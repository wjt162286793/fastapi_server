import asyncio
from types import SimpleNamespace

import pytest

from app.api import conversations as chat


def test_recent_pairs_only():
    items = [{"question": str(i), "answer": "answer"} for i in range(10, 0, -1)]
    messages = chat.context(items)
    assert [m["content"] for m in messages[::2]] == list("3456789") + ["10"]
    assert [m["role"] for m in messages] == ["user", "assistant"] * 8
    items[1]["answer"] = "a" * 12000
    assert len(chat.context(items)) == 2


def test_retrieval():
    docs = [{"title": t, "content": b} for t, b in [
        ("订单", "订单状态"), ("上传", "大文件分片上传"), ("流程", "登录失败")]]
    assert chat.rank("分片上传怎么办", docs) == [docs[1]]
    assert chat.rank("unknown", docs) == []
    docs[0]["content"] = "可以在订单支持页面申请上传"
    assert chat.rank("大文件分片上传", docs) == [docs[1]]


def test_workspace_isolation(monkeypatch):
    class DB:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    async def auth(*args):
        return {"id": "same-user"}, "token"

    monkeypatch.setattr(chat, "SessionLocal", DB)
    monkeypatch.setattr(chat, "authenticate", auth)
    response = SimpleNamespace(headers={})
    first = asyncio.run(chat.identity(response, "token", "a" * 64))
    second = asyncio.run(chat.identity(response, "token", "b" * 64))
    assert first != second and first[0] == second[0]
    with pytest.raises(chat.HTTPException):
        asyncio.run(chat.identity(response, "token", ""))


@pytest.mark.parametrize("fail", [False, True])
def test_stream_saves_only_completed_answers(monkeypatch, fail):
    from unittest.mock import AsyncMock, MagicMock
    monkeypatch.setattr(chat, "SessionLocal", MagicMock())
    monkeypatch.setattr(chat.settings, "ai_api_key", "test")
    saved = AsyncMock()
    monkeypatch.setattr(chat, "save", saved)

    async def fake(messages):
        assert messages[-1]["content"] == "hello"
        yield "one"
        if fail:
            raise ValueError()
        yield "two"

    async def read():
        request = SimpleNamespace(headers={"accept-language": "zh-CN"})
        res = await chat.chat(chat.Prompt(message="hello"), ("user", "space"), request)
        return [item async for item in res.body_iterator]

    monkeypatch.setattr(chat, "completion", fake)
    frames = asyncio.run(read())
    if fail:
        saved.assert_not_called()
        assert frames[-1].startswith("event: error")
    else:
        assert saved.await_args.args[3] == "onetwo"
        assert frames[-1].startswith("event: end")
