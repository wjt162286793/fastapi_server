import secrets

from fastapi.testclient import TestClient

from app.config import settings
from app.i18n import (
    prefers_english,
    translate_json_body,
    translate_message,
    translate_response_messages,
)
from app.main import app


def test_language_preference_respects_quality_and_defaults_to_chinese():
    assert prefers_english("en-US,en;q=0.9,zh-CN;q=0.7")
    assert not prefers_english("en-US;q=0.5,zh-CN;q=1")
    assert not prefers_english(None)


def test_only_known_user_message_fields_are_translated():
    source = {
        "msg": "账号密码错误",
        "data": {
            "displayName": "平台管理员",
            "answer": "账号密码错误",
            "message": "账号密码错误",
        },
    }

    translated = translate_response_messages(source)

    assert translated["msg"] == "Incorrect username or password."
    assert translated["data"] == source["data"]


def test_json_body_translates_nested_validation_messages():
    body = b'{"detail":[{"msg":"Value error, \xe8\xb4\xa6\xe5\x8f\xb7\xe5\x8f\xaa\xe8\x83\xbd\xe5\x8c\x85\xe5\x90\xab\xe5\xad\x97\xe6\xaf\x8d\xe3\x80\x81\xe6\x95\xb0\xe5\xad\x97\xe3\x80\x81\xe7\x82\xb9\xe3\x80\x81\xe6\xa8\xaa\xe7\xba\xbf\xe5\x92\x8c\xe4\xb8\x8b\xe5\x88\x92\xe7\xba\xbf"}]}'

    translated = translate_json_body(body).decode("utf-8")

    assert "Username may contain only letters" in translated
    assert "Value error" in translated


def test_devops_success_and_failure_messages_are_localized_without_touching_data():
    source = {
        "msg": "系统已更新",
        "data": {
            "status": "运行中",
            "name": "我的系统",
            "message": "系统已更新",
        },
    }

    translated = translate_response_messages(source)

    assert translated["msg"] == "System updated."
    assert translated["data"] == source["data"]
    assert translate_message("模板版本已变化，请重新加载") == (
        "The template version has changed. Reload it and try again."
    )
    assert translate_message("已回滚到 v12") == "Rolled back to v12"


def test_auth_validation_response_follows_accept_language(monkeypatch, tmp_path):
    # TestClient runs the app lifespan, including on a read-only CI checkout.
    monkeypatch.setattr(settings, "jwt_secret_key", secrets.token_hex(32))
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "redis_url", "")
    monkeypatch.setattr(settings, "auth_private_key_file", None)

    with TestClient(app, base_url="https://testserver") as client:
        chinese = client.post("/auth/login", json={})
        english = client.post(
            "/auth/login",
            json={},
            headers={"Accept-Language": "en-US"},
        )

    assert chinese.json()["msg"] == "账号或密码不能为空"
    assert english.json()["msg"] == "Username and password are required."
    assert "accept-language" in chinese.headers["vary"].lower()
    assert "accept-language" in english.headers["vary"].lower()
