import random
import time
import uuid
from math import isfinite
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import request_data
from app.core.auth import auth_dependency, build_user_info, login_by_password
from app.core.db import execute, fetch_all, fetch_one, get_db


UNIT = Decimal("0.00000001")


def money(value):
    try:
        result = Decimal(str(value)).quantize(UNIT, rounding=ROUND_HALF_UP)
        if not result.is_finite() or not 0 < result < 10**16:
            raise ValueError
        return result
    except InvalidOperation as exc:
        raise ValueError from exc


router = APIRouter()
exchange_auth = auth_dependency("exchange")
protected = APIRouter(dependencies=[Depends(exchange_auth)])
intervals = {"1m": 60, "15m": 900, "4h": 14400, "1d": 86400}
base_prices = {
    "BTCUSDT": 118000.0,
    "ETHUSDT": 3200.0,
    "SOLUSDT": 180.0,
    "BNBUSDT": 680.0,
    "XRPUSDT": 0.62,
    "DOGEUSDT": 0.18,
    "ADAUSDT": 0.75,
    "AVAXUSDT": 42.0,
    "DOTUSDT": 8.2,
    "LINKUSDT": 18.0,
    "LTCUSDT": 95.0,
    "TRXUSDT": 0.13,
}
demo_initial_balances = {
    "CNY": 50000.0,
    "USD": 5000.0,
    "USDT": 10000.0,
    "BTC": 0.1,
    "ETH": 2.0,
    "SOL": 20.0,
    "BNB": 1.0,
    "XRP": 1000.0,
    "DOGE": 10000.0,
    "ADA": 1000.0,
    "AVAX": 20.0,
    "DOT": 100.0,
    "LINK": 50.0,
    "LTC": 10.0,
    "TRX": 10000.0,
}
market_schema_ready = False
demo_schema_ready = False
market_quote_cache: dict[str, tuple[float, float]] = {}
pay_types = {"buy", "sell"}
pay_channels = {"zfb", "wx"}


