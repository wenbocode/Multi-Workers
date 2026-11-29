# Design: mw-codex-proxy-management
## §0 设计前提锚定
spec_path: .agenticdoc/mw-codex-proxy-management/spec.md
spec_locked_at: 2026-11-06
ac_count: 6
ac_ids: AC-001, AC-002, AC-003, AC-004, AC-005, AC-006
## §1 架构选型
D-001：项目 .mw/codex-local.json 持有 endpoint/token，所有新进程从控制工作区读。否决仅靠环境继承：旧 launcher 无法更新。环境手动模式仍支持。
D-002：本地 provider 独立身份 openai-codex-local，codex 选择重定向到该身份。否决改写共享 OAuth 或伪造 refresh：违反认证隔离。dispatch 记录仍使用 codex 前缀。
D-003：Python 服务管理生命周期及共享统计；TS 非阻塞轮询并提供 monitor 缓存。stop 走鉴权 HTTP drain，不按任意 PID 杀进程。
调研：evidence/research/design-local.md。
## §2 模块划分与接口
codex_proxy.py：项目管理 start/stop/status/check/serve，原子配置和启动锁；复用 codex_local RelayServer。
codex_local.py：鉴权状态、登录检查、drain、请求统计。
shared/codex-proxy.ts：配置、HTTP 诊断、缓存和管理命令。
shared/codex-local.ts：provider 和调用检查、heartbeat watchdog、事件 hooks。
pm/ui-bridge.ts：/mw proxy 分发；autopilot/monitor.ts：状态渲染。
## §5 Function Flow
```mermaid
graph TD
 A["proxy start"] -->|lock| B["load or create config"]
 B -->|offline| C["spawn relay"]
 B -->|online| D["authenticated status"]
 C -->|ready| D
 E["select codex"] -->|configured| F["local provider"]
 F -->|before request| D
 D -->|ready| G["complete with heartbeat and deadline"]
 D -->|failure| H["visible bounded error"]
 G -->|result or error| I["turn end check and monitor"]
 J["proxy stop"] -->|authenticated| K["drain then shutdown"]
```
## §6 Coverage Matrix
| 功能 | 正常 | 边界 | 异常 | 层级 |
|---|---|---|---|---|
| lifecycle | start/status/stop | parallel start/drain | collision/offline | L2 |
| routing | PM/worker | dual root/stored OAuth | invalid config | L1 |
| checks | before/during/after | total timeout | heartbeat loss/auth failure | L1/L2 |
## §7 Verification Contract
VC-001: start twice returns same instance; Source: AC-001; Layer: L2.
VC-002: draining rejects request and completes existing request; Source: AC-002; Layer: L2.
VC-003: PM/worker select local provider with stored OAuth unchanged; Source: AC-003; Layer: L1.
VC-004: offline/auth/heartbeat/deadline failures end in error; Source: AC-004; Layer: L1/L2.
VC-005: monitor reports active duration and health, hooks perform no inference; Source: AC-005; Layer: L1.
VC-006: light vs deep calls differ by exactly one inference; Source: AC-006; Layer: L2.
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
不打印 token/prompt；HTTP 无重定向；状态统计锁保护。CLI 假后端测试不消耗账号额度。
