import pytest

from app.api.ai import retrieve, tokenize
from app.core.db import _statement


def test_sql_placeholders_are_named_for_sqlalchemy():
    statement, params = _statement("SELECT * FROM items WHERE id = ? AND status = ?", [17, "active"])
    assert statement == "SELECT * FROM items WHERE id = :p0 AND status = :p1"
    assert params == {"p0": 17, "p1": "active"}


def test_sql_placeholder_count_is_checked():
    with pytest.raises(ValueError):
        _statement("SELECT ?", [])


def test_tokenize_chinese_and_words():
    assert tokenize("支付状态") == ["支", "付", "状", "态"]
    assert tokenize("Order status") == ["order", "status"]


def test_knowledge_base_retrieval_returns_citations():
    results = retrieve("如何查询订单和行情")
    assert results
    assert results[0]["id"].startswith("exchange_faq.md#")
