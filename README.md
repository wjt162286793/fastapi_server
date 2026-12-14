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

修改 `.env` 中的 `DATABASE_URL`、`AUTH_TOKEN_SECRET` 和 `JWT_SECRET_KEY`，按需配置 AI 服务，然后启动。`JWT_SECRET_KEY` 必须是至少 32 字节的独立随机值，不能与兼容旧 token 的 `AUTH_TOKEN_SECRET` 共用：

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

本项目不在源码中保存原 Express 项目的数据库密码。内置演示用户回退默认关闭；仅可在隔离的本地演示环境通过 `AUTH_DEMO_FALLBACK_ENABLED=true` 显式启用，生产环境必须保持关闭并使用数据库中的正式账号。

## 接口迁移

- `GET /`、`/portal`、`/test/*`：健康/示例路由
- `/auth/*`、`/portal/*`、`/devops/*`：登录与用户信息
- `/exchange/*`：认证、订单、行情、K 线
- `/bigdata/*`：图表、资产、字典、工作台、流程/组织图、文件记录
- `/fileMode/*`：普通 multipart 文件上传与健康检查；Tus 分片上传由官方 tusd 服务处理
- `POST /aisys/`：受统一认证保护的 SSE 大模型响应
- `POST /assistant/chat`：本地 Markdown 检索、会话记忆和可选模型工具调用
- `WS /pay`：支付订单状态轮询
- `/html/*`、`/json/*`、`/stylesheets/*`：原有静态文件

统一认证接口仍返回原有的 `code`、`msg`、`data` 结构，受保护接口使用 `Authorization: Bearer <token>`。`POST /auth/register` 要求 8 至 128 位密码，密码以 Argon2id 哈希存储；已有 PBKDF2 账号在成功登录后逐步升级。`POST /auth/login` 返回 HS256 JWT，默认有效期 12 小时，可由 `JWT_ACCESS_TOKEN_EXPIRES_IN` 配置；迁移期间仍验证旧 HMAC token。

主应用、交易所、大数据与 AI 共用 `intergration_token`，前端请求统一携带 Bearer token。自助注册的应用规则为 `main`、`exchange`、`bigdata`、`aisystem`。按当前原型决策，DevOps 接口只校验登录 token，不单独要求 `devops` scope；因此所有已登录用户都可访问 DevOps 演示接口，不能将当前权限管理页视为生产级 RBAC。

DevOps 模块使用进程内存和静态 seed 数据，服务重启后写入恢复为初始数据；流水线与编排执行返回模拟结果，不会连接真实 Git、构建器或部署主机。它适合展示页面、接口联调与表单配置器，不适合承载生产资源或执行真实部署。

## 配置

配置项见 `.env.example`。部署环境应使用两个互不相同的随机 `AUTH_TOKEN_SECRET` 与 `JWT_SECRET_KEY`、正确的 MySQL 凭据和明确的 `CORS_ORIGINS`；不要把 `.env` 加入版本控制。AI 接口通过 `AI_BASE_URL`、`AI_API_KEY`、`AI_MODEL` 配置。上传内容保存在 `public/uploadFile`，该目录已加入忽略列表。

## 大文件上传（tusd）

大文件上传使用官方 `tusd` v2.10.4，不再由 FastAPI 自行实现 Tus 协议。FastAPI 继续负责登录鉴权、文件哈希计算、数据库登记和下载/删除；tusd 负责断点续传，并与 FastAPI 共用 `UPLOAD_DIR`。上传文件和 tusd 的 `.info` 元数据都保存在该目录中。

本地 Windows 在 FastAPI 启动后，另开终端运行：

```powershell
.\scripts\run_tusd.ps1
```

Linux 服务器运行：

```bash
bash scripts/run_tusd.sh
```

脚本首次运行会从 tusd 官方 GitHub Release 下载对应平台的预编译程序，并校验固定的 SHA-256；程序放在被 Git 忽略的 `tools/tusd/` 目录。无需安装 Go 或 Docker。服务默认监听 `8052`，Tus endpoint 为 `/fileMode/`，最大文件大小沿用 `UPLOAD_MAX_SIZE_MB`，默认 1 GiB。请确认 `.env` 中的 `TUSD_UPLOAD_DIR` 与 `UPLOAD_DIR` 指向同一目录。

