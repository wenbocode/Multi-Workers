# Spec: Bounded recovery for native summary truncation

Key: mw-summary-truncation-recovery
AC Locked at 2026-11-10; user approved the discussed repair and separate key.

## §0 Goal Alignment
来源 .agenticdoc/goal.md（已确立）：长上下文任务可持续，避免 worker 因压缩机制提前停止。
- GC-1: 通过 Extension API/provider wrapper 集成，不修改 pi 核心。
- GC-2: 请求逐次遵循当前预算、认证和并发限制；取消不恢复；不重放任务工具。
- 冲突：无。新 key 独立于另一 PM 正在推进的 mw-worker-thinking-command；依赖已 DONE 的 mw-native-compaction。
- 预期收益：原生摘要一次 length 后可以在同一任务中有限恢复，验证成功前不保存 compaction。

## §1 范围
仅修复摘要 thinking/output 预算与 length/空摘要的有限恢复、保存前守卫和安全诊断。继续复用 pi 原生 compaction 的生成、持久化和上下文恢复。
不修改每条工具结果2000字符策略；不升级依赖、不改共享配置、不构建安装重启、不提交。
调研：evidence/research/spec-runtime.md。

## §2 约束
长度结束无法可靠证明语义完整，采取保守重新生成；不以标题、标点或非空正文猜测完整性。重生最多一次，每次独立重新入槽/检查预算认证。成功摘要 stop 且正文非空才能交给原生保存；纯 thinking 不算正文。

## §3 验收标准
| AC | 描述 |
| --- | --- |
| AC-001 | 在原生摘要继承业务 high、原输出上限8192时，实际摘要请求 reasoning=off，初始输出上限为min(模型上限,max(原额度,16384))；业务请求原参数保持不变。 |
| AC-002 | 在第一次摘要返回length时，单次原生摘要调用最多重生一次；重生请求要求简洁且输出上限为min(模型上限,初始额度乘2)，成功后同一任务继续，工具副作用计数为1。[REVISED @ 2026-11-10: 明确history/prefix分别有界] |
| AC-003 | 在连续两次length或stop但正文为空/纯thinking时，不保存失败摘要，不发送后续业务请求，保留历史并有限结案；正常非空stop摘要才可保存。 |
| AC-004 | 在取消、认证/预算变化或上游error时，恢复不得绕过当前认证/预算/并发控制；取消后不得新增摘要调用，外层错误重试继续使用原生规则。 |
| AC-005 | 在恢复成功或耗尽时，诊断保留尝试次数、实际输出额度、thinking、状态与已知usage安全数字，不泄露正文；已知多次成功恢复用量不丢失且不双计，恢复成功不残留失败状态。 |
| AC-006 | 在离线真实AgentSession与worker夹具下，验证恢复/耗尽/取消及持久化行为；专项测试通过、独立审查及根check结果完整留证，2000字符策略未变。 |

## §4 风险
非空stop不能保证语义无损，沿用原生摘要契约；length一律视为未验证，避免不可靠完整性启发式。提高摘要输出预留可能触发已有硬预算拒绝，必须如实报告。

## §5 记忆前馈
### 可复用资产
_arch_snapshot.md 中context-controller/provider-policies、原生requestCompaction桥、真实AgentSession/worker faux harness、nativeSummaryFailure安全投影。
### 需规避坑点
P-002禁止改共享配置；P-005生产链证据不能仅手写fixture；P-007独立审查短输出；P-008文档同步；P-017根formatter在保护副本运行；B-001先算后写。
