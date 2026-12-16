<div align="center">

<img src="docs/images/cover.png" width="100%" alt="Integration API · FastAPI 异步后端">

# 集成平台 · FastAPI 后端

**用一套异步 API 处理登录、分片上传、流式对话和模拟订单状态。**

[![GitHub Stars](https://img.shields.io/github/stars/wjt162286793/fastapi_server?style=flat&logo=github)](https://github.com/wjt162286793/fastapi_server/stargazers)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776ab)
![FastAPI](https://img.shields.io/badge/FastAPI-Async-009688)
![MySQL](https://img.shields.io/badge/MySQL-8.4-4479a1)
![Redis](https://img.shields.io/badge/Redis-7.4-d54331)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ed)

[在线体验](https://app.wangjingtao.fun/) · [快速启动](#快速启动) · [前端仓库](https://github.com/wjt162286793/integration_project) · [配置与运维](docs/operations.md) · [反馈问题](https://github.com/wjt162286793/fastapi_server/issues)

</div>

## 在线体验

| 体验入口 | 共享测试账号 | 测试密码 |
| --- | --- | --- |
| [打开集成平台](https://app.wangjingtao.fun/) | `admin` | `admin123` |

> 仅供技术演示。多人共用同一身份，操作可能互相影响。请勿上传个人文件、提交密钥或填写真实交易信息。自建环境需先注册，线上账号不随代码分发。

在[数据工作台](https://data.wangjingtao.fun/)用无敏感信息的小文件观察分片请求，或在[模拟交易所](https://trade.wangjingtao.fun/)查看行情。演示站只展示应用，交互式 API 文档请在本地打开。

## AI 工作台

[在线体验](https://ai.wangjingtao.fun/) · [接口与配置](docs/chat.md) · [流式对话源码](app/api/conversations.py) · [测试](tests/test_conversations.py)

工作台通过 `/aisys` 流式返回结果，支持多轮对话、来源展开和历史记录管理。未配置模型密钥时，可以用项目知识库体验原文检索。

- **持久化**　[迁移 v3](app/migrate.py) 创建会话、问答、知识片段三张表。服务端按用户和浏览器工作区查询，使用 revision 检查并发更新。成功保存后才发送 end。
- **上下文**　加载最近完整问答，最多 8 轮、12000 个历史字符。列表与历史按页读取，删除会话级联删除问答。
- **检索**　对中文双字组及英文单词进行匹配，按标题和词频加权，过滤低分项，最多返回 3 条。该实现面向小型公开资料集，不依赖向量数据库。
- **接口边界**　旧版工具助手 `/assistant/chat` 与工作台独立，仍使用进程内历史。工作台密钥只配置在后端。

## 从一次请求理解项目

```mermaid
flowchart LR
    A["Vue 3 宿主和四个子应用"] --> B["Nginx / Vite 代理"]
    B --> C["FastAPI"]
    C --> D["MySQL · 业务记录"]
    C --> E["Redis · 重放校验与令牌撤销"]
    C --> F["磁盘 · 分片与成品文件"]
    C --> G["可选模型服务 · SSE"]
```

| 场景 | 请求路径 | 源码与设计 |
| --- | --- | --- |
| 登录与退出 | `GET /auth/public-key` → `POST /auth/login` → `GET /auth/userInfo` | [凭据校验](app/core/credentials.py) 校验 JWE、请求时间和请求编号。[认证模块](app/core/auth.py) 负责密码哈希和 Bearer 会话 |
| 大文件上传 | `POST /fileMode/upload-chunk` → `POST /fileMode/complete-upload` | [文件路由](app/api/files.py) 检查归属、片号和总大小，完成后按内容去重 |
| 数据工作台 | `POST /bigdata/assets/import` | [数据接口](app/api/bigdata.py) 处理资产导入、图表、工作台和模型版本 |
| 模拟交易 | `/exchange/*` · `WS /pay` | [交易接口](app/api/exchange.py) 与 [WebSocket 入口](app/main.py) 提供行情和模拟订单状态 |
| AI 对话 | `POST /aisys/` · `POST /assistant/chat` | [MySQL 对话记忆与轻量 RAG](docs/chat.md)，支持 DeepSeek 流式输出、资料溯源与无密钥摘录模式 |
| 运维原型 | `/devops/*` | [演示接口](app/devops/) 使用进程内数据，重启后复位，不连接真实构建或部署主机 |

## 快速启动

### 方式一 · 同时运行前后端

Windows PowerShell、Git 和 Docker Desktop（Linux 容器）即可。保留两个仓库的同级目录结构。

```powershell
git clone https://github.com/wjt162286793/integration_project.git
git clone https://github.com/wjt162286793/fastapi_server.git
cd integration_project
.\start-docker.ps1
```

打开 [控制台](http://localhost:9100/) 注册本地账号。浏览 [Swagger UI](http://127.0.0.1:8151/docs) 或下载 [OpenAPI 定义](http://127.0.0.1:8151/openapi.json)。Compose 自动初始化独立数据库、Redis 和上传卷。

### 方式二 · 只运行 Python 服务

准备 Python 3.11+ 和 MySQL，创建一个空的 `utf8mb4` 数据库。在本仓库根目录执行以下命令。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

编辑 `.env`，填写 `DATABASE_URL`，为 `AUTH_TOKEN_SECRET` 和 `JWT_SECRET_KEY` 分别生成独立随机值。可在本机执行两次 `python -c "import secrets; print(secrets.token_urlsafe(48))"`。如设置了 `REDIS_URL`，启动前确认 Redis 可用。本地单进程无 Redis 时可留空，共享登录私钥需要 Redis。

```powershell
python -m app.migrate
python -m app
```

默认端口为 8051。已有数据库请先备份，迁移会记录版本，无需导入历史 SQL。详见[配置与运维手册](docs/operations.md)。

### 两个快速检查

另开 PowerShell 窗口。Docker 使用 8151，直接运行 Python 时改为 8051。

```powershell
$base = 'http://127.0.0.1:8151'
(Invoke-RestMethod "$base/auth/public-key").spki.Length
Invoke-RestMethod "$base/fileMode/health"
```

第一条应打印大于零的公钥长度，第二条返回 `status` 和 `maxSize`（字节）。这两项只检查入口和配置。要验证数据库写入，请在本地前端注册并上传测试文件。

## 联调时容易忽略的细节

1. **登录**。浏览器使用[前端加密模块](https://github.com/wjt162286793/integration_project/blob/main/shared/credentials.ts)封装凭据。后续请求携带 `Authorization: Bearer <token>`。HTTP 200 仍需检查业务 `code`，7001、7002 表示认证异常，7010 时应重新生成请求。
2. **上传**。客户端用 `multipart/form-data` 逐片发送 `upload_id`、`chunk_index`、`total_chunks`、`filename` 和 `chunk`，索引从 0 开始。当前前端每片 2 MiB。重试要沿用原编号和字节，完成时提交含 `upload_id` 和 `total_size` 的 JSON。代理要为表单开销预留空间。
3. **反向代理**。前端的 `/mainapi` 等前缀由网关处理。直接请求 FastAPI 时使用上表路径。SSE 关闭代理缓冲，WebSocket 保留协议升级头。
4. **演示边界**。DevOps 仅校验登录状态，权限页面不能保护生产资源。数据库和文件卷里的真实写入会持久化。公开演示请隔离数据、限制写入和模型用量，保持 `AUTH_DEMO_FALLBACK_ENABLED=false`。

## Internationalization

The API localizes supported user-facing prompts according to `Accept-Language`, while leaving business data and AI-generated content unchanged. See the [internationalization guide](docs/internationalization.md) for the message-field boundary, SSE handling, and instructions for adding translations.

## 开发与测试

在已安装开发依赖的虚拟环境执行 `python -m pytest -q`。从[登录凭据测试](tests/test_credentials.py)、[接口权限测试](tests/test_api_access.py)和[回归用例](tests/test_regressions.py)开始阅读。提交 [Issue](https://github.com/wjt162286793/fastapi_server/issues) 时附上运行方式、路径、HTTP 状态及脱敏后的业务码，切勿附上令牌或私钥。
