import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api import ai as ai_api
from app.api import exchange as exchange_api
from app.core.db import get_db
from app.devops import api as devops_api
from app.devops.store import store as devops_store
from app.main import app


def test_exchange_order_lookup_is_scoped_to_owner(monkeypatch):
    captured = {}

    async def fake_fetch_one(_db, sql, params):
        captured.update(sql=sql, params=params)
        return None

    monkeypatch.setattr(exchange_api, "fetch_one", fake_fetch_one)
    result = asyncio.run(exchange_api.get_order(object(), "order-123", "alice"))

    assert result is None
    assert "user_from = ?" in captured["sql"]
    assert captured["params"] == ["order-123", "alice"]


def test_demo_payment_settlement_uses_funding_wallet_and_refuses_overspend(monkeypatch):
    class FakeDb:
        def __init__(self):
            self.calls = []

        async def execute(self, statement, params):
            self.calls.append((str(statement), params))

    async def fake_ensure_balances(_db, _account):
        return None

    monkeypatch.setattr(exchange_api, "ensure_demo_balances", fake_ensure_balances)
    db = FakeDb()

    async def enough_balance(_db, _sql, _params):
        return {"available": 2}

    monkeypatch.setattr(exchange_api, "fetch_one", enough_balance)
    order = {"to_type": "BTC", "to_value": 1, "get_type": "CNY", "get_value": 60000}
    result = asyncio.run(exchange_api.settle_demo_payment(db, order, "alice"))

    assert result is None
    assert len(db.calls) == 4
    assert db.calls[0][1] == {"amount": 1.0, "account": "alice", "asset": "BTC"}
    assert db.calls[2][1] == {"amount": 60000.0, "account": "alice", "asset": "CNY"}

    async def insufficient_balance(_db, _sql, _params):
        return {"available": 0.5}

    monkeypatch.setattr(exchange_api, "fetch_one", insufficient_balance)
    db = FakeDb()
    result = asyncio.run(exchange_api.settle_demo_payment(db, order, "alice"))

    assert "余额不足" in result
    assert db.calls == []


def test_exchange_demo_market_account_and_otc_routes(monkeypatch):
    async def fake_db():
        yield object()

    async def fake_ticker(symbol, interval, db):
        return {
            "code": 200,
            "data": {"close": 100.0, "changePct": 1.25, "volume": 500.0},
        }

    async def fake_ensure_demo_balances(_db, _account):
        return None

    async def fake_fetch_all(_db, sql, params):
        assert params == ["alice"]
        if "GROUP BY asset" in sql:
            return [{
                "asset": "USDT",
                "available": 10000,
                "locked": 0,
                "fundingAvailable": 0,
            }]
        return []

    monkeypatch.setattr(exchange_api, "ticker", fake_ticker)
    monkeypatch.setattr(exchange_api, "ensure_demo_balances", fake_ensure_demo_balances)
    monkeypatch.setattr(exchange_api, "fetch_all", fake_fetch_all)
    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[exchange_api.exchange_auth] = lambda: ({"account": "alice"}, "token")
    try:
        client = TestClient(app)
        overview = client.get("/exchange/market/overview")
        orderbook = client.get("/exchange/account/orderbook", params={"symbol": "BTCUSDT"})
        assets = client.get("/exchange/account/assets")
        orders = client.get("/exchange/account/orders", params={"status": "open"})
        ledger = client.get("/exchange/account/ledger")
        history = client.get("/exchange/pay/history")
        merchants = client.get("/exchange/pay/merchants", params={"side": "buy"})
        next_orderbook = client.get("/exchange/account/orderbook", params={"symbol": "BTCUSDT"})
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(exchange_api.exchange_auth, None)

    assert orderbook.json()["code"] == 200
    assert orderbook.json()["data"]["source"] == "demo"
    assert len(orderbook.json()["data"]["asks"]) == 10
    assert len(orderbook.json()["data"]["bids"]) == 10
    btc_quote = next(item for item in overview.json()["data"] if item["symbol"] == "BTCUSDT")
    assert orderbook.json()["data"]["midPrice"] == btc_quote["price"]
    assert orderbook.json()["data"]["asks"][0]["price"] > btc_quote["price"]
    assert orderbook.json()["data"]["bids"][0]["price"] < btc_quote["price"]
    assert orderbook.json()["data"]["asks"] != next_orderbook.json()["data"]["asks"]
    assert assets.json()["data"][0]["asset"] == "USDT"
    assert assets.json()["data"][0]["price"] == 1
    assert orders.json()["code"] == 200
    assert orders.json()["data"][0]["source"] == "sample"
    assert ledger.json()["data"][0]["source"] == "sample"
    assert history.json()["data"][0]["source"] == "sample"
    assert merchants.json()["code"] == 200
    assert len(merchants.json()["data"]) == 8
    assert all(item["source"] == "demo" for item in merchants.json()["data"])


