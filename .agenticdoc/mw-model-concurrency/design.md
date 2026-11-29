# Design: mw-model-concurrency
## §0 设计前提锚定
spec_path: .agenticdoc/mw-model-concurrency/spec.md
spec_locked_at: 2026-11-06
ac_count: 6
ac_ids: AC-001, AC-002, AC-003, AC-004, AC-005, AC-006
## §1 架构选型
D-001：公开 ModelRegistry.registerProvider(native wrapper) 包装 stream/streamSimple；原 provider 的认证、目录与传输保留。否决 before_provider_request：异常被 runner 捕获，无法 fail closed。配置 provider 在 session/context/model/compact 事件重检，重复包装用 native provider 标记去重。
D-002：~/.mw/concurrency/state.json 保存 limits 和请求队列，短 O_EXCL 事务 + UUID 临时文件原子替换；不引入中心服务。MW_CONCURRENCY_DIR 可用于隔离测试，所有协作进程必须一致。仅 PID 明确不存在时清理条目；锁故障有界失败、不按 TTL 超卖。
D-003：120 秒等待上界，200ms 检查；队列 FIFO 约束同模型及同平台聚合规则，无关模型独立。配置降低不打断在途，活跃量下降后再准入。调研 evidence/research/design-local.md。
## §2 模块与接口
shared/model-concurrency.ts：规范化 provider/model、状态事务、限额配置、等待/释放、状态输出。
shared/model-concurrency-extension.ts：provider 包装、事件安装、/mw 子命令实现。
index.ts 所有 PM/worker 入口安装；pm/ui-bridge.ts 增加命令分支。文档独立 model-concurrency.md。不修改 pi 核心或 Python launcher。
## §5 Function Flow
```mermaid
graph TD
 A["mw concurrency command"] -->|validate| B["locked config transaction"]
 A -->|invalid| E["visible error"]
 C["PM or worker stream"] -->|configured| D["enqueue request"]
 C -->|unconfigured| F["original provider"]
 D -->|capacity| F
 D -->|full| G["wait with cancellation"]
 G -->|retry| D
 G -->|timeout or abort| E
 F -->|terminal or throw| H["release slot"]
 B -->|show| I["limits active waiting"]
```
## §6 Coverage Matrix
| Path | Normal | Boundary | Error | Layer |
|---|---|---|---|---|
| command | set/show/clear | aliases/wildcards/live change | bad values/corrupt state | L1 |
| coordination | multi process N=2 | independent routes/aggregate | cancellation/dead PID/stale lock | L2 |
| provider | PM/worker runtime | refresh/repeat/tool events | provider throw/error | L1/L2 |
## §7 Verification Contract
VC-001: command readback equals configured integer; Source: AC-001; Layer: L1.
VC-002: concurrent child processes peak <=2 and final active=0; Source: AC-002; Layer: L2.
VC-003: aggregate and exact limits both hold, aliases share counts; Source: AC-003; Layer: L1/L2.
VC-004: aborted/timed out wait sends zero requests, terminal frees slot, dead PID reclaimed, invalid state refuses; Source: AC-004; Layer: L1/L2.
VC-005: actual ModelRuntime stream/streamSimple share limiter across PM/worker contexts, original auth/options/tool events survive refresh; Source: AC-005; Layer: L1.
VC-006: hot changes affect next admission and status has active/waiting, absent config passes through; Source: AC-006; Layer: L1.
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
配置不包含认证/提示词。锁失败可见且不向模型发出请求。PID 重用可能保守保留旧槽位，不按年龄自动误回收活跃请求。独立 CLI 和未加载扩展的程序不受控制；本机账户级而非分布式账号级。
