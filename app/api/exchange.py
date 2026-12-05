import random
import time
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import request_data
from app.core.auth import auth_dependency, build_user_info, login_by_password
from app.core.db import execute, fetch_all, fetch_one, get_db


router = APIRouter()
exchange_auth = auth_dependency("exchange")
protected = APIRouter(dependencies=[Depends(exchange_auth)])
intervals = {"1m": 60, "15m": 900, "4h": 14400, "1d": 86400}
base_prices = {"BTCUSDT": 118000.0, "ETHUSDT": 3200.0, "SOLUSDT": 180.0}
pay_types = {"buy", "sell"}
pay_channels = {"zfb", "wx"}


@router.post("/login")
async def exchange_login(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    account = str(body.get("account") or "").strip()
    password = str(body.get("password") or "").strip()
    if not account or not password:
        return {"code": 7004, "msg": "账号或密码不能为空"}
    result = await login_by_password(db, account, password, "exchange")
    result.pop("ok", None)
    return result


@protected.get("/userInfo")
async def exchange_user_info(auth=Depends(exchange_auth)):
    user, token = auth
    return {"code": 200, "msg": "success", "data": build_user_info(user, token)}


@protected.get("/test")
async def exchange_test():
    return PlainTextResponse("测试通过")


async def ensure_market_schema(db: AsyncSession):
    await execute(
        db,
        """CREATE TABLE IF NOT EXISTS exchange_kline (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            symbol VARCHAR(32) NOT NULL,
            interval_key VARCHAR(16) NOT NULL,
            ts INT UNSIGNED NOT NULL,
            `open` DECIMAL(20,8) NOT NULL,
            high DECIMAL(20,8) NOT NULL,
            low DECIMAL(20,8) NOT NULL,
            `close` DECIMAL(20,8) NOT NULL,
            volume DECIMAL(24,8) NOT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uk_exchange_kline_symbol_interval_ts (symbol, interval_key, ts),
            KEY idx_exchange_kline_symbol_interval (symbol, interval_key)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    )


async def ensure_klines(db: AsyncSession, symbol: str, interval: str, limit: int):
    await ensure_market_schema(db)
    step = intervals[interval]
    counts = await fetch_one(
        db, "SELECT COUNT(1) AS cnt FROM exchange_kline WHERE symbol = ? AND interval_key = ?", [symbol, interval]
    )
    if counts and int(counts["cnt"]) >= limit:
        return
    last = await fetch_one(
        db,
        "SELECT ts, `close` FROM exchange_kline WHERE symbol = ? AND interval_key = ? ORDER BY ts DESC LIMIT 1",
        [symbol, interval],
    )
    end_ts = int(time.time()) // step * step
    if last:
        start_ts = int(last["ts"]) + step
        count = max(0, min(limit, (end_ts - int(last["ts"])) // step))
        previous_close = float(last["close"])
    else:
        start_ts = end_ts - (limit - 1) * step
        count = limit
        previous_close = base_prices.get(symbol, 1000.0)
    for index in range(count):
        open_price = previous_close
        close_price = open_price * (1 + random.uniform(-0.0025, 0.0025))
        high = max(open_price, close_price) * (1 + random.uniform(0.0005, 0.0025))
        low = min(open_price, close_price) * (1 - random.uniform(0.0005, 0.0025))
        await execute(
            db,
            """INSERT IGNORE INTO exchange_kline
               (symbol, interval_key, ts, `open`, high, low, `close`, volume)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [symbol, interval, start_ts + index * step, open_price, high, low, close_price, random.uniform(20, 120)],
        )
        previous_close = close_price


async def read_klines(db: AsyncSession, symbol: str, interval: str, limit: int) -> list[dict[str, Any]]:
    await ensure_market_schema(db)
    rows = await fetch_all(
        db,
        """SELECT ts AS time, `open`, high, low, `close`, volume
           FROM exchange_kline WHERE symbol = ? AND interval_key = ?
           ORDER BY ts DESC LIMIT ?""",
        [symbol, interval, limit],
    )
    return [
        {key: (int(value) if key == "time" else float(value)) for key, value in row.items()}
        for row in reversed(rows)
    ]


@protected.get("/market/symbols")
async def symbols():
    return {"code": 200, "msg": "success", "data": list(base_prices)}


@protected.get("/market/rates")
async def market_rates():
    # This exchange app uses demo market prices; USD is treated as USDT.
    cny_per_unit = {"CNY": 1.0, "USD": 7.13}
    cny_per_unit.update({
        symbol.removesuffix("USDT"): price * cny_per_unit["USD"]
        for symbol, price in base_prices.items()
    })
    data = [
        {"from": source, "to": target, "rate": round(source_value / target_value, 10)}
        for source, source_value in cny_per_unit.items()
        for target, target_value in cny_per_unit.items()
        if source != target
    ]
    return {"code": 200, "msg": "success", "data": data}


@protected.get("/market/kline")
async def kline(
    symbol: str = "BTCUSDT",
    interval: str = "15m",
    limit: int = Query(default=200),
    db: AsyncSession = Depends(get_db),
):
    symbol = symbol.upper()
    limit = max(50, min(500, limit))
    if symbol not in base_prices:
        return {"code": 7201, "msg": "交易对不支持"}
    if interval not in intervals:
        return {"code": 7202, "msg": "K线周期不支持"}
    try:
        await ensure_klines(db, symbol, interval, limit)
        return {"code": 200, "msg": "success", "data": await read_klines(db, symbol, interval, limit)}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7507, "msg": "K线数据获取失败"})


