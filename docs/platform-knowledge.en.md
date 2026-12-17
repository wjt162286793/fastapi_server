# Integration Platform User Guide
> 集成平台使用指南

## Micro-Frontend Architecture and Sub-Applications
> 微前端架构与子应用

The Vue 3 host integrates four sub-applications through Wujie: a simulated exchange, a data workspace, AI chat, and DevOps management. The exchange and data workspace use React. The host provides child applications with the shared sign-in state and theme. Each application can also be opened independently; cross-domain access may require signing in again.
> Vue 3 主应用通过 Wujie 集成模拟交易所、数据工作台、AI 对话和运维管理四个子应用。交易所和数据工作台使用 React。宿主向子应用提供共享的登录状态和主题。每个应用也可以独立打开；跨域访问时可能需要重新登录。

## Resumable Large-File Uploads
> 大文件分片上传与断点重试

In the Big Data application, select **Large File Upload**. Supported formats are jpg, jpeg, png, zip, and rar. The frontend limit is 1000 MiB, with 2 MiB per chunk. Keep the page open to pause and resume an upload. A chunk is aborted after 45 seconds without progress. Network errors and specified transient errors are retried automatically up to two times. Refreshing the page clears the current file selection and progress. If the result of merging is uncertain, refresh the file list first.
> 在大数据系统中选择“大文件上传”。支持 jpg、jpeg、png、zip 和 rar 格式，前端上限为 1000 MiB，每片 2 MiB。保留当前页面可暂停后继续上传。连续 45 秒无进展会中止分片；网络异常或指定的临时错误最多自动重试两次。刷新页面会丢失当前文件选择和进度。如果无法确定合并结果，请先刷新文件列表。

## Context and Conversation History
> AI 对话的上下文记忆

Successfully completed conversations are written to MySQL. History is available after reopening the same browser on the same site and signing in to the same account. Each request includes up to the latest 8 complete turns, with a combined history limit of 12,000 characters. Select **New Chat** to start over. Deleting a conversation also deletes its messages. Clearing browser site data removes the local entry point to the history.
> 成功完成的问答会写入 MySQL。在同一浏览器、同一站点重新打开并登录同一账号后，可以查看历史记录。每次请求最多带入最近 8 轮完整问答，历史正文合计最多 12000 个字符。点击“新建对话”可重新开始。删除会话会同时删除其中的问答。清理浏览器站点数据会失去原历史入口。

## Knowledge Retrieval and Citations
> 知识库检索与引用

When the knowledge base is enabled, the system retrieves up to 3 excerpts from project documents by keyword. With a model configured, the excerpts are sent to the model as reference material and can be expanded below the answer. Without a model, the app provides source excerpts only and does not generate a simulated answer. The knowledge base contains only the Integration Platform user guide and Exchange FAQ.
> 开启知识库后，系统按关键词从项目文档中检索最多 3 个片段。配置模型后，片段会作为参考资料传给模型，并可在回答下方展开查看。未配置模型时只提供原文摘录，不生成模拟回答。资料范围仅限集成平台使用指南和交易所常见问题。
