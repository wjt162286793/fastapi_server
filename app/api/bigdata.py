import aiofiles
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import request_data
from app.config import settings
from app.core.auth import auth_dependency
from app.core.db import execute, fetch_all, fetch_one, get_db


router = APIRouter(dependencies=[Depends(auth_dependency("bigdata"))])
NO_DATA = object()


def ok(data: Any = NO_DATA):
    result = {"code": 200, "msg": "success"}
    if data is not NO_DATA:
        result["data"] = data
    return result


def err(code: int, message: str):
    return {"code": code, "msg": message}


def now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def json_value(value: Any):
    if value is None:
        return None
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return None


def parse_json(value: Any):
    if not value:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


async def list_assets(
    db: AsyncSession,
    table: str,
    columns: str,
    filters: list[tuple[str, Any]],
    page: int,
    page_size: int,
    order_by: str,
):
    conditions = []
    params: list[Any] = []
    for condition, value in filters:
        if value is not None:
            conditions.append(condition)
            params.extend(value if isinstance(value, tuple) else [value])
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    total_row = await fetch_one(db, f"SELECT COUNT(1) AS total FROM {table}{where}", params)
    rows = await fetch_all(
        db,
        f"SELECT {columns} FROM {table}{where} ORDER BY {order_by} DESC LIMIT ? OFFSET ?",
        [*params, page_size, (page - 1) * page_size],
    )
    return {"list": rows, "total": int((total_row or {}).get("total", 0)), "page": page, "pageSize": page_size}


