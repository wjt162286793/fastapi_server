"""Regression tests for file integrity, session semantics, templates and chart windows."""
import asyncio
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import UploadFile

from app.api import bigdata, exchange, files
from app.devops import api as devops
from app.devops.store import Store


AUTH = ({"id": "review", "account": "review"}, "test")


@pytest.fixture
def upload(monkeypatch, tmp_path):
    monkeypatch.setattr(files.settings, "upload_dir", tmp_path)
    monkeypatch.setattr(files, "execute", AsyncMock(return_value=1))

    async def lookup(db, sql, args=()):
        return {"owner_id": "review"} if "bigdata_upload_owners" in sql else None

    monkeypatch.setattr(files, "fetch_one", lookup)
    monkeypatch.setattr(files, "request_data", AsyncMock(return_value={
        "upload_id": "sample", "filename": "sample.txt", "total_size": 6
    }))

    async def run(parts):
        for index, content in parts:
            result = await files.upload_chunk(
                "sample", index, 2, "sample.txt", UploadFile(file=BytesIO(content)), AUTH, None
            )
            if not isinstance(result, dict) or result.get("code") != 200:
                return result
        return await files.complete_upload(None, AUTH, None)

    return run


def test_same_chunk_retry_preserves_content(upload, tmp_path):
    result = asyncio.run(upload([(0, b"abc"), (0, b"abc"), (1, b"def")]))
    assert result["code"] == 200
    assert (tmp_path / "sample").read_bytes() == b"abcdef"


def test_incomplete_upload_cannot_be_finalized(upload, tmp_path):
    result = asyncio.run(upload([(0, b"abc")]))
    assert not (tmp_path / "sample").exists(), "缺片时不能生成正式文件"
    assert result.get("code") != 200 if isinstance(result, dict) else result.status_code >= 400


def test_missing_model_is_not_an_auth_failure(monkeypatch):
    monkeypatch.setattr(bigdata, "fetch_one", AsyncMock(return_value=None))
    result = asyncio.run(bigdata.modebuild_detail("flow", "deleted", AUTH, None))
    assert result["code"] not in (200, 7001, 7002), "失效的资源引用不能触发退出登录"


def test_unpublished_template_has_no_formal_instance(monkeypatch):
    store = Store()
    monkeypatch.setattr(devops, "store", store)
    initial = len(store.form_instances)
    asyncio.run(devops.save_form_template_draft("review-draft", {"schema": []}))
    result = asyncio.run(devops.create_form_instance({
        "templateKey": "review-draft", "values": {"name": "sample"}
    }, AUTH))
    assert len(store.form_instances) == initial, "预览草稿不能产生正式实例"
    assert result["code"] != 200


def test_kline_advances_when_previous_window_is_full(monkeypatch):
    monkeypatch.setattr(exchange, "ensure_market_schema", AsyncMock())
    monkeypatch.setattr(exchange, "time", SimpleNamespace(time=lambda: 90000))
    monkeypatch.setattr(exchange, "fetch_one", AsyncMock(return_value={
        "cnt": 96, "ts": 89100, "close": 100.0
    }))
    db = SimpleNamespace(execute=AsyncMock(), commit=AsyncMock())
    asyncio.run(exchange.ensure_klines(db, "BTCUSDT", "15m", 96))
    assert db.execute.await_count > 0, "已有 96 根但已跨到下一周期，应补最新一根"


def test_atomic_write_rolls_back_on_second_write():
    from app.core.db import atomic_write, execute

    db = AsyncMock(info={})
    db.execute.side_effect = [SimpleNamespace(rowcount=1), RuntimeError("write failed")]

    async def run():
        async with atomic_write(db):
            await execute(db, "UPDATE first_table SET value=?", [1])
            await execute(db, "UPDATE second_table SET value=?", [2])

    with pytest.raises(RuntimeError):
        asyncio.run(run())
    db.commit.assert_not_awaited()
    db.rollback.assert_awaited_once()
    assert not db.info


def test_stale_form_publication_is_rejected(monkeypatch):
    monkeypatch.setattr(devops, "store", Store())
    key = "review-template"
    asyncio.run(devops.save_form_template_draft(key, {"revision": 0, "schema": []}))
    asyncio.run(devops.save_form_template_draft(key, {"revision": 1, "schema": []}))
    assert asyncio.run(devops.publish_form_template(key, 1))["code"] == 7409
    assert asyncio.run(devops.publish_form_template(key, 2))["code"] == 200


def test_conflicting_retry_keeps_first_chunk(upload, tmp_path):
    response = asyncio.run(upload([(0, b"abc"), (0, b"xyz")]))
    assert response.status_code == 409
    assert (tmp_path / "sample.chunks" / "0.part").read_bytes() == b"abc"
