<div align="center">

<img src="docs/images/cover.png" width="100%" alt="Integration Platform - FastAPI asynchronous backend / 集成平台 - FastAPI 异步后端">

# Integration Platform - FastAPI Backend
> 集成平台 - FastAPI 后端

**An asynchronous API for sign-in, chunked uploads, streaming conversations, and simulated order status.**
> **用一套异步 API 处理登录、分片上传、流式对话和模拟订单状态。**

[![GitHub Stars](https://img.shields.io/github/stars/wjt162286793/fastapi_server?style=flat&logo=github)](https://github.com/wjt162286793/fastapi_server/stargazers)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776ab)
![FastAPI](https://img.shields.io/badge/FastAPI-Async-009688)
![MySQL](https://img.shields.io/badge/MySQL-8.4-4479a1)
![Redis](https://img.shields.io/badge/Redis-7.4-d54331)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ed)

[Chinese README](README.md) · [Live Demo / 在线体验](https://app.wangjingtao.fun/) · [Quick Start / 快速启动](#quick-start) · [Frontend Repository / 前端仓库](https://github.com/wjt162286793/integration_project/blob/main/README.en.md) · [Configuration and Operations / 配置与运维](docs/operations.en.md) · [Report an Issue / 反馈问题](https://github.com/wjt162286793/fastapi_server/issues)

</div>

## Live Demo
> 在线体验

| Entry point / 体验入口 | Shared demo account / 共享测试账号 | Password / 测试密码 |
| --- | --- | --- |
| [Open Integration Platform / 打开集成平台](https://app.wangjingtao.fun/) | `admin` | `admin123` |

> For technical demonstration only. Multiple visitors share the same identity, so their actions may affect one another. Do not upload personal files, submit secrets, or enter real trading information. Register first in a self-hosted environment; online account credentials are not distributed with the source code.
> 仅供技术演示。多人共用同一身份，操作可能互相影响。请勿上传个人文件、提交密钥或填写真实交易信息。自建环境需先注册，线上账号不随代码分发。

Use the [Data Workspace](https://data.wangjingtao.fun/) to observe chunk requests with a non-sensitive small file, or view market data in the [simulated exchange](https://trade.wangjingtao.fun/). The demo site displays the applications; open the interactive API documentation locally.
> 可在[数据工作台](https://data.wangjingtao.fun/)使用无敏感信息的小文件观察分片请求，或在[模拟交易所](https://trade.wangjingtao.fun/)查看行情。演示站只展示应用；交互式 API 文档请在本地打开。

## AI Workspace
> AI 工作台

[Open the live workspace / 在线体验](https://ai.wangjingtao.fun/) · [API and Configuration / 接口与配置](docs/chat.en.md) · [Platform Knowledge Guide / 平台知识库指南](docs/platform-knowledge.en.md) · [Exchange FAQ Knowledge Base / 交易所 FAQ 知识库](docs/exchange-faq-knowledge.en.md) · [Streaming Chat Source / 流式对话源码](app/api/conversations.py) · [Tests / 测试](tests/test_conversations.py)

The workspace streams results through `/aisys` and supports multi-turn conversations, expandable citations, and history management. Without a model key, you can try source retrieval from the project knowledge base.
> 工作台通过 `/aisys` 流式返回结果，支持多轮对话、展开来源和历史记录管理。未配置模型密钥时，可以体验项目知识库原文检索。

- **Persistence:** [Migration v3](app/migrate.py) creates tables for conversations, messages, and knowledge excerpts. The service queries by user and browser workspace and uses revision checks for concurrent updates. It sends `end` only after a successful save.<br>**持久化：**[迁移 v3](app/migrate.py) 创建会话、问答和知识片段三张表。服务端按用户和浏览器工作区查询，并通过 revision 检查并发更新。只有成功保存后才发送 `end`。
- **Context:** Loads up to the latest 8 complete turns and 12,000 historical characters. Lists and history are paginated; deleting a conversation also deletes its messages.<br>**上下文：**最多加载最近 8 轮完整问答和 12000 个历史字符。列表和历史记录均分页读取；删除会话会级联删除问答。
- **Retrieval:** Matches Chinese bigrams and English words, weights titles and term frequency, filters low-scoring excerpts, and returns up to 3 results. This implementation targets a small public corpus and does not require a vector database.<br>**检索：**匹配中文双字组和英文单词，按标题和词频加权，过滤低分片段，最多返回 3 条。该实现面向小型公开资料集，不依赖向量数据库。
- **API boundary:** The legacy tool assistant at `/assistant/chat` is independent and still keeps its history in process memory. Configure workspace keys only on the backend.<br>**接口边界：**旧版工具助手 `/assistant/chat` 独立运行，仍使用进程内历史。工作台密钥只在后端配置。

## Follow a Request Through the System
> 从一次请求理解项目

```mermaid
flowchart LR
    A["Vue 3 host and four sub-applications / Vue 3 宿主和四个子应用"] --> B["Nginx / Vite proxy / Nginx / Vite 代理"]
    B --> C["FastAPI"]
    C --> D["MySQL · business records / MySQL · 业务记录"]
    C --> E["Redis · replay checks and token revocation / Redis · 重放校验和令牌撤销"]
    C --> F["Disk · chunks and completed files / 磁盘 · 分片和成品文件"]
    C --> G["Optional model service · SSE / 可选模型服务 · SSE"]
```

| Scenario / 场景 | Request path / 请求路径 | Source and design / 源码与设计 |
| --- | --- | --- |
| Sign-in and sign-out<br>登录与退出 | `GET /auth/public-key` → `POST /auth/login` → `GET /auth/userInfo` | [Credential validation / 凭据校验](app/core/credentials.py) validates JWE, request time, and request ID. [Authentication / 认证模块](app/core/auth.py) handles password hashing and Bearer sessions.<br>校验 JWE、请求时间和请求编号；认证模块负责密码哈希和 Bearer 会话。 |
| Large-file upload<br>大文件上传 | `POST /fileMode/upload-chunk` → `POST /fileMode/complete-upload` | [File routes / 文件路由](app/api/files.py) validate ownership, chunk index, and total size, then deduplicate completed files by content.<br>检查归属、分片编号和总大小，完成后按内容去重。 |
| Data workspace<br>数据工作台 | `POST /bigdata/assets/import` | [Data endpoints / 数据接口](app/api/bigdata.py) handle asset imports, charts, workbench data, and model versions.<br>处理资产导入、图表、工作台和模型版本。 |
| Simulated trading<br>模拟交易 | `/exchange/*` · `WS /pay` | [Exchange endpoints / 交易接口](app/api/exchange.py) and the [WebSocket entry point / WebSocket 入口](app/main.py) provide market data and simulated order status.<br>提供行情和模拟订单状态。 |
| AI conversations<br>AI 对话 | `POST /aisys/` · `POST /assistant/chat` | [MySQL conversation memory and lightweight RAG / MySQL 对话记忆与轻量 RAG](docs/chat.en.md), with DeepSeek streaming, source citations, and keyless excerpt mode.<br>支持 DeepSeek 流式输出、资料溯源和无密钥摘录模式。 |
| DevOps prototype<br>运维原型 | `/devops/*` | [Demo endpoints / 演示接口](app/devops/) use in-process data that resets after restart; they do not connect to real build systems or deployment hosts.<br>使用进程内数据，服务重启后复位，不连接真实构建系统或部署主机。 |

## Quick Start
> 快速启动

### Option 1 - Run the Frontend and Backend Together
> 方式一：同时运行前后端

You need Windows PowerShell, Git, and Docker Desktop in Linux-container mode. Keep both repositories under the same parent directory.
> 需要 Windows PowerShell、Git 和 Linux 容器模式的 Docker Desktop。两个仓库需保持同级目录结构。

```powershell
git clone https://github.com/wjt162286793/integration_project.git
git clone https://github.com/wjt162286793/fastapi_server.git
cd integration_project
.\start-docker.ps1
```

Open the [console](http://localhost:9100/) and register a local account. Browse the [Swagger UI](http://127.0.0.1:8151/docs) or download the [OpenAPI definition](http://127.0.0.1:8151/openapi.json). Compose initializes an isolated database, Redis instance, and upload volume.
> 打开[控制台](http://localhost:9100/)并注册本地账号。查看 [Swagger UI](http://127.0.0.1:8151/docs)，或下载 [OpenAPI 定义](http://127.0.0.1:8151/openapi.json)。Compose 会自动初始化独立数据库、Redis 和上传卷。

### Option 2 - Run Only the Python Service
> 方式二：只运行 Python 服务

Install Python 3.11 or later and MySQL, then create an empty `utf8mb4` database. Run these commands from the backend repository root:
> 准备 Python 3.11+ 和 MySQL，并创建一个空的 `utf8mb4` 数据库。在后端仓库根目录执行以下命令：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Edit `.env` and set `DATABASE_URL`. Generate separate random values for `AUTH_TOKEN_SECRET` and `JWT_SECRET_KEY`. You can run the following command locally twice:
> 编辑 `.env` 并设置 `DATABASE_URL`。为 `AUTH_TOKEN_SECRET` 和 `JWT_SECRET_KEY` 分别生成独立随机值。可在本机运行以下命令两次：

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

If `REDIS_URL` is set, confirm that Redis is available before startup. For a local single-process run without Redis, leave it empty; shared login private-key handling requires Redis.
> 如果设置了 `REDIS_URL`，启动前确认 Redis 可用。本地单进程且不使用 Redis 时可留空；共享登录私钥需要 Redis。

```powershell
python -m app.migrate
python -m app
```

The default port is `8051`. Back up an existing database first. Migrations record their versions, so there is no need to import legacy SQL. See the [configuration and operations guide](docs/operations.en.md).
> 默认端口为 `8051`。已有数据库请先备份。迁移会记录版本，无需导入历史 SQL。详见[配置与运维手册](docs/operations.en.md)。

### Two Quick Checks
> 两个快速检查

Open another PowerShell window. Use port `8151` with Docker or change it to `8051` when running Python directly.
> 另开一个 PowerShell 窗口。Docker 环境使用 `8151` 端口，直接运行 Python 时改为 `8051`。

```powershell
$base = 'http://127.0.0.1:8151'
(Invoke-RestMethod "$base/auth/public-key").spki.Length
Invoke-RestMethod "$base/fileMode/health"
```

The first command should print a public-key length greater than zero. The second should return `status` and `maxSize` in bytes. These checks verify only the endpoint and configuration. To verify database writes, register in the local frontend and upload a test file.
> 第一条命令应打印大于零的公钥长度，第二条应返回 `status` 和以字节计的 `maxSize`。这两项只检查入口和配置。要验证数据库写入，请在本地前端注册并上传测试文件。

## Integration Details to Keep in Mind
> 联调时容易忽略的细节

1. **Sign-in.** The browser uses the [frontend credential module](https://github.com/wjt162286793/integration_project/blob/main/shared/credentials.ts) to package credentials. Subsequent requests include `Authorization: Bearer <token>`. For HTTP 200 responses, also check the business `code`: `7001` and `7002` indicate authentication errors; regenerate the request for `7010`.<br>**登录。**浏览器使用[前端加密模块](https://github.com/wjt162286793/integration_project/blob/main/shared/credentials.ts)封装凭据。后续请求携带 `Authorization: Bearer <token>`。HTTP 200 仍需检查业务 `code`：`7001` 和 `7002` 表示认证异常，`7010` 时应重新生成请求。
2. **Uploads.** The client sends `upload_id`, `chunk_index`, `total_chunks`, `filename`, and `chunk` in multipart form data. Indices start at 0. The current frontend uses 2 MiB chunks. Retries must use the same ID and bytes. Completion submits JSON containing `upload_id` and `total_size`. Allow extra space for multipart overhead in the proxy.<br>**上传。**客户端通过 `multipart/form-data` 逐片发送 `upload_id`、`chunk_index`、`total_chunks`、`filename` 和 `chunk`，索引从 0 开始。当前前端每片 2 MiB。重试需沿用原编号和字节；完成时提交包含 `upload_id` 和 `total_size` 的 JSON。代理需为表单开销预留空间。
3. **Reverse proxy.** The gateway handles frontend prefixes such as `/mainapi`. Use the paths listed above when calling FastAPI directly. Disable proxy buffering for SSE and preserve protocol upgrade headers for WebSockets.<br>**反向代理。**前端的 `/mainapi` 等前缀由网关处理。直接请求 FastAPI 时使用上表路径。SSE 需关闭代理缓冲，WebSocket 需保留协议升级头。
4. **Demo boundaries.** DevOps checks only the sign-in state; its permission page does not protect production resources. Writes to the database and file volume persist. Isolate data and limit writes and model usage in public demos. Keep `AUTH_DEMO_FALLBACK_ENABLED=false`.<br>**演示边界。**DevOps 仅校验登录状态，权限页面不能保护生产资源。写入数据库和文件卷的数据会持久化。公开演示请隔离数据、限制写入和模型用量，并保持 `AUTH_DEMO_FALLBACK_ENABLED=false`。

## Internationalization
> 国际化

The API localizes supported user-facing prompts according to `Accept-Language`, while leaving business data and AI-generated content unchanged. See the [internationalization guide](docs/internationalization.md) for message-field boundaries, SSE handling, and instructions for adding translations.
> API 根据 `Accept-Language` 翻译受支持的用户提示，同时保持业务数据和 AI 生成内容不变。消息字段边界、SSE 处理和新增翻译的方法见[国际化指南](docs/internationalization.md)。

## Development and Tests
> 开发与测试

Run `python -m pytest -q` in a virtual environment with development dependencies installed. Start with the [credential tests](tests/test_credentials.py), [API access tests](tests/test_api_access.py), and [regression tests](tests/test_regressions.py). When filing an [Issue](https://github.com/wjt162286793/fastapi_server/issues), include the run mode, path, HTTP status, and a redacted business code. Never include tokens or private keys.
> 在已安装开发依赖的虚拟环境中运行 `python -m pytest -q`。可从[登录凭据测试](tests/test_credentials.py)、[接口权限测试](tests/test_api_access.py)和[回归用例](tests/test_regressions.py)开始阅读。提交 [Issue](https://github.com/wjt162286793/fastapi_server/issues) 时，请附上运行方式、路径、HTTP 状态和脱敏后的业务码，切勿附上令牌或私钥。
