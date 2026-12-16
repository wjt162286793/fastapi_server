"""DevOps 平台 API 路由。

对应设计稿的 14 个模块 + 表单配置器。数据来自内存 store（seed.py 静态数据）。
所有接口统一返回 {code, msg, data} 结构，且都需要有效登录令牌。
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import PlainTextResponse

from app.core.auth import auth_dependency
from app.devops.store import store
from app.i18n import prefers_english, translate_message

router = APIRouter()
require_auth = auth_dependency()


def ok(data: Any = None, msg: str = "success") -> dict[str, Any]:
    return {"code": 200, "msg": msg, "data": data}


def fail(code: int, msg: str) -> dict[str, Any]:
    return {"code": code, "msg": msg}


def _match_keyword(record: dict[str, Any], keyword: str) -> bool:
    if not keyword:
        return True
    query = keyword.strip().lower()
    return any(query in str(value).lower() for value in record.values() if not isinstance(value, (list, dict)))


# ============================================================ 概览
@router.get("/overview", dependencies=[Depends(require_auth)])
async def overview():
    pipelines_running = sum(1 for item in store.pipelines if item.get("status") == "运行中")
    failed = sum(1 for item in store.pipelines if item.get("status") == "失败")
    pending_cards = sum(
        1
        for iteration in store.iterations
        for card in iteration.get("cards", [])
        if card.get("status") not in {"已完成", "发布上线"}
    )
    return ok(
        {
            "metrics": [
                {"label": "业务系统", "value": len(store.systems), "unit": "个", "caption": "已登记系统"},
                {"label": "应用服务", "value": len(store.applications), "unit": "个", "caption": "纳入交付管理"},
                {"label": "启用流水线", "value": len(store.pipelines), "unit": "条", "caption": f"{pipelines_running} 条运行中"},
                {"label": "待处理迭代卡片", "value": pending_cards, "unit": "项", "caption": f"{failed} 条流水线异常"},
            ],
            "systems": store.systems,
            "recentPipelines": sorted(store.pipelines, key=lambda item: item.get("updatedAt", ""), reverse=True)[:4],
            "machines": {
                "total": len(store.machines),
                "healthy": sum(1 for item in store.machines if item.get("status") == "运行中"),
            },
        }
    )


# ============================================================ 部门管理
@router.get("/departments/tree", dependencies=[Depends(require_auth)])
async def department_tree():
    nodes = {item["id"]: {**deepcopy(item), "children": []} for item in store.departments}
    roots: list[dict[str, Any]] = []
    for item in store.departments:
        node = nodes[item["id"]]
        parent = item.get("parentId")
        if parent and parent in nodes:
            nodes[parent]["children"].append(node)
        else:
            roots.append(node)
    return ok(roots)


@router.get("/departments/{department_id}/members", dependencies=[Depends(require_auth)])
async def department_members(department_id: str):
    members = [item for item in store.members if item.get("departmentId") == department_id]
    return ok(members)


# ============================================================ 系统管理
@router.get("/systems", dependencies=[Depends(require_auth)])
async def list_systems(
    scope: str = Query("all", pattern="^(all|mine|joined|favorite)$"),
    keyword: str = Query(""),
):
    items = list(store.systems)
    if scope == "mine":
        items = [item for item in items if item.get("createdBy") == "王建"]
    elif scope == "joined":
        items = [item for item in items if "王建" in item.get("members", [])]
    elif scope == "favorite":
        items = [item for item in items if item.get("favorite")]
    items = [item for item in items if _match_keyword(item, keyword)]
    return ok({"total": len(items), "items": items})


@router.post("/systems", dependencies=[Depends(require_auth)])
async def create_system(payload: dict[str, Any] = Body(...)):
    if not str(payload.get("name") or "").strip():
        return fail(7004, "系统名称不能为空")
    record = store.create(store.systems, "sys", {
        "name": payload.get("name"),
        "key": payload.get("key") or str(payload.get("name", "")).lower().replace(" ", "-"),
        "departmentId": payload.get("departmentId"),
        "department": payload.get("department") or "研发中心",
        "members": payload.get("members", []),
        "applicationIds": [],
        "applications": 0,
        "owner": payload.get("owner") or "王建",
        "status": payload.get("status") or "规划中",
        "description": payload.get("description", ""),
        "favorite": False,
        "createdBy": payload.get("owner") or "王建",
        "createdAt": "",
        "orchestration": {"mode": "串行", "description": "待补充编排策略"},
    })
    return ok(record, "系统创建成功")


@router.get("/systems/{system_id}", dependencies=[Depends(require_auth)])
async def get_system(system_id: str):
    record = store.find(store.systems, system_id)
    if not record:
        return fail(7404, "系统不存在")
    apps = [item for item in store.applications if item.get("systemId") == system_id]
    return ok({**record, "applicationList": apps})


@router.put("/systems/{system_id}", dependencies=[Depends(require_auth)])
async def update_system(system_id: str, payload: dict[str, Any] = Body(...)):
    record = store.update(store.systems, system_id, payload)
    return ok(record, "系统已更新") if record else fail(7404, "系统不存在")


@router.delete("/systems/{system_id}", dependencies=[Depends(require_auth)])
async def delete_system(system_id: str):
    return ok(None, "系统已删除") if store.remove(store.systems, system_id) else fail(7404, "系统不存在")


@router.put("/systems/{system_id}/orchestration", dependencies=[Depends(require_auth)])
async def update_system_orchestration(system_id: str, payload: dict[str, Any] = Body(...)):
    record = store.find(store.systems, system_id)
    if not record:
        return fail(7404, "系统不存在")
    record["orchestration"] = {"mode": payload.get("mode", "串行"), "description": payload.get("description", "")}
    return ok(record, "编排策略已保存")


# ============================================================ 应用管理
APPLICATION_TYPE_LABELS = {
    "python": "Python / FastAPI",
    "node": "Node / Vue",
    "java": "Java / Spring",
    "php": "PHP",
    "html": "HTML / 静态站点",
}


@router.get("/applications", dependencies=[Depends(require_auth)])
async def list_applications(keyword: str = Query(""), type: str = Query("")):
    items = list(store.applications)
    if type:
        items = [item for item in items if item.get("type") == type]
    items = [item for item in items if _match_keyword(item, keyword)]
    stats: dict[str, int] = {}
    for item in store.applications:
        stats[item["type"]] = stats.get(item["type"], 0) + 1
    return ok({"total": len(items), "items": items, "typeStats": stats})


@router.post("/applications", dependencies=[Depends(require_auth)])
async def create_application(payload: dict[str, Any] = Body(...)):
    if not str(payload.get("name") or "").strip():
        return fail(7004, "应用名称不能为空")
    app_type = payload.get("type") or "node"
    system_id = payload.get("systemId")
    system = next((item for item in store.systems if item["id"] == system_id), None)
    record = store.create(store.applications, "app", {
        "name": payload.get("name"),
        "systemId": system_id,
        "system": system["name"] if system else payload.get("system", "—"),
        "type": app_type,
        "typeLabel": APPLICATION_TYPE_LABELS.get(app_type, app_type),
        "repository": payload.get("repository", ""),
        "branch": payload.get("branch") or "main",
        "owner": payload.get("owner") or "王建",
        "members": payload.get("members", []),
        "status": "待配置",
        "description": payload.get("description", ""),
        "environments": [],
        "packages": [],
        "qualityGate": {"coverage": 0, "duplicated": 0, "blockers": 0, "passed": False},
        "formValues": payload.get("formValues", {}),
    })
    return ok(record, "应用创建成功")


@router.get("/applications/{application_id}", dependencies=[Depends(require_auth)])
async def get_application(application_id: str):
    record = store.find(store.applications, application_id)
    return ok(record) if record else fail(7404, "应用不存在")


@router.put("/applications/{application_id}", dependencies=[Depends(require_auth)])
async def update_application(application_id: str, payload: dict[str, Any] = Body(...)):
    record = store.update(store.applications, application_id, payload)
    return ok(record, "应用已更新") if record else fail(7404, "应用不存在")


@router.delete("/applications/{application_id}", dependencies=[Depends(require_auth)])
async def delete_application(application_id: str):
    return ok(None, "应用已删除") if store.remove(store.applications, application_id) else fail(7404, "应用不存在")


# ============================================================ 仓库管理
@router.get("/repositories", dependencies=[Depends(require_auth)])
async def list_repositories(keyword: str = Query("")):
    items = [item for item in store.repositories if _match_keyword(item, keyword)]
    return ok({"total": len(items), "items": items})


@router.get("/repositories/{repository_id}", dependencies=[Depends(require_auth)])
async def get_repository(repository_id: str):
    record = store.find(store.repositories, repository_id)
    return ok(record) if record else fail(7404, "仓库不存在")


# ============================================================ 机器管理
@router.get("/machines", dependencies=[Depends(require_auth)])
async def list_machines(keyword: str = Query("")):
    items = [item for item in store.machines if _match_keyword(item, keyword)]
    ports = [
        {"machine": machine["name"], "ip": machine["ip"], **port}
        for machine in store.machines
        for port in machine.get("ports", [])
    ]
    return ok({"total": len(items), "items": items, "ports": ports})


@router.post("/machines", dependencies=[Depends(require_auth)])
async def create_machine(payload: dict[str, Any] = Body(...)):
    if not str(payload.get("name") or "").strip():
        return fail(7004, "机器名称不能为空")
    record = store.create(store.machines, "mach", {
        "name": payload.get("name"),
        "ip": payload.get("ip", "待分配"),
        "os": payload.get("os", "Ubuntu 22.04"),
        "cpu": payload.get("cpu", "4 核"),
        "memory": payload.get("memory", "8 GB"),
        "disk": payload.get("disk", "200 GB SSD"),
        "room": payload.get("room", "华东-可用区 A"),
        "status": "申请中",
        "owner": payload.get("owner") or "郑爽",
        "tags": payload.get("tags", ["申请"]),
        "ports": [],
    })
    return ok(record, "机器申请已提交")


@router.post("/machines/{machine_id}/ports", dependencies=[Depends(require_auth)])
async def create_machine_port(machine_id: str, payload: dict[str, Any] = Body(...)):
    machine = store.find(store.machines, machine_id)
    if not machine:
        return fail(7404, "机器不存在")
    port = int(payload.get("port") or 0)
    if port <= 0 or port > 65535:
        return fail(7004, "端口号无效")
    machine.setdefault("ports", []).append({
        "port": port,
        "application": payload.get("application", "—"),
        "protocol": payload.get("protocol", "TCP"),
        "status": "已申请",
    })
    return ok(machine, "端口已新增")


# ============================================================ 流水线管理
@router.get("/pipelines", dependencies=[Depends(require_auth)])
async def list_pipelines(keyword: str = Query(""), application: str = Query("")):
    items = list(store.pipelines)
    if application:
        items = [item for item in items if item.get("application") == application]
    items = [item for item in items if _match_keyword(item, keyword)]
    return ok({"total": len(items), "items": items})


@router.post("/pipelines", dependencies=[Depends(require_auth)])
async def create_pipeline(payload: dict[str, Any] = Body(...)):
    if not str(payload.get("name") or "").strip():
        return fail(7004, "流水线名称不能为空")
    app_id = payload.get("applicationId")
    application = next((item for item in store.applications if item["id"] == app_id), None)
    record = store.create(store.pipelines, "pipe", {
        "name": payload.get("name"),
        "applicationId": app_id,
        "application": application["name"] if application else payload.get("application", "—"),
        "type": payload.get("type") or (application["type"] if application else "node"),
        "environment": payload.get("environment", "测试环境"),
        "branch": payload.get("branch", "main"),
        "status": "待运行",
        "params": payload.get("params", {}),
        "formValues": payload.get("formValues", {}),
        "lastRun": None,
    })
    return ok(record, "流水线创建成功")


@router.get("/pipelines/{pipeline_id}", dependencies=[Depends(require_auth)])
async def get_pipeline(pipeline_id: str):
    record = store.find(store.pipelines, pipeline_id)
    if not record:
        return fail(7404, "流水线不存在")
    runs = [run for run in store.pipeline_runs.values() if run.get("pipelineId") == pipeline_id]
    runs.sort(key=lambda item: item.get("startedAt", ""), reverse=True)
    return ok({**record, "runs": runs})


@router.put("/pipelines/{pipeline_id}", dependencies=[Depends(require_auth)])
async def update_pipeline(pipeline_id: str, payload: dict[str, Any] = Body(...)):
    record = store.update(store.pipelines, pipeline_id, payload)
    return ok(record, "流水线已更新") if record else fail(7404, "流水线不存在")


@router.delete("/pipelines/{pipeline_id}", dependencies=[Depends(require_auth)])
async def delete_pipeline(pipeline_id: str):
    return ok(None, "流水线已删除") if store.remove(store.pipelines, pipeline_id) else fail(7404, "流水线不存在")


@router.post("/pipelines/{pipeline_id}/run", dependencies=[Depends(require_auth)])
async def run_pipeline(pipeline_id: str):
    pipeline = store.find(store.pipelines, pipeline_id)
    if not pipeline:
        return fail(7404, "流水线不存在")
    run_id = store.new_id("run")
    stages = _build_stages(pipeline.get("type", "node"))
    run = {
        "id": run_id,
        "pipelineId": pipeline_id,
        "pipeline": pipeline["name"],
        "status": "成功",
        "trigger": "手动触发",
        "duration": "1 分 30 秒",
        "startedAt": store.now(),
        "finishedAt": "",
        "stages": stages,
    }
    store.pipeline_runs[run_id] = run
    pipeline["status"] = "运行中"
    pipeline["lastRun"] = {"id": run_id, "status": "成功", "duration": run["duration"], "startedAt": "刚刚"}
    return ok(run, "流水线已触发")


@router.get("/pipelines/runs/{run_id}", dependencies=[Depends(require_auth)])
async def get_pipeline_run(run_id: str):
    run = store.pipeline_runs.get(run_id)
    return ok(run) if run else fail(7404, "执行记录不存在")


def _build_stages(app_type: str) -> list[dict[str, Any]]:
    if app_type == "java":
        build = {"name": "Maven 构建", "status": "成功", "duration": "2 分 10 秒", "logs": ["mvn clean package -DskipTests", "BUILD SUCCESS"]}
    elif app_type == "python":
        build = {"name": "安装依赖", "status": "成功", "duration": "24 秒", "logs": ["pip install -r requirements.txt", "Successfully installed 32 packages"]}
    else:
        build = {"name": "构建", "status": "成功", "duration": "42 秒", "logs": ["npm run build", "✓ built in 41.6s"]}
    return [
        {"name": "拉取代码", "status": "成功", "duration": "4 秒", "logs": ["git clone ... ok"]},
        build,
        {"name": "部署", "status": "成功", "duration": "12 秒", "logs": ["rsync → target host", "service restart ok"]},
        {"name": "健康检查", "status": "成功", "duration": "6 秒", "logs": ["GET /health -> 200 OK"]},
    ]


# ============================================================ 迭代管理
@router.get("/iterations", dependencies=[Depends(require_auth)])
async def list_iterations():
    return ok({"total": len(store.iterations), "items": store.iterations})


@router.post("/iterations", dependencies=[Depends(require_auth)])
async def create_iteration(payload: dict[str, Any] = Body(...)):
    if not str(payload.get("name") or "").strip():
        return fail(7004, "迭代名称不能为空")
    record = store.create(store.iterations, "iter", {
        "name": payload.get("name"),
        "cycle": payload.get("cycle", ""),
        "department": payload.get("department", "研发中心"),
        "owner": payload.get("owner") or "王建",
        "startDate": payload.get("startDate", ""),
        "endDate": payload.get("endDate", ""),
        "status": "进行中",
        "cards": [],
    })
    return ok(record, "迭代创建成功")


@router.get("/iterations/{iteration_id}", dependencies=[Depends(require_auth)])
async def get_iteration(iteration_id: str):
    record = store.find(store.iterations, iteration_id)
    return ok(record) if record else fail(7404, "迭代不存在")


@router.post("/iterations/{iteration_id}/cards", dependencies=[Depends(require_auth)])
async def create_iteration_card(iteration_id: str, payload: dict[str, Any] = Body(...)):
    iteration = store.find(store.iterations, iteration_id)
    if not iteration:
        return fail(7404, "迭代不存在")
    if not str(payload.get("title") or "").strip():
        return fail(7004, "需求名称不能为空")
    prefix = str(payload.get("prefix") or "OPS").upper()
    seq = len(iteration.get("cards", [])) + 1
    card = {
        "id": store.new_id("card"),
        "title": payload.get("title"),
        "requirementId": payload.get("requirementId") or f"{prefix}-26-12-{seq:02d}",
        "priority": payload.get("priority", "中"),
        "status": payload.get("status", "待开发"),
        "creator": payload.get("creator") or "王建",
        "assignee": payload.get("assignee", ""),
        "startDate": payload.get("startDate", ""),
        "dueDate": payload.get("dueDate", ""),
        "description": payload.get("description", ""),
        "tags": payload.get("tags", []),
        "attachments": payload.get("attachments", []),
    }
    iteration.setdefault("cards", []).insert(0, card)
    return ok(card, "卡片创建成功")


@router.patch("/iterations/{iteration_id}/cards/{card_id}", dependencies=[Depends(require_auth)])
async def update_iteration_card(iteration_id: str, card_id: str, payload: dict[str, Any] = Body(...)):
    iteration = store.find(store.iterations, iteration_id)
    if not iteration:
        return fail(7404, "迭代不存在")
    card = next((item for item in iteration.get("cards", []) if item["id"] == card_id), None)
    if not card:
        return fail(7404, "卡片不存在")
    for key, value in payload.items():
        if key != "id":
            card[key] = value
    return ok(card, "卡片已更新")


# ============================================================ 测试管理
@router.get("/testing/plans", dependencies=[Depends(require_auth)])
async def list_test_plans():
    return ok({"total": len(store.test_plans), "items": store.test_plans})


@router.get("/testing/cases", dependencies=[Depends(require_auth)])
async def list_test_cases(planId: str = Query("")):
    items = [item for item in store.test_cases if not planId or item.get("planId") == planId]
    return ok({"total": len(items), "items": items})


@router.post("/testing/cases", dependencies=[Depends(require_auth)])
async def create_test_case(payload: dict[str, Any] = Body(...)):
    if not str(payload.get("title") or "").strip():
        return fail(7004, "用例标题不能为空")
    record = store.create(store.test_cases, "case", {
        "planId": payload.get("planId", ""),
        "title": payload.get("title"),
        "precondition": payload.get("precondition", ""),
        "steps": payload.get("steps", ""),
        "expected": payload.get("expected", ""),
        "priority": payload.get("priority", "中"),
        "executor": payload.get("executor", ""),
        "status": "待执行",
    })
    return ok(record, "用例创建成功")


@router.patch("/testing/cases/{case_id}", dependencies=[Depends(require_auth)])
async def update_test_case(case_id: str, payload: dict[str, Any] = Body(...)):
    record = store.update(store.test_cases, case_id, payload)
    return ok(record, "用例已更新") if record else fail(7404, "用例不存在")


# ============================================================ 编排管理
@router.get("/orchestrations", dependencies=[Depends(require_auth)])
async def list_orchestrations():
    return ok({"total": len(store.orchestrations), "items": store.orchestrations})


@router.get("/orchestrations/{orchestration_id}", dependencies=[Depends(require_auth)])
async def get_orchestration(orchestration_id: str):
    record = store.find(store.orchestrations, orchestration_id)
    return ok(record) if record else fail(7404, "编排不存在")


@router.post("/orchestrations/{orchestration_id}/run", dependencies=[Depends(require_auth)])
async def run_orchestration(orchestration_id: str):
    record = store.find(store.orchestrations, orchestration_id)
    if not record:
        return fail(7404, "编排不存在")
    record["status"] = "运行中"
    for node in record.get("nodes", []):
        node["status"] = "运行中"
    return ok(record, "编排已触发")


# ============================================================ 任务管理
@router.get("/tasks", dependencies=[Depends(require_auth)])
async def list_tasks():
    return ok({"total": len(store.tasks), "items": store.tasks})


@router.post("/tasks", dependencies=[Depends(require_auth)])
async def create_task(payload: dict[str, Any] = Body(...)):
    if not str(payload.get("name") or "").strip():
        return fail(7004, "任务名称不能为空")
    record = store.create(store.tasks, "task", {
        "name": payload.get("name"),
        "cron": payload.get("cron", "0 6 * * 6"),
        "cronText": payload.get("cronText", ""),
        "action": payload.get("action", "执行流水线"),
        "target": payload.get("target", ""),
        "status": "已启用",
        "owner": payload.get("owner") or "郑爽",
        "lastRunAt": "—",
        "nextRunAt": "—",
    })
    return ok(record, "任务创建成功")


@router.patch("/tasks/{task_id}", dependencies=[Depends(require_auth)])
async def update_task(task_id: str, payload: dict[str, Any] = Body(...)):
    record = store.update(store.tasks, task_id, payload)
    return ok(record, "任务已更新") if record else fail(7404, "任务不存在")


@router.delete("/tasks/{task_id}", dependencies=[Depends(require_auth)])
async def delete_task(task_id: str):
    return ok(None, "任务已删除") if store.remove(store.tasks, task_id) else fail(7404, "任务不存在")


# ============================================================ 日志管理
@router.get("/logs", dependencies=[Depends(require_auth)])
async def list_logs(
    source: str = Query(""),
    application: str = Query(""),
    environment: str = Query(""),
    level: str = Query(""),
    keyword: str = Query(""),
):
    items = list(store.log_files)
    if source:
        items = [item for item in items if item.get("source") == source]
    if application:
        items = [item for item in items if item.get("application") == application]
    if environment:
        items = [item for item in items if item.get("environment") == environment]
    if level:
        items = [item for item in items if item.get("level") == level]
    items = [item for item in items if _match_keyword(item, keyword)]
    return ok({"total": len(items), "items": items})


@router.get("/logs/{log_id}", dependencies=[Depends(require_auth)])
async def get_log(log_id: str):
    record = store.find(store.log_files, log_id)
    if not record:
        return fail(7404, "日志不存在")
    return ok({**record, "lines": store.log_content(log_id)})


@router.get("/logs/{log_id}/download", dependencies=[Depends(require_auth)])
async def download_log(log_id: str, request: Request):
    record = store.find(store.log_files, log_id)
    if not record:
        message = "日志不存在"
        if prefers_english(request.headers.get("accept-language")):
            message = translate_message(message)
        return PlainTextResponse(message, status_code=404)
    body = "\n".join(store.log_content(log_id))
    return PlainTextResponse(
        body,
        headers={"Content-Disposition": f'attachment; filename="{record["name"]}"'},
    )


# ============================================================ 权限管理
@router.get("/permissions/matrix", dependencies=[Depends(require_auth)])
async def permission_matrix():
    return ok({"roles": store.rules_matrix})


@router.get("/permissions/users", dependencies=[Depends(require_auth)])
async def permission_users():
    return ok({"total": len(store.permission_users), "items": store.permission_users})


@router.put("/permissions/users/{user_id}", dependencies=[Depends(require_auth)])
async def update_permission_user(user_id: str, payload: dict[str, Any] = Body(...)):
    record = store.update(store.permission_users, user_id, payload)
    return ok(record, "权限已更新") if record else fail(7404, "用户不存在")


# ============================================================ 配置管理
@router.get("/settings/configs", dependencies=[Depends(require_auth)])
async def list_configs(keyword: str = Query("")):
    items = [item for item in store.config_items if _match_keyword(item, keyword)]
    return ok({"total": len(items), "items": items})


@router.post("/settings/configs", dependencies=[Depends(require_auth)])
async def create_config(payload: dict[str, Any] = Body(...)):
    if not str(payload.get("name") or "").strip():
        return fail(7004, "配置名称不能为空")
    record = store.create(store.config_items, "cfg", {
        "name": payload.get("name"),
        "scope": payload.get("scope", "全局"),
        "templateKey": payload.get("templateKey", ""),
        "version": 1,
        "status": "草稿",
        "owner": payload.get("owner") or "王建",
    })
    return ok(record, "配置创建成功")


@router.put("/settings/configs/{config_id}", dependencies=[Depends(require_auth)])
async def update_config(config_id: str, payload: dict[str, Any] = Body(...)):
    record = store.update(store.config_items, config_id, payload)
    return ok(record, "配置已更新") if record else fail(7404, "配置不存在")


@router.delete("/settings/configs/{config_id}", dependencies=[Depends(require_auth)])
async def delete_config(config_id: str):
    return ok(None, "配置已删除") if store.remove(store.config_items, config_id) else fail(7404, "配置不存在")


# ============================================================ 表单模板（配置器）
@router.get("/form-templates", dependencies=[Depends(require_auth)])
async def list_form_templates(scope: str = Query("")):
    items = []
    for template in store.form_templates.values():
        if scope and template["meta"].get("scope") != scope:
            continue
        items.append(template["meta"])
    return ok({"total": len(items), "items": items})


@router.get("/form-templates/{key}", dependencies=[Depends(require_auth)])
async def get_form_template(key: str, version: int = Query(0)):
    template = store.form_templates.get(key)
    if not template:
        return fail(7404, "模板不存在")
    result = deepcopy(template)
    if version:
        snapshot = next((item for item in template.get("versions", []) if item["version"] == version), None)
        if not snapshot:
            return fail(7404, "版本不存在")
        result["schema"] = snapshot["schema"]
        result["rules"] = snapshot["rules"]
        result["meta"] = {**snapshot.get("meta", template["meta"]), "version": version, "status": "published"}
    return ok(result)


@router.put("/form-templates/{key}/draft", dependencies=[Depends(require_auth)])
async def save_form_template_draft(key: str, payload: dict[str, Any] = Body(...)):
    template = store.form_templates.setdefault(key, {
        "meta": {"key": key, "name": payload.get("name", key), "scope": payload.get("scope", "application"), "type": payload.get("type", ""), "version": 0, "status": "draft", "layout": {"columns": 2, "labelWidth": 110}},
        "schema": [],
        "rules": [],
        "versions": [],
    })
    revision = template["meta"].get("revision", 0)
    if payload.get("revision", revision) != revision:
        return fail(7409, "模板已被更新，请重新加载后再保存")
    if any(not isinstance(payload.get(k, []), list) for k in ("schema", "rules")):
        return fail(7004, "字段和规则必须为数组")
    if "schema" in payload:
        template["schema"] = payload["schema"]
    if "rules" in payload:
        template["rules"] = payload["rules"]
    meta = payload.get("meta")
    if isinstance(meta, dict):
        template["meta"].update({k: v for k, v in meta.items() if k in {"name", "type", "scope", "layout"}})
    template["meta"]["revision"] = revision + 1
    template["meta"]["status"] = "draft"
    return ok(template, "草稿已保存")


@router.post("/form-templates/{key}/publish", dependencies=[Depends(require_auth)])
async def publish_form_template(key: str, revision: int | None = None):
    template = store.form_templates.get(key)
    if not template:
        return fail(7404, "模板不存在")
    if revision is not None and revision != template["meta"].get("revision", 0):
        return fail(7409, "模板已被修改，发布已停止")
    if template["meta"]["status"] != "draft":
        return fail(7409, "没有可发布的草稿")
    versions = template.setdefault("versions", [])
    highest = max([int(template["meta"].get("version") or 0)] + [int(item["version"]) for item in versions])
    next_version = highest + 1
    versions.append({
        "version": next_version,
        "meta": deepcopy(template["meta"]),
        "schema": deepcopy(template["schema"]),
        "rules": deepcopy(template["rules"]),
        "publishedAt": store.now(),
    })
    template["meta"]["revision"] = template["meta"].get("revision", 0) + 1
    template["meta"]["version"] = next_version
    template["meta"]["status"] = "published"
    return ok(template["meta"], "模板已发布")


@router.post("/form-templates/{key}/rollback", dependencies=[Depends(require_auth)])
async def rollback_form_template(key: str, payload: dict[str, Any] = Body(...)):
    template = store.form_templates.get(key)
    if not template:
        return fail(7404, "模板不存在")
    target = int(payload.get("version") or 0)
    snapshot = next((item for item in template.get("versions", []) if item["version"] == target), None)
    if not snapshot:
        return fail(7404, "版本不存在")
    template["schema"] = deepcopy(snapshot["schema"])
    template["rules"] = deepcopy(snapshot["rules"])
    revision = template["meta"].get("revision", 0)
    template["meta"].update(deepcopy(snapshot.get("meta", {})))
    template["meta"]["revision"] = revision + 1
    template["meta"]["version"] = target
    template["meta"]["status"] = "published"
    return ok(template["meta"], f"已回滚到 v{target}")


@router.get("/form-templates/{key}/versions", dependencies=[Depends(require_auth)])
async def form_template_versions(key: str):
    template = store.form_templates.get(key)
    if not template:
        return fail(7404, "模板不存在")
    return ok([{"version": item["version"], "publishedAt": item["publishedAt"]} for item in template.get("versions", [])])


@router.post("/form-instances", dependencies=[Depends(require_auth)])
async def create_form_instance(payload: dict[str, Any] = Body(...), auth=Depends(require_auth)):
    key = str(payload.get("templateKey") or "")
    template = store.form_templates.get(key)
    if not template:
        return fail(7404, "模板不存在")
    if template["meta"]["status"] != "published" or not template["meta"].get("version"):
        return fail(7409, "请先发布模板，再提交正式实例")
    if payload.get("version", template["meta"]["version"]) != template["meta"]["version"]:
        return fail(7409, "模板版本已变化，请重新加载")
    values = payload.get("values")
    if not isinstance(values, dict):
        return fail(7004, "表单数据必须为对象")
    record = store.create(store.form_instances, "inst", {
        "templateKey": key,
        "version": template["meta"].get("version", 0),
        "values": values,
        "createdBy": auth[0].get("displayName") or auth[0].get("account"),
    })
    return ok(record, "表单已提交")


@router.get("/form-instances", dependencies=[Depends(require_auth)])
async def list_form_instances(templateKey: str = Query("")):
    items = [item for item in store.form_instances if not templateKey or item.get("templateKey") == templateKey]
    return ok({"total": len(items), "items": items})
