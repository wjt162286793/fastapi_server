import asyncio
from contextlib import asynccontextmanager
from contextlib import suppress

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app.api import ai, auth, bigdata, exchange, files
from app.config import PROJECT_ROOT, settings
from app.core.auth import AuthFailure
from app.core.db import SessionLocal, engine, fetch_one


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    yield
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
    return JSONResponse(status_code=200, content={"code": exc.code, "msg": exc.message})


@app.get("/", response_class=PlainTextResponse)
async def index():
    return "测试成功"


app.include_router(auth.router)
app.include_router(exchange.router, prefix="/exchange")
app.include_router(bigdata.router, prefix="/bigdata")
app.include_router(files.router, prefix="/fileMode")
app.include_router(ai.aisys_router, prefix="/aisys")
app.include_router(ai.assistant_router, prefix="/assistant")


async def poll_payment_status(websocket: WebSocket, order_id: str):
    while True:
        try:
            async with SessionLocal() as db:
                order = await fetch_one(db, "SELECT status FROM pay_table WHERE id = ? LIMIT 1", [order_id])
            if order and order.get("status") == "success":
                await websocket.send_json({"status": "success", "id": order_id})
                return
        except Exception:
            pass
        await asyncio.sleep(2)


@app.websocket("/pay")
async def payment_status(websocket: WebSocket):
    await websocket.accept()
    polling_task = None
    try:
        while True:
            order_id = (await websocket.receive_text()).strip()
            if not order_id:
                continue
            if polling_task and not polling_task.done():
                polling_task.cancel()
                with suppress(asyncio.CancelledError):
                    await polling_task
            polling_task = asyncio.create_task(poll_payment_status(websocket, order_id))
    except WebSocketDisconnect:
        pass
    finally:
        if polling_task and not polling_task.done():
            polling_task.cancel()
            with suppress(asyncio.CancelledError):
                await polling_task


app.mount("/", StaticFiles(directory=str(PROJECT_ROOT / "public"), html=True), name="public")