@protected.get("/market/ticker")
async def ticker(symbol: str = "BTCUSDT", interval: str = "15m", db: AsyncSession = Depends(get_db)):
    symbol = symbol.upper()
    if symbol not in base_prices:
        return {"code": 7201, "msg": "交易对不支持"}
    if interval not in intervals:
        return {"code": 7202, "msg": "K线周期不支持"}
    try:
        limit = (86400 + intervals[interval] - 1) // intervals[interval]
        await ensure_klines(db, symbol, interval, limit)
        rows = await read_klines(db, symbol, interval, limit)
        if not rows:
            return {"code": 7203, "msg": "无行情数据"}
        open_price, close_price = rows[0]["open"], rows[-1]["close"]
        change = close_price - open_price
        return {
            "code": 200,
            "msg": "success",
            "data": {
                "symbol": symbol,
                "open": open_price,
                "close": close_price,
                "high": max(row["high"] for row in rows),
                "low": min(row["low"] for row in rows),
                "volume": round(sum(row["volume"] for row in rows), 8),
                "change": round(change, 8),
                "changePct": round(change / open_price * 100, 4) if open_price else 0,
            },
        }
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7508, "msg": "行情数据获取失败"})


@protected.get("/market/overview")
async def market_overview(db: AsyncSession = Depends(get_db)):
    try:
        data = []
        for symbol in base_prices:
            result = await ticker(symbol=symbol, interval="15m", db=db)
            if isinstance(result, JSONResponse):
                return result
            if result.get("code") != 200:
                return result
            quote = result["data"]
            data.append({
                "symbol": symbol,
                "price": quote["close"],
                "changePct": quote["changePct"],
                "volume": quote["volume"],
                "marketValue": None,
            })
        return {"code": 200, "msg": "success", "data": data}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7509, "msg": "市场行情获取失败"})


@protected.get("/account/orderbook")
async def account_orderbook(symbol: str = "BTCUSDT", db: AsyncSession = Depends(get_db)):
    symbol = symbol.upper()
    if symbol not in base_prices:
        return {"code": 7201, "msg": "交易对不支持"}
    try:
        quote = await ticker(symbol=symbol, interval="15m", db=db)
        if isinstance(quote, JSONResponse):
            return quote
        if quote.get("code") != 200:
            return quote

        mid_price = float(quote["data"]["close"])
        seed = sum((index + 1) * ord(char) for index, char in enumerate(symbol))
        ask_random = random.Random(seed)
        bid_random = random.Random(seed + 1)
        spread = mid_price * 0.0001
        step = mid_price * 0.0005
        asks = [
            {
                "price": round(mid_price + spread + step * level, 8),
                "amount": round(ask_random.uniform(0.001, 0.25), 6),
            }
            for level in range(10)
        ]
        bids = [
            {
                "price": round(mid_price - spread - step * level, 8),
                "amount": round(bid_random.uniform(0.001, 0.25), 6),
            }
            for level in range(10)
        ]
        return {
            "code": 200,
            "msg": "success",
            "data": {
                "symbol": symbol,
                "midPrice": round(mid_price, 8),
                "source": "demo",
                "asks": asks,
                "bids": bids,
            },
        }
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7510, "msg": "订单簿数据获取失败"})


@protected.get("/account/assets")
async def account_assets():
    return {"code": 200, "msg": "success", "data": []}


@protected.get("/account/orders")
async def account_orders(status: str = "open"):
    return {"code": 200, "msg": "success", "data": []}


@protected.get("/pay/merchants")
async def otc_merchants(side: str = "buy"):
    if side not in pay_types:
        return {"code": 7101, "msg": "交易方向无效"}
    return {"code": 200, "msg": "success", "data": []}


