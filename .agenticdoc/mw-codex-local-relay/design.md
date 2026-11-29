# Design: mw-codex-local-relay

## §0 设计前提锚定
spec_path: spec.md; ac_count: 6; AC-001, AC-002, AC-003, AC-004, AC-005, AC-006。

## §1 架构选型
D-001：Python 标准库 HTTP server 提供 /complete（NDJSON 保活/result/error）和 /health。避免新增依赖。
D-002：扩展 opt-in 覆盖 openai-codex provider 的 streamSimple；保留既有 catalog/prefix/launcher。自定义协议传递 pi Context，避免损失工具历史。
D-003：每请求 codex exec --ephemeral --ignore-user-config --output-schema；完整历史 JSON 放 stdin，避免 Windows argv 上限。结果 schema 为 text + tool_calls，参数是 JSON 字符串；adapter 解码成 pi toolCall。CLI 没有 pi 工具，工具实际执行仍在 pi。
D-004：loopback + bearer token + 禁止 Origin；上限 8 MiB、并发 2、CLI 180 秒。disconnect 检测由每秒保活写触发，取消只清理该请求子树。CLI cwd 为空临时目录，read-only / never approval，禁 shell、apps、plugins、多 agent、web search。
D-005：模型名原样传 -m；不硬编码替换。文本首版，图像显式拒绝。usage 从 CLI turn.completed 取；无 usage 则为 0，不估算收费。
调研：evidence/research/design-cli.md。

## §2 模块与接口
- packages/multi-workers/codex_local.py：CLI、HTTP、输入/结果校验、进程清理。
- agent-team-loop/shared/codex-local.ts：provider 注册、NDJSON 消费和 pi 事件转换。
- index.ts：PM/worker 分支前调用注册。
- 独立 Python/TS 测试与 docs/codex-local.md。

## §3 Function Flow
Environment → optional provider registration → pi context POST /complete → authenticate/validate/capacity → isolated CLI → JSON schema output → validate text/tool requests → pi stream → existing pi tool execution → next request with updated history。
非法请求在 spawn 前失败；CLI 错误/超时变成 error event；断连设置 cancel，finally 清理进程和临时目录。

## §4 Coverage Matrix
| 面 | 正常 | 边界/错误 |
| --- | --- | --- |
| 注册 | PM/worker、既有模型 | 默认关闭、URL/token 非法 |
| 请求 | 文本、工具历史 | 图像、大小、鉴权、满载 |
| CLI | 独立进程、stdin、结构化结果 | 非零退出、超时、取消、未知工具 |
| 返回 | 文本、工具、usage | 截断流、错误事件 |

## §5 Verification Contract
VC-001: 开关关闭 registerProvider=0；开启注册 openai-codex 的本地 streamSimple。Layer: L1; Source: AC-001。
VC-002: HTTP/CLI 替身读到完整 model/context；两请求临时目录不同。Layer: L2; Source: AC-002。
VC-003: tool_calls 转换后参数与原请求相等；未知工具拒绝。Layer: L1; Source: AC-003。
VC-004: 非法鉴权/URL/图像/超大/满载不 spawn。Layer: L2; Source: AC-004。
VC-005: timeout/cancel 后子进程退出；CLI 错误和截断流不生成 done。Layer: L2; Source: AC-005。
VC-006: 文档列完整命令；真实账号 smoke 结果单独留证，不混同替身。Layer: L0/L2; Source: AC-006。

## §6 AC → VC
AC-001 → VC-001; AC-002 → VC-002; AC-003 → VC-003; AC-004 → VC-004; AC-005 → VC-005; AC-006 → VC-006。
