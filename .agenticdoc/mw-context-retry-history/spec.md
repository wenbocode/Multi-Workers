# Spec: failed retry history must not suppress native compaction

## §0 Goal Alignment
对齐goal.md长任务持续执行及不修改pi核心约束；修正MW历史工具批次判断与pi失败重试语义差异。预期收益：失败响应中未执行的工具调用不再使后续自动压缩长期失效；已执行工具不重放。

## 范围与约束
用户报告UEPerformanceFlow的MW_CONTEXT_POLICY:INPUT_BUDGET。只读实际会话确认2026-11-11 00:57估算374158/B373760，触发线299008；00:48失败assistant(error)残留edit调用而无result，pi重试移除内存失败响应，MW却从原始历史读回并判INCOMPLETE_TOOL_BATCH。当前已部署核心/扩展同哈希，新会话已有多次native成功，非简单旧版本或512k配置失效。
最小修复MW分组工具：error/aborted响应的toolCall未执行，不建立待匹配工具组；成功/length响应和真实toolResult仍严格配对。保留原始历史、预算、参数、重试及父取消语义；不伪造结果，不执行UE业务，不改其文件或共享配置。定向离线验证后交付修复；不自动commit。

## 验收标准
- AC-001：历史error/aborted含未执行toolCall，后续完整业务批次仍能计划native压缩，原始对象不改。
- AC-002：真正缺失/重复/孤立工具结果仍被拒绝，成功及length工具批次不被跳过。
- AC-003：真实AgentSession离线provider失败带toolCall后自动retry，MW后续native压缩及同任务续行成功，副作用工具次数=1；现有PM/worker生命周期回归通过。
- AC-004：只读实际UE历史重放分组与预算规划，故障根因闭合；不改真实session、UE文件或配置，不发送真实模型请求。
- AC-005：独立复核及完整npm run check留证，源码生成和历史保留职责明确；不绕过硬预算，不自动提交。

## 记忆前馈
### 可复用资产
复用_arch_snapshot.md的ContextController、completeContextGroups、原生requestCompaction和真实AgentSession/harness/faux；复用上一key的PM/worker print生命周期回归。
### 需规避坑点
P-005/P-023用真实生产链证明，不以helper绿代续行；P-002不改共享配置；P-017完整check在保护副本；B-001先算后写并回读。保留失败历史，不把预算扩大作为修法。
