import asyncio
import json
from contextlib import asynccontextmanager
from contextlib import suppress

from fastapi import Depends, FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app.api import ai, auth, bigdata, exchange, files
from app.devops import api as devops_api
from app.config import PROJECT_ROOT, settings
from app.core.cache import close_redis, get_redis
from app.core.credentials import private_key
from app.core.auth import AuthFailure, auth_dependency, authenticate
from app.core.db import SessionLocal, engine, fetch_one, get_db


@asynccontextmanager
async def lifespan(_: FastAPI):
    if len(settings.jwt_secret_key.encode()) < 32 or settings.jwt_secret_key == settings.auth_token_secret:
        raise RuntimeError("请配置至少 32 字节且独立的 JWT_SECRET_KEY")
    if settings.auth_private_key_file and not settings.redis_url:
        raise RuntimeError("配置共享登录密钥时必须启用 Redis")
    await asyncio.to_thread(private_key)
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    redis = get_redis()
    try:
        if redis is not None:
            await redis.ping()
        yield
    finally:
        await close_redis()
        await engine.dispose()


app = FastAPI(title=settings.app_name, version=settings.app_version, lifespan=lifespan)
origins = [origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(AuthFailure)
async def auth_failure_handler(_: Request, exc: AuthFailure):
    return JSONResponse(
        status_code=200, content={"code": exc.code, "msg": exc.message},
        headers={"Cache-Control": "no-store"},
    )


@app.get("/", response_class=PlainTextResponse)
async def index():
    return "测试成功"


app.include_router(auth.router)
app.include_router(exchange.router, prefix="/exchange")
app.include_router(bigdata.router, prefix="/bigdata")
app.include_router(files.router, prefix="/fileMode")
app.include_router(ai.aisys_router, prefix="/aisys")
app.include_router(ai.assistant_router, prefix="/assistant")
app.include_router(devops_api.router, prefix="/devops")


@app.get("/uploadFile/{tus_id}")
async def uploaded_file_download(
    tus_id: str,
    auth=Depends(auth_dependency("bigdata")),
    db=Depends(get_db),
):
    return await files.uploaded_file_response(tus_id, str(auth[0]["id"]), db)


async def poll_payment_status(websocket: WebSocket, order_id: str, account: str):
    while True:
        try:
            async with SessionLocal() as db:
                order = await fetch_one(
                    db,
                    "SELECT status FROM pay_table WHERE id = ? AND user_from = ? LIMIT 1",
                    [order_id, account],
                )
            if not order:
                await websocket.send_json({"status": "not_found", "id": order_id})
                return
            if order.get("status") in {"cancel", "success"}:
                await websocket.send_json({"status": order["status"], "id": order_id})
                return
        except WebSocketDisconnect:
            return
        except Exception:
            await websocket.close(code=1011, reason="payment query unavailable")
            return
        await asyncio.sleep(2)


@app.websocket("/pay")
async def payment_status(websocket: WebSocket):
    await websocket.accept()
    polling_task = None
    try:
        try:
            credentials = json.loads(await websocket.receive_text())
            if not isinstance(credentials, dict):
                raise ValueError
            token = str(credentials.get("token") or "")
            order_id = str(credentials.get("id") or "").strip()
            if not order_id:
                raise ValueError
            async with SessionLocal() as db:
                user, _ = await authenticate(f"Bearer {token}", db, "exchange")
        except AuthFailure:
            await websocket.close(code=1008, reason="authentication required")
            return
        except (ValueError, json.JSONDecodeError):
            await websocket.close(code=1008, reason="invalid credentials")
            return
        account = user["account"]
        polling_task = asyncio.create_task(poll_payment_status(websocket, order_id, account))
        while True:
            order_id = (await websocket.receive_text()).strip()
            if not order_id or order_id.startswith("{"):
                continue
            if polling_task and not polling_task.done():
                polling_task.cancel()
                with suppress(asyncio.CancelledError):
                    await polling_task
            polling_task = asyncio.create_task(poll_payment_status(websocket, order_id, account))
    except WebSocketDisconnect:
        pass
    finally:
        if polling_task and not polling_task.done():
            polling_task.cancel()
            with suppress(asyncio.CancelledError):
                await polling_task


for folder in ("html", "stylesheets"):
    app.mount(f"/{folder}", StaticFiles(directory=str(PROJECT_ROOT / "public" / folder), html=True), name=folder)
