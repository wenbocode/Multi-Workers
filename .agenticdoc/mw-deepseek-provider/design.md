# Design
## §0 设计前提锚定
spec_path: .agenticdoc/mw-deepseek-provider/spec.md
spec_locked_at: 2026-11-08
ac_count: 4
ac_ids: AC-001, AC-002, AC-003, AC-004
## §1 架构选型
D-001 新 shared/deepseek-provider.ts 从控制项目读取 .mw/deepseek.json，缺失 no-op；schema 小且严格。调用现有 deepseekProvider 模板及 pi.registerProvider，仅覆盖 baseUrl/models，保留原生认证。flash 使用原 flash 模板并补官方 id、图像能力和 effort 映射；pro 保持 text-only。成本为已有估算，不新增币种推算。
D-002 providers.json 的 deepseek 凭证链补 ~/.pi/agent/auth.json deepseek.key，同步 mw_common fallback。保留旧 port route（服务外部 CLI 用），pi launcher 已专门直连，不改其控制流。
D-003 index.ts 在 PM/worker 分支和并发包装前注册。依赖顶层 import，不改生成模型表、不引入新依赖、不自动改角色。
## §5 Function Flow
project or PI_WORKER_TASK → controlRoot → config validation → native templates → pi.registerProvider → PM/worker ModelRuntime → native OpenAI stream；凭证 env→pi auth→launcher isolated env。
## §6 Coverage Matrix
| Path | Coverage |
|---|---|
| missing/valid/invalid config | TS fixture |
| PM/dual worker registration | real ModelRuntime |
| tool turn + reasoning/cache | fake fetch SSE, no network |
| credentials env/file/missing | Python real resolver + launcher |
## §7 Verification Contract
VC-001: runtime accepts both configured models and streams text/tools/reasoning/cache with native adapter; Source: AC-001; Layer: L2.
VC-002: shipped credential chain env-first, file fallback, missing fails; direct argv and credential strip; Source: AC-002; Layer: L2.
VC-003: malformed/unsupported configuration rejected and dual root resolves to control; Source: AC-003; Layer: L1/L2.
VC-004: actual config and sample match, usage documented; targeted regression and checks; Source: AC-004; Layer: L1/L2.
## §8 AC → VC 映射表
| AC | VC |
|---|---|
| AC-001 | VC-001 |
| AC-002 | VC-002 |
| AC-003 | VC-003 |
| AC-004 | VC-004 |
