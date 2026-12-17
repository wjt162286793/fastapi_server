# FastAPI Installation, Configuration, and Compatibility
> FastAPI 安装、配置与兼容性

## Requirements
> 环境

- Python 3.11 or later<br>Python 3.11 或更新版本
- MySQL 5.7 or later<br>MySQL 5.7+

## Docker Deployment
> Docker 部署

This service includes a Dockerfile. Place `fastapi_server` and `integration_project` under the same parent directory, then start `compose.yaml` from `integration_project`. The startup script generates an isolated configuration, waits for MySQL and Redis, runs migrations, and starts FastAPI. The container does not read the development `.env`. The container API documentation is available at http://127.0.0.1:8151/docs. See the [wheelhouse guide](../wheelhouse/README.md) for offline dependencies.
> 本服务提供 Dockerfile。将 `fastapi_server` 和 `integration_project` 放在同一父目录下，并在 `integration_project` 中启动 `compose.yaml`。启动脚本会生成独立配置，等待 MySQL 和 Redis 可用后自动执行迁移，再启动 FastAPI。容器不读取开发用的 `.env`。容器版 API 文档地址为 http://127.0.0.1:8151/docs。离线依赖说明见 [wheelhouse 指南](../wheelhouse/README.md)。

## Installation and Startup
> 安装与启动

Run these commands from the backend repository root. If `.env` already exists, keep its current configuration.
> 以下命令在后端仓库根目录执行。若 `.env` 已存在，请保留原有配置。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Set `DATABASE_URL`, `AUTH_TOKEN_SECRET`, and `JWT_SECRET_KEY` in `.env`, and configure the AI service if needed. `JWT_SECRET_KEY` must be a unique random value of at least 32 bytes; do not reuse `AUTH_TOKEN_SECRET`, which supports legacy tokens:
> 在 `.env` 中设置 `DATABASE_URL`、`AUTH_TOKEN_SECRET` 和 `JWT_SECRET_KEY`，并按需配置 AI 服务。`JWT_SECRET_KEY` 必须是独立的随机值且至少 32 字节；不要与用于兼容旧 token 的 `AUTH_TOKEN_SECRET` 共用：

```powershell
python -m app.migrate
python -m app
```

At startup, the service reads `HOST` and `PORT` from `.env`. The default port is `8051`, the same as the Express project. For development, run `python -m uvicorn app.main:app --host 0.0.0.0 --port 8051 --reload`. API documentation is at `http://127.0.0.1:8051/docs`.
> 服务启动时读取 `.env` 中的 `HOST` 和 `PORT`。默认端口为 `8051`，与 Express 项目一致。开发模式可运行 `python -m uvicorn app.main:app --host 0.0.0.0 --port 8051 --reload`。API 文档地址为 `http://127.0.0.1:8051/docs`。

## Database
> 数据库

Create an empty `utf8mb4` database and configure `DATABASE_URL` before running `python -m app.migrate` on first startup or upgrade. Migrations create authentication, exchange, file, and business tables and handle legacy columns and indexes. Applied versions are recorded in `integration_migrations`; rerunning the command skips versions that have already been applied. Back up an existing database before upgrading. Do not import a full legacy database dump or run `init_exchange.sql` separately.
> 首次启动或升级前，请先创建 `utf8mb4` 空数据库并配置 `DATABASE_URL`，再运行 `python -m app.migrate`。迁移会创建认证、交易、文件和业务表，并处理旧库字段与索引。已应用版本记录在 `integration_migrations` 中，重复运行会跳过已应用版本。升级已有数据库前请先备份。无需导入历史全库导出，也不要单独运行 `init_exchange.sql`。

Connection string format:
> 连接字符串格式：

```text
mysql+aiomysql://username:password@host:3306/intergration?charset=utf8mb4
```

The original Express project's database password is not stored in source code. The built-in demo-user fallback is disabled by default. It may be enabled explicitly with `AUTH_DEMO_FALLBACK_ENABLED=true` only in an isolated local demo. Keep it disabled in production and use database-backed accounts.
> 源码中不保存原 Express 项目的数据库密码。内置演示用户回退默认关闭；仅可在隔离的本地演示环境中显式设置 `AUTH_DEMO_FALLBACK_ENABLED=true` 启用。生产环境必须保持关闭，并使用数据库中的正式账号。

