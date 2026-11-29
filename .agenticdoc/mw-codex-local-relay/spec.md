# Spec: mw-codex-local-relay

## §0 Goal Alignment
- 对齐：为 PM 和隔离的 pi workers 增加本地 LLM 转发入口，复用本机 Codex CLI 登录的 ChatGPT 账号。
- GC-1：保留现有文件驱动调度、worker 进程隔离与工具白名单。
- GC-2：仅通过 Extension API 接入，不修改 pi 核心或共享认证配置。
- 冲突：无。
- 预期收益：同一个 opt-in 环境下 PM 和 worker 的 codex 路由都经过本地 CLI，测试可观察请求、模型、历史与工具往返。

## §1 功能概述
用户已确认：调用本机 Codex CLI，复用登录账号；不指向当前聊天。
增加独立 Python 本地服务与 TypeScript provider adapter。默认关闭，复用 codex/模型名路由。每次调用携带调用方完整上下文，CLI 只返回本轮文本和结构化工具请求，工具由 pi 执行。
首版仅支持文本上下文；图像输入明确报错，不静默丢弃。CLI 结构化输出是工具请求的转译层，并非原生 Responses API 代理。

## §2 约束
仅监听 127.0.0.1，使用独立本地 bearer token；不复制或读取 ChatGPT 认证文件。每请求独立临时工作目录、禁用 CLI shell、插件和多 agent，read-only sandbox，禁止自动提权。有界并发、请求大小、执行时限；取消与异常终止子进程。
不自动切换已有窗口、重启已有 mw 服务、修改共享配置或提交代码。

## §3 验收标准
AC-001: 未设置转发 URL 时，扩展调用 registerProvider 次数为 0；设置合法 URL/token 时，PM 与 worker 激活都注册同一转发实现。
AC-002: 文本请求下，转发层保留 model/systemPrompt/messages/tools，返回 Codex 最终文本；两个请求的目录与历史互不共享。
AC-003: Codex 返回工具请求时，pi 收到 toolUse 和可解析参数；未知工具及非法参数 JSON 被拒绝，CLI 不执行 pi 工具。
AC-004: 错误 token、非 loopback URL、图像输入、超大请求、并发耗尽均明确拒绝；不产生未授权 CLI 调用。
AC-005: CLI 失败、超时或取消时，调用明确失败且所属子进程终止；不以空文本冒充成功。
AC-006: 定向测试覆盖真实 HTTP 和 CLI 子进程替身，文档提供服务、PM、worker 启用和撤销步骤；真实账号冒烟结果如实记录。

## §4 风险与未决项
每次启动 CLI 并回放历史有额外延迟；首版没有原生 token 流，服务发送保活事件，完成后发出文本/工具事件。CLI 版本需要支持 exec --ignore-user-config --ephemeral --output-schema。真实模型权限由本机登录账号决定。

## §5 记忆前馈
### 可复用资产
复用 mw-provider-routing 的 codex prefix、launcher 的 openai-codex 凭证隔离与显式模型参数，以及 agent-team-loop 的全模式扩展入口。
### 需规避坑点
P-002：不改共享认证配置。P-005：验证真实激活入口和 worker env 继承。P-015：文档明确 mw 服务须从相同环境启动。P-025：不把替身测试称为真实账号验证。P-042：不覆盖其他会话的 dist。P-001/P-010：UTF-8 定点补丁。

调研：evidence/research/spec-routing.md。