def test_quick_trade_rejects_unsupported_and_mispriced_pairs(monkeypatch):
    captured = []

    async def fake_db():
        yield object()

    async def fake_execute(_db, _sql, params):
        captured.append(params)

    monkeypatch.setattr(exchange_api, "execute", fake_execute)
    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[exchange_api.exchange_auth] = lambda: (
        {"account": "alice"},
        "token",
    )
    try:
        client = TestClient(app)
        unsupported = client.post(
            "/exchange/pay/createBuy",
            json={
                "pay_type": "buy",
                "to_type": "CNY",
                "to_value": 100,
                "get_type": "USDT",
                "get_value": 100,
            },
        )
        mispriced = client.post(
            "/exchange/pay/createBuy",
            json={
                "pay_type": "buy",
                "to_type": "CNY",
                "to_value": 100,
                "get_type": "BTC",
                "get_value": 1,
            },
        )
        valid = client.post(
            "/exchange/pay/createBuy",
            json={
                "pay_type": "buy",
                "to_type": "CNY",
                "to_value": 713,
                "get_type": "BTC",
                "get_value": 0.0008474,
            },
        )
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(exchange_api.exchange_auth, None)

    assert unsupported.json()["code"] == 7102
    assert mispriced.json()["code"] == 7103
    assert valid.json()["code"] == 200
    assert len(captured) == 1
    assert captured[0][2] == "buy"
    assert captured[0][3] == "CNY"
    assert captured[0][5] == "BTC"


def test_assistant_order_tool_is_scoped_to_authenticated_account(monkeypatch):
    captured = {}

    async def fake_fetch_one(_db, sql, params):
        captured.update(sql=sql, params=params)
        return None

    monkeypatch.setattr(ai_api, "fetch_one", fake_fetch_one)
    result = asyncio.run(
        ai_api.run_tool(object(), "get_order", {"id": "order-123"}, "alice")
    )

    assert result == {"ok": False, "error": "订单不存在"}
    assert "user_from = ?" in captured["sql"]
    assert captured["params"] == ["order-123", "alice"]


def test_assistant_session_history_is_scoped_to_authenticated_user():
    ai_api.sessions.clear()

    alice_history = ai_api.get_session_history("user-1", "shared-session")
    alice_history.append({"role": "user", "content": "alice private"})
    bob_history = ai_api.get_session_history("user-2", "shared-session")

    assert bob_history == []
    assert ai_api.get_session_history("user-1", "shared-session") == [
        {"role": "user", "content": "alice private"}
    ]
    ai_api.sessions.clear()


def test_assistant_chat_requires_aisystem_auth():
    async def fake_db():
        yield object()

    app.dependency_overrides[get_db] = fake_db
    try:
        response = TestClient(app).post("/assistant/chat", json={"message": "hello"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    assert response.json()["code"] == 7001


def test_devops_form_instance_uses_authenticated_creator_and_existing_template():
    user = {"id": "user-1", "account": "alice", "displayName": "Alice"}
    app.dependency_overrides[devops_api.require_auth] = lambda: (user, "token")
    template_key = next(iter(devops_store.form_templates))
    try:
        client = TestClient(app)
        response = client.post(
            "/devops/form-instances",
            json={
                "templateKey": template_key,
                "values": {"field": "value"},
                "createdBy": "forged user",
            },
        )
        missing_template = client.post(
            "/devops/form-instances",
            json={"templateKey": "missing-template", "values": {}},
        )
        invalid_values = client.post(
            "/devops/form-instances",
            json={"templateKey": template_key, "values": []},
        )
    finally:
        app.dependency_overrides.pop(devops_api.require_auth, None)
        devops_store.reset()

    assert response.json()["data"]["createdBy"] == "Alice"
    assert missing_template.json()["code"] == 7404
    assert invalid_values.json()["code"] == 7004


def test_file_upload_and_download_routes_require_bigdata_auth():
    async def fake_db():
        yield object()

    app.dependency_overrides[get_db] = fake_db
    try:
        client = TestClient(app)
        responses = [
            client.post("/fileMode/upload", files={"file": ("probe.txt", b"probe")}),
            client.post(
                "/fileMode/upload-chunk",
                data={"upload_id": "probe", "chunk_index": "0", "total_chunks": "1"},
                files={"chunk": ("chunk.bin", b"probe")},
            ),
            client.post("/fileMode/complete-upload", json={"upload_id": "test-upload"}),
            client.get("/fileMode/download/test-upload"),
            client.post("/fileMode/download/test-upload", data={"token": ""}),
            client.get("/uploadFile/test-upload"),
        ]
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert [response.json()["code"] for response in responses] == [7001] * 6


def test_upload_health_does_not_disclose_server_filesystem_path():
    response = TestClient(app).get("/fileMode/health")

    assert response.json()["status"] == "OK"
    assert "uploadDir" not in response.json()


def test_payment_websocket_rejects_missing_token():
    with pytest.raises(WebSocketDisconnect):
        with TestClient(app).websocket_connect("/pay") as websocket:
            websocket.send_json({"id": "order-123", "token": ""})
            websocket.receive_text()
