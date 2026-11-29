# Spec: DP 可选辅助下的 PM 自主推进与结案

> Decision signoff: required

## §0 Goal Alignment

DP 离线期间，PM 在原授权内推进到真实验收和结案。沿用原 key、认领、能力和独审门禁。预期收益由同程离线结案及负例零越权判定。

## Acceptance Criteria

| AC | 可观察结果 |
|---|---|
| AC-101 | Windows 同一离线运行通过公开派工、两个独立来源补证、Worker 实际执行、独审 QG、本地 followup、正式签收和隔离 Done。缺独审、证据漂移或缺外部授权时对应入口拒绝。 |
| AC-102 | 八个 active DP 各有可追踪的反馈、实际 owner、动作和结果。Worker 自评由当前 Worker 执行。相同异常按行为验证，保留角色、闭集选择和路由边界。 |
| AC-103 | 错 claim、父取消、用户停止、过期来源以及签收或派工确认丢失均保留作用范围。核对真实效果，重复派工或重签次数为零。外部授权缺失时独立工作仍能执行。 |
| AC-104 | 派工在队列锁内从同一父预算一次划出固定步骤和费用。Worker 在工具执行前强制限额及派工时确定的绝对截止时间。子卡超额或过期动作数为零，父耗尽后无新队列行。未用额度永久保留扣减，重复终态和重试均不增加可用额度。 |

[修订映射](evidence/replan-r3/mapping.md)
### 可复用资产

复用 type-fallback、decide-policy/registry、ui-bridge 派发门、decision-followup 绑定/原子写、PM_CONTINUE_HINT/triggerTurn、ack_worker_result、worker 看门狗/真实终态、独立 review/QG 流程、gate policy 和唯一 sign writer。当前任务状态与 pm-state 负责窄恢复，不重造调度器。

### 需规避坑点

P-005/P-023：新增来源须有真实写者和所有适用消费者；P-012：保留失败来源及原文；P-011：claim 不以模型参数自证；P-026/P-033：卡片与实际执行一致；B-001：先核前置再写。特别避免把“返回 next”“worker done”“写了本地选择”“文档覆盖率100%”等同于真实完成。


