import base64
import json
import os
import uuid

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient

from app.api import auth
from app.core import credentials
from app.main import app


def encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def seal(client, path, age=0):
    response = client.get("/auth/public-key")
    assert response.headers["cache-control"] == "no-store"
    config = response.json()
    key = serialization.load_der_public_key(base64.b64decode(config["spki"]))
    cek = AESGCM.generate_key(bit_length=256)
    wrapped = key.encrypt(cek, padding.OAEP(
        mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None,
    ))
    header = encode(b'{"alg":"RSA-OAEP-256","enc":"A256GCM"}')
    payload = {
        "path": path, "issuedAt": config["issuedAt"] - age, "id": uuid.uuid4().hex,
        "data": {"account": "sample", "password": "密" * 128},
    }
    iv = os.urandom(12)
    ciphertext = AESGCM(cek).encrypt(iv, json.dumps(payload).encode(), header.encode())
    return {"jwe": ".".join([header, encode(wrapped), encode(iv), encode(ciphertext[:-16]), encode(ciphertext[-16:])])}


@pytest.fixture
def client(monkeypatch):
    async def accept(_db, account, password, *_):
        assert account == "sample" and password == "密" * 128
        return {"code": 200}

    monkeypatch.setattr(credentials, "get_redis", lambda: None)
    monkeypatch.setattr(auth, "login_by_password", accept)
    monkeypatch.setattr(auth, "register_user", accept)
    return TestClient(app)


@pytest.mark.parametrize("path", ["/auth/login", "/auth/register", "/portal/login", "/devops/login", "/exchange/login"])
def test_encrypted_credentials(client, path):
    body = seal(client, path)
    response = client.post(path, json=body)
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["code"] == 200
    assert client.post(path, json=body).json()["code"] == 7010
    assert client.post(path, json={"account": "sample", "password": "plaintext"}).json()["code"] == 7010


def test_wrong_path_expired_and_changed_message(client):
    path = "/auth/login"
    changed = seal(client, path)
    parts = changed["jwe"].split(".")
    parts[4] = encode(os.urandom(16))
    for body in [seal(client, "/auth/register"), seal(client, path, 120), {"jwe": ".".join(parts)}, {"jwe": "bad"}]:
        assert client.post(path, json=body).json()["code"] == 7010
