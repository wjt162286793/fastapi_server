# FastAPI 安装、配置与兼容性

## 环境

- Python 3.11 或更新版本
- MySQL 5.7+

## Docker 部署

本服务提供 Dockerfile。请将 fastapi_server 与 integration_project 放在同一父目录，在 integration_project 中启动 compose.yaml。启动脚本生成独立配置，等待 MySQL 和 Redis 可用后自动执行迁移，再启动 FastAPI。容器不读取开发用的 .env。容器版文档见 http://127.0.0.1:8151/docs 。离线依赖说明见 [wheelhouse](../wheelhouse/README.md)。

## 安装与启动

以下命令在后端仓库根目录执行。已有 .env 时请保留原配置。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

修改 `.env` 中的 `DATABASE_URL`、`AUTH_TOKEN_SECRET` 和 `JWT_SECRET_KEY`，按需配置 AI 服务，然后启动。`JWT_SECRET_KEY` 必须是至少 32 字节的独立随机值，不能与兼容旧 token 的 `AUTH_TOKEN_SECRET` 共用：

```powershell
python -m app.migrate
python -m app
```

启动时会读取 `.env` 的 `HOST` 和 `PORT`，默认端口与 Express 项目一致，为 `8051`。开发模式可运行 `python -m uvicorn app.main:app --host 0.0.0.0 --port 8051 --reload`。API 文档地址为 `http://127.0.0.1:8051/docs`。

## 数据库

请先创建 utf8mb4 空数据库并配置 DATABASE_URL。首次启动或升级前执行 python -m app.migrate。迁移会创建认证、交易、文件与业务表，并处理旧库字段和索引，版本记录保存在 integration_migrations 中。重复执行会跳过已应用版本。升级已有数据库前请先备份。无需导入历史全库导出或单独运行 init_exchange.sql。

连接字符串格式：

```text
mysql+aiomysql://用户名:密码@主机:3306/intergration?charset=utf8mb4
```

本项目不在源码中保存原 Express 项目的数据库密码。内置演示用户回退默认关闭；仅可在隔离的本地演示环境通过 `AUTH_DEMO_FALLBACK_ENABLED=true` 显式启用，生产环境必须保持关闭并使用数据库中的正式账号。

## AI 工作台部署检查

升级前备份 MySQL，确认执行 `python -m app.migrate`。版本 v3 初始化会话表和项目知识库，重复启动保留原数据。旧版前端缺少工作区头，前后端应成对更新。详见[会话、检索与部署](chat.md)。

## 接口迁移

- `GET /`、`/portal`、`/test/*`：健康/示例路由
- `/auth/*`、`/portal/*`、`/devops/*`：登录与用户信息
- `/exchange/*`：认证、订单、行情、K 线
- `/bigdata/*`：图表、资产、字典、工作台、流程/组织图、文件记录
- `/fileMode/*`：原生上传、分片、完成、下载和健康检查。独立 Tus 协议服务为可选项
- `POST /aisys/`：受统一认证保护的 SSE 大模型响应
- `POST /assistant/chat`：本地 Markdown 检索、会话记忆和可选模型工具调用
- `WS /pay`：支付订单状态轮询
- `/html/*`、`/stylesheets/*`：原有静态文件

统一认证接口仍返回原有的 `code`、`msg`、`data` 结构，受保护接口使用 `Authorization: Bearer <token>`。`POST /auth/register` 要求 8 至 128 位密码，密码以 Argon2id 哈希存储；已有 PBKDF2 账号在成功登录后逐步升级。`POST /auth/login` 返回 HS256 JWT，默认有效期 12 小时，可由 `JWT_ACCESS_TOKEN_EXPIRES_IN` 配置；迁移期间仍验证旧 HMAC token。

主应用、交易所、大数据与 AI 共用 `intergration_token`，前端请求统一携带 Bearer token。自助注册的应用规则为 `main`、`exchange`、`bigdata`、`aisystem`。按当前原型决策，DevOps 接口只校验登录 token，不单独要求 `devops` scope；因此所有已登录用户都可访问 DevOps 演示接口，不能将当前权限管理页视为生产级 RBAC。

