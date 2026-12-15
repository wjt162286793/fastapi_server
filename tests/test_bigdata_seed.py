import asyncio
from unittest.mock import AsyncMock
import json
import uuid

from app.api import bigdata


def test_default_asset_initialization_copies_templates_per_user(monkeypatch):
    statements = []

    async def execute(_db, sql, params=None):
        statements.append((sql, params))
        return 1

    monkeypatch.setattr(bigdata, "execute", execute)

    copied = asyncio.run(bigdata.initialize_user_default_assets(object(), "user-123"))

    assert set(copied) == {
        "ai_property_table",
        "physical_assets",
        "crypto_assets",
        "bigdata_assets",
    }
    assert len(statements) == 4
    for sql, params in statements:
        assert "INSERT IGNORE" in sql
        assert "SHA2(CONCAT(?, ':', id),256)" in sql
        assert "owner_id IN ('system','0','')" in sql
        assert params == ["user-123", "user-123"]


def test_per_user_demo_seeds_ignore_duplicate_ids(monkeypatch):
    seeded_ids = set()
    insert_attempts = []
    initialized_users = set()
    model_seed_attempts = []

    async def fetch_one(_db, _sql, _params=None):
        return {"total": 0}

    async def fetch_all(_db, _sql, _params=None):
        return []

    async def execute(_db, sql, params=None):
        if sql.lstrip().upper().startswith("INSERT"):
            assert sql.lstrip().upper().startswith("INSERT IGNORE")
            if "bigdata_model_seed_users" in sql:
                user_id = params[0]
                if user_id in initialized_users:
                    return 0
                initialized_users.add(user_id)
                return 1
            insert_attempts.append(params[0])
            seeded_ids.add(params[0])
            if any(table in sql for table in ("flow_chart_table", "org_chart_table", "bigdata_models")):
                model_seed_attempts.append(sql)
            return 1

    monkeypatch.setattr(bigdata, "fetch_one", fetch_one)
    monkeypatch.setattr(bigdata, "fetch_all", fetch_all)
    monkeypatch.setattr(bigdata, "execute", execute)

    async def seed_twice():
        await bigdata.seed_bigdata_user(object(), "test-user")
        await bigdata.seed_bigdata_user(object(), "test-user")

    asyncio.run(seed_twice())

    assert len(model_seed_attempts) == 3
    assert initialized_users == {"test-user"}
    assert len(insert_attempts) > len(seeded_ids)


def test_clear_models_is_scoped_to_authenticated_owner(monkeypatch):
    statements = []

    async def execute(_db, sql, params=None):
        statements.append((sql, params))
        return {"flow_chart_table": 4, "org_chart_table": 3, "bigdata_models": 2}[
            sql.split("DELETE FROM ")[1].split()[0]
        ]

    monkeypatch.setattr(bigdata, "execute", execute)

    db = AsyncMock(info={})
    result = asyncio.run(bigdata.modebuild_clear([{"id": "current-user"}], db))
    db.commit.assert_awaited_once()

    assert result["code"] == 200
    assert result["data"] == {"flow": 4, "org": 3, "other": 2, "total": 9}
    assert len(statements) == 3
    assert all("WHERE user_id = ?" in sql and params == ["current-user"] for sql, params in statements)


def test_model_list_includes_public_models_with_owner_and_favorite_flags(monkeypatch):
    async def fetch_all(_db, sql, _params=None):
        if "FROM flow_chart_table" in sql:
            return [
                {"id": "mine", "user_id": "current-user", "name": "我的流程"},
                {"id": "shared", "user_id": "another-user", "name": "共享流程"},
            ]
        if "bigdata_model_favorites" in sql:
            return [{"model_kind": "flow", "model_id": "shared"}]
        raise AssertionError(f"Unexpected query: {sql}")

    monkeypatch.setattr(bigdata, "fetch_all", fetch_all)

    result = asyncio.run(bigdata.modebuild_list("flow", [{"id": "current-user"}], object()))

    assert result["code"] == 200
    assert result["data"][0]["is_mine"] is True
    assert result["data"][0]["is_favorite"] is False
    assert result["data"][1]["is_mine"] is False
    assert result["data"][1]["is_favorite"] is True


def test_copy_graph_creates_uuid_cells_and_remaps_edge_endpoints():
    source = {
        "cells": [
            {
                "id": "old-node-a",
                "shape": "rect",
                "x": 10,
                "y": 20,
                "data": {"label": "A"},
                "children": ["old-node-b"],
            },
            {"id": "old-node-b", "shape": "rect", "x": 150, "y": 20, "data": {"label": "B"}},
            {
                "id": "old-edge",
                "shape": "edge",
                "source": {"cell": "old-node-a", "port": "right-old-node-a"},
                "target": {"cell": "old-node-b", "port": "left-old-node-b"},
                "parent": "old-node-a",
                "vertices": [{"x": 80, "y": 35}],
            },
        ],
    }
    target = {"cells": [{"id": "existing-target-cell"}], "metadata": {"keep": True}}

    cloned, copied_count = bigdata.copy_graph_with_fresh_ids(source, target)

    assert copied_count == 3
    assert cloned["metadata"] == {"keep": True}
    assert cloned["cells"][0]["id"] == "existing-target-cell"
    copied = cloned["cells"][1:]
    for cell in copied:
        uuid.UUID(cell["id"])
        assert cell["id"] not in {"old-node-a", "old-node-b", "old-edge"}
    remapped_nodes = {cell["data"]["label"]: cell["id"] for cell in copied if cell.get("data")}
    copied_edge = next(cell for cell in copied if cell["shape"] == "edge")
    assert copied_edge["source"]["cell"] == remapped_nodes["A"]
    assert copied_edge["target"]["cell"] == remapped_nodes["B"]
    assert copied_edge["source"]["port"] == f"right-{remapped_nodes['A']}"
    assert copied_edge["target"]["port"] == f"left-{remapped_nodes['B']}"
    assert copied_edge["parent"] == remapped_nodes["A"]
    assert copied[0]["children"] == [remapped_nodes["B"]]
    assert copied[0]["x"] == 50
    assert copied_edge["vertices"] == [{"x": 120, "y": 75}]


