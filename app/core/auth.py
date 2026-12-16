import asyncio
import base64
import hashlib
import hmac
import json
import time
import uuid
from hashlib import sha256
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, Header
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from redis.exceptions import RedisError

from app.config import settings
from app.core.cache import get_redis
from app.core.db import execute, fetch_one, get_db


password_hasher = PasswordHasher()
PUBLIC_APP_RULES = ["main", "exchange", "bigdata", "aisystem"]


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
    secret = settings.auth_token_secret.encode()
    if len(secret) < 32:
        raise ValueError("AUTH_TOKEN_SECRET must contain at least 32 bytes")
    return hmac.new(secret, value.encode(), hashlib.sha256).hexdigest()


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
        "_persisted": True,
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
    except Exception as exc:
        await db.rollback()
        if not settings.auth_demo_fallback_enabled:
            raise AuthFailure(7500, "认证数据库暂不可用") from exc
    if settings.auth_demo_fallback_enabled and account is not None:
        return FALLBACK_USERS.get(account)
    if settings.auth_demo_fallback_enabled and user_id is not None:
        return next((user for user in FALLBACK_USERS.values() if user["id"] == user_id), None)
    return None


def build_user_info(user: dict[str, Any], token: str) -> dict[str, Any]:
    return {
        "user_id": user["id"],
        "account": user["account"],
        "displayName": user["displayName"],
        "token": token,
        "appRuleList": user["appRuleList"],
    }


def _verify_password(password: str, user: dict[str, Any]) -> bool:
    encoded_hash = str(user.get("passwordHash") or "")
    if encoded_hash.startswith("$argon2id$"):
        try:
            return password_hasher.verify(encoded_hash, password)
        except (InvalidHashError, VerificationError, VerifyMismatchError):
            return False
    salt = str(user.get("passwordSalt") or "")
    return bool(salt and hmac.compare_digest(_hash_password(password, salt), encoded_hash))


def _create_access_token(user: dict[str, Any]) -> str:
    secret = settings.jwt_secret_key.encode("utf-8")
    if len(secret) < 32:
        raise RuntimeError("JWT_SECRET_KEY must contain at least 32 bytes")
    issued_at = int(time.time())
    claims = {
        "sub": user["id"],
        "uid": user["id"],
        "account": user["account"],
        "iat": issued_at,
        "nbf": issued_at,
        "exp": issued_at + settings.jwt_access_token_expires_in,
        "jti": str(uuid.uuid4()),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
    }
    return jwt.encode(claims, secret, algorithm="HS256")


def _decode_access_token(token: str) -> dict[str, Any]:
    try:
        return jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=["HS256"],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
        )
    except jwt.PyJWTError:
        raise AuthFailure(7002, "token已失效")