DevOps 模块使用进程内存和静态 seed 数据，服务重启后写入恢复为初始数据；流水线与编排执行返回模拟结果，不会连接真实 Git、构建器或部署主机。它适合展示页面、接口联调与表单配置器，不适合承载生产资源或执行真实部署。

## 登录传输与兼容

五个浏览器应用先请求 GET /auth/public-key 取得 SPKI 公钥和服务端时间，再提交仅含 jwe 字段的 JSON。凭据使用紧凑 JWE，固定 RSA-OAEP-256 与 A256GCM，绑定目标接口、服务端时间和随机请求编号。服务端接受 90 秒内的请求，允许最多 5 秒的时钟偏差。重复或无效请求返回业务码 7010，请重新提交。登录成功后仍沿用现有 Bearer 会话。注册和密码校验使用 Argon2id，成功登录时会根据当前参数更新旧哈希。

- 本地单进程默认生成临时 RSA 私钥。服务重启后旧请求需要重新提交。未启用 Redis 时，进程内记录最多保留 4096 个未清理编号，仅用于本地单进程。
- 多进程或多副本需要在所有实例配置相同的 AUTH_PRIVATE_KEY_FILE，指向仓库外仅服务可读的 RSA PEM 文件，密钥至少 2048 位。使用相同 Redis 实例和数据库记录一次性编号，确保主机时钟同步。不要将私钥提交到 Git。
- 现有 API 客户端在 HTTPS 下仍可按原结构提交账号密码，这一兼容路径不提供 JWE 的一次性编号校验。普通 HTTP 接口拒绝原格式。反向代理终止 TLS 时仅信任指定网关提供的协议头。公开环境全站启用 HTTPS，避免登录公钥或页面脚本遭到替换，并保护后续会话。参考 [OWASP 身份验证指南](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)。
- 本地运行 python -m pytest -q，tests/test_credentials.py 覆盖五个登录或注册接口、重复请求、过期、修改密文和接口绑定。

## 配置

配置项见 `.env.example`。部署环境应使用两个互不相同的随机 `AUTH_TOKEN_SECRET` 与 `JWT_SECRET_KEY`、正确的 MySQL 凭据和明确的 `CORS_ORIGINS`；不要把 `.env` 加入版本控制。AI 接口通过 `AI_BASE_URL`、`AI_API_KEY`、`AI_MODEL` 配置。上传内容保存在 `public/uploadFile`，该目录已加入忽略列表。

## 原生上传与可选 Tus 服务

当前 Bigdata 使用原生分片，每片 2 MiB，开发代理把 /fileMode/ 和去掉 /bigdata-sub-api 前缀后的请求转到 FastAPI 8051。保留 Authorization 请求头，代理单个请求的大小限制应高于分片加 multipart 开销。禁止直接静态暴露存储目录。

同一会话按索引写片，重复上传相同字节会确认成功，片号冲突或缺片拒绝完成。完成时需传 upload_id 和 total_size。旧版未完成的 .part 文件请重新选择后上传。原有已登记的完整文件仍使用原路径下载。

可选 tusd 服务通过 scripts/run_tusd.ps1 或 scripts/run_tusd.sh 启动。若接入 Tus 客户端，单独将 /tus/ 映射至 8052 并使 TUSD_BASE_PATH 与其一致，存储目录与 FastAPI 保持一致。保留 pre-create 鉴权和服务器分配的上传编号，在网关对每次请求校验登录和上传归属。不要将上述原生分片路由转到 8052。

## 兼容性

取消模拟订单使用 POST /exchange/pay/cancelOrder?id=订单编号。画布详情包含 revision，保存时携带原版本，复制时传 target_revision，冲突时返回业务码 409。资产批量导入使用 POST /bigdata/assets/import，提交 JSON 数组，每批最多 1000 条。业务输入错误与记录不存在分别使用 422 和 404，登录态失效仍使用 7001 和 7002。

## 测试

```powershell
python -m pytest -q
```

测试无需连接 MySQL；需要验证业务数据接口时，请先配置并启动 MySQL。