## AI Workspace Deployment Checks
> AI 工作台部署检查

Back up MySQL before upgrading and confirm that `python -m app.migrate` has run. Migration v3 initializes the conversation tables and project knowledge base; repeated startups preserve existing data. Older frontend versions do not send the workspace header, so upgrade the frontend and backend together. See [Conversations, Retrieval, and Deployment](chat.en.md).
> 升级前备份 MySQL，并确认已执行 `python -m app.migrate`。v3 迁移会初始化会话表和项目知识库，重复启动会保留已有数据。旧版前端不会发送工作区请求头，因此前后端应成对升级。详见[会话、检索与部署](chat.en.md)。

## API Migration
> 接口迁移

- `GET /`, `/portal`, `/test/*`: health and example routes<br>`GET /`、`/portal`、`/test/*`：健康检查和示例路由
- `/auth/*`, `/portal/*`, `/devops/*`: authentication and user information<br>`/auth/*`、`/portal/*`、`/devops/*`：登录与用户信息
- `/exchange/*`: authentication, orders, market data, and candlesticks<br>`/exchange/*`：认证、订单、行情和 K 线
- `/bigdata/*`: charts, assets, dictionaries, workbench, workflow and organization diagrams, and file records<br>`/bigdata/*`：图表、资产、字典、工作台、流程图和组织图、文件记录
- `/fileMode/*`: native upload, chunk upload, completion, download, and health check. A standalone Tus protocol service is optional.<br>`/fileMode/*`：原生上传、分片、完成、下载和健康检查。独立 Tus 协议服务为可选项。
- `POST /aisys/`: SSE model responses protected by unified authentication<br>`POST /aisys/`：受统一认证保护的 SSE 大模型响应
- `POST /assistant/chat`: local Markdown retrieval, conversation memory, and optional model tool calls<br>`POST /assistant/chat`：本地 Markdown 检索、会话记忆和可选模型工具调用
- `WS /pay`: payment-order status polling<br>`WS /pay`：支付订单状态轮询
- `/html/*`, `/stylesheets/*`: legacy static files<br>`/html/*`、`/stylesheets/*`：原有静态文件

Unified authentication endpoints retain the existing `code`, `msg`, and `data` response structure. Protected endpoints use `Authorization: Bearer <token>`. `POST /auth/register` requires a password 8 to 128 characters long and stores it with Argon2id. Existing PBKDF2 accounts are upgraded after a successful sign-in. `POST /auth/login` returns an HS256 JWT that is valid for 12 hours by default; set `JWT_ACCESS_TOKEN_EXPIRES_IN` to change the lifetime. Legacy HMAC tokens remain supported during migration.
> 统一认证接口仍返回原有的 `code`、`msg`、`data` 结构，受保护接口使用 `Authorization: Bearer <token>`。`POST /auth/register` 要求密码长度为 8 至 128 位，并使用 Argon2id 哈希存储。已有 PBKDF2 账号会在成功登录后逐步升级。`POST /auth/login` 返回 HS256 JWT，默认有效期为 12 小时，可通过 `JWT_ACCESS_TOKEN_EXPIRES_IN` 配置。迁移期间仍会验证旧 HMAC token。

The host, Exchange, Big Data, and AI applications share `intergration_token`; frontend requests include a Bearer token. Self-registration enables the application rules `main`, `exchange`, `bigdata`, and `aisystem`. Under the current prototype decision, DevOps endpoints validate only the sign-in token and do not require a separate `devops` scope. All signed-in users can access the DevOps demo endpoints, so the current permission-management page is not production-grade RBAC.
> 主应用、交易所、大数据和 AI 共用 `intergration_token`，前端请求统一携带 Bearer token。自助注册的应用规则为 `main`、`exchange`、`bigdata` 和 `aisystem`。按当前原型决策，DevOps 接口只校验登录 token，不单独要求 `devops` scope。因此所有已登录用户都可访问 DevOps 演示接口，当前权限管理页不属于生产级 RBAC。