@protected.post("/pay/createBuy")
async def create_buy(request: Request, auth=Depends(exchange_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    pay_type = body.get("pay_type")
    if pay_type not in pay_types:
        return {"code": 7101, "msg": "交易类型无效"}
    if not body.get("to_type") or not body.get("get_type"):
        return {"code": 7102, "msg": "币种不能为空"}
    try:
        to_value, get_value = float(body.get("to_value")), float(body.get("get_value"))
        if to_value <= 0 or get_value <= 0:
            raise ValueError
    except (TypeError, ValueError):
        return {"code": 7103, "msg": "交易数量无效"}
    order_id = str(uuid.uuid4())
    try:
        await execute(
            db,
            """INSERT INTO pay_table (id,user_from,pay_type,to_type,to_value,get_type,get_value,status,create_time)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'created', NOW())""",
            [order_id, auth[0]["account"], pay_type, str(body["to_type"]), f"{to_value:.8f}", str(body["get_type"]), f"{get_value:.8f}"],
        )
        return {"code": 200, "msg": "success", "id": order_id}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7501, "msg": "创建交易失败"})


async def get_order(db: AsyncSession, order_id: str, account: str):
    return await fetch_one(
        db,
        "SELECT * FROM pay_table WHERE id = ? AND user_from = ? LIMIT 1",
        [order_id, account],
    )


@protected.get("/pay/buyInfo")
async def buy_info(id: str | None = None, auth=Depends(exchange_auth), db: AsyncSession = Depends(get_db)):
    if not id:
        return {"code": 7104, "msg": "缺少订单ID"}
    try:
        order = await get_order(db, id, auth[0]["account"])
        return {"code": 200, "msg": "success", "data": order} if order else {"code": 7105, "msg": "订单不存在"}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7502, "msg": "查询订单失败"})


@protected.post("/pay/order")
async def place_order(request: Request, auth=Depends(exchange_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    order_id, pay_from = body.get("id"), body.get("pay_from")
    if not order_id:
        return {"code": 7104, "msg": "缺少订单ID"}
    if pay_from not in pay_channels:
        return {"code": 7106, "msg": "支付方式无效"}
    try:
        account = auth[0]["account"]
        order = await get_order(db, str(order_id), account)
        if not order:
            return {"code": 7105, "msg": "订单不存在"}
        if order["status"] in {"cancel", "success"}:
            return {"code": 7107, "msg": "订单状态不可下单"}
        await execute(
            db,
            "UPDATE pay_table SET pay_from = ?, pay_with = ?, status = 'pending' WHERE id = ? AND user_from = ?",
            [pay_from, body.get("pay_with") or "", order_id, account],
        )
        return {"code": 200, "msg": "success"}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7503, "msg": "下单失败"})


@protected.get("/pay/cancelOrder")
async def cancel_order(id: str | None = None, auth=Depends(exchange_auth), db: AsyncSession = Depends(get_db)):
    if not id:
        return {"code": 7104, "msg": "缺少订单ID"}
    try:
        account = auth[0]["account"]
        order = await get_order(db, id, account)
        if not order:
            return {"code": 7105, "msg": "订单不存在"}
        if order["status"] == "success":
            return {"code": 7108, "msg": "支付成功订单不可取消"}
        await execute(db, "UPDATE pay_table SET status = 'cancel', end_time = NOW() WHERE id = ? AND user_from = ?", [id, account])
        return {"code": 200, "msg": "success", "data": await get_order(db, id, account)}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7504, "msg": "取消订单失败"})


@protected.get("/pay/history")
async def pay_history(auth=Depends(exchange_auth), db: AsyncSession = Depends(get_db)):
    try:
        rows = await fetch_all(
            db,
            """SELECT id,get_type,get_value,to_type,to_value,pay_type,status,create_time
               FROM pay_table WHERE user_from = ? ORDER BY create_time DESC""",
            [auth[0]["account"]],
        )
        return {"code": 200, "msg": "success", "data": rows}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7505, "msg": "查询历史订单失败"})


@protected.post("/pay/payhd")
async def pay_order(request: Request, auth=Depends(exchange_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    order_id = body.get("id")
    if not order_id:
        return {"code": 7104, "msg": "缺少订单ID"}
    try:
        account = auth[0]["account"]
        order = await get_order(db, str(order_id), account)
        if not order:
            return {"code": 7105, "msg": "订单不存在"}
        if order["status"] == "cancel":
            return {"code": 7109, "msg": "已取消订单不可支付"}
        if order["status"] == "success":
            return {"code": 200, "msg": "success"}
        await execute(
            db,
            "UPDATE pay_table SET end_time = NOW(), status = 'success' WHERE id = ? AND user_from = ?",
            [order_id, account],
        )
        return {"code": 200, "msg": "success"}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7506, "msg": "支付更新失败"})


router.include_router(protected)
