# Design: mw-workspace-config-gate
## §0 设计前提锚定
spec_path: .agenticdoc/mw-workspace-config-gate/spec.md; spec_locked_at: 2026-11-13; ac_count: 5; ac_ids: AC-001, AC-002, AC-003, AC-004, AC-005。

## §1 决策
D-001：复用两语言 resolver 的 source=default，增加派发专用配置校验，不能改变普通查询语义。拒绝第二 marker（首次也会漏）及 prose 模式解析（不可靠）。见 evidence/research/design-dispatch.md。
D-002：门禁必须早于 write-face 判定、任务/profile 写入及队列落盘；复用配置错误通道。single 明确 mode/active，dual/partition 完整 env 激活保留。错误不能自动降级 single。

## §2 模块
TS target-config.ts 暴露派发专用解析，task-dispatcher.ts 在共享队列锁内、读写面之前调用；通用 workspace-write-face.ts/worker 解析保持可查询默认。Python 的 workspace_dispatch.py 封装同一原始 resolver 和错误类型，由 autopilot/dispatch.py 的现有 try/except 调用。配置快照供写面和profile共同使用；Python锁等待及TS异步能力探测后复验配置，丢失或改变即拒绝。

## §5 Function Flow
PM / conductor → 解析工作区 → source=default 时 TargetConfigError 并拒绝 → 显式配置时原有写面检查 → 异步/锁等待后的配置复验 → profile/任务及队列事务。失败时Python不创建worker目录，两个低层派发API不改变既有任务或队列；Python允许既有审计事件。PM前端可预先生成任务书，门禁不对该既有前端文件准备流程作原子性承诺。

## §6 Coverage Matrix
| 场景 | 覆盖 | 层级 |
| --- | --- | --- |
| dual/partition 首次缺失和删除 | 两真实派发 API + 字节快照 | L1 |
| 空/注释/空映射/无关字段 | 两入口拒绝，错误定位 | L1 |
| 显式 single/dual/partition 与 env | 成功入队、profile/根正确 | L1 |
| 查询 default、坏配置和不完整 env | resolver 及派发反例 | L1 |
| 质量/静态检查 | 独立复核与 npm run check | L0/L1 |

## §7 Verification Contract
VC-001: 缺配 dual/partition 两入口拒绝且任务/队列快照相同。Layer: L1. Output: [VERIFY] VC-001: missing-config=blocked side-effects=0. Source: AC-001。
VC-002: 空配置矩阵拒绝且错误包含根/路径/模式/来源/修复方法。Layer: L1. Output: [VERIFY] VC-002: implicit-default=blocked. Source: AC-002。
VC-003: 显式三模式与有效 env 激活可派发，坏配置拒绝。Layer: L1. Output: [VERIFY] VC-003: explicit-modes=pass. Source: AC-003。
VC-004: 查询 default 保留且文档初始化提示一致。Layer: L1. Output: [VERIFY] VC-004: query-default=preserved. Source: AC-004。
VC-005: 定向回归、全仓检查与独立复核留存原始日志。Layer: L0/L1. Output: [VERIFY] VC-005: validation=recorded. Source: AC-005。

## §8 AC → VC 映射
| AC | VC |
| --- | --- |
| AC-001 | VC-001 |
| AC-002 | VC-002 |
| AC-003 | VC-003 |
| AC-004 | VC-004 |
| AC-005 | VC-005 |