@router.post("/login")
async def exchange_login(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    account = str(body.get("account") or "").strip()
    password = str(body.get("password") or "")
    if not account or not password:
        return {"code": 7004, "msg": "账号或密码不能为空"}
    client_ip = request.client.host if request.client else None
    result = await login_by_password(db, account, password, "exchange", client_ip)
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
    global market_schema_ready
    if market_schema_ready:
        return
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
    market_schema_ready = True


async def ensure_demo_schema(db: AsyncSession):
    global demo_schema_ready
    if demo_schema_ready:
        return
    await execute(
        db,
        """CREATE TABLE IF NOT EXISTS exchange_demo_assets (
            account VARCHAR(64) NOT NULL,
            wallet VARCHAR(16) NOT NULL DEFAULT 'spot',
            asset VARCHAR(16) NOT NULL,
            available DECIMAL(24,8) NOT NULL DEFAULT 0,
            locked DECIMAL(24,8) NOT NULL DEFAULT 0,
            updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            PRIMARY KEY (account, wallet, asset),
            KEY idx_exchange_demo_assets_account (account)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    )
    await execute(
        db,
        """CREATE TABLE IF NOT EXISTS exchange_demo_orders (
            id CHAR(36) NOT NULL,
            account VARCHAR(64) NOT NULL,
            symbol VARCHAR(32) NOT NULL,
            side VARCHAR(8) NOT NULL,
            price DECIMAL(24,8) NOT NULL,
            amount DECIMAL(24,8) NOT NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'open',
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            PRIMARY KEY (id),
            KEY idx_exchange_demo_orders_owner_status (account, status, created_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    )
    await execute(
        db,
        """CREATE TABLE IF NOT EXISTS exchange_demo_ledger (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            account VARCHAR(64) NOT NULL,
            action VARCHAR(16) NOT NULL,
            asset VARCHAR(16) NOT NULL,
            amount DECIMAL(24,8) NOT NULL,
            note VARCHAR(128) NOT NULL,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (id),
            KEY idx_exchange_demo_ledger_owner_time (account, created_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    )
    demo_schema_ready = True


def _live_market_price(symbol: str, reference_price: float) -> float:
    now = time.monotonic()
    cached = market_quote_cache.get(symbol)
    if cached and now - cached[0] < 4:
        return cached[1]
    previous_price = cached[1] if cached else reference_price
    price = previous_price * random.uniform(0.9998, 1.0002)
    market_quote_cache[symbol] = (now, price)
    return price


async def ensure_demo_balances(db: AsyncSession, account: str):
    await ensure_demo_schema(db)
    rows = [
        {
            "account": account,
            "wallet": wallet,
            "asset": asset,
            "amount": amount if wallet == "spot" else 0,
        }
        for wallet in ("spot", "funding")
        for asset, amount in demo_initial_balances.items()
    ]
    await db.execute(
        text("""INSERT IGNORE INTO exchange_demo_assets
                (account, wallet, asset, available, locked)
                VALUES (:account, :wallet, :asset, :amount, 0)"""),
        rows,
    )
    await db.commit()


def _asset_price(asset: str) -> float:
    if asset == "CNY":
        return round(1 / 7.13, 8)
    return 1.0 if asset in {"USD", "USDT"} else base_prices.get(f"{asset}USDT", 0.0)


def _demo_merchants(side: str) -> list[dict[str, Any]]:
    names = ["星河商行", "晨曦数字", "云帆 OTC", "远山交易", "海盐资产", "北辰商户", "青禾数贸", "白鲸金融"]
    payment_options = ["支付宝", "微信支付", "银行卡"]
    direction_adjustment = 0.04 if side == "buy" else -0.04
    merchants = []
    for index, name in enumerate(names):
        price = round(7.10 + index * 0.012 + direction_adjustment, 3)
        minimum = 100 + (index % 4) * 100
        maximum = 5000 + (index % 4) * 5000
        merchants.append({
            "id": f"demo-{side}-{index + 1}",
            "name": name,
            "unitPrice": price,
            "availableAmount": f"{round(random.uniform(500, 15000), 2)} USDT",
            "minLimit": minimum,
            "maxLimit": maximum,
            "orderCount": random.randint(300, 12000),
            "completionRate": round(random.uniform(96, 99.9), 1),
            "responseTime": f"{random.randint(10, 60)}秒",
            "paymentMethod": random.choice(payment_options),
            "source": "demo",
        })
    return merchants


async def ensure_klines(db: AsyncSession, symbol: str, interval: str, limit: int):
    await ensure_market_schema(db)
    step = intervals[interval]
    end_ts = int(time.time()) // step * step
    start_ts = end_ts - (limit - 1) * step
    window = await fetch_one(db, """SELECT MIN(ts) AS first_ts, MAX(ts) AS ts, COUNT(*) AS cnt
        FROM exchange_kline WHERE symbol=? AND interval_key=? AND ts BETWEEN ? AND ?""",
        [symbol, interval, start_ts, end_ts])
    if window and window["cnt"] == limit and window["ts"] == end_ts:
        return
    previous_close = base_prices.get(symbol, 1000.0)
    if window and window.get("first_ts") == start_ts and window["ts"] < end_ts and (
        window["cnt"] == (window["ts"] - start_ts) // step + 1
    ):
        last = await fetch_one(db, """SELECT `close` FROM exchange_kline
            WHERE symbol=? AND interval_key=? AND ts=?""", [symbol, interval, window["ts"]])
        if last:
            previous_close = float(last["close"])
            start_ts = window["ts"] + step
    count = (end_ts - start_ts) // step + 1
    candles = []
    for index in range(count):
        open_price = previous_close
        close_price = open_price * (1 + random.uniform(-0.0025, 0.0025))
        high = max(open_price, close_price) * (1 + random.uniform(0.0005, 0.0025))
        low = min(open_price, close_price) * (1 - random.uniform(0.0005, 0.0025))
        candles.append({
            "symbol": symbol,
            "interval": interval,
            "ts": start_ts + index * step,
            "open": open_price,
            "high": high,
            "low": low,
            "close": close_price,
            "volume": random.uniform(20, 120),
        })
        previous_close = close_price
    if candles:
        await db.execute(
            text("""INSERT IGNORE INTO exchange_kline
                    (symbol, interval_key, ts, `open`, high, low, `close`, volume)
                    VALUES (:symbol, :interval, :ts, :open, :high, :low, :close, :volume)"""),
            candles,
        )
        await db.commit()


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
        open_price = rows[0]["open"]
        close_price = _live_market_price(symbol, rows[-1]["close"])
        change = close_price - open_price
        return {
            "code": 200,
            "msg": "success",
            "data": {
                "symbol": symbol,
                "open": open_price,
                "close": close_price,
                "high": max(max(row["high"] for row in rows), close_price),
                "low": min(min(row["low"] for row in rows), close_price),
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
            price = quote["close"]
            data.append({
                "symbol": symbol,
                "price": round(price, 8),
                "changePct": quote["changePct"],
                "volume": round(quote["volume"], 8),
                "marketValue": None,
                "source": "demo",
                "updatedAt": int(time.time()),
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
        spread = mid_price * random.uniform(0.00005, 0.00015)
        step = mid_price * random.uniform(0.0002, 0.0006)
        asks = [
            {
                "price": round(mid_price + spread + step * level, 8),
                "amount": round(random.uniform(0.001, 0.25), 6),
            }
            for level in range(10)
        ]
        bids = [
            {
                "price": round(mid_price - spread - step * level, 8),
                "amount": round(random.uniform(0.001, 0.25), 6),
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
async def account_assets(auth=Depends(exchange_auth), db: AsyncSession = Depends(get_db)):
    try:
        account = auth[0]["account"]
        await ensure_demo_balances(db, account)
        rows = await fetch_all(
            db,
            """SELECT asset,
                      SUM(CASE WHEN wallet = 'spot' THEN available ELSE 0 END) AS available,
                      SUM(CASE WHEN wallet = 'spot' THEN locked ELSE 0 END) AS locked,
                      SUM(CASE WHEN wallet = 'funding' THEN available ELSE 0 END) AS fundingAvailable
               FROM exchange_demo_assets WHERE account = ? GROUP BY asset""",
            [account],
        )
        data = []
        for row in rows:
            asset = str(row["asset"])
            data.append({
                "asset": asset,
                "available": float(row["available"] or 0),
                "locked": float(row["locked"] or 0),
                "fundingAvailable": float(row["fundingAvailable"] or 0),
                "price": _asset_price(asset),
                "change": round(random.uniform(-2.5, 3.5), 2),
                "source": "demo",
            })
        return {"code": 200, "msg": "success", "data": data}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7511, "msg": "模拟资产获取失败"})


@protected.get("/account/ledger")
async def account_ledger(auth=Depends(exchange_auth), db: AsyncSession = Depends(get_db)):
    try:
        await ensure_demo_balances(db, auth[0]["account"])
        rows = await fetch_all(
            db,
            """SELECT id, action, asset, amount, note, created_at AS createdAt
               FROM exchange_demo_ledger WHERE account = ? ORDER BY id DESC LIMIT 100""",
            [auth[0]["account"]],
        )
        if not rows:
            rows = [{
                "id": -1,
                "action": "sample",
                "asset": "USDT",
                "amount": 0,
                "note": "演示样例，仅展示流水字段，不产生余额变动",
                "createdAt": time.strftime("%Y-%m-%d %H:%M:%S"),
                "source": "sample",
            }]
        return {"code": 200, "msg": "success", "data": rows}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7512, "msg": "模拟资金流水获取失败"})


@protected.post("/account/assets/operation")
async def account_asset_operation(request: Request, auth=Depends(exchange_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    action = str(body.get("action") or "")
    asset = str(body.get("asset") or "USDT").upper()
    direction = str(body.get("direction") or "spot_to_funding")
    try:
        amount = float(body.get("amount"))
        if not isfinite(amount) or amount <= 0 or amount > 1_000_000_000:
            raise ValueError
    except (TypeError, ValueError):
        return {"code": 7513, "msg": "请输入有效数量"}
    if asset not in demo_initial_balances:
        return {"code": 7514, "msg": "当前演示账户不支持该资产"}
    if action not in {"deposit", "withdraw", "transfer"}:
        return {"code": 7515, "msg": "资产操作类型无效"}
    if action == "transfer" and direction not in {"spot_to_funding", "funding_to_spot"}:
        return {"code": 7516, "msg": "划转方向无效"}

    account = auth[0]["account"]
    from_wallet = "funding" if action == "withdraw" or direction == "funding_to_spot" else "spot"
    to_wallet = "spot" if action == "deposit" or direction == "funding_to_spot" else "funding"
    if action == "deposit":
        from_wallet, to_wallet = "", "funding"
    elif action == "withdraw":
        from_wallet, to_wallet = "funding", ""

    try:
        await ensure_demo_balances(db, account)
        if from_wallet:
            source = await fetch_one(
                db,
                "SELECT available FROM exchange_demo_assets WHERE account = ? AND wallet = ? AND asset = ? FOR UPDATE",
                [account, from_wallet, asset],
            )
            if not source or float(source["available"]) < amount:
                return {"code": 7517, "msg": f"{from_wallet == 'spot' and '交易' or '资金'}账户余额不足"}
            await db.execute(
                text("""UPDATE exchange_demo_assets SET available = available - :amount
                        WHERE account = :account AND wallet = :wallet AND asset = :asset"""),
                {"amount": amount, "account": account, "wallet": from_wallet, "asset": asset},
            )
        if to_wallet:
            await db.execute(
                text("""UPDATE exchange_demo_assets SET available = available + :amount
                        WHERE account = :account AND wallet = :wallet AND asset = :asset"""),
                {"amount": amount, "account": account, "wallet": to_wallet, "asset": asset},
            )
        note = {
            "deposit": "演示充值到账",
            "withdraw": "演示提现成功",
            "transfer": f"演示账户划转 {from_wallet} -> {to_wallet}",
        }[action]
        await db.execute(
            text("""INSERT INTO exchange_demo_ledger (account, action, asset, amount, note)
                    VALUES (:account, :action, :asset, :amount, :note)"""),
            {"account": account, "action": action, "asset": asset, "amount": amount, "note": note},
        )
        await db.commit()
        return {"code": 200, "msg": "success", "data": {"action": action, "asset": asset, "amount": amount, "source": "demo"}}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7518, "msg": "模拟资产操作失败"})


@protected.get("/account/orders")
async def account_orders(status: str = "open", auth=Depends(exchange_auth), db: AsyncSession = Depends(get_db)):
    if status not in {"open", "closed", "all"}:
        return {"code": 7519, "msg": "委托状态筛选无效"}
    try:
        await ensure_demo_balances(db, auth[0]["account"])
        status_clause = "" if status == "all" else ("AND status = 'open'" if status == "open" else "AND status <> 'open'")
        rows = await fetch_all(
            db,
            f"""SELECT id, symbol, side, price, amount, status, created_at AS createdAt
                FROM exchange_demo_orders WHERE account = ? {status_clause}
                ORDER BY created_at DESC LIMIT 100""",
            [auth[0]["account"]],
        )
        data = [
            {**row, "price": float(row["price"]), "amount": float(row["amount"]), "source": "demo"}
            for row in rows
        ]
        if not data:
            now = time.strftime("%Y-%m-%d %H:%M:%S")
            samples = {
                "open": [{
                    "id": "sample-open-btc",
                    "symbol": "BTCUSDT",
                    "side": "buy",
                    "price": round(base_prices["BTCUSDT"] * 0.998, 2),
                    "amount": 0.002,
                    "status": "open",
                    "createdAt": now,
                    "source": "sample",
                }],
                "closed": [{
                    "id": "sample-closed-eth",
                    "symbol": "ETHUSDT",
                    "side": "sell",
                    "price": round(base_prices["ETHUSDT"] * 1.01, 2),
                    "amount": 0.05,
                    "status": "cancelled",
                    "createdAt": now,
                    "source": "sample",
                }],
                "all": [
                    {
                        "id": "sample-open-btc",
                        "symbol": "BTCUSDT",
                        "side": "buy",
                        "price": round(base_prices["BTCUSDT"] * 0.998, 2),
                        "amount": 0.002,
                        "status": "open",
                        "createdAt": now,
                        "source": "sample",
                    },
                    {
                        "id": "sample-closed-eth",
                        "symbol": "ETHUSDT",
                        "side": "sell",
                        "price": round(base_prices["ETHUSDT"] * 1.01, 2),
                        "amount": 0.05,
                        "status": "cancelled",
                        "createdAt": now,
                        "source": "sample",
                    },
                ],
            }
            data = samples[status]
        return {"code": 200, "msg": "success", "data": data}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7520, "msg": "模拟委托获取失败"})


@protected.post("/account/orders")
async def create_account_order(request: Request, auth=Depends(exchange_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    symbol = str(body.get("symbol") or "").upper()
    side = str(body.get("side") or "")
    if symbol not in base_prices:
        return {"code": 7521, "msg": "交易对不支持"}
    if side not in pay_types:
        return {"code": 7522, "msg": "委托方向无效"}
    try:
        price, amount = money(body.get("price")), money(body.get("amount"))
        if not isfinite(price) or not isfinite(amount) or price <= 0 or amount <= 0 or amount > 1_000_000:
            raise ValueError
    except (TypeError, ValueError):
        return {"code": 7523, "msg": "价格或数量无效"}

    account = auth[0]["account"]
    order_id = str(uuid.uuid4())
    reserve_asset = "USDT" if side == "buy" else symbol.removesuffix("USDT")
    reserve_amount = (price * amount).quantize(UNIT, rounding=ROUND_HALF_UP) if side == "buy" else amount
    if reserve_amount <= 0:
        return {"code": 7523, "msg": "交易金额过小"}
    try:
        await ensure_demo_balances(db, account)
        balance = await fetch_one(
            db,
            """SELECT available FROM exchange_demo_assets
               WHERE account = ? AND wallet = 'spot' AND asset = ? FOR UPDATE""",
            [account, reserve_asset],
        )
        if not balance or Decimal(str(balance["available"])) < reserve_amount:
            return {"code": 7524, "msg": f"{reserve_asset} 模拟可用余额不足"}
        await db.execute(
            text("""UPDATE exchange_demo_assets
                    SET available = available - :amount, locked = locked + :amount
                    WHERE account = :account AND wallet = 'spot' AND asset = :asset"""),
            {"amount": reserve_amount, "account": account, "asset": reserve_asset},
        )
        await db.execute(
            text("""INSERT INTO exchange_demo_orders (id, account, symbol, side, price, amount, status)
                    VALUES (:id, :account, :symbol, :side, :price, :amount, 'open')"""),
            {"id": order_id, "account": account, "symbol": symbol, "side": side, "price": price, "amount": amount},
        )
        await db.execute(
            text("""INSERT INTO exchange_demo_ledger (account, action, asset, amount, note)
                    VALUES (:account, 'order_lock', :asset, :amount, :note)"""),
            {"account": account, "asset": reserve_asset, "amount": reserve_amount, "note": f"模拟{side}单冻结"},
        )
        await db.commit()
        return {"code": 200, "msg": "success", "id": order_id, "source": "demo"}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7525, "msg": "模拟委托创建失败"})


@protected.post("/account/orders/{order_id}/cancel")
async def cancel_account_order(order_id: str, auth=Depends(exchange_auth), db: AsyncSession = Depends(get_db)):
    account = auth[0]["account"]
    try:
        await ensure_demo_balances(db, account)
        order = await fetch_one(
            db,
            "SELECT id, symbol, side, price, amount, status FROM exchange_demo_orders WHERE id = ? AND account = ? FOR UPDATE",
            [order_id, account],
        )
        if not order:
            return {"code": 7526, "msg": "委托不存在"}
        if order["status"] != "open":
            return {"code": 7527, "msg": "该委托已结束"}
        reserve_asset = "USDT" if order["side"] == "buy" else str(order["symbol"]).removesuffix("USDT")
        reserve_amount = (money(order["price"]) * money(order["amount"])).quantize(UNIT, rounding=ROUND_HALF_UP) if order["side"] == "buy" else money(order["amount"])
        await db.execute(
            text("""UPDATE exchange_demo_assets
                    SET available = available + :amount, locked = locked - :amount
                    WHERE account = :account AND wallet = 'spot' AND asset = :asset"""),
            {"amount": reserve_amount, "account": account, "asset": reserve_asset},
        )
        await db.execute(
            text("""UPDATE exchange_demo_orders SET status = 'cancelled'
                    WHERE id = :id AND account = :account AND status = 'open'"""),
            {"id": order_id, "account": account},
        )
        await db.execute(
            text("""INSERT INTO exchange_demo_ledger (account, action, asset, amount, note)
                    VALUES (:account, 'order_unlock', :asset, :amount, '模拟撤单释放冻结')"""),
            {"account": account, "asset": reserve_asset, "amount": reserve_amount},
        )
        await db.commit()
        return {"code": 200, "msg": "success", "source": "demo"}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7528, "msg": "模拟撤单失败"})


@protected.get("/pay/merchants")
async def otc_merchants(side: str = "buy"):
    if side not in pay_types:
        return {"code": 7101, "msg": "交易方向无效"}
    return {"code": 200, "msg": "success", "data": _demo_merchants(side)}


@protected.post("/pay/otcOrder")
async def create_otc_order(request: Request, auth=Depends(exchange_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    side = str(body.get("side") or "")
    merchant_id = str(body.get("merchantId") or "")
    if side not in pay_types or merchant_id not in {item["id"] for item in _demo_merchants(side)}:
        return {"code": 7110, "msg": "演示商家或交易方向无效"}
    try:
        amount = float(body.get("amount"))
        if not isfinite(amount) or amount <= 0:
            raise ValueError
    except (TypeError, ValueError):
        return {"code": 7111, "msg": "请输入有效交易数量"}

    merchant_index = int(merchant_id.rsplit("-", 1)[1]) - 1
    unit_price = round(7.10 + merchant_index * 0.012 + (0.04 if side == "buy" else -0.04), 3)
    minimum = 100 + (merchant_index % 4) * 100
    maximum = 5000 + (merchant_index % 4) * 5000
    cny_total = amount if side == "buy" else amount * unit_price
    if cny_total < minimum or cny_total > maximum:
        return {"code": 7112, "msg": f"订单金额需在 {minimum} - {maximum} CNY"}
    cny_value = amount if side == "buy" else cny_total
    usdt_value = cny_total / unit_price if side == "buy" else amount
    order_id = str(uuid.uuid4())
    try:
        await execute(
            db,
            """INSERT INTO pay_table (id,user_from,pay_type,to_type,to_value,get_type,get_value,status,create_time)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'created', NOW())""",
            [
                order_id,
                auth[0]["account"],
                side,
                "CNY" if side == "buy" else "USDT",
                f"{cny_value if side == 'buy' else usdt_value:.8f}",
                "USDT" if side == "buy" else "CNY",
                f"{usdt_value if side == 'buy' else cny_value:.8f}",
            ],
        )
        return {"code": 200, "msg": "success", "id": order_id, "price": unit_price, "source": "demo"}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7113, "msg": "模拟 OTC 订单创建失败"})


@protected.post("/pay/createBuy")
async def create_buy(request: Request, auth=Depends(exchange_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    pay_type = str(body.get("pay_type") or "")
    if pay_type not in pay_types:
        return {"code": 7101, "msg": "交易类型无效"}
    to_type = str(body.get("to_type") or "").upper()
    get_type = str(body.get("get_type") or "").upper()
    allowed_pair = (
        to_type in {"CNY", "USD"} and get_type in {"BTC", "ETH"}
        if pay_type == "buy"
        else to_type in {"BTC", "ETH"} and get_type in {"CNY", "USD"}
    )
    if not allowed_pair:
        return {"code": 7102, "msg": "当前仅支持 CNY/USD 与 BTC/ETH 的快捷演示交易"}
    try:
        to_value, get_value = float(body.get("to_value")), float(body.get("get_value"))
        if (
            not isfinite(to_value)
            or not isfinite(get_value)
            or to_value <= 0
            or get_value <= 0
        ):
            raise ValueError
    except (TypeError, ValueError):
        return {"code": 7103, "msg": "交易数量无效"}
    fiat_value = to_value if pay_type == "buy" else get_value
    if fiat_value < 10 or fiat_value > 5_000_000:
        return {"code": 7103, "msg": "单笔演示交易金额需在 10 - 5,000,000 CNY/USD"}
    expected_value = to_value * _asset_price(to_type) / _asset_price(get_type)
    if abs(get_value - expected_value) > max(expected_value * 0.02, 1e-8):
        return {"code": 7103, "msg": "交易数量与当前演示汇率不匹配，请重新计算"}
    order_id = str(uuid.uuid4())
    try:
        await execute(
            db,
            """INSERT INTO pay_table (id,user_from,pay_type,to_type,to_value,get_type,get_value,status,create_time)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'created', NOW())""",
            [order_id, auth[0]["account"], pay_type, to_type, f"{to_value:.8f}", get_type, f"{get_value:.8f}"],
        )
        return {"code": 200, "msg": "success", "id": order_id}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7501, "msg": "创建交易失败"})


async def get_order(db: AsyncSession, order_id: str, account: str, *, lock: bool = False):
    return await fetch_one(
        db,
        "SELECT * FROM pay_table WHERE id = ? AND user_from = ? LIMIT 1" + (" FOR UPDATE" if lock else ""),
        [order_id, account],
    )


async def settle_demo_payment(db: AsyncSession, order: dict[str, Any], account: str) -> str | None:
    outgoing_asset = str(order.get("to_type") or "").upper()
    incoming_asset = str(order.get("get_type") or "").upper()
    try:
        outgoing_amount = money(order.get("to_value"))
        incoming_amount = money(order.get("get_value"))
    except (TypeError, ValueError):
        return "订单资产数量无效"

    if outgoing_asset in demo_initial_balances:
        balance = await fetch_one(
            db,
            """SELECT available FROM exchange_demo_assets
               WHERE account = ? AND wallet = 'funding' AND asset = ? FOR UPDATE""",
            [account, outgoing_asset],
        )
        if not balance or Decimal(str(balance["available"])) < outgoing_amount:
            return f"资金账户 {outgoing_asset} 余额不足，请先划转演示资产"
        await db.execute(
            text("""UPDATE exchange_demo_assets SET available = available - :amount
                    WHERE account = :account AND wallet = 'funding' AND asset = :asset"""),
            {"amount": outgoing_amount, "account": account, "asset": outgoing_asset},
        )
        await db.execute(
            text("""INSERT INTO exchange_demo_ledger (account, action, asset, amount, note)
                    VALUES (:account, 'otc_sell', :asset, :amount, '演示出售扣减')"""),
            {"account": account, "asset": outgoing_asset, "amount": outgoing_amount},
        )

    if incoming_asset in demo_initial_balances:
        await db.execute(
            text("""UPDATE exchange_demo_assets SET available = available + :amount
                    WHERE account = :account AND wallet = 'funding' AND asset = :asset"""),
            {"amount": incoming_amount, "account": account, "asset": incoming_asset},
        )
        await db.execute(
            text("""INSERT INTO exchange_demo_ledger (account, action, asset, amount, note)
                    VALUES (:account, 'otc_buy', :asset, :amount, '演示购买到账')"""),
            {"account": account, "asset": incoming_asset, "amount": incoming_amount},
        )
    return None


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
        order = await get_order(db, str(order_id), account, lock=True)
        if not order:
            return {"code": 7105, "msg": "订单不存在"}
        if order["status"] in {"cancel", "success"}:
            return {"code": 7107, "msg": "订单状态不可下单"}
        if order["status"] == "pending":
            return {"code": 7107, "msg": "该订单已下单，请勿重复提交"}
        await execute(
            db,
            "UPDATE pay_table SET pay_from = ?, pay_with = ?, status = 'pending' WHERE id = ? AND user_from = ? AND status='created'",
            [pay_from, body.get("pay_with") or "", order_id, account],
        )
        return {"code": 200, "msg": "success"}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7503, "msg": "下单失败"})


@protected.post("/pay/cancelOrder")
async def cancel_order(id: str | None = None, auth=Depends(exchange_auth), db: AsyncSession = Depends(get_db)):
    if not id:
        return {"code": 7104, "msg": "缺少订单ID"}
    try:
        account = auth[0]["account"]
        order = await get_order(db, id, account, lock=True)
        if not order:
            return {"code": 7105, "msg": "订单不存在"}
        if order["status"] == "cancel":
            return {"code": 200, "msg": "success", "data": order}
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
        if not rows:
            now = time.strftime("%Y-%m-%d %H:%M:%S")
            rows = [
                {
                    "id": "DEMO-SAMPLE-BUY",
                    "get_type": "BTC",
                    "get_value": "0.00084740",
                    "to_type": "CNY",
                    "to_value": "713.00",
                    "pay_type": "buy",
                    "status": "success",
                    "create_time": now,
                    "source": "sample",
                },
                {
                    "id": "DEMO-SAMPLE-SELL",
                    "get_type": "USD",
                    "get_value": "320.00",
                    "to_type": "ETH",
                    "to_value": "0.10000000",
                    "pay_type": "sell",
                    "status": "success",
                    "create_time": now,
                    "source": "sample",
                },
            ]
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
        await ensure_demo_balances(db, account)
        order = await get_order(db, str(order_id), account, lock=True)
        if not order:
            return {"code": 7105, "msg": "订单不存在"}
        if order["status"] == "cancel":
            return {"code": 7109, "msg": "已取消订单不可支付"}
        if order["status"] == "success":
            return {"code": 200, "msg": "success"}
        if order["status"] != "pending":
            return {"code": 7114, "msg": "请先选择支付方式并下单"}
        settlement_error = await settle_demo_payment(db, order, account)
        if settlement_error:
            await db.rollback()
            return {"code": 7114, "msg": settlement_error}
        await execute(
            db,
            "UPDATE pay_table SET end_time = NOW(), status = 'success' WHERE id = ? AND user_from = ? AND status='pending'",
            [order_id, account],
        )
        return {"code": 200, "msg": "success"}
    except Exception:
        await db.rollback()
        return JSONResponse(status_code=500, content={"code": 7506, "msg": "支付更新失败"})


router.include_router(protected)
