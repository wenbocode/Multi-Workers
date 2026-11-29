# Spec: MW triggers native pi compaction

> Key: mw-native-compaction
> 用户2026-11-10明确授权：按完整复用pi compact方案修改，MW保留预算与触发，PM与worker续行不重复工具。

## §0 Goal Alignment
来源 .agenticdoc/goal.md，已确立。
- 对齐：消除MW重复摘要实现导致的任务中断，使PM/Worker长任务可持续。
- GC-1：优先通过Extension API接入，不fork或修改pi核心；若公开API无法证明满足，先报告边界，不用私有patch冒充完成。
- GC-2：任务隔离、配置来源、写面与文件协调不变。
- 冲突：无；可行性研究先验证原生生命周期，再实施。
- 用户本轮明确批准单次例外：允许最小pi核心公开生命周期接口，不改摘要算法、不改Agent内核；先不构建安装。此记录覆盖GC-1中本次核心接口限制，锁定AC保持原文。
- 预期收益：真实AgentSession产生原生compaction条目，自动继续工具后的下一请求，既有工具副作用计数严格为1。

## §1 范围
替换MW受管JSON摘要/自定义checkpoint生产路径，完整复用pi原生压缩的生成、持久化和活动上下文恢复。MW负责配置预算、触发、请求前检查以及worker安全结案。PM/worker均覆盖，每完整工具批次后的下一请求边界可触发。
继承上一key安全诊断资产，但不再要求六字段JSON；保留手动compact及原生overflow恢复。兼顾print/RPC/TUI生产生命周期，不以额外用户重发或worker进程重启作为自动续行。
不提交、安装、重启共享服务、修改用户凭据/全局settings或做真实付费模型验证。源码替换及所需定向测试/文档在授权内。

## §2 约束
压缩失败、用户取消、无进展、仍超预算必须有限停止；不无限摘要、不重放业务请求或工具、不扩大窗口。真实session/worker生产测试为必要验收，纯mock callback不足。新诊断不持久化原始上游秘密。
原生压缩参数与MW策略的职责必须明确，配置不能静默无效；设计明确旧字段处理，不自动写共享配置。

## §3 验收标准
AC Locked at 2026-11-10，依据用户明确选择方案和实施授权。

| AC | 描述 |
| --- | --- |
| AC-001 | 在达到MW阈值且开启自动压缩时，实际生成pi原生compaction条目并重建活动上下文，业务路径不再生成MW六字段摘要/checkpoint。 |
| AC-002 | 在PM完整工具批次后触发压缩时，原prompt生命周期等待压缩及后续任务完成，无需用户重发，副作用工具执行次数=1。 |
| AC-003 | 在真实worker相同场景，压缩期间不产生done/failed/needs-clarification或phase推进，最终按业务结果结案，副作用工具执行次数=1。 |
| AC-004 | 在长工具结果使下一请求超过阈值或输入预算时，发送业务前先处理压缩/拒绝，不能发送超预算业务请求或拆开未完成工具批次。 |
| AC-005 | 在自动压缩关闭、固定上下文超预算或配置无效时，仍按原预算拒绝规则停止且不偷偷调大配置，不产生摘要调用。 |
| AC-006 | 在原生压缩失败、取消或无进展时，有界停止且无后续业务请求/工具重放；用户取消不触发自动恢复。 |
| AC-007 | 在手动compact、原生overflow及MW触发交错时，无递归/并行重复压缩，手动功能保留；原始会话历史可追溯，resume加载原生压缩状态。 |
| AC-008 | 在排队后配置/认证/模型变化时，仍重新读取并检查真实请求预算、独立并发槽和认证，无预算或并发控制旁路。 |
| AC-009 | 在原生压缩成功或失败时，usage沿原生计量来源不双计；保留已有历史MW usage读取，不把控制消息误计为业务。 |
| AC-010 | 在失败需要展示原因时，安全诊断与状态可区分，未泄漏API key/URL/body/stack/任务秘密；无法识别保持unknown。 |
| AC-011 | 在真实PM和worker的离线生产夹具下，验证多工具批次、用户取消、失败、恢复及至少两个压缩周期，print/RPC不会提前退出。 |
| AC-012 | 在完整实现和独立复核后逐AC留证，保护副本执行npm run check并披露既有失败；文档明确原生/MW职责、配置变化及未安装事实。 |

## §4 风险
ctx.compact会abort且仅回调返回，错误调用位置可死锁或让worker提前退出；原生auto compaction仅特定边界执行。必须先验证可行接线。自动摘要预算/trigger与原生参数的语义不同，不能将旧字段静默丢弃。

## §5 记忆前馈
### 可复用资产
_arch_snapshot.md §1.8 的context-policy/context-budget/provider-policies、worker终态桥、usage.py原生compaction读取；上一key安全投影与真实runtime/session/worker夹具；pi原生compact/SessionManager持久化。
### 需规避坑点
P-002不改共享凭据/settings；P-005/P-023生产路径证据而非手写fixture冒充接线；P-007有界分工报告；P-008职责变更同步文档；P-017只在保护副本执行全仓formatter；B-001先算后写并回读。
