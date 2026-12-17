# DeepSeek Workspace and Lightweight RAG
> DeepSeek 工作台与轻量 RAG

## Try It in One Minute
> 用一分钟体验

Open the AI workspace and select the example prompt about an interrupted large-file upload. Note the returned source IDs, then expand the references and compare them with the original text. Refresh the page; the most recently completed conversation should be restored automatically. When DeepSeek is enabled, turn off the knowledge base and ask, "What timeout did you mention earlier?" to verify conversation history. A new conversation does not include messages from the previous one.
> 进入 AI 工作台，选择“大文件分片上传中断怎么办？”示例，观察返回的资料编号，展开参考资料并核对原文。刷新后会自动恢复最近一次完成的会话。开启 DeepSeek 时，关闭知识库并追问“刚才提到的超时时间是多少？”，以验证历史上下文。新建会话不会带入前一个会话的消息。

## APIs and Data
> 接口与数据

Run `python -m app.migrate` to migrate MySQL to v3. On the first migration, Markdown files under `app/kb/*.md` are split by heading and inserted into `ai_knowledge`. An applied migration version is not imported again. Add knowledge through a controlled migration that maintains `source_id`, `title`, and `content` in the table; editing the original Markdown does not rebuild the index automatically. The knowledge base is shared by all signed-in users with AI permission and should contain public information only.
> 运行 `python -m app.migrate` 将 MySQL 迁移到 v3。首次迁移时，`app/kb/*.md` 下的 Markdown 文件会按标题切片并写入 `ai_knowledge`。已应用的迁移版本不会再次导入。新增资料需通过受控迁移维护表中的 `source_id`、`title` 和 `content`；修改原始 Markdown 不会自动重建索引。知识库由所有已登录且有 AI 权限的用户共享，只应存放公开资料。

| Request / 请求 | Purpose / 作用 |
| --- | --- |
| `GET /aisys/sessions?offset=0` | Recent conversations, knowledge excerpt count, and configured model name; 30 entries per page<br>最近会话、知识片段数量和已配置模型名，每页 30 条 |
| `GET /aisys/sessions/{id}?before=0` | The latest 30 turns. Set `before` to the earliest turn number to load older turns.<br>最近 30 轮；将 `before` 设为最早一轮的序号即可向前翻页。 |
| `POST /aisys` | JSON containing `message` and `knowledge`. For a follow-up, also send `session_id` and the `revision` from the previous `end` event.<br>JSON 包含 `message` 和 `knowledge`。续聊还需传入 `session_id` 和上一次 `end` 事件中的 `revision`。 |
| `DELETE /aisys/sessions/{id}` | Deletes the conversation and its messages. A committed deletion cannot be undone.<br>删除会话及所属问答；提交后无法撤销。 |

All requests require Bearer authentication and `X-Chat-Space`. The frontend generates a random 32-byte identifier in the current site's `localStorage`; the backend stores only its SHA-256 hash and also isolates data by authenticated user. Do not log this request header. Clearing browser data, changing devices, or switching sites removes the local entry point to history but does not automatically delete database records. The same account and browser profile on the same site can access the same history. Do not enter sensitive information in the demo.
> 所有请求都需要 Bearer 认证和 `X-Chat-Space`。前端在当前站点的 `localStorage` 中生成随机 32 字节标识；后端只存储其 SHA-256 哈希，并同时按认证用户隔离数据。不要记录该请求头。清除浏览器数据、更换设备或切换站点会移除本地历史入口，但不会自动删除数据库记录。同一站点中使用相同账号和浏览器配置仍可访问相同历史。演示环境请勿输入敏感信息。

## Processing Flow
> 处理流程

1. The service loads the latest eight turns from the current conversation as complete question-and-answer pairs, up to 12,000 characters total. This excludes the current question and retrieved sources. A single oversized turn may be omitted from model input.<br>服务查询当前会话最近八轮完整问答，历史总计最多 12000 个字符，不包括本次问题和检索资料。单轮内容过长时可能不会进入模型输入。
2. When the knowledge base is enabled, the service searches the small public corpus using Chinese bigrams and English words. It applies frequency-based downranking and title weighting, filters excerpts scoring below 35% of the top score, and selects up to three excerpts. This is keyword-based retrieval augmentation, not a vector database. Source IDs identify retrieval candidates and do not guarantee that every answer sentence is correct.<br>开启知识库后，服务使用中文双字组和英文单词检索小型公开资料库，按片段频率降权、按标题加权，过滤得分低于首位 35% 的片段，最多选择三段。这是关键词检索增强，不是向量数据库。资料编号表示检索候选，不保证回答中的每句话都准确。
3. If `AI_API_KEY` is configured, the service calls the configured DeepSeek-compatible endpoint. Without a key, it returns matching source text without generating a multi-turn answer. It explicitly reports when no source is found. The legacy `/assistant/chat` endpoint keeps a separate in-process tool-call history and does not share history with this workspace.<br>配置 `AI_API_KEY` 后，服务会调用已配置的 DeepSeek 兼容接口。未配置密钥时只返回命中的原文，不生成多轮回答；检索不到时会明确提示。旧版 `/assistant/chat` 接口仍使用独立的进程内工具调用历史，与该工作台不共享历史。
4. For SSE, `connected` returns sources and mode, `message` returns incremental output, and `end` returns the ID and revision after the MySQL transaction commits. The service saves the question, answer, and source snapshot. Generation failures do not save a partial turn. If the connection drops after commit, refresh the conversation to confirm its state. Concurrent follow-ups use optimistic revision checks; this cannot guarantee that the upstream model is billed only once.<br>SSE 的 `connected` 事件返回来源和模式，`message` 事件返回增量内容，MySQL 事务提交后 `end` 事件返回 ID 和 revision。服务会保存问题、回答和来源快照。生成失败时不会保存半轮内容。如果提交后连接断开，请刷新会话确认状态。并发续聊通过 revision 乐观校验，但无法保证上游模型只计费一次。

## Deployment and Operations
> 部署与运维

For local development, configure `AI_API_KEY`, `AI_BASE_URL`, and `AI_MODEL` in the backend `.env`. The standard frontend Compose setup uses `DOCKER_AI_API_KEY`, `DOCKER_AI_BASE_URL`, and `DOCKER_AI_MODEL`. For the Baota offline package, see its deployment guide. Do not put keys in the frontend or in container images. Upgrade the frontend and backend together. The proxy must preserve authentication and workspace headers and disable SSE buffering.
> 本地开发时，在后端 `.env` 中配置 `AI_API_KEY`、`AI_BASE_URL` 和 `AI_MODEL`。标准前端 Compose 使用 `DOCKER_AI_API_KEY`、`DOCKER_AI_BASE_URL` 和 `DOCKER_AI_MODEL`。宝塔离线包请参阅对应部署说明。不要将密钥放进前端或容器镜像。前后端应一起升级。代理需保留认证和工作区请求头，并关闭 SSE 缓冲。

Chat content is stored as readable text and has no automatic expiration policy. For a public demo, keep paid models disabled by default and configure usage quotas and a retention policy before enabling them. When a model is enabled, user questions, history, and retrieved excerpts are sent to the model service. For a large corpus, consider an inverted or vector index instead of scanning the full table on every request.
> 聊天内容以可读文本存储，且没有自动过期策略。公开演示建议默认关闭付费模型，配置使用配额和数据保留策略后再启用。启用模型后，用户问题、历史记录和命中的资料摘录会发送给模型服务。资料库较大时，可考虑使用倒排索引或向量索引，避免每次请求扫描整张资料表。
