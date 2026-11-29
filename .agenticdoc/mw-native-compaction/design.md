# Design: native pi compaction at safe boundaries

## §0 设计前提锚定
spec_path: spec.md; spec_locked_at: 2026-11-10; ac_count: 12。
用户已批准core-bridge-proposal的最小核心例外并要求直接实施；生成参数由pi接管，MW保留预算/开关/触发。引用research/design-native-lifecycle.md与spec-feasibility.md、review-preimplementation.md。

## 架构选型
D-001 采用通用typed requestCompaction安全边界请求；否决ctx.compact+嵌套send续行：真实print反例证实依赖listener顺序。
D-002 AgentSession复用现有原生compact执行体，公开manual compact仍先abort；边界请求不abort当前run。首请求前与完整tool batch后消费队列，并把原生重建的messages返回现有prepareNextTurn snapshot。禁止改packages/agent循环、伪造overflow、注入隐藏user/error或另开run。
D-003 核心通用接口只携带生命周期请求/回调，不依赖MW模块或携带MW生成覆盖；使用pi当前原生配置、thinking、retry、提示词、持久化及事件。明确request不受pi自动enabled挡住，但MW自己先查enabled。
D-004 MW在before_agent_start及完整turn_end评估预算/触发，provider最终复核硬预算/当前认证/并发。压缩期间的native signal独立识别，无递归。callback对实际压缩后上下文复核progress/预算，可拒绝继续；失败、父取消不恢复；无未完成工具批次压缩。
D-005 MW原有target/keep/maxSummary/time字段明确标注pi接管、设置这些字段明确拒绝并给原生入口，保留读取旧配置文件而非静默当生效；不自动写真实配置。业务不再产生受管JSON摘要/checkpoint；历史usage统计保留。
D-006 安全错误投影在MW摘要provider/回调边界完成，原生usage正常持久化，不新增重复MW计量；失败未知usage不可虚造已知0。新接口异常不得变成任务成功，worker在同run最终settled按typed失败处理。

D-007 执行期真实边界修复：原生findCutPoint在最新toolResult超过keepRecent且其后没有可用切点时退回首条，导致Nothing to compact。为已授权安全边界接入补最小回退：保留所属assistant及其完整工具批次，摘要更早历史；不得通过增大pi keepRecent设置或调测试数据掩盖。仅修切点边界，不改摘要生成算法、提示词或参数来源。证据evidence/W3-native-cut-finding.log，先由W1核实精确修改再独立复验。

D-008 phased-worker生命周期必要补充：真实runPrintMode证明既有phase的void扩展续行可先于phase任务返回并dispose，见W3-phase-print-initial.log。核心需把settlement期间显式启动的扩展子续行纳入原prompt等待，按真实父子Promise归属join，不用全局Promise集合等待自身，不靠waitForIdle时序或延迟掩盖。仍保留原phase新run语义，压缩本身不新增run；不改phase决策或Agent内核。

## Function Flow
```mermaid
graph TD
    A["首请求或完整工具批次"] --> B["MW预算与触发检查"]
    B --> C["请求安全边界压缩"]
    C --> D["pi原生生成和持久化"]
    D --> E["MW进展和预算复核"]
    E --> F["同run使用新上下文续行"]
    B --> G["硬预算拒绝"]
    D --> H["失败或取消终态"]
    E --> H
    F --> I["业务完成后统一结案"]
```
节点条件：B未达阈值直接业务请求，关闭但超预算走G；C只消费一次请求；D成功到E，异常/父取消到H；E无进展或仍超预算到H；F保留已完成tool结果不重放工具。所有退出均由原prompt等待，print/RPC不另设定时续行。

## 模块与写面
W1核心：agent-session.ts与extensions/types/runner/loader必要绑定，自有core request测试。
W2 MW：context-controller/extension/provider-policies、worker必要桥、现有context相关测试更新，保留安全投影和预算公共资产。
W3生产链：单独native-compaction-lifecycle测试，真实AgentSessionRuntime、print/RPC、worker，不与W2改同文件。
W4：独立review/QG及保护副本check，不能用测试作者自验冒充独立审查。

## Coverage Matrix
| AC | VC | 路径 |
| --- | --- | --- |
| AC-001 | VC-001 | 原生compaction产生；MW自定义生产路径不再调用 |
| AC-002 | VC-002 | PM同prompt等待、已完成工具各1次 |
| AC-003 | VC-003 | 真worker压缩中不exit/phase，最终只结案一次 |
| AC-004 | VC-004 | 大tool结果下一请求前压缩/拒绝，完整批次不可拆 |
| AC-005 | VC-005 | disabled/invalid/fixed-budget拒绝且摘要0调用 |
| AC-006 | VC-006 | 原生失败/cancel/no-progress有界0续行业务 |
| AC-007 | VC-007 | manual/overflow交错、原始历史与resume |
| AC-008 | VC-008 | 排队/模型/策略/认证变化重新复核和并发槽 |
| AC-009 | VC-009 | 原生usage单计、历史MW usage可读 |
| AC-010 | VC-010 | 新失败安全投影、秘密不落盘、unknown不伪造 |
| AC-011 | VC-011 | 两周期/多工具、真实print/RPC及取消/失败 |
| AC-012 | VC-012 | 独立审查/保护副本根check/文档/未安装 |

## Verification Contract
VC-001: 原生compaction条目>=1，运行期间MW checkpoint和managed-summary usage新增数=0。Layer:L2。Source: AC-001。
VC-002: 原prompt返回晚于最终异步settled，各tool side effect=1，无额外user。Layer:L2。Source: AC-002。
VC-003: 真worker压缩时run保持running、最终exit一次，phase只业务完成后推进。Layer:L2。Source: AC-003。
VC-004: 超阈值长tool后业务provider入参满足inputBudget，无孤立toolResult。Layer:L2。Source: AC-004。
VC-005: disabled/invalid/fixed-budget时摘要调用0，不改模型/配置。Layer:L1。Source: AC-005。
VC-006: error/cancel/no-progress后业务调用0，原取消语义保留。Layer:L2。Source: AC-006。
VC-007: manual可用、无并发递归，重新打开SessionManager取原生压缩状态。Layer:L2。Source: AC-007。
VC-008: 排队后policy/auth/model变化仍检查实际request，已占槽不递归。Layer:L2。Source: AC-008。
VC-009: 原生compaction usage读一次，历史MW统计回归通过。Layer:L2。Source: AC-009。
VC-010: 恶意upstream sentinel不出现在新诊断/持久化，category固定白名单。Layer:L1。Source: AC-010。
VC-011: 至少两个原生周期、多工具计数各1，真实print/RPC original run等待。Layer:L2。Source: AC-011。
VC-012: 完整check日志、逐AC独立审查与源哈希证据完整，未build/install。Layer:L0。Source: AC-012。

输出证据为每项VC对应实际断言和原始日志，不用总测试数量代替覆盖。边界请求具体签名由W1/W2先固定，符合以上职责才能实施；改变AC必须另行受控记录。
