import base64
import hashlib
import hmac
import json
import time
from typing import Any

from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.db import fetch_one, get_db


FALLBACK_USERS = {
    "admin": {
        "id": "user_admin",
        "account": "admin",
        "displayName": "平台管理员",
        "status": 1,
        "passwordSalt": "8b976bc3372750f47ac219a993bd2f91",
        "passwordHash": "0c5450eca3156fbbf50d0ce335b049e121eade57196a881434b9881743f7b8ef2299152b784c4c51ed95dda50ebc3dddaf739cd7774488ec034c5539ac9b4216",
        "appRuleList": ["exchange", "bigdata", "aisystem"],
    },
    "tenement": {
        "id": "user_tenement",
        "account": "tenement",
        "displayName": "租户用户",
        "status": 1,
        "passwordSalt": "841ad970417f28d419952f0a69c67991",
        "passwordHash": "fa9822ffc64b7888be70b6d0a0a27db9ded70abaca247bbc698aed563ee6107a319c8be9af7bc968e5fce450a076724f20d0e2c3f6a05acf23e215c1581ac15c",
        "appRuleList": ["exchange", "bigdata"],
    },
}


class AuthFailure(Exception):
    def __init__(self, code: int, message: str):
        self.code = code
        self.message = message


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _sign(value: str) -> str:
    return hmac.new(settings.auth_token_secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def _hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha512", password.encode(), salt.encode(), 120000, dklen=64).hex()


def _parse_rule_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if item]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return [str(item) for item in parsed if item]
        except ValueError:
            return [item.strip() for item in value.split(",") if item.strip()]
    return []


def _normalize_user(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    return {
        "id": str(row.get("id")),
        "account": row.get("account"),
        "displayName": row.get("display_name") or row.get("displayName") or row.get("account"),
        "status": int(row.get("status") if row.get("status") is not None else 1),
        "passwordSalt": row.get("password_salt") or row.get("passwordSalt"),
        "passwordHash": row.get("password_hash") or row.get("passwordHash"),
        "appRuleList": _parse_rule_list(row.get("app_rule_list") or row.get("appRuleList")),
    }


async def find_user(db: AsyncSession, account: str | None = None, user_id: str | None = None) -> dict[str, Any] | None:
    column, value = ("account", account) if account is not None else ("id", user_id)
    try:
        row = await fetch_one(
            db,
            f"SELECT id, account, display_name, password_salt, password_hash, app_rule_list, status FROM integration_users WHERE {column} = ? LIMIT 1",
            [value],
        )
        if row:
            return _normalize_user(row)
    except Exception:
        await db.rollback()
    if account is not None:
        return FALLBACK_USERS.get(account)
    return next((user for user in FALLBACK_USERS.values() if user["id"] == user_id), None)


def build_user_info(user: dict[str, Any], token: str) -> dict[str, Any]:
    return {
        "user_id": user["id"],
        "account": user["account"],
        "displayName": user["displayName"],
        "token": token,
        "appRuleList": user["appRuleList"],
    }


async def login_by_password(db: AsyncSession, account: str, password: str, app_name: str | None = None) -> dict[str, Any]:
    user = await find_user(db, account=account)
    if not user or not hmac.compare_digest(_hash_password(password, user["passwordSalt"]), user["passwordHash"]):
        return {"ok": False, "code": 7003, "msg": "账号密码错误"}
    if user["status"] != 1:
        return {"ok": False, "code": 7005, "msg": "账号已被禁用"}
    if app_name and app_name not in user["appRuleList"]:
        return {"ok": False, "code": 7006, "msg": "当前账号无权限访问该系统"}
    now = int(time.time())
    payload = {"uid": user["id"], "account": user["account"], "iat": now, "exp": now + settings.auth_token_expires_in}
    encoded = _b64encode(json.dumps(payload, separators=(",", ":")).encode())
    token = f"{encoded}.{_sign(encoded)}"
    return {"ok": True, "code": 200, "msg": "success", "data": build_user_info(user, token)}


async def authenticate(
    authorization: str | None,
    db: AsyncSession,
    app_name: str | None = None,
) -> tuple[dict[str, Any], str]:
    token = (authorization or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token:
        raise AuthFailure(7001, "未提供认证token")
    parts = token.split(".")
    if len(parts) != 2 or not hmac.compare_digest(parts[1], _sign(parts[0])):
        raise AuthFailure(7002, "token已失效")
    try:
        payload = json.loads(_b64decode(parts[0]))
    except (ValueError, json.JSONDecodeError):
        raise AuthFailure(7002, "token已失效")
    if not payload.get("exp") or int(payload["exp"]) < int(time.time()):
        raise AuthFailure(7002, "token已失效")
    user = await find_user(db, user_id=str(payload.get("uid", "")))
    if not user or user["status"] != 1:
        raise AuthFailure(7002, "token已失效")
    if app_name and app_name not in user["appRuleList"]:
        raise AuthFailure(7006, "当前账号无权限访问该系统")
    return user, token


def auth_dependency(app_name: str | None = None):
    async def dependency(
        authorization: str | None = Header(default=None),
        db: AsyncSession = Depends(get_db),
    ) -> tuple[dict[str, Any], str]:
        return await authenticate(authorization, db, app_name)

    return dependency
