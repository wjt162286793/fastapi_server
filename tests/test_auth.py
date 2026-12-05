import asyncio
import json
import time

import jwt
import pytest
from fastapi.testclient import TestClient

from app.api import auth as auth_api
from app.config import settings
from app.core import auth
from app.core.db import get_db
from app.main import app
from app.schemas.auth import RegisterRequest


class FakeDatabase:
    async def rollback(self):
        pass


def test_register_schema_normalizes_account_and_requires_strong_password():
    request = RegisterRequest.model_validate(
        {"account": "New.User_1", "password": "A-long-test-password-123", "displayName": " New User "}
    )

    assert request.account == "new.user_1"
    assert request.display_name == "New User"
    with pytest.raises(ValueError):
        RegisterRequest.model_validate({"account": "new", "password": "short"})


def test_password_hash_uses_argon2id_and_accepts_legacy_pbkdf2():
    password = "A-long-test-password-123"
    encoded_hash = auth.password_hasher.hash(password)

    assert encoded_hash.startswith("$argon2id$")
    assert auth._verify_password(password, {"passwordHash": encoded_hash})
    assert not auth._verify_password("wrong-password", {"passwordHash": encoded_hash})
    assert auth._verify_password(
        password,
        {"passwordSalt": "legacy-salt", "passwordHash": auth._hash_password(password, "legacy-salt")},
    )

def test_demo_account_fallback_is_opt_in(monkeypatch):
    async def no_database_user(_db, _sql, _params):
        return None

    monkeypatch.setattr(auth, "fetch_one", no_database_user)
    monkeypatch.setattr(settings, "auth_demo_fallback_enabled", False)
    assert asyncio.run(auth.find_user(FakeDatabase(), account="admin")) is None

    monkeypatch.setattr(settings, "auth_demo_fallback_enabled", True)
    assert asyncio.run(auth.find_user(FakeDatabase(), account="admin")) == auth.FALLBACK_USERS["admin"]


def test_jwt_contains_standard_claims_and_validates_for_registered_user(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret_key", "test-jwt-signing-key-" * 3)
    user = {
        "id": "user-123",
        "account": "new.user",
        "displayName": "New User",
        "status": 1,
        "appRuleList": ["main", "exchange", "bigdata", "aisystem"],
    }
    token = auth._create_access_token(user)
    claims = jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=["HS256"],
        audience=settings.jwt_audience,
        issuer=settings.jwt_issuer,
    )

    assert claims["sub"] == user["id"]
    assert claims["account"] == user["account"]
    assert claims["exp"] > claims["iat"]

    async def fake_find_user(_db, user_id=None, account=None):
        assert user_id == user["id"]
        return user

    monkeypatch.setattr(auth, "find_user", fake_find_user)
    authenticated_user, authenticated_token = asyncio.run(auth.authenticate(f"Bearer {token}", object(), "bigdata"))
    assert authenticated_user == user
    assert authenticated_token == token


def test_legacy_hmac_token_remains_valid_during_migration(monkeypatch):
    user = {
        "id": "user-legacy",
        "account": "legacy",
        "displayName": "Legacy User",
        "status": 1,
        "appRuleList": ["exchange"],
    }
    payload = auth._b64encode(
        json.dumps({"uid": user["id"], "exp": int(time.time()) + 60}, separators=(",", ":")).encode()
    )
    token = f"{payload}.{auth._sign(payload)}"

    async def fake_find_user(_db, user_id=None, account=None):
        return user if user_id == user["id"] else None

    monkeypatch.setattr(auth, "find_user", fake_find_user)
    authenticated_user, _ = asyncio.run(auth.authenticate(token, object(), "exchange"))
    assert authenticated_user == user


def test_register_creates_argon2_user_with_public_app_permissions(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret_key", "test-jwt-signing-key-" * 3)
    inserted = {}

    async def fake_fetch_one(_db, _sql, _params):
        return None

    async def fake_execute(_db, _sql, params):
        inserted["params"] = params
        return 1

    monkeypatch.setattr(auth, "fetch_one", fake_fetch_one)
    monkeypatch.setattr(auth, "execute", fake_execute)
    result = asyncio.run(
        auth.register_user(FakeDatabase(), "new.user", "A-long-test-password-123", "New User")
    )

    assert result["code"] == 200
    assert result["data"]["appRuleList"] == ["main", "exchange", "bigdata", "aisystem"]
    assert "devops" not in result["data"]["appRuleList"]
    assert inserted["params"][4].startswith("$argon2id$")
    assert auth.password_hasher.verify(inserted["params"][4], "A-long-test-password-123")


def test_register_endpoint_validates_and_delegates(monkeypatch):
    received = {}

    async def fake_register_user(_db, account, password, display_name):
        received.update(account=account, password=password, display_name=display_name)
        return {"code": 200, "msg": "success", "data": {"token": "test-token"}}

    async def fake_db():
        yield FakeDatabase()

    monkeypatch.setattr(auth_api, "register_user", fake_register_user)
    app.dependency_overrides[get_db] = fake_db
    try:
        client = TestClient(app)
        response = client.post(
            "/auth/register",
            json={"account": "New.User", "password": "A-long-test-password-123", "displayName": "New User"},
        )
        invalid = client.post("/auth/register", json={"account": "bad", "password": "short"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    assert response.json()["data"]["token"] == "test-token"
    assert received == {
        "account": "new.user",
        "password": "A-long-test-password-123",
        "display_name": "New User",
    }
    assert invalid.json()["code"] == 7004