创建上传时 tusd 会调用 FastAPI 的 `/fileMode/internal/pre-create` Hook，验证现有 Authorization token 及 `bigdata` 权限；传输过程的 Hook 也会检查 token。线上 Nginx 还应使用 FastAPI 的 `/fileMode/internal/auth-check` 对每个 Tus 请求做 `auth_request`，确保 HEAD/PATCH 等请求在到达 tusd 前也经过鉴权。Uppy 仍使用 Tus 协议，但独立应用和主应用子应用走不同入口：

- 独立应用使用同源 `/fileMode/`；开发服务器会将其代理到本地 tusd。
- 主应用内的 bigdata 子应用使用 `/bigdata-sub-api/fileMode/`；Vite 开发代理会将它转发到 tusd。
- 线上应在当前前端域名的 HTTPS 反向代理中分别转发 `/fileMode/` 和 `/bigdata-sub-api/fileMode/` 到 `127.0.0.1:8052/fileMode/`。不要让 HTTPS 页面直接请求 HTTP tusd 端口，否则浏览器会拦截混合内容。

线上反向代理需关闭请求缓冲并延长超时，避免代理先缓存整个文件、破坏分片传输。Nginx 示例（将对应 `location` 合并到现有站点配置）：

```nginx
location /fileMode/ {
    if ($http_access_control_request_method != "") {
        add_header Access-Control-Allow-Origin *;
        add_header Access-Control-Allow-Methods "POST, PATCH, HEAD, OPTIONS";
        add_header Access-Control-Allow-Headers "Authorization, Tus-Resumable, Upload-Length, Upload-Metadata, Upload-Offset, Content-Type, Upload-Checksum, Upload-Defer-Length, Upload-Concat";
        add_header Access-Control-Max-Age 86400;
        return 204;
    }
    auth_request /_tusd_auth;
    proxy_pass http://127.0.0.1:8052/fileMode/;
    proxy_http_version 1.1;
    proxy_request_buffering off;
    proxy_buffering off;
    client_max_body_size 0;
    proxy_read_timeout 3600s;
    proxy_send_timeout 3600s;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}

location /bigdata-sub-api/fileMode/ {
    if ($http_access_control_request_method != "") {
        add_header Access-Control-Allow-Origin *;
        add_header Access-Control-Allow-Methods "POST, PATCH, HEAD, OPTIONS";
        add_header Access-Control-Allow-Headers "Authorization, Tus-Resumable, Upload-Length, Upload-Metadata, Upload-Offset, Content-Type, Upload-Checksum, Upload-Defer-Length, Upload-Concat";
        add_header Access-Control-Max-Age 86400;
        return 204;
    }
    auth_request /_tusd_auth;
    proxy_pass http://127.0.0.1:8052/fileMode/;
    proxy_http_version 1.1;
    proxy_request_buffering off;
    proxy_buffering off;
    client_max_body_size 0;
    proxy_read_timeout 3600s;
    proxy_send_timeout 3600s;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}

location = /_tusd_auth {
    internal;
    proxy_pass http://127.0.0.1:8051/fileMode/internal/auth-check;
    proxy_pass_request_body off;
    proxy_set_header Content-Length "";
    proxy_set_header Authorization $http_authorization;
}
```

如果 tusd 位于反向代理之后，在 tusd 所用 `.env` 中设置 `TUSD_BEHIND_PROXY=true`，让 tusd 返回浏览器可访问的外部上传 URL。默认 tusd 只监听 `127.0.0.1:8052`；若反向代理在其他机器/容器，再按网络拓扑调整 `TUSD_HOST`，并通过防火墙限制访问。线上只开放 HTTPS 入口，不要直接暴露 tusd 端口。

## 测试

```powershell
python -m pytest -q
```

测试无需连接 MySQL；需要验证业务数据接口时，请先配置并启动 MySQL。