@router.get("/chart/overview")
async def chart_overview(db: AsyncSession = Depends(get_db)):
    try:
        daily = await fetch_all(db, "SELECT day_index,user_count FROM chart_daily_user_stats ORDER BY day_index ASC")
        domains = await fetch_all(db, "SELECT domain_key,value FROM chart_domain_distribution ORDER BY sort ASC,id ASC")
        regions = await fetch_all(db, "SELECT region_key,value FROM chart_region_stats ORDER BY sort ASC,id ASC")
        modules = await fetch_all(db, "SELECT module_key,value FROM chart_module_usage ORDER BY sort ASC,id ASC")
        growth = await fetch_all(db, "SELECT asset_key,month_index,value FROM chart_asset_growth ORDER BY asset_key ASC,month_index ASC")
        points = await fetch_all(db, "SELECT lng,lat,color FROM chart_map_point ORDER BY sort ASC,id ASC")
        lines = await fetch_all(db, "SELECT from_lng,from_lat,to_lng,to_lat,color FROM chart_map_line ORDER BY sort ASC,id ASC")
        daily_values = [0] * 7
        for row in daily:
            index = int(row["day_index"])
            if 1 <= index <= 7:
                daily_values[index - 1] = int(row["user_count"] or 0)
        growth_map: dict[str, list[int]] = {}
        for row in growth:
            key = str(row["asset_key"] or "")
            growth_map.setdefault(key, [0] * 12)
            month = int(row["month_index"])
            if 1 <= month <= 12:
                growth_map[key][month - 1] = int(row["value"] or 0)
        return ok(
            {
                "dailyUserValues": daily_values,
                "applicationDomainDistribution": [{"key": str(row["domain_key"] or ""), "value": int(row["value"] or 0)} for row in domains],
                "mainRegions": [{"key": str(row["region_key"] or ""), "value": int(row["value"] or 0)} for row in regions],
                "moduleUsageDistribution": [{"key": str(row["module_key"] or ""), "value": int(row["value"] or 0)} for row in modules],
                "mainAssetGrowth": [{"key": key, "values": growth_map[key]} for key in sorted(growth_map)],
                "map": {
                    "points": [
                        {"value": [float(row["lng"] or 0), float(row["lat"] or 0)], **({"itemStyle": {"color": row["color"]}} if row.get("color") else {})}
                        for row in points
                    ],
                    "lines": [
                        {
                            "coords": [[float(row["from_lng"] or 0), float(row["from_lat"] or 0)], [float(row["to_lng"] or 0), float(row["to_lat"] or 0)]],
                            **({"lineStyle": {"color": row["color"]}} if row.get("color") else {}),
                        }
                        for row in lines
                    ],
                },
            }
        )
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/dict/{kind}")
async def dictionary(kind: str, db: AsyncSession = Depends(get_db)):
    tables = {
        "aiStatus": "ai_status_table",
        "virtualStatus": "virtual_status_table",
        "virtualType": "virtual_type_table",
        "physicalCategory": "physical_category_table",
    }
    table = tables.get(kind)
    if not table:
        return err(404, "not found")
    try:
        return ok(await fetch_all(db, f"SELECT value,label FROM {table} ORDER BY id ASC"))
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/aiPropertyList")
async def ai_property_list(
    page: int = 1,
    pageSize: int = 10,
    id: str | None = None,
    level: int | None = None,
    tags: str | None = None,
    status: str | None = None,
    name: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    filters = [
        ("id LIKE ?", (f"%{id}%",) if id else None),
        ("level = ?", level),
        ("tags LIKE ?", (f"%{tags}%",) if tags else None),
        ("(status = ? OR status = (SELECT label FROM ai_status_table WHERE value = ? LIMIT 1))", (status, status) if status else None),
        ("(cname LIKE ? OR ename LIKE ?)", (f"%{name}%", f"%{name}%") if name else None),
    ]
    try:
        data = await list_assets(
            db, "ai_property_table",
            "id,cname,ename,type,level,tags,department_ename,update_time,create_time,remark,status,context_length",
            filters, max(1, page), max(1, pageSize), "update_time",
        )
        return ok(data)
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/createAiProperty")
async def create_ai_property(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(7001, "id required")
    now = now_text()
    values = [
        body.get("id"), body.get("cname") or "", body.get("ename") or "", body.get("type") or "",
        int(body.get("level") or 3), body.get("tags") or "", body.get("department_ename") or "",
        now, now, body.get("remark") or "", body.get("status") or "",
        int(body.get("input_price") or 0), int(body.get("output_price") or 0), int(body.get("context_length") or 0),
    ]
    try:
        await execute(db, """INSERT INTO ai_property_table
            (id,cname,ename,type,level,tags,department_ename,update_time,create_time,remark,status,input_price,output_price,context_length)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", values)
        return ok()
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/updateAiProperty")
async def update_ai_property(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(7001, "id required")
    values = [
        body.get("cname") or "", body.get("ename") or "", body.get("type") or "", int(body.get("level") or 3),
        body.get("tags") or "", body.get("department_ename") or "", now_text(), body.get("remark") or "",
        body.get("status") or "", int(body.get("input_price") or 0), int(body.get("output_price") or 0),
        int(body.get("context_length") or 0), body["id"],
    ]
    try:
        affected = await execute(db, """UPDATE ai_property_table SET cname=?,ename=?,type=?,level=?,tags=?,department_ename=?,
            update_time=?,remark=?,status=?,input_price=?,output_price=?,context_length=? WHERE id=?""", values)
        return ok() if affected else err(7002, "not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/deleteAiProperty")
async def delete_ai_property(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(7001, "id required")
    try:
        affected = await execute(db, "DELETE FROM ai_property_table WHERE id = ?", [body["id"]])
        return ok() if affected else err(7002, "not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/physicalAssetList")
async def physical_asset_list(
    page: int = 1, pageSize: int = 10, id: str | None = None, name: str | None = None,
    category: str | None = None, db: AsyncSession = Depends(get_db),
):
    filters = [
        ("id LIKE ?", (f"%{id}%",) if id else None),
        ("name LIKE ?", (f"%{name}%",) if name else None),
        ("(category = ? OR category = (SELECT label FROM physical_category_table WHERE value = ? LIMIT 1))", (category, category) if category else None),
    ]
    try:
        return ok(await list_assets(db, "physical_assets", "id,name,category,brand,model,purchase_price,created_at,updated_at", filters, max(1, page), max(1, pageSize), "updated_at"))
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/createPhysicalAsset")
async def create_physical_asset(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(7001, "id required")
    now = now_text()
    values = [
        body["id"], body.get("name") or "", body.get("category") or "", body.get("brand") or "", body.get("model") or "",
        body.get("serial_number") or "", body.get("remark") or "", body.get("img") or "", body.get("purchase_date") or None,
        float(body.get("purchase_price") or 0), now, now,
    ]
    try:
        await execute(db, """INSERT INTO physical_assets
            (id,name,category,brand,model,serial_number,remark,img,purchase_date,purchase_price,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", values)
        return ok()
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/updatePhysicalAsset")
async def update_physical_asset(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(7001, "id required")
    values = [
        body.get("name") or "", body.get("category") or "", body.get("brand") or "", body.get("model") or "",
        body.get("serial_number") or "", body.get("remark") or "", body.get("img") or "", body.get("purchase_date") or None,
        float(body.get("purchase_price") or 0), now_text(), body["id"],
    ]
    try:
        affected = await execute(db, """UPDATE physical_assets SET name=?,category=?,brand=?,model=?,serial_number=?,remark=?,
            img=?,purchase_date=?,purchase_price=?,updated_at=? WHERE id=?""", values)
        return ok() if affected else err(7002, "not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/deletePhysicalAsset")
async def delete_physical_asset(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(7001, "id required")
    try:
        affected = await execute(db, "DELETE FROM physical_assets WHERE id = ?", [body["id"]])
        return ok() if affected else err(7002, "not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/virtualAssetList")
async def virtual_asset_list(
    page: int = 1, pageSize: int = 10, id: str | None = None, name: str | None = None,
    status: str | None = None, type: str | None = None, db: AsyncSession = Depends(get_db),
):
    filters = [
        ("id LIKE ?", (f"%{id}%",) if id else None),
        ("name LIKE ?", (f"%{name}%",) if name else None),
        ("(status = ? OR status = (SELECT label FROM virtual_status_table WHERE value = ? LIMIT 1))", (status, status) if status else None),
        ("(name = ? OR chain = ? OR symbol = ?)", (type, type, type) if type else None),
    ]
    try:
        data = await list_assets(
            db, "crypto_assets",
            "id,symbol,name,chain,type,contract_address,decimals,current_price,price_change_24h,status,created_at,updated_at",
            filters, max(1, page), max(1, pageSize), "updated_at",
        )
        return ok(data)
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/createVirtual")
async def create_virtual(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(7001, "id required")
    now = now_text()
    values = [
        body["id"], body.get("symbol") or "", body.get("name") or "", body.get("chain") or "", body.get("type") or "coin",
        body.get("contract_address") or "", int(body.get("decimals") or 0), float(body.get("current_price") or 0),
        float(body.get("price_change_24h") or 0), body.get("status") or "", now, now,
    ]
    try:
        await execute(db, """INSERT INTO crypto_assets
            (id,symbol,name,chain,type,contract_address,decimals,current_price,price_change_24h,status,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", values)
        return ok()
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/updateVirtual")
async def update_virtual(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(7001, "id required")
    values = [
        body.get("symbol") or "", body.get("name") or "", body.get("chain") or "", body.get("type") or "coin",
        body.get("contract_address") or "", int(body.get("decimals") or 0), float(body.get("current_price") or 0),
        float(body.get("price_change_24h") or 0), body.get("status") or "", now_text(), body["id"],
    ]
    try:
        affected = await execute(db, """UPDATE crypto_assets SET symbol=?,name=?,chain=?,type=?,contract_address=?,decimals=?,
            current_price=?,price_change_24h=?,status=?,updated_at=? WHERE id=?""", values)
        return ok() if affected else err(7002, "not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/deleteVirtual")
async def delete_virtual(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(7001, "id required")
    try:
        affected = await execute(db, "DELETE FROM crypto_assets WHERE id = ?", [body["id"]])
        return ok() if affected else err(7002, "not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/workbench/todoList")
async def todo_list(user_id: str | None = None, db: AsyncSession = Depends(get_db)):
    if not user_id:
        return err(7001, "user_id required")
    try:
        return ok(await fetch_all(db, "SELECT * FROM todo_table WHERE user_id = ? ORDER BY update_at DESC", [user_id]))
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/workbench/createTodo")
async def create_todo(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    now = now_text()
    todo_id = body.get("id") or f"t_{int(datetime.now().timestamp() * 1000)}"
    row = {
        "id": todo_id, "create_at": now, "update_at": now, "user_id": body.get("user_id") or "",
        "title": body.get("title") or "", "detail": body.get("detail") or "",
        "status": body.get("status") or "pending", "level": int(body.get("level") or 3),
    }
    try:
        await execute(db, "INSERT INTO todo_table (id,create_at,update_at,user_id,title,detail,status,level) VALUES (?,?,?,?,?,?,?,?)", list(row.values()))
        return ok(row)
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/workbench/updateTodo")
async def update_todo(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(7001, "id required")
    allowed = ("user_id", "title", "detail", "status", "level")
    updates = [(key, int(body[key]) if key == "level" else body[key]) for key in allowed if key in body]
    updates.append(("update_at", now_text()))
    try:
        await execute(db, f"UPDATE todo_table SET {','.join(f'{key} = ?' for key, _ in updates)} WHERE id = ?", [value for _, value in updates] + [body["id"]])
        row = await fetch_one(db, "SELECT * FROM todo_table WHERE id = ?", [body["id"]])
        return ok(row) if row else err(7001, "todo not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/workbench/finishTodo")
async def finish_todo(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(7001, "id required")
    try:
        affected = await execute(db, "UPDATE todo_table SET status = ?,update_at = ? WHERE id = ?", [body.get("status") or "done", now_text(), body["id"]])
        row = await fetch_one(db, "SELECT * FROM todo_table WHERE id = ?", [body["id"]])
        return ok(row) if affected else err(7001, "todo not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/workbench/deleteTodo")
async def delete_todo(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(7001, "id required")
    try:
        removed = await execute(db, "DELETE FROM todo_table WHERE id = ?", [body["id"]])
        return ok({"removed": removed})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/workbench/systemMessageList")
async def system_message_list(user_id: str | None = None, db: AsyncSession = Depends(get_db)):
    if not user_id:
        return err(7002, "user_id required")
    try:
        return ok(await fetch_all(db, "SELECT * FROM sys_msg_table WHERE user_id = ? ORDER BY create_at DESC", [user_id]))
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/workbench/createSystemMessage")
async def create_system_message(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    now = now_text()
    message_id = body.get("id") or f"m_{int(datetime.now().timestamp() * 1000)}"
    row = {
        "id": message_id, "user_id": body.get("user_id") or "", "title": body.get("title") or "",
        "content": body.get("content") or "", "msg_status": int(body.get("msg_status") or 0), "create_at": now, "update_at": now,
    }
    try:
        await execute(db, "INSERT INTO sys_msg_table (id,user_id,title,content,msg_status,create_at,update_at) VALUES (?,?,?,?,?,?,?)", list(row.values()))
        return ok(row)
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/workbench/readSystemMessage")
async def read_system_message(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(7002, "id required")
    try:
        affected = await execute(db, "UPDATE sys_msg_table SET msg_status = 1,update_at = ? WHERE id = ?", [now_text(), body["id"]])
        row = await fetch_one(db, "SELECT * FROM sys_msg_table WHERE id = ?", [body["id"]])
        return ok(row) if affected else err(7002, "system message not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/workbench/deleteSystemMessage")
async def delete_system_message(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(7002, "id required")
    try:
        removed = await execute(db, "DELETE FROM sys_msg_table WHERE id = ?", [body["id"]])
        return ok({"removed": removed})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/workbench/summary")
async def workbench_summary(user_id: str | None = None, db: AsyncSession = Depends(get_db)):
    try:
        if user_id:
            todo = await fetch_one(db, "SELECT COUNT(1) AS value FROM todo_table WHERE user_id = ? AND (status IS NULL OR status NOT IN ('done','已完成'))", [user_id])
            messages = await fetch_one(db, "SELECT COUNT(1) AS value FROM sys_msg_table WHERE user_id = ? AND msg_status = 0", [user_id])
        else:
            todo = await fetch_one(db, "SELECT COUNT(1) AS value FROM todo_table WHERE status IS NULL OR status NOT IN ('done','已完成')")
            messages = await fetch_one(db, "SELECT COUNT(1) AS value FROM sys_msg_table WHERE msg_status = 0")
        return ok({"pendingTodoCount": int((todo or {}).get("value", 0)), "unreadMessageCount": int((messages or {}).get("value", 0))})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/modeBuild/{kind}/list")
async def modebuild_list(kind: str, user_id: str | None = None, db: AsyncSession = Depends(get_db)):
    if kind not in {"flow", "org"}:
        return err(404, "not found")
    table = "flow_chart_table" if kind == "flow" else "org_chart_table"
    try:
        sql = f"SELECT id,user_id,name,cname,ename,create_at,update_at FROM {table}"
        rows = await fetch_all(db, sql + (" WHERE user_id = ? ORDER BY update_at DESC" if user_id else " ORDER BY update_at DESC"), [user_id] if user_id else [])
        return ok(rows)
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/modeBuild/{kind}/detail")
async def modebuild_detail(kind: str, id: str | None = None, db: AsyncSession = Depends(get_db)):
    if kind not in {"flow", "org"}:
        return err(404, "not found")
    if not id:
        return err(7001, "id required")
    table = "flow_chart_table" if kind == "flow" else "org_chart_table"
    try:
        row = await fetch_one(db, f"SELECT * FROM {table} WHERE id = ? LIMIT 1", [id])
        if not row:
            return err(7001, "not found")
        row["graph_json"] = parse_json(row.get("graph_json"))
        return ok({key: row.get(key) for key in ("id", "user_id", "name", "cname", "ename", "graph_json", "create_at", "update_at")})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/modeBuild/{kind}/create")
async def modebuild_create(kind: str, request: Request, db: AsyncSession = Depends(get_db)):
    if kind not in {"flow", "org"}:
        return err(404, "not found")
    body = await request_data(request)
    now = now_text()
    prefix, table, default_name = ("flow", "flow_chart_table", "Flow Chart") if kind == "flow" else ("organization", "org_chart_table", "Organization Chart")
    new_id = body.get("id") or f"{prefix}_{int(datetime.now().timestamp() * 1000)}"
    name = body.get("name") or body.get("cname") or body.get("ename") or default_name
    cname, ename = body.get("cname") or name, body.get("ename") or name
    try:
        await execute(db, f"INSERT INTO {table} (id,user_id,name,cname,ename,graph_json,create_at,update_at) VALUES (?,?,?,?,?,?,?,?)", [new_id, body.get("user_id") or "", name, cname, ename, '{"cells":[]}', now, now])
        return ok({"id": new_id, "user_id": body.get("user_id") or "", "name": name, "cname": cname, "ename": ename, "graph_json": {"cells": []}, "create_at": now, "update_at": now})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/modeBuild/{kind}/updateMeta")
async def modebuild_update(kind: str, request: Request, db: AsyncSession = Depends(get_db)):
    if kind not in {"flow", "org"}:
        return err(404, "not found")
    body = await request_data(request)
    if not body.get("id"):
        return err(7001, "id required")
    table = "flow_chart_table" if kind == "flow" else "org_chart_table"
    fields = [(field, body[field]) for field in ("name", "cname", "ename") if field in body]
    fields.append(("update_at", now_text()))
    try:
        await execute(db, f"UPDATE {table} SET {','.join(f'{field} = ?' for field, _ in fields)} WHERE id = ?", [value for _, value in fields] + [body["id"]])
        row = await fetch_one(db, f"SELECT id,user_id,name,cname,ename,create_at,update_at FROM {table} WHERE id = ? LIMIT 1", [body["id"]])
        return ok(row)
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/modeBuild/{kind}/save")
async def modebuild_save(kind: str, request: Request, db: AsyncSession = Depends(get_db)):
    if kind not in {"flow", "org"}:
        return err(404, "not found")
    body = await request_data(request)
    if not body.get("id"):
        return err(7001, "id required")
    table = "flow_chart_table" if kind == "flow" else "org_chart_table"
    now = now_text()
    try:
        await execute(db, f"UPDATE {table} SET graph_json = ?,update_at = ? WHERE id = ?", [json_value(body.get("graph_json")), now, body["id"]])
        return ok({"id": body["id"], "update_at": now})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/modeBuild/{kind}/delete")
async def modebuild_delete(kind: str, request: Request, db: AsyncSession = Depends(get_db)):
    if kind not in {"flow", "org"}:
        return err(404, "not found")
    body = await request_data(request)
    if not body.get("id"):
        return err(7001, "id required")
    table = "flow_chart_table" if kind == "flow" else "org_chart_table"
    try:
        return ok({"removed": await execute(db, f"DELETE FROM {table} WHERE id = ?", [body["id"]])})
    except Exception:
        await db.rollback()
        return err(500, "db error")


def file_items_from_disk() -> list[dict[str, Any]]:
    items = []
    try:
        metadata_files = list(settings.upload_dir.glob("*.info"))
        metadata_files.extend(
            path for path in settings.upload_dir.glob("*.json")
            if not path.with_suffix(".info").exists()
        )
        for meta_path in metadata_files:
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                metadata = meta.get("MetaData") or meta.get("metadata") or {}
                name = metadata.get("name") or metadata.get("filename") or meta.get("name") or ""
                tus_id = meta_path.stem
                expected_size = int(meta.get("Size", meta.get("size")) or 0)
                offset = int(meta.get("Offset", meta.get("offset", expected_size)) or 0)
                is_tusd_info = meta_path.suffix == ".info"
                # Native .json sidecar has no Offset field; treat as complete.
                is_native = meta_path.suffix == ".json" and "Offset" not in meta and "offset" not in meta
                if bool(meta.get("SizeIsDeferred")) or (not is_tusd_info and not is_native and offset != expected_size):
                    continue
                file_path = settings.upload_dir / tus_id
                if not file_path.is_file():
                    continue
                if expected_size and file_path.stat().st_size != expected_size:
                    continue
                actual_size = file_path.stat().st_size
                items.append({
                    "hash": tus_id, "tus_id": tus_id, "name": name,
                    "extension": meta.get("extension") or Path(name).suffix.lstrip("."),
                    "size": actual_size,
                    "time": datetime.fromtimestamp(file_path.stat().st_mtime),
                    "type": metadata.get("type") or metadata.get("filetype") or "",
                })
            except (OSError, ValueError, TypeError):
                continue
    except OSError:
        return []
    return sorted(items, key=lambda item: item.get("time") or "", reverse=True)


async def scan_upload_metadata(db: AsyncSession):
    inserted = failed = 0
    for item in file_items_from_disk():
        try:
            await execute(db, """INSERT INTO file_table (hash,tus_id,name,extension,size,time)
                VALUES (?,?,?,?,?,?) ON DUPLICATE KEY UPDATE tus_id=VALUES(tus_id),name=VALUES(name),
                extension=VALUES(extension),size=VALUES(size),time=VALUES(time)""",
                [item["hash"], item["tus_id"], item["name"], item["extension"], item["size"], item["time"] or datetime.now()])
            inserted += 1
        except Exception:
            await db.rollback()
            failed += 1
    return {"inserted": inserted, "failed": failed}


@router.get("/fileList")
async def file_list(db: AsyncSession = Depends(get_db)):
    try:
        rows = await fetch_all(db, "SELECT * FROM file_table ORDER BY time DESC")
        if not rows or any(not row.get("name") or not row.get("extension") for row in rows):
            await scan_upload_metadata(db)
            rows = await fetch_all(db, "SELECT * FROM file_table ORDER BY time DESC")
        if not rows:
            return ok(file_items_from_disk())
        for row in rows:
            if not row.get("extension"):
                row["extension"] = Path(row.get("name") or "").suffix.lstrip(".")
        return ok(rows)
    except Exception:
        await db.rollback()
        return ok(file_items_from_disk())


@router.get("/file/check")
async def file_check(hash: str | None = None, db: AsyncSession = Depends(get_db)):
    if not hash:
        return err(7001, "hash required")
    try:
        row = await fetch_one(db, "SELECT * FROM file_table WHERE hash = ? LIMIT 1", [hash])
        return ok({"exists": row is not None, "record": row})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/file/rescan")
async def file_rescan(db: AsyncSession = Depends(get_db)):
    try:
        return ok(await scan_upload_metadata(db))
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/savehashTofile")
async def save_hash(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    tus_id = str(body.get("tus_id") or body.get("hash") or "").strip()
    if not tus_id or Path(tus_id).name != tus_id or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in tus_id):
        return err(7001, "valid tus_id required")
    file_path = settings.upload_dir / tus_id
    meta_path = settings.upload_dir / f"{tus_id}.info"
    if not meta_path.is_file():
        meta_path = settings.upload_dir / f"{tus_id}.json"
    try:
        if not file_path.is_file() or not meta_path.is_file():
            return err(404, "uploaded file not found")
        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        size = file_path.stat().st_size
        expected_size = int(metadata.get("Size", metadata.get("size")) or 0)
        offset = int(metadata.get("Offset", metadata.get("offset", size)) or 0)
        is_tusd_info = meta_path.suffix == ".info"
        # Native .json sidecar has no Offset field; completeness is verified by file size.
        is_native = meta_path.suffix == ".json" and "Offset" not in metadata and "offset" not in metadata
        # Tusd tracks the current offset in the data file size, not the .info Offset field.
        if (
            bool(metadata.get("SizeIsDeferred"))
            or (expected_size and size != expected_size)
            or (not is_tusd_info and not is_native and offset != size)
        ):
            return err(409, "upload is not complete")

        digest = hashlib.sha256()
        async with aiofiles.open(file_path, "rb") as uploaded_file:
            while chunk := await uploaded_file.read(1024 * 1024):
                digest.update(chunk)
        file_hash = digest.hexdigest()
        tus_metadata = metadata.get("MetaData") or metadata.get("metadata") or {}
        name = str(body.get("name") or tus_metadata.get("name") or tus_metadata.get("filename") or tus_id)
        extension = str(body.get("extension") or Path(name).suffix.lstrip(".")).strip()
        if extension.lower() in {"undefined", "null"}:
            extension = ""
        created_at = datetime.fromtimestamp(file_path.stat().st_mtime)

        existing = await fetch_one(db, "SELECT * FROM file_table WHERE hash = ? LIMIT 1", [file_hash])
        existing_tus_id = str((existing or {}).get("tus_id") or (existing or {}).get("hash") or "")
        existing_path = settings.upload_dir / existing_tus_id if existing_tus_id else None
        if existing and existing_tus_id != tus_id and existing_path and existing_path.is_file():
            file_path.unlink(missing_ok=True)
            meta_path.unlink(missing_ok=True)
            return ok({**existing, "duplicate": True})

        await execute(db, """INSERT INTO file_table (hash,tus_id,name,extension,size,time) VALUES (?,?,?,?,?,?)
            ON DUPLICATE KEY UPDATE tus_id=VALUES(tus_id),name=VALUES(name),extension=VALUES(extension),
            size=VALUES(size),time=VALUES(time)""",
            [file_hash, tus_id, name, extension, size, created_at])
        saved_record = await fetch_one(db, "SELECT * FROM file_table WHERE hash = ? LIMIT 1", [file_hash])
        return ok({**(saved_record or {}), "duplicate": False})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/deleteFile")
async def delete_file(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    file_hash = body.get("hash")
    if not file_hash:
        return err(7001, "hash required")
    try:
        row = await fetch_one(db, "SELECT * FROM file_table WHERE hash = ? LIMIT 1", [file_hash])
        if not row:
            row = await fetch_one(db, "SELECT * FROM file_table WHERE tus_id = ? LIMIT 1", [file_hash])
        if row:
            tus_id = str(row.get("tus_id") or "")
            if tus_id and Path(tus_id).name == tus_id:
                for path in (
                    settings.upload_dir / tus_id,
                    settings.upload_dir / f"{tus_id}.info",
                    settings.upload_dir / f"{tus_id}.json",
                    settings.upload_dir / f"{tus_id}.part",
                ):
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pass
            await execute(db, "DELETE FROM file_table WHERE hash = ?", [row["hash"]])
            return ok({"removed": 1})
        return ok({"removed": 0})
    except Exception:
        await db.rollback()
        return err(500, "db error")
