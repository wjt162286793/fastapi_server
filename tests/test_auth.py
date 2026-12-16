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

    class FakeRedis:
        async def exists(self, _key):
            return 0

    monkeypatch.setattr(auth, "get_redis", lambda: FakeRedis())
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


def test_login_rate_limit_blocks_repeated_failures(monkeypatch):
    class FakeRedis:
        def __init__(self):
            self.count = 0
            self.expiration = None

        async def incr(self, _key):
            self.count += 1
            return self.count

        async def expire(self, _key, seconds):
            self.expiration = seconds

    redis = FakeRedis()

    async def missing_user(_db, account=None, user_id=None):
        return None

    monkeypatch.setattr(auth, "get_redis", lambda: redis)
    monkeypatch.setattr(auth, "find_user", missing_user)
    monkeypatch.setattr(settings, "auth_login_attempt_limit", 1)
    monkeypatch.setattr(settings, "auth_login_attempt_window", 900)

    first = asyncio.run(auth.login_by_password(FakeDatabase(), "unknown", "wrong", client_ip="127.0.0.1"))
    second = asyncio.run(auth.login_by_password(FakeDatabase(), "unknown", "wrong", client_ip="127.0.0.1"))

    assert first["code"] == 7003
    assert second["code"] == 7009
    assert redis.count == 2
    assert redis.expiration == 900


def test_logout_revokes_token_until_expiration(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret_key", "test-jwt-signing-key-" * 3)
    user = {
        "id": "user-123",
        "account": "new.user",
        "displayName": "New User",
        "status": 1,
        "appRuleList": ["main"],
    }
    token = auth._create_access_token(user)
    stored = {}

    class FakeRedis:
        async def set(self, key, value, ex):
            stored.update(key=key, value=value, expiration=ex)

    monkeypatch.setattr(auth, "get_redis", lambda: FakeRedis())

    asyncio.run(auth.revoke_access_token(token))

    assert stored["key"] == f"auth:revoked:{auth.sha256(token.encode()).hexdigest()}"
    assert stored["value"] == "1"
    assert stored["expiration"] > 0


def test_authentication_rejects_revoked_token(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret_key", "test-jwt-signing-key-" * 3)
    user = {
        "id": "user-123",
        "account": "new.user",
        "displayName": "New User",
        "status": 1,
        "appRuleList": ["main"],
    }
    token = auth._create_access_token(user)

    class FakeRedis:
        async def exists(self, _key):
            return 1

    monkeypatch.setattr(auth, "get_redis", lambda: FakeRedis())

    with pytest.raises(auth.AuthFailure) as failure:
        asyncio.run(auth.authenticate(token, FakeDatabase()))

    assert failure.value.code == 7002


def test_legacy_hmac_token_remains_valid_during_migration(monkeypatch):
    monkeypatch.setattr(settings, "auth_token_secret", "test-legacy-signing-secret-" * 2)
    user = {
        "id": "user-legacy",
        "account": "legacy",
        "displayName": "Legacy User",
        "status": 1,
        "appRuleList": ["exchange"],
    }

    class FakeRedis:
        async def exists(self, _key):
            return 0

    payload = auth._b64encode(
        json.dumps({"uid": user["id"], "exp": int(time.time()) + 60}, separators=(",", ":")).encode()
    )
    token = f"{payload}.{auth._sign(payload)}"

    async def fake_find_user(_db, user_id=None, account=None):
        return user if user_id == user["id"] else None

    monkeypatch.setattr(auth, "find_user", fake_find_user)
    monkeypatch.setattr(auth, "get_redis", lambda: FakeRedis())
    authenticated_user, _ = asyncio.run(auth.authenticate(token, object(), "exchange"))
    assert authenticated_user == user


def test_legacy_hmac_token_is_rejected_without_a_strong_secret(monkeypatch):
    monkeypatch.setattr(settings, "auth_token_secret", "")

    with pytest.raises(auth.AuthFailure) as failure:
        auth._decode_legacy_token("payload.signature")

    assert failure.value.code == 7002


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


def test_devops_login_accepts_registered_user_without_devops_permission(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret_key", "test-jwt-signing-key-" * 3)

    class FakeRedis:
        async def incr(self, _key):
            return 1

        async def expire(self, _key, _seconds):
            return True

        async def delete(self, _key):
            return 1

    monkeypatch.setattr(auth, "get_redis", lambda: FakeRedis())
    user = {
        "id": "user-registered",
        "account": "new.user",
        "displayName": "New User",
        "status": 1,
        "appRuleList": ["main", "exchange", "bigdata", "aisystem"],
    }

    async def fake_find_user(_db, account=None, user_id=None):
        assert account == "new.user"
        return user

    monkeypatch.setattr(auth, "find_user", fake_find_user)
    monkeypatch.setattr(auth, "_verify_password", lambda _password, _user: True)

    result = asyncio.run(auth.login_by_password(FakeDatabase(), "New.User", "valid-password"))

    assert result["code"] == 200
    assert result["data"]["token"]
    assert "devops" not in result["data"]["appRuleList"]


def test_devops_login_endpoint_does_not_apply_an_app_permission_scope(monkeypatch):
    received = {}

    async def fake_login_by_password(_db, account, password, app_name=None, client_ip=None):
        received.update(account=account, password=password, app_name=app_name, client_ip=client_ip)
        return {"code": 200, "msg": "success", "data": {"token": "registered-user-token"}}

    async def fake_db():
        yield FakeDatabase()

    monkeypatch.setattr(auth_api, "login_by_password", fake_login_by_password)
    app.dependency_overrides[get_db] = fake_db
    try:
        response = TestClient(app, base_url="https://testserver").post(
            "/devops/login",
            json={"account": "new.user", "password": "valid-password"},
        )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    assert response.json()["code"] == 200
    assert received == {
        "account": "new.user",
        "password": "valid-password",
        "app_name": None,
        "client_ip": "testclient",
    }


def test_devops_user_info_accepts_registered_user_without_app_permission(monkeypatch):
    user = {
        "id": "user-registered",
        "account": "new.user",
        "displayName": "New User",
        "status": 1,
        "appRuleList": ["main", "exchange", "bigdata", "aisystem"],
    }
    received = {}

    async def fake_authenticate(_authorization, _db, app_name=None):
        received["app_name"] = app_name
        return user, "registered-user-token"

    async def fake_db():
        yield FakeDatabase()

    monkeypatch.setattr(auth, "authenticate", fake_authenticate)
    app.dependency_overrides[get_db] = fake_db
    try:
        response = TestClient(app).get(
            "/devops/userInfo",
            headers={"Authorization": "Bearer registered-user-token"},
        )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    assert response.json()["code"] == 200
    assert response.json()["data"]["account"] == "new.user"
    assert received["app_name"] is None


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
        client = TestClient(app, base_url="https://testserver")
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
