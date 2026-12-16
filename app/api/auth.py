from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import auth_dependency, build_user_info, login_by_password, register_user, revoke_access_token
from app.core.credentials import credential_data, public_config
from app.core.db import get_db
from app.schemas.auth import LoginRequest, RegisterRequest


def prevent_auth_cache(response: Response):
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(dependencies=[Depends(prevent_auth_cache)])
protected_auth = auth_dependency()


@router.get("/auth/public-key")
def auth_public_key():
    return JSONResponse(public_config(), headers={"Cache-Control": "no-store"})


async def read_credentials(request: Request, path: str) -> dict[str, Any]:
    try:
        body = await request_data(request)
    except (ValueError, RecursionError):
        return {}
    return await credential_data(body, path, request.url.scheme == "https")


async def request_data(request: Request) -> dict[str, Any]:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        value = await request.json()
    elif "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type:
        value = dict(await request.form())
    else:
        try:
            value = await request.json()
        except Exception:
            value = {}
    return value if isinstance(value, dict) else {}


@router.post("/auth/login")
async def login(request: Request, db: AsyncSession = Depends(get_db)):
    return await password_login(request, db, "/auth/login")


async def password_login(request: Request, db: AsyncSession, path: str):
    try:
        body = LoginRequest.model_validate(await read_credentials(request, path))
    except ValidationError:
        return {"code": 7004, "msg": "账号或密码不能为空"}
    client_ip = request.client.host if request.client else None
    scope = {"/auth/login": body.appName, "/exchange/login": "exchange"}.get(path)
    result = await login_by_password(db, body.account, body.password, scope, client_ip)
    result.pop("ok", None)
    return result


@router.post("/auth/register")
async def register(request: Request, db: AsyncSession = Depends(get_db)):
    try:
        body = RegisterRequest.model_validate(await read_credentials(request, "/auth/register"))
    except ValidationError as exc:
        first_error = exc.errors()[0]
        return {"code": 7004, "msg": first_error.get("msg", "注册信息无效")}
    return await register_user(db, body.account, body.password, body.display_name)


@router.get("/auth/userInfo")
async def auth_user_info(auth=Depends(protected_auth)):
    user, token = auth
    return {"code": 200, "msg": "success", "data": build_user_info(user, token)}


@router.post("/auth/logout")
async def logout(auth=Depends(protected_auth)):
    await revoke_access_token(auth[1])
    return {"code": 200, "msg": "success"}


@router.get("/portal")
@router.get("/portal/")
async def portal_index():
    return PlainTextResponse("11111")


@router.post("/portal/login")
async def portal_login(request: Request, db: AsyncSession = Depends(get_db)):
    return await password_login(request, db, "/portal/login")


@router.get("/portal/userInfo")
async def portal_user_info(auth=Depends(protected_auth)):
    user, token = auth
    return {"code": 200, "msg": "success", "data": build_user_info(user, token)}


@router.post("/devops/login")
async def devops_login(request: Request, db: AsyncSession = Depends(get_db)):
    return await password_login(request, db, "/devops/login")


@router.get("/devops/userInfo")
async def devops_user_info(auth=Depends(auth_dependency())):
    user, token = auth
    return {"code": 200, "msg": "success", "data": build_user_info(user, token)}


@router.get("/test/userName/{user_name}/id/{user_id}")
async def test_username_id(user_name: str, user_id: str):
    return {"userName": user_name, "id": user_id}


@router.get("/test/userName/{name}-{user_id}")
async def test_username_compact(name: str, user_id: str):
    return {"name": name, "id": user_id}


@router.get("/test/userName/functions")
async def test_functions():
    return PlainTextResponse("回调2")


@router.get("/test/userName/centerFun")
async def test_center_function():
    return PlainTextResponse("中间件测试")