def test_copy_model_api_appends_graph_only_to_owned_target(monkeypatch):
    models = {
        ("flow", "source"): {
            "id": "source",
            "user_id": "another-user",
            "graph_json": json.dumps({"cells": [{"id": "source-node", "shape": "rect", "x": 10, "y": 20}]}),
        },
        ("mind", "target"): {
            "id": "target",
            "user_id": "current-user",
            "graph_json": json.dumps({"cells": [{"id": "existing-node", "shape": "ellipse", "x": 1, "y": 2}]}),
        },
    }
    statements = []

    async def read_body(_request):
        return {
            "source_kind": "flow",
            "source_id": "source",
            "target_kind": "mind",
            "target_id": "target",
        }

    async def fetch_model_record(_db, kind, model_id, owner_id=None):
        if (kind, model_id) == ("flow", "source"):
            assert owner_id is None
            return models.get((kind, model_id))
        if owner_id != "current-user":
            return None
        return models.get((kind, model_id))

    async def execute(_db, sql, params=None):
        statements.append((sql, params))
        return 1

    async def fetch_one(_db, sql, params=None):
        return {"id": params[0]} if sql.startswith("SELECT id FROM bigdata_models") else None

    monkeypatch.setattr(bigdata, "request_data", read_body)
    monkeypatch.setattr(bigdata, "fetch_model_record", fetch_model_record)
    monkeypatch.setattr(bigdata, "execute", execute)
    monkeypatch.setattr(bigdata, "fetch_one", fetch_one)

    result = asyncio.run(bigdata.modebuild_copy(object(), [{"id": "current-user"}], object()))

    assert result["code"] == 200
    assert result["data"]["copied_cells"] == 1
    sql, params = statements[0]
    assert "WHERE id = ? AND user_id = ? AND kind = ?" in sql
    assert params[2:] == ["target", "current-user", "mind", 0]
    assert "AND revision=?" in sql
    copied_graph = json.loads(params[0])
    assert len(copied_graph["cells"]) == 2
    assert copied_graph["cells"][0]["id"] == "existing-node"
    uuid.UUID(copied_graph["cells"][1]["id"])


def test_copy_model_api_rejects_non_owned_target(monkeypatch):
    reads = []
    writes = []

    async def read_body(_request):
        return {
            "source_kind": "flow",
            "source_id": "shared-source",
            "target_kind": "mind",
            "target_id": "someone-elses-target",
        }

    async def fetch_model_record(_db, kind, model_id, owner_id=None):
        reads.append((kind, model_id, owner_id))
        if (kind, model_id) == ("flow", "shared-source") and owner_id is None:
            return {"id": model_id, "graph_json": {"cells": []}}
        return None

    async def execute(_db, sql, params=None):
        writes.append((sql, params))
        return 1

    monkeypatch.setattr(bigdata, "request_data", read_body)
    monkeypatch.setattr(bigdata, "fetch_model_record", fetch_model_record)
    monkeypatch.setattr(bigdata, "execute", execute)

    result = asyncio.run(bigdata.modebuild_copy(object(), [{"id": "current-user"}], object()))

    assert result["code"] == 403
    assert reads == [
        ("flow", "shared-source", None),
        ("mind", "someone-elses-target", "current-user"),
    ]
    assert writes == []


def test_model_detail_allows_reading_another_users_model(monkeypatch):
    async def fetch_one(_db, _sql, _params=None):
        return {
            "id": "shared",
            "user_id": "another-user",
            "name": "共享模型",
            "graph_json": json.dumps({"cells": [{"id": "public-node"}]}),
        }

    monkeypatch.setattr(bigdata, "fetch_one", fetch_one)

    result = asyncio.run(bigdata.modebuild_detail("flow", "shared", [{"id": "current-user"}], object()))

    assert result["code"] == 200
    assert result["data"]["user_id"] == "another-user"
    assert result["data"]["graph_json"]["cells"][0]["id"] == "public-node"


def test_model_save_rejects_non_owner(monkeypatch):
    statements = []

    async def read_body(_request):
        return {"id": "other-model", "graph_json": {"cells": []}}

    async def execute(_db, sql, params=None):
        statements.append((sql, params))
        return 0

    async def fetch_one(_db, _sql, _params=None):
        return None

    monkeypatch.setattr(bigdata, "request_data", read_body)
    monkeypatch.setattr(bigdata, "execute", execute)
    monkeypatch.setattr(bigdata, "fetch_one", fetch_one)

    result = asyncio.run(bigdata.modebuild_save("flow", object(), [{"id": "current-user"}], object()))

    assert result["code"] == 403
    sql, params = statements[0]
    assert "WHERE id = ? AND user_id = ?" in sql
    assert params[-3:] == ["other-model", "current-user", 0]
