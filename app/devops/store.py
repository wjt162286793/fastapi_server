"""DevOps 演示数据的内存存储层。

以 seed.py 的静态数据为初始值，提供简单的增删改查。
进程重启后数据回到初始状态，适合作为前端联调的假数据后端。
"""

from __future__ import annotations

import uuid
from copy import deepcopy
from datetime import datetime
from typing import Any

from app.devops import seed


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


class Store:
    """按集合管理字典列表，元素以 id 唯一标识。"""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.departments: list[dict[str, Any]] = deepcopy(seed.DEPARTMENTS)
        self.members: list[dict[str, Any]] = deepcopy(seed.MEMBERS)
        self.systems: list[dict[str, Any]] = deepcopy(seed.SYSTEMS)
        self.applications: list[dict[str, Any]] = deepcopy(seed.APPLICATIONS)
        self.repositories: list[dict[str, Any]] = deepcopy(seed.REPOSITORIES)
        self.machines: list[dict[str, Any]] = deepcopy(seed.MACHINES)
        self.pipelines: list[dict[str, Any]] = deepcopy(seed.PIPELINES)
        self.pipeline_runs: dict[str, dict[str, Any]] = deepcopy(seed.PIPELINE_RUNS)
        self.iterations: list[dict[str, Any]] = deepcopy(seed.ITERATIONS)
        self.test_plans: list[dict[str, Any]] = deepcopy(seed.TEST_PLANS)
        self.test_cases: list[dict[str, Any]] = deepcopy(seed.TEST_CASES)
        self.orchestrations: list[dict[str, Any]] = deepcopy(seed.ORCHESTRATIONS)
        self.tasks: list[dict[str, Any]] = deepcopy(seed.TASKS)
        self.log_files: list[dict[str, Any]] = deepcopy(seed.LOG_FILES)
        self.rules_matrix: list[dict[str, Any]] = deepcopy(seed.RULES_MATRIX)
        self.permission_users: list[dict[str, Any]] = deepcopy(seed.PERMISSION_USERS)
        self.config_items: list[dict[str, Any]] = deepcopy(seed.CONFIG_ITEMS)
        self.form_templates: dict[str, dict[str, Any]] = deepcopy(seed.FORM_TEMPLATES)
        self.form_instances: list[dict[str, Any]] = deepcopy(seed.FORM_INSTANCES)
        self._seed_template_versions()

    def _seed_template_versions(self) -> None:
        """为演示用的已发布模板补齐历史版本快照，保证版本历史与回滚可用。"""
        for template in self.form_templates.values():
            versions = template.setdefault("versions", [])
            meta = template.get("meta", {})
            version = int(meta.get("version") or 0)
            if meta.get("status") == "published" and version > 0 and not versions:
                published_at = meta.get("updatedAt") or _now()
                template["versions"] = [
                    {
                        "version": index,
                        "meta": deepcopy(meta),
                        "schema": deepcopy(template.get("schema", [])),
                        "rules": deepcopy(template.get("rules", [])),
                        "publishedAt": published_at,
                    }
                    for index in range(1, version + 1)
                ]

    # ------------------------------------------------------------------ 通用
    @staticmethod
    def now() -> str:
        return _now()

    @staticmethod
    def new_id(prefix: str) -> str:
        return f"{prefix}-{uuid.uuid4().hex[:8]}"

    @staticmethod
    def find(items: list[dict[str, Any]], item_id: str) -> dict[str, Any] | None:
        return next((item for item in items if item.get("id") == item_id), None)

    @staticmethod
    def remove(items: list[dict[str, Any]], item_id: str) -> bool:
        for index, item in enumerate(items):
            if item.get("id") == item_id:
                items.pop(index)
                return True
        return False

    def create(self, items: list[dict[str, Any]], prefix: str, payload: dict[str, Any]) -> dict[str, Any]:
        record = {**deepcopy(payload), "id": payload.get("id") or self.new_id(prefix)}
        record.setdefault("createdAt", _now())
        record["updatedAt"] = _now()
        items.insert(0, record)
        return record

    @staticmethod
    def update(items: list[dict[str, Any]], item_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        record = Store.find(items, item_id)
        if record is None:
            return None
        for key, value in payload.items():
            if key in {"id", "createdAt"}:
                continue
            record[key] = value
        record["updatedAt"] = _now()
        return record

    def log_content(self, log_id: str) -> list[str]:
        return seed.LOG_CONTENT.get(log_id, ["(该日志文件的演示内容为空)"])


store = Store()