def _decode_legacy_token(token: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 2:
        raise AuthFailure(7002, "token已失效")
    try:
        signature = _sign(parts[0])
    except ValueError:
        raise AuthFailure(7002, "token已失效")
    if not hmac.compare_digest(parts[1], signature):
        raise AuthFailure(7002, "token已失效")
    try:
        payload = json.loads(_b64decode(parts[0]))
    except (ValueError, json.JSONDecodeError):
        raise AuthFailure(7002, "token已失效")
    if not payload.get("exp") or int(payload["exp"]) < int(time.time()):
        raise AuthFailure(7002, "token已失效")
    return payload


async def login_by_password(
    db: AsyncSession,
    account: str,
    password: str,
    app_name: str | None = None,
    client_ip: str | None = None,
) -> dict[str, Any]:
    normalized_account = account.strip().lower()
    redis = get_redis()
    rate_identity = f"{client_ip or 'unknown'}:{normalized_account}"
    rate_key = f"auth:login:{sha256(rate_identity.encode()).hexdigest()}"
    if redis is not None:
        try:
            attempts = await redis.incr(rate_key)
            if attempts == 1:
                await redis.expire(rate_key, settings.auth_login_attempt_window)
            if attempts > settings.auth_login_attempt_limit:
                return {"ok": False, "code": 7009, "msg": "登录尝试过于频繁，请稍后再试"}
        except RedisError:
            return {"ok": False, "code": 7500, "msg": "认证服务暂不可用"}

    user = await find_user(db, account=normalized_account)
    if not user or not await asyncio.to_thread(_verify_password, password, user):
        return {"ok": False, "code": 7003, "msg": "账号密码错误"}
    if redis is not None:
        try:
            await redis.delete(rate_key)
        except RedisError:
            return {"ok": False, "code": 7500, "msg": "认证服务暂不可用"}
    if user["status"] != 1:
        return {"ok": False, "code": 7005, "msg": "账号已被禁用"}
    if app_name and app_name not in user["appRuleList"]:
        return {"ok": False, "code": 7006, "msg": "当前账号无权限访问该系统"}
    if user.get("_persisted") and (
        not str(user["passwordHash"]).startswith("$argon2id$")
        or password_hasher.check_needs_rehash(user["passwordHash"])
    ):
        try:
            await execute(
                db,
                "UPDATE integration_users SET password_salt = ?, password_hash = ?, updated_at = NOW() WHERE id = ? AND password_hash = ?",
                ["argon2id", await asyncio.to_thread(password_hasher.hash, password), user["id"], user["passwordHash"]],
            )
        except Exception:
            await db.rollback()
    token = _create_access_token(user)
    return {"ok": True, "code": 200, "msg": "success", "data": build_user_info(user, token)}


async def register_user(
    db: AsyncSession,
    account: str,
    password: str,
    display_name: str | None = None,
) -> dict[str, Any]:
    account = account.strip().lower()
    try:
        existing = await fetch_one(db, "SELECT id FROM integration_users WHERE account = ? LIMIT 1", [account])
    except Exception:
        await db.rollback()
        return {"code": 7500, "msg": "注册服务暂不可用"}
    if existing or (settings.auth_demo_fallback_enabled and account in FALLBACK_USERS):
        return {"code": 7008, "msg": "账号已存在"}
    user = {
        "id": str(uuid.uuid4()),
        "account": account,
        "displayName": (display_name or account).strip()[:64] or account,
        "status": 1,
        "passwordSalt": "argon2id",
        "passwordHash": await asyncio.to_thread(password_hasher.hash, password),
        "appRuleList": PUBLIC_APP_RULES.copy(),
        "_persisted": True,
    }
    token = _create_access_token(user)
    try:
        await execute(
            db,
            """INSERT INTO integration_users
               (id, account, display_name, password_salt, password_hash, app_rule_list, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, NOW(), NOW())""",
            [
                user["id"],
                user["account"],
                user["displayName"],
                user["passwordSalt"],
                user["passwordHash"],
                json.dumps(user["appRuleList"], separators=(",", ":")),
                user["status"],
            ],
        )
    except IntegrityError:
        await db.rollback()
        return {"code": 7008, "msg": "账号已存在"}
    except Exception:
        await db.rollback()
        return {"code": 7500, "msg": "注册服务暂不可用"}
    return {"code": 200, "msg": "success", "data": build_user_info(user, token)}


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
    payload = _decode_access_token(token) if token.count(".") == 2 else _decode_legacy_token(token)
    redis = get_redis()
    if redis is not None:
        try:
            if await redis.exists(f"auth:revoked:{sha256(token.encode()).hexdigest()}"):
                raise AuthFailure(7002, "token已失效")
        except RedisError:
            raise AuthFailure(7500, "认证服务暂不可用")
    user = await find_user(db, user_id=str(payload.get("uid") or payload.get("sub") or ""))
    if not user or user["status"] != 1:
        raise AuthFailure(7002, "token已失效")
    if app_name and app_name not in user["appRuleList"]:
        raise AuthFailure(7006, "当前账号无权限访问该系统")
    return user, token


async def revoke_access_token(token: str) -> None:
    redis = get_redis()
    if redis is None:
        return
    payload = _decode_access_token(token) if token.count(".") == 2 else _decode_legacy_token(token)
    remaining = int(payload.get("exp") or 0) - int(time.time())
    if remaining > 0:
        try:
            await redis.set(
                f"auth:revoked:{sha256(token.encode()).hexdigest()}",
                "1",
                ex=remaining,
            )
        except RedisError:
            raise AuthFailure(7500, "认证服务暂不可用")


def auth_dependency(app_name: str | None = None):
    async def dependency(
        authorization: str | None = Header(default=None),
        db: AsyncSession = Depends(get_db),
    ) -> tuple[dict[str, Any], str]:
        return await authenticate(authorization, db, app_name)

    return dependency
