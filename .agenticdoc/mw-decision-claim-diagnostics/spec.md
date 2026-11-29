# Spec: decision claim diagnostics

> Key: mw-decision-claim-diagnostics
> 创建时间: 2026-11-12T11:01:57+08:00
> 状态: scoped; diagnostic identifiers finalized after research, acceptance scope confirmed by user

## §0 Goal Alignment
来源：`.agenticdoc/goal.md`。本需求服务于多 PM 窗口文件协调的可观测性：让决策提交者能区分 key 字段缺失和当前窗口没有有效认领。
- GC-1：沿用文件协调，不新增调度器。
- GC-2：仅扩展实现，不修改 pi 核心。
- GC-3：保留当前认领与权限校验，诊断不得自动抢占、写索引或放行。
- 冲突：无。
- 预期收益：构造认领无效情形时，工具明确报告原因与安全下一步；原有效认领的决策行为不变。

## §1 功能概述
用户明确分工：另一个窗口负责方案第1项认领逻辑；本窗口只做第2项错误提示。原 `mw-decide-window-controls` 的正式QG/签收/DONE暂停，须等用户通知第1项完成才能继续。

### 核心场景
PM已传key但其索引行idle；没有本窗口active claim；key属于其他窗口；多个匹配导致歧义；索引不可读/损坏；有效认领正常调用。错误应说明不是往审核正文补meta.key，不自动重试或夺取认领。

### 不包含
不改IndexStore.claim、认领降级规则、Python框架/服务、权限判据、真实DP配置、真实QG/sign、部署/构建/安装/重启/提交。只为已有拒绝增加诊断，不以错误提示修复认领。

## §2 业务约束
TypeScript扩展与离线vitest/faux provider。保持available=false和既有fail-closed拒绝行为；诊断为本地可观察事实，不输出凭证、绝对路径、原始异常栈、其他key的完整索引。共享脏文件必须做最小增量，保存已有修改。check采用受控保护副本，禁止根目录全仓write格式化并发窗口文件。

## §3 验收标准（AC）
| AC 编号 | 描述 |
|---|---|
| AC-001 | 在PM请求key对应idle/缺失/其他窗口持有、没有本窗口active claim、歧义或索引读取异常的构造条件下，决策工具给出可区分的原因和安全下一步，不再只有meta.key缺失提示；全部拒绝available=false。索引缺失、空或损坏行被既有读取器忽略而无法区分时，明确报告不可判明，不猜具体原因。 |
| AC-002 | 在上述认领拒绝条件下，ask和已知决策receipt在本地阻断，决策/签收/生命周期子进程调用数均为0；索引和原权限策略无写入或放宽。 |
| AC-003 | 在唯一有效本窗口active claim或合法worker身份条件下，原决策/receipt身份和行为保持一致；worker越权仍拒绝，新增诊断不提供伪造meta入口。 |
| AC-004 | 在源码交付条件下，新增/改动测试全部通过且相关旧回归无新增失败；独立复核检查实际改动与拒绝副作用；不运行真实QG/部署，原交付等待用户通知。 |

## §4 风险与未决项
需调研具体诊断字段与状态码，避免诊断重复实现授权规则或把读取失败误报无claim。认领逻辑本身由新窗口处理，本key只读该文件；若外部窗口修改decision-tool.ts/decide-policy.ts，应先协调写面。阶段文档PM串行维护。RQ1建议只读解析导出会触及index-store.ts，PM否决此额外写面；以readAll单次结果提取诊断，保留无法区分的缺失/空/损坏状态，禁止编造精度。

## §5 记忆前馈
### 可复用资产
复用_arch_snapshot中的IndexStore文件事务、现有决策材料入口、faux harness、advance_phase/audit_phase；保留runAskDecision和身份校验，不重建决策或认领系统。
### 需规避坑点
P-011索引是身份权威，不按pm-state镜像判活；P-017根check带write，必须保护副本；P-025机器证据需可定位；P-026派发卡必须完整且种子有path:line；P-006验证标记使用process.stdout.write；B-001禁止先截断后求值。

## 并行性分析
SPEC/DESIGN共用两项互不重复的研究：RQ1核对授权拒绝和诊断的最小实现边界，RQ2核对错误消费面/测试/副作用证据。唯一证据文件各异，研究与产品写入隔离；PM串行汇总spec/design。编码因decision-tool与诊断接线耦合，只派一个写者；独立复核等待实现冻结。
