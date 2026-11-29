# Design: failed assistant attempts are not executable tool batches

## Function Flow
历史保留error/aborted → MW completeContextGroups把该assistant视为独立非执行消息 → 后续成功toolCall严格匹配results → 同一预算计划native → pi原生持久化/续行。真实未完成批次仍拒绝。

## 实现
仅shared/context-checkpoint.ts的completeContextGroups建立pending map时排除stopReason=error/aborted的toolCall；不改内容、存盘、序列化、摘要算法/预算或pi内核。不得普遍忽略缺失result，不跳过length，不合成工具结果。若error后出现孤立toolResult仍拒绝。
真实AgentSession回归要驱动pi原有自动retry（第一个失败response携带edit toolCall但绝不执行），retry后的业务工具完成再超过MW触发线，真正compact和续行；所有副作用各一次、无隐藏user和提前退出，原失败历史仍在。

## Coverage Matrix
| AC | VC | 路径 |
| --- | --- | --- |
| AC-001 | VC-001 | error/aborted历史工具调用独立；后续native规划成立 |
| AC-002 | VC-002 | 成功/length缺结果、重复、孤立结果保持拒绝 |
| AC-003 | VC-003 | 真实retry→工具结果→native→同prompt完成，历史与副作用 |
| AC-004 | VC-004 | 实际UE故障前leaf只读重建，分组及规划通过 |
| AC-005 | VC-005 | 独立审查、定向/生命周期及保护副本根check |

## Verification Contract
VC-001: error/aborted含toolCall后正常组可计数、plan非空且输入历史对象字节不变。L1。
VC-002: stop/length缺结果、重复/孤立result仍抛错；不得放行真实未完成批次。L1。
VC-003: faux真实session至少一次原生compaction及最终业务完成；失败edit调用0次、成功业务工具1次、原错误entry仍存在，原prompt等待。L2。
VC-004: 对真实session故障前e9deebc5只读执行pi重建及MW helper，分组PASS、预算512000及trigger299008不变，native规划成立；不写session/项目文件。L2。
VC-005: 非作者独立复跑断言；npm run check全输出通过或明确既有诊断；原生参数/旧成功生命周期回归不变，不commit。L0/L2。

## 写面与职责
W1实现者独占helper、新独立回归test/extensions/agent-team-loop-context-retry-history.test.ts及必要CHANGELOG一条；先红后绿，完整读文件，不碰原native-summary新修复或core。W2非作者独立review、原会话只读重放、保护副本check由PM组织；任何新缺陷证实后回原作者。当前节点产品实现可独立派给内置agent，PM维护流程和实际证据。
