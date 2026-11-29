# Design
## §0 设计前提锚定
spec_path: .agenticdoc/mw-concurrency-monitor-codex-models/spec.md
spec_locked_at: 2026-11-06
ac_count: 6
ac_ids: AC-001, AC-002, AC-003, AC-004, AC-005, AC-006
## §1 架构选型
D-001 请求状态新增可选 project/taskPath 来源，真实 acquireModelSlot 入口写入；独立 concurrency-view.ts 只读快照和格式化供 monitor/list_tasks/show 使用，避免 UI 内重复计数。否决推测 worker PID/按任务名匹配，跨项目会误归属。
D-002 新 codex-models.ts 将 CODEX_HOME/models_cache.json 可见元数据合并到内置 fallback，白名单解析 slug/display_name/context_window/reasoning，文本能力和费用沿用本地协议限制。否决硬编码 GPT-6 或修改 models.generated.ts；无认证读取。原目录保留避免移除既有功能。/mw proxy models 显式重新注册并显示来源，不要求代理在线。
D-003 validateModelValue 对 codex 优先使用已注册的本地目录；unknown 继续拒绝。session_start 已从同目录注册新模型，worker 路由仍为 codex/。调研见 evidence/research/design-local.md。
## §2 模块
model-concurrency.ts writer；concurrency-view.ts snapshot/rows/worker wait描述；monitor.ts 展示；ui-bridge.ts list_tasks 接线。codex-models.ts 本机目录；codex-local.ts 注册与刷新；dispatch-models.ts 校验。
## §5 Function Flow
```mermaid
graph TD
 A["PM or worker request"] -->|enqueue| B["state with task identity"]
 B -->|read only| C["concurrency snapshot"]
 C -->|valid| D["monitor and list tasks"]
 C -->|unreadable| E["visible unavailable"]
 F["local Codex activation or models command"] -->|read cache| G["validate visible metadata"]
 G -->|usable| H["merge builtin and cache models"]
 G -->|missing or corrupt| I["builtin with diagnostic"]
 H -->|register| J["local registry and dispatch validation"]
 I -->|register| J
```
## §6 Coverage Matrix
| Function | Normal | Boundary | Error | Layer |
|---|---|---|---|---|
| concurrency view | exact/aggregate counts | all projects/unknown attribution | missing/corrupt | L1/L2 |
| worker readback | actual waiting writer | dual root/same names | no attribution | L2 |
| catalog | cache visible GPT-6 | CODEX_HOME/refresh/fallback | hidden/invalid/unknown model | L1/L2 |
## §7 Verification Contract
VC-001: monitor rows contain limit/active/waiting after state change; Source: AC-001; Layer: L2.
VC-002: actual enqueue → monitor/list_tasks identifies task by full path, no other-project match; Source: AC-002; Layer: L2.
VC-003: missing/corrupt snapshots show not configured/unavailable, bytes unchanged; Source: AC-003; Layer: L1.
VC-004: visible cached models register using CODEX_HOME, hidden/invalid ignored, fallback diagnosed; Source: AC-004; Layer: L1.
VC-005: local-only id accepted by dispatch and carried unchanged to fake HTTP complete; Source: AC-005; Layer: L2.
VC-006: actual models command updates registry, no inference and original regression PASS; Source: AC-006; Layer: L2.
## §8 AC → VC 映射表
| AC | VC |
|---|---|
| AC-001 | VC-001 |
| AC-002 | VC-002 |
| AC-003 | VC-003 |
| AC-004 | VC-004 |
| AC-005 | VC-005 |
| AC-006 | VC-006 |
## §9 非功能
monitor 按既有 4 秒采集，只读；新 request attribution 不含 prompt/token。路径匹配遵守平台大小写规则。缓存支持有大小边界的解析、只白名单字段，不导入缓存提示词。纯目录刷新无付费请求，权限仍由 CLI 真请求判定。
