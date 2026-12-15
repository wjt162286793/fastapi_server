import asyncio
import hashlib
import json
from fastapi.testclient import TestClient

from app.api import bigdata, files
from app.config import settings
from app.core.auth import AuthFailure
from app.main import app


def test_tusd_auth_check_supports_proxy_authorization(monkeypatch):
    async def authenticate(authorization, _db, app_name):
        assert app_name == "bigdata"
        if authorization != "valid-token":
            raise AuthFailure(7002, "token已失效")

    async def fake_db():
        return object()

    monkeypatch.setattr(files, "authenticate", authenticate)
    app.dependency_overrides[files.get_db] = fake_db
    try:
        client = TestClient(app)
        allowed = client.get("/fileMode/internal/auth-check", headers={"Authorization": "valid-token"})
        denied = client.get("/fileMode/internal/auth-check")
    finally:
        app.dependency_overrides.pop(files.get_db, None)

    assert allowed.status_code == 204
    assert denied.status_code == 401


def test_tusd_pre_create_hook_authenticates_forwarded_authorization(monkeypatch):
    received = {}

    async def authenticate(authorization, _db, app_name):
        received.update(authorization=authorization, app_name=app_name)

    async def fake_db():
        return object()

    monkeypatch.setattr(files, "authenticate", authenticate)
    app.dependency_overrides[files.get_db] = fake_db
    try:
        response = TestClient(app).post(
            "/fileMode/internal/pre-create",
            json={
                "Type": "pre-create",
                "Event": {"HTTPRequest": {"Header": {"Authorization": ["Bearer test-token"]}}},
            },
        )
    finally:
        app.dependency_overrides.pop(files.get_db, None)

    assert response.status_code == 200
    assert response.json() == {}
    assert received == {"authorization": "Bearer test-token", "app_name": "bigdata"}


def test_tusd_pre_create_hook_returns_rejection_for_invalid_token(monkeypatch):
    async def authenticate(_authorization, _db, _app_name):
        raise AuthFailure(7002, "token已失效")

    async def fake_db():
        return object()

    monkeypatch.setattr(files, "authenticate", authenticate)
    app.dependency_overrides[files.get_db] = fake_db
    try:
        response = TestClient(app).post(
            "/fileMode/internal/pre-create",
            json={
                "Type": "pre-create",
                "Event": {"HTTPRequest": {"Header": {"Authorization": ["Bearer bad-token"]}}},
            },
        )
    finally:
        app.dependency_overrides.pop(files.get_db, None)

    assert response.status_code == 200
    assert response.json()["RejectUpload"] is True
    assert response.json()["HTTPResponse"]["StatusCode"] == 401


def test_file_items_read_tusd_info_files_and_skip_incomplete_uploads(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", tmp_path)
    (tmp_path / "complete-id").write_bytes(b"complete")
    (tmp_path / "complete-id.info").write_text(json.dumps({
        "ID": "complete-id",
        "Size": 8,
        "Offset": 0,
        "MetaData": {"name": "archive.zip"},
    }), encoding="utf-8")
    (tmp_path / "partial-id").write_bytes(b"part")
    (tmp_path / "partial-id.info").write_text(json.dumps({
        "ID": "partial-id",
        "Size": 8,
        "Offset": 4,
        "MetaData": {"name": "partial.zip"},
    }), encoding="utf-8")

    items = bigdata.file_items_from_disk()

    assert len(items) == 1
    assert items[0]["tus_id"] == "complete-id"
    assert items[0]["name"] == "archive.zip"
    assert items[0]["size"] == 8
    assert items[0]["extension"] == "zip"


def test_save_hash_accepts_frontend_payload_and_tusd_info(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", tmp_path)
    upload_id = "upload_123"
    content = b"archive contents"
    (tmp_path / upload_id).write_bytes(content)
    (tmp_path / f"{upload_id}.info").write_text(
        json.dumps({
            "ID": upload_id,
            "Size": len(content),
            "Offset": 0,
            "MetaData": {"name": "archive.zip"},
        }),
        encoding="utf-8",
    )
    stored_rows = []

    async def request_data(_request):
        return {"tus_id": upload_id, "name": "archive.zip", "extension": "zip", "size": len(content)}

    async def execute(_db, _sql, params):
        stored_rows.append(params)

    async def fetch_one(_db, _sql, params):
        if "bigdata_upload_owners" in _sql:
            return {"owner_id": "alice"}
        return {
            "hash": params[0],
            "tus_id": upload_id,
            "name": "archive.zip",
            "extension": "zip",
            "size": len(content),
        }

    class FakeDatabase:
        info = {}

        async def commit(self):
            pass

        async def rollback(self):
            pass

    monkeypatch.setattr(bigdata, "request_data", request_data)
    monkeypatch.setattr(bigdata, "execute", execute)
    monkeypatch.setattr(bigdata, "fetch_one", fetch_one)

    result = asyncio.run(
        bigdata.save_hash(
            object(),
            auth=({"id": "alice"}, "token"),
            db=FakeDatabase(),
        )
    )

    assert result["code"] == 200
    assert result["data"]["hash"] == hashlib.sha256(content).hexdigest()
    assert result["data"]["duplicate"] is False
    assert stored_rows[0][0] == hashlib.sha256(content).hexdigest()
    assert stored_rows[1][0] == "alice"
