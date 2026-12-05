from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import auth_dependency, build_user_info, login_by_password
from app.core.db import get_db


router = APIRouter()
protected_auth = auth_dependency()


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
    body = await request_data(request)
    account = str(body.get("account") or "").strip()
    password = str(body.get("password") or "").strip()
    app_name = str(body.get("appName") or "").strip() or None
    if not account or not password:
        return {"code": 7004, "msg": "账号或密码不能为空"}
    result = await login_by_password(db, account, password, app_name)
    result.pop("ok", None)
    return result


@router.get("/auth/userInfo")
async def auth_user_info(auth=Depends(protected_auth)):
    user, token = auth
    return {"code": 200, "msg": "success", "data": build_user_info(user, token)}


@router.post("/auth/logout")
async def logout(auth=Depends(protected_auth)):
    return {"code": 200, "msg": "success"}


@router.get("/portal")
@router.get("/portal/")
async def portal_index():
    return PlainTextResponse("11111")


@router.post("/portal/login")
async def portal_login(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    account = str(body.get("account") or "").strip()
    password = str(body.get("password") or "").strip()
    if not account or not password:
        return {"code": 7004, "msg": "账号或密码不能为空"}
    result = await login_by_password(db, account, password)
    result.pop("ok", None)
    return result


@router.get("/portal/userInfo")
async def portal_user_info(auth=Depends(protected_auth)):
    user, token = auth
    return {"code": 200, "msg": "success", "data": build_user_info(user, token)}


DEVOPS_USERS = {
    "admin": ("admin_a1b2c3d4e5f6", ["appMode", "fileMode", "pipelineMode", "taskMode"]),
    "tenement": ("tenement_a1b2c3d4e5f6", ["appMode", "pipelineMode", "taskMode"]),
}


@router.post("/devops/login")
async def devops_login(request: Request):
    body = await request_data(request)
    account = str(body.get("account") or "")
    if account not in DEVOPS_USERS:
        return {"code": 7003, "msg": "账号密码错误"}
    token, rules = DEVOPS_USERS[account]
    return {
        "code": 200,
        "msg": "success",
        "data": {"account": "admin", "token": token, "appRuleList": rules},
    }


@router.get("/devops/userInfo")
async def devops_user_info(authorization: str | None = Header(default=None)):
    tokens = {token: rules for token, rules in DEVOPS_USERS.values()}
    token = authorization or ""
    if not token:
        return {"code": 7001, "msg": "未提供认证token"}
    if token not in tokens:
        return {"code": 7002, "msg": "token已失效"}
    return {"code": 200, "msg": "success", "data": {"account": "admin", "token": token, "appRuleList": tokens[token]}}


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
