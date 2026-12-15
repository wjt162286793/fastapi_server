import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import request_data
from app.config import PROJECT_ROOT, settings
from app.core.auth import auth_dependency
from app.core.db import fetch_all, fetch_one, get_db


aisys_router = APIRouter(dependencies=[Depends(auth_dependency("aisystem"))])
assistant_router = APIRouter()
sessions: dict[tuple[str, str], list[dict[str, Any]]] = {}


def get_session_history(user_id: str | int, session_id: str) -> list[dict[str, Any]]:
    """Keep in-memory assistant history isolated by authenticated user."""
    key = (str(user_id), session_id)
    if key not in sessions and len(sessions) >= 512:
        sessions.pop(next(iter(sessions)))
    return sessions.setdefault(key, [])


def event_stream_error(message: str):
    async def generate():
        yield f"event: error\ndata: {json.dumps({'error': message}, ensure_ascii=False)}\n\n"
    return StreamingResponse(generate(), status_code=500, media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@aisys_router.options("/")
async def ai_options():
    return StreamingResponse(iter(()), status_code=204, headers={"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "POST, OPTIONS", "Access-Control-Allow-Headers": "Content-Type"})


@aisys_router.post("/")
@aisys_router.post("")
async def ai_stream(request: Request):
    body = await request_data(request)
    message = str(body.get("message") or "").strip()
    if not message or len(message) > 8000:
        return {"code": 422, "msg": "消息长度应为 1 至 8000 字符"}
    if not settings.ai_api_key:
        return event_stream_error("AI_API_KEY未配置")

    async def generate():
        client = AsyncOpenAI(api_key=settings.ai_api_key, base_url=settings.ai_base_url)
        try:
            stream = await client.chat.completions.create(
                model=settings.ai_model,
                messages=[{"role": "user", "content": message}],
                stream=True,
            )
            yield 'event: connected\ndata: {"status": "Stream-Started"}\n\n'
            async for chunk in stream:
                content = chunk.choices[0].delta.content or ""
                if content:
                    yield f"data: {json.dumps({'content': content}, ensure_ascii=False)}\n\n"
            yield 'event: end\ndata: {"status": "Stream-Completed"}\n\n'
        except Exception:
            yield 'event: error\ndata: {"error": "Stream generation failed"}\n\n'
        finally:
            await client.close()

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "Content-Type"},
    )


def knowledge_chunks() -> list[dict[str, str]]:
    chunks = []
    directory = PROJECT_ROOT / "app" / "kb"
    for path in directory.glob("*.md"):
        for index, section in enumerate(re.split(r"\n(?=## )", path.read_text(encoding="utf-8"))):
            text = section.strip()
            if text:
                chunks.append({"id": f"{path.name}#{index + 1}", "source": path.name, "text": text})
    return chunks


def tokenize(text: str) -> list[str]:
    normalized = re.sub(r"[^\w\u3400-\u9fff]+", " ", str(text).lower()).strip()
    parts = normalized.split()
    if len(parts) <= 1:
        cjk = "".join(re.findall(r"[\u3400-\u9fff]", normalized))
        if cjk:
            return list(cjk)
    return parts


def retrieve(question: str, top_k: int = 4) -> list[dict[str, Any]]:
    query_tokens = tokenize(question)
    scored = []
    for chunk in knowledge_chunks():
        text = chunk["text"].lower()
        score = sum(text.count(token) for token in query_tokens if token)
        if score:
            scored.append({**chunk, "score": score})
    return sorted(scored, key=lambda row: row["score"], reverse=True)[:top_k]


def build_system(citations: list[dict[str, Any]]) -> str:
    source_text = "\n\n".join(f"来源[{item['id']}]: {item['text']}" for item in citations)
    return (
        "你是一个交易所系统的AI助手，主要帮助用户解决使用问题与排障。"
        "你必须优先使用提供的来源内容回答；如果来源不足，先提出你需要的关键信息。"
        "你可以调用工具来查询订单/行情数据，拿到结果后再解释。回答要简洁、分点、可执行。"
        + (f"\n\n可用资料:\n{source_text}" if source_text else "")
    )


TOOL_DEFINITIONS = [
    {"type": "function", "function": {"name": "get_order", "description": "根据订单ID查询快捷买币订单信息", "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}}},
    {"type": "function", "function": {"name": "get_order_history", "description": "查询快捷买币订单历史（可选按账号过滤）", "parameters": {"type": "object", "properties": {"account": {"type": "string"}}}}},
    {"type": "function", "function": {"name": "get_kline", "description": "获取K线数据", "parameters": {"type": "object", "properties": {"symbol": {"type": "string"}, "interval": {"type": "string"}, "limit": {"type": "number"}}, "required": ["symbol", "interval"]}}},
    {"type": "function", "function": {"name": "get_ticker", "description": "根据K线汇总行情Ticker", "parameters": {"type": "object", "properties": {"symbol": {"type": "string"}, "interval": {"type": "string"}}, "required": ["symbol", "interval"]}}},
]


async def run_tool(db: AsyncSession, name: str, args: dict[str, Any], account: str):
    if name == "get_order":
        order_id = str(args.get("id") or "").strip()
        if not order_id:
            return {"ok": False, "error": "缺少订单ID"}
        order = await fetch_one(
            db,
            "SELECT id,pay_type,to_type,to_value,get_type,get_value,status,create_time,end_time FROM pay_table WHERE id = ? AND user_from = ? LIMIT 1",
            [order_id, account],
        )
        return {"ok": True, "data": order} if order else {"ok": False, "error": "订单不存在"}
    if name == "get_order_history":
        sql = "SELECT id,pay_type,to_type,to_value,get_type,get_value,status,create_time,end_time FROM pay_table"
        rows = await fetch_all(
            db,
            sql + " WHERE user_from = ? ORDER BY create_time DESC LIMIT 50",
            [account],
        )
        return {"ok": True, "data": rows}
    if name in {"get_kline", "get_ticker"}:
        symbol, interval = str(args.get("symbol") or "BTCUSDT").upper(), str(args.get("interval") or "15m")
        limit = max(50, min(500, int(args.get("limit") or 200))) if name == "get_kline" else max(50, min(500, 86400 // {"1m": 60, "15m": 900, "4h": 14400, "1d": 86400}.get(interval, 900)))
        rows = await fetch_all(db, """SELECT ts AS time,`open`,high,low,`close`,volume FROM exchange_kline
            WHERE symbol = ? AND interval_key = ? ORDER BY ts DESC LIMIT ?""", [symbol, interval, limit])
        data = [
            {key: (int(value) if key == "time" else float(value)) for key, value in row.items()}
            for row in reversed(rows)
        ]
        if name == "get_kline":
            return {"ok": True, "data": data}
        if not data:
            return {"ok": False, "error": "无行情数据"}
        opening, closing = data[0]["open"], data[-1]["close"]
        change = closing - opening
        return {
            "ok": True,
            "data": {
                "symbol": symbol, "open": opening, "close": closing,
                "high": max(row["high"] for row in data), "low": min(row["low"] for row in data),
                "volume": round(sum(row["volume"] for row in data), 8), "change": round(change, 8),
                "changePct": round(change / opening * 100, 4) if opening else 0,
            },
        }
    return {"ok": False, "error": "工具不可用"}


@assistant_router.post("/chat")
async def assistant_chat(
    request: Request,
    auth=Depends(auth_dependency("aisystem")),
    db: AsyncSession = Depends(get_db),
):
    body = await request_data(request)
    message = str(body.get("message") or "").strip()
    if not message or len(message) > 8000:
        return {"code": 422, "msg": "消息长度应为 1 至 8000 字符"}
    session_id = str(body.get("session_id") or "").strip() or f"s_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}"
    if len(session_id) > 128:
        return {"code": 400, "msg": "session_id长度不能超过128"}
    can_query_exchange = "exchange" in auth[0].get("appRuleList", [])
    citations = retrieve(message)
    citation_refs = [{"id": item["id"], "source": item["source"]} for item in citations]
    if not settings.ai_api_key:
        fallback = (
            f"我先基于资料回答（未启用大模型）：\n\n{chr(10).join(item['text'] for item in citations)}\n\n"
            "如果你希望我能自动调用工具并生成更自然的对话，请配置 AI_API_KEY。"
            if citations else "当前未配置 AI_API_KEY，且资料库未命中相关内容。你可以补充问题细节或扩充知识库。"
        )
        return {"code": 200, "msg": "success", "data": {"session_id": session_id, "reply": fallback, "citations": citation_refs}}
    history = get_session_history(auth[0]["id"], session_id)
    client = AsyncOpenAI(api_key=settings.ai_api_key, base_url=settings.ai_base_url)
    try:
        messages: list[Any] = [{"role": "system", "content": build_system(citations)}, *history, {"role": "user", "content": message}]
        for _ in range(3):
            response = await client.chat.completions.create(
                model=settings.ai_model, messages=messages, **({"tools": TOOL_DEFINITIONS, "tool_choice": "auto"} if can_query_exchange else {})
            )
            assistant_message = response.choices[0].message
            messages.append(assistant_message.model_dump(exclude_none=True))
            if not assistant_message.tool_calls:
                reply = assistant_message.content or ""
                sessions[(str(auth[0]["id"]), session_id)] = [
                    *history,
                    {"role": "user", "content": message},
                    {"role": "assistant", "content": reply},
                ][-12:]
                return {"code": 200, "msg": "success", "data": {"session_id": session_id, "reply": reply, "citations": citation_refs}}
            for call in assistant_message.tool_calls:
                try:
                    if not can_query_exchange:
                        raise PermissionError
                    args = json.loads(call.function.arguments or "{}")
                    result = await run_tool(db, call.function.name, args, auth[0]["account"])
                except Exception:
                    await db.rollback()
                    result = {"ok": False, "error": "工具执行失败"}
                messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(result, ensure_ascii=False, default=str)})
        return {"code": 7509, "msg": "助手执行超时"}
    except Exception:
        await db.rollback()
        return {"code": 7510, "msg": "助手服务异常"}
    finally:
        await client.close()