The DevOps module uses in-process memory and static seed data. Writes return to their initial values after a service restart. Pipeline and orchestration actions return simulated results and do not connect to real Git, builders, or deployment hosts. The module is suitable for demonstrating UI, API integration, and form configuration, but not for managing production resources or performing real deployments.
> DevOps 模块使用进程内存和静态种子数据，服务重启后写入内容会恢复为初始值。流水线与编排操作返回模拟结果，不会连接真实 Git、构建器或部署主机。该模块适合展示页面、接口联调和表单配置，不适合管理生产资源或执行真实部署。

## Credential Transport and Compatibility
> 登录传输与兼容

The five browser applications first request `GET /auth/public-key` to obtain the SPKI public key and server time, then submit a JSON body containing only the `jwe` field. Credentials use compact JWE with fixed RSA-OAEP-256 and A256GCM algorithms and are bound to the target endpoint, server time, and a random request ID. The server accepts requests within 90 seconds and allows up to 5 seconds of clock skew. Replayed or invalid requests return business code `7010`; submit the request again. Successful sign-in continues to use the existing Bearer session. Registration and password verification use Argon2id, and successful sign-in updates legacy hashes according to the current parameters.
> 五个浏览器应用先请求 `GET /auth/public-key` 获取 SPKI 公钥和服务器时间，再提交只包含 `jwe` 字段的 JSON。凭据使用固定 RSA-OAEP-256 和 A256GCM 算法的紧凑 JWE，并绑定目标接口、服务器时间和随机请求编号。服务端接受 90 秒内的请求，允许最多 5 秒时钟偏差。重放或无效请求返回业务码 `7010`，请重新提交。登录成功后仍沿用现有 Bearer 会话。注册和密码校验使用 Argon2id，成功登录时会按当前参数升级旧哈希。

- A local single process generates a temporary RSA private key by default. After a service restart, submit old requests again. Without Redis, the in-process replay record keeps up to 4096 uncleared IDs and is intended only for local single-process use.<br>本地单进程默认生成临时 RSA 私钥。服务重启后，旧请求需重新提交。未启用 Redis 时，进程内重放记录最多保留 4096 个未清理编号，仅适用于本地单进程。
- Multi-process or multi-replica deployments must configure the same `AUTH_PRIVATE_KEY_FILE` on every instance. It must point to an RSA PEM file outside the repository and readable only by the service; use a key of at least 2048 bits. Use the same Redis instance and database records for one-time request IDs, and keep host clocks synchronized. Never commit the private key to Git.<br>多进程或多副本部署需在所有实例配置相同的 `AUTH_PRIVATE_KEY_FILE`，指向仓库外仅服务可读的 RSA PEM 文件，密钥至少 2048 位。一次性请求编号需使用同一 Redis 实例和数据库记录，并确保主机时间同步。不要将私钥提交到 Git。
- Existing API clients may still submit account and password fields in the original format over HTTPS, but this compatibility path does not provide JWE's one-time request-ID validation. Ordinary HTTP endpoints reject the original format. When TLS terminates at a reverse proxy, trust protocol headers only from the specified gateway. Enable HTTPS across the entire public site to prevent replacement of the login key or page scripts and to protect subsequent sessions. See the [OWASP Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html).<br>现有 API 客户端仍可在 HTTPS 下按原结构提交账号和密码，但该兼容路径不提供 JWE 的一次性请求编号校验。普通 HTTP 接口会拒绝原格式。TLS 在反向代理终止时，只信任指定网关提供的协议头。公开环境应全站启用 HTTPS，防止登录公钥或页面脚本遭替换，并保护后续会话。参见 [OWASP 身份验证指南](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)。
- Run `python -m pytest -q` locally. `tests/test_credentials.py` covers the five sign-in or registration endpoints, replay, expiration, ciphertext modification, and endpoint binding.<br>在本地运行 `python -m pytest -q`。`tests/test_credentials.py` 覆盖五个登录或注册接口、请求重放、过期、密文修改和接口绑定。

## Configuration
> 配置

