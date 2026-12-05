import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api import ai as ai_api
from app.api import exchange as exchange_api
from app.core.db import get_db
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


def test_exchange_orderbook_and_empty_assets_routes(monkeypatch):
    async def fake_db():
        yield object()

    async def fake_ticker(symbol, interval, db):
        return {"code": 200, "data": {"close": 100.0}}

    monkeypatch.setattr(exchange_api, "ticker", fake_ticker)
    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[exchange_api.exchange_auth] = lambda: ({"account": "alice"}, "token")
    try:
        client = TestClient(app)
        orderbook = client.get("/exchange/account/orderbook", params={"symbol": "BTCUSDT"})
        assets = client.get("/exchange/account/assets")
        orders = client.get("/exchange/account/orders", params={"status": "open"})
        merchants = client.get("/exchange/pay/merchants", params={"side": "buy"})
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(exchange_api.exchange_auth, None)

    assert orderbook.json()["code"] == 200
    assert orderbook.json()["data"]["source"] == "demo"
    assert len(orderbook.json()["data"]["asks"]) == 10
    assert len(orderbook.json()["data"]["bids"]) == 10
    assert assets.json() == {"code": 200, "msg": "success", "data": []}
    assert orders.json() == {"code": 200, "msg": "success", "data": []}
    assert merchants.json() == {"code": 200, "msg": "success", "data": []}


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


def test_payment_websocket_rejects_missing_token():
    with pytest.raises(WebSocketDisconnect):
        with TestClient(app).websocket_connect("/pay") as websocket:
            websocket.send_json({"id": "order-123", "token": ""})
            websocket.receive_text()
