"""Narrow compact JWE profile for browser login and registration."""
import asyncio
import base64
import json
import time
from functools import lru_cache

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from redis.exceptions import RedisError

from app.config import settings
from app.core.auth import AuthFailure
from app.core.cache import get_redis

TTL = 90
HEADER = {"alg": "RSA-OAEP-256", "enc": "A256GCM"}
_seen: dict[str, float] = {}


@lru_cache(maxsize=1)
def private_key() -> rsa.RSAPrivateKey:
    path = settings.auth_private_key_file
    if not path:
        return rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 2048:
        raise ValueError("AUTH_PRIVATE_KEY_FILE requires RSA 2048 or stronger")
    return key


def public_config() -> dict:
    public = private_key().public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return {"spki": base64.b64encode(public).decode(), "issuedAt": int(time.time())}


def _decode(value: str) -> bytes:
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def _decrypt(value: str, path: str) -> tuple[dict, str]:
    header, wrapped, iv, ciphertext, tag = value.split(".")
    if json.loads(_decode(header)) != HEADER:
        raise ValueError
    nonce, mac = _decode(iv), _decode(tag)
    if len(nonce) != 12 or len(mac) != 16:
        raise ValueError
    key = private_key().decrypt(
        _decode(wrapped),
        padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
    )
    if len(key) != 32:
        raise ValueError
    payload = json.loads(AESGCM(key).decrypt(nonce, _decode(ciphertext) + mac, header.encode()))
    if not isinstance(payload, dict) or payload.get("path") != path:
        raise ValueError
    issued = payload.get("issuedAt")
    if type(issued) is not int or not -5 <= time.time() - issued <= TTL:
        raise ValueError
    data, request_id = payload.get("data"), payload.get("id")
    if not isinstance(data, dict) or not isinstance(request_id, str) or len(request_id) != 32:
        raise ValueError
    return data, bytes.fromhex(request_id).hex()


async def _accept_once(request_id: str) -> bool:
    redis = get_redis()
    if redis is not None:
        return bool(await redis.set("auth:once:" + request_id, "1", ex=TTL + 6, nx=True))
    # Single-process development only. Never evict an unexpired entry.
    now = time.monotonic()
    if len(_seen) >= 4096:
        for key in [k for k, expiry in _seen.items() if expiry <= now]:
            del _seen[key]
    if request_id in _seen or len(_seen) >= 4096:
        return False
    _seen[request_id] = now + TTL + 6
    return True


async def credential_data(body: dict, path: str, secure: bool) -> dict:
    # Legacy API clients can submit a normal body over HTTPS only.
    if "jwe" not in body and secure:
        return body
    value = body.get("jwe")
    try:
        if not isinstance(value, str) or len(value) > 8192 or len(body) != 1:
            raise ValueError
        data, request_id = await asyncio.to_thread(_decrypt, value, path)
        if await _accept_once(request_id):
            return data
    except RedisError as exc:
        raise AuthFailure(7500, "认证服务暂不可用") from exc
    except (ValueError, InvalidTag, RecursionError):
        pass
    raise AuthFailure(7010, "登录请求无效或已过期，请重新提交")