See `.env.example` for configuration options. Deployment environments must use separate random values for `AUTH_TOKEN_SECRET` and `JWT_SECRET_KEY`, valid MySQL credentials, and an explicit `CORS_ORIGINS`. Do not add `.env` to version control. Configure the AI endpoint with `AI_BASE_URL`, `AI_API_KEY`, and `AI_MODEL`. Uploads are stored in `public/uploadFile`, which is ignored by Git.
> 配置项见 `.env.example`。部署环境应使用两个互不相同的随机 `AUTH_TOKEN_SECRET` 和 `JWT_SECRET_KEY`、有效的 MySQL 凭据以及明确的 `CORS_ORIGINS`。不要将 `.env` 加入版本控制。AI 接口通过 `AI_BASE_URL`、`AI_API_KEY` 和 `AI_MODEL` 配置。上传内容保存在已加入 Git 忽略列表的 `public/uploadFile` 目录。

## Native Upload and Optional Tus Service
> 原生上传与可选 Tus 服务

Big Data currently uses native chunk uploads of 2 MiB each. The development proxy forwards `/fileMode/` requests and requests with the `/bigdata-sub-api` prefix removed to FastAPI on port 8051. Preserve the `Authorization` header, and set the proxy's request-size limit above the chunk size plus multipart overhead. Never expose the storage directory as static content.
> 当前 Big Data 使用原生分片上传，每片 2 MiB。开发代理将 `/fileMode/` 请求，以及去掉 `/bigdata-sub-api` 前缀后的请求，转发到 8051 端口的 FastAPI。保留 `Authorization` 请求头，并将代理单请求大小限制设置为高于分片加 multipart 开销。禁止将存储目录作为静态内容直接暴露。

Chunks are written by index within an upload session. Re-uploading identical bytes is acknowledged as successful; conflicting chunk numbers or missing chunks prevent completion. Completion requires `upload_id` and `total_size`. Re-select and upload legacy unfinished `.part` files. Previously registered complete files remain downloadable at their original paths.
> 同一上传会话按索引写入分片。重复上传相同字节会确认成功；片号冲突或缺片会阻止完成。完成请求需传入 `upload_id` 和 `total_size`。旧版未完成的 `.part` 文件需重新选择并上传。原有已登记的完整文件仍可按原路径下载。

The optional Tus service can be started with `scripts/run_tusd.ps1` or `scripts/run_tusd.sh`. If a Tus client is enabled, map `/tus/` to port 8052 separately and set `TUSD_BASE_PATH` to match. Keep its storage directory aligned with FastAPI's. Preserve pre-create authorization and server-assigned upload IDs, and have the gateway validate authentication and upload ownership on every request. Do not route the native chunk endpoints described above to port 8052.
> 可通过 `scripts/run_tusd.ps1` 或 `scripts/run_tusd.sh` 启动可选 Tus 服务。接入 Tus 客户端时，需单独将 `/tus/` 映射到 8052 端口，并确保 `TUSD_BASE_PATH` 与其一致。存储目录需与 FastAPI 保持一致。保留预创建鉴权和服务器分配的上传编号，并由网关在每次请求时校验登录状态和上传归属。不要将上述原生分片接口转发到 8052 端口。

## Compatibility
> 兼容性

Cancel a simulated order with `POST /exchange/pay/cancelOrder?id=<order-id>`. Canvas details include `revision`; include the original revision when saving and `target_revision` when copying. A conflict returns business code `409`. Bulk asset import uses `POST /bigdata/assets/import` with a JSON array of up to 1000 items per batch. Invalid business input returns `422`; missing records return `404`; an expired sign-in returns `7001` or `7002`.
> 取消模拟订单使用 `POST /exchange/pay/cancelOrder?id=<order-id>`。画布详情包含 `revision`，保存时携带原版本，复制时传入 `target_revision`。冲突返回业务码 `409`。资产批量导入使用 `POST /bigdata/assets/import`，提交 JSON 数组，每批最多 1000 条。业务输入错误返回 `422`，记录不存在返回 `404`，登录态失效返回 `7001` 或 `7002`。

## Tests
> 测试

```powershell
python -m pytest -q
```

Tests do not require a MySQL connection. To verify business-data endpoints, configure and start MySQL first.
> 测试无需连接 MySQL。验证业务数据接口时，请先配置并启动 MySQL。
