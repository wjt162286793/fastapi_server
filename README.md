# Integration Server (FastAPI)

这是一个独立的 Python 后端项目，用于替代 `integration_server` 中的 Express 服务。Express 原项目保持不变。本项目保留原 HTTP 路径、主要 JSON 响应结构、MySQL 表结构、静态资源、AI SSE、文件上传以及支付状态 WebSocket。

## 环境

- Python 3.11 或更新版本
- MySQL 5.7+

## 安装与启动

在本目录执行：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

修改 `.env` 中的 `DATABASE_URL`、`AUTH_TOKEN_SECRET`，按需配置 AI 服务，然后启动：

```powershell
python -m app
```

启动时会读取 `.env` 的 `HOST` 和 `PORT`，默认端口与 Express 项目一致，为 `8051`。开发模式可运行 `python -m uvicorn app.main:app --host 0.0.0.0 --port 8051 --reload`。API 文档地址为 `http://127.0.0.1:8051/docs`。

## 数据库

`wjt_sql_v1.sql` 是原项目的完整 MySQL dump，含有 `DROP TABLE`，导入前请确认目标数据库及数据备份。也可以按原项目流程初始化现有数据库。`init_exchange.sql` 只用于初始化交易模块的演示表。

连接字符串格式：

```text
mysql+aiomysql://用户名:密码@主机:3306/intergration?charset=utf8mb4
```

本项目不在源码中保存原 Express 项目的数据库密码。认证服务在数据库不可用或用户表未初始化时沿用原项目的内置演示用户回退逻辑。

## 接口迁移

- `GET /`、`/portal`、`/test/*`：健康/示例路由
- `/auth/*`、`/portal/*`、`/devops/*`：登录与用户信息
- `/exchange/*`：认证、订单、行情、K 线
- `/bigdata/*`：图表、资产、字典、工作台、流程/组织图、文件记录
- `/fileMode/*`：文件上传与健康检查
- `POST /aisys/`：受统一认证保护的 SSE 大模型响应
- `POST /assistant/chat`：本地 Markdown 检索、会话记忆和可选模型工具调用
- `WS /pay`：支付订单状态轮询
- `/html/*`、`/json/*`、`/stylesheets/*`：原有静态文件

统一认证接口仍返回原有的 `code`、`msg`、`data` 结构，受保护接口使用 `Authorization: Bearer <token>`。`/devops` 保留原演示 token 逻辑。

## 配置

配置项见 `.env.example`。部署环境应使用随机 `AUTH_TOKEN_SECRET`、正确的 MySQL 凭据和明确的 `CORS_ORIGINS`；AI 接口通过 `AI_BASE_URL`、`AI_API_KEY`、`AI_MODEL` 配置。上传内容保存在 `public/uploadFile`，该目录已加入忽略列表。

## 测试

```powershell
python -m pytest -q
```

测试无需连接 MySQL；需要验证业务数据接口时，请先配置并启动 MySQL。
