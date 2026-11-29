# Design: decision claim diagnostics

## §0 设计前提锚定
- spec_path: `.agenticdoc/mw-decision-claim-diagnostics/spec.md`
- spec_locked_at: 2026-11-12T11:18:00+08:00（用户确认范围；基于RQ1明确不可判明边界）
- ac_count: 4
- ac_ids: AC-001, AC-002, AC-003, AC-004
- 并行分析：SPEC/DESIGN复用RQ1边界与RQ2消费面证据，产品写面与另一窗口index-store/Python认领互斥隔离；本key一个编码写者，复核依赖冻结。

## §1 架构选型
### D-001 一次判定同时返回诊断
采用RQ1方案1的受限版：decide-policy中新增结构化inspectPmClaim，现有claimedPmKey保持string|undefined外观并委托；权限谓词、normalizeKey、keyNameRefusal和精确claimId比较必须保持。boundKey的PM分支取结构化结果；worker/unknown分支保持原identity。ask/receipt拒绝结果加claim诊断字段和安全固定提示，JSON单行和available=false不变。
否决拒绝后重新读索引诊断：原因可能与拒绝快照不一致，且复制授权规则。
调研：evidence/research/spec-diagnostic-boundary-20261112.md。

### D-002 禁止触及其他窗口文件
不采纳RQ1建议的index-store只读解析导出：即便只改export，也与另一窗口同文件写者冲突。只用既有IndexStore.readAll单次调用的rows或catch；返回0行时只能称index-empty-or-unparseable（也可能缺文件），提示无法区分缺失/空/损坏，不再调用read/stat/exists补推断。不改变readAll容错，不新增严格解析器，不让旧可接受状态变拒绝。可读的部分损坏若剩余有效行可授权，保持旧接受行为。

### D-003 输出与安全
只暴露稳定原因码、固定说明与安全下一步，最多本请求row status；不输出foreign ClaimId、其他key列表、绝对路径/异常栈。保持原input-incomplete和blocked-ask-human不变，但claim专用拒绝移除missing_fields中的meta.key，改为claim_diagnosis独立可选字段（reason/message/recovery），明确meta.key是本地身份核验未成立，不是material漏填。不得修改unavailable默认载荷；只有ask/receipt的claim拒绝分支附加诊断，pm-select-type严格三键返回不变。同步工具description/guidelines排除claim诊断的材料补字段重试，保留通用no-guessing directive。提示本轮停止并上报blocked；不得自动重试、强制接管、自动写索引、补meta或更换CLI绕过。用户授权正常切换后可由正常流程继续，不由诊断执行恢复。

## §2 核心结构
现有IndexStore.readAll（不改）→ inspectPmClaim（单一权限谓词和原因）→ claimedPmKey兼容返回值及decision-tool的bound身份结构。已有triage/type-fallback只读claimedPmKey值，不改变分支。诊断仅输出，不进入模型material或元数据schema。

## §3 模块划分
允许产品：shared/decide-policy.ts、pm/decision-tool.ts。优先新增test/suite/decision-claim-diagnostics.test.ts避免改共享大测试；必要仅最小更新decision-context-agent-materials测试。CHANGELOG仅当前Unreleased追加，不改已发布内容。不改ui-bridge、index-store、Python、core、guard、dist、配置。

## §4 接口与集成
inspect返回判别联合：成功key；失败cause和固定recovery。claimedPmKey委托只返回成功key。诊断名由编码者统一为稳定literal union（例如key-not-found、key-inactive、foreign-owner、no-active-claim、ambiguous-claim、invalid-key、index-unreadable、index-empty-or-unparseable、worker-key-mismatch/unknown-role）；精确命名必须测试锁定且报告列明。
ask与已知receipt在原调用runAskDecision/writeDecisionLifecycle之前拒绝并输出同类诊断。worker使用task卡身份，不错误宣称需要PM claim。合法正常路径不新增诊断泄漏。

## §5 Function Flow
```mermaid
graph TD
    A["Ask or known receipt"] --> B{"Worker identity?"}
    B -->|yes| C["Original card identity check"]
    B -->|no| D["Read PM claim once"]
    D --> E{"Original authorization predicate passes?"}
    E -->|yes| F["Original decision or receipt execution"]
    E -->|no| G["Local refusal with reason and safe next step"]
    C -->|valid| F
    C -->|invalid| G
    G --> H["Stop with zero decision children and zero index writes"]
```

## §6 Coverage Matrix
| 功能 | 正常 | 边界 | 异常 | 层级 |
|---|---|---|---|---|
| PM身份 | 唯一self-active且key唯一 | 大小写/空白与旧值相同、多self显式key | idle/done/foreign/no claim/duplicate/invalid/IO | L1 |
| Worker | 合法卡自有key | 无PM索引照常 | 错key/unknown role/越权 | L1 |
| Ask/receipt | 原模型/receipt替身调用 | 已知decision后claim丢失 | 0 runner/0 sign/0 lifecycle及索引字节不变 | L1 |
| 索引 | headerless/标准头 | 空/缺失/不可解析说明unknown | read throw不泄漏exception | L1 |
| 输出 | 原成功身份 | 单行JSON、原reason分类保留 | 原因码、固定恢复说明、不建议自动抢占 | L1 |

## §7 Verification Contract
VC-001: 每种认领拒绝输出精确原因及非material解释；缺失/空/损坏不可区分时输出显式unknown边界，available=false。Layer: L1。Output: [VERIFY] VC-001: claim_diagnostics=pass。Source: AC-001。
VC-002: 拒绝ask和已知receipt的runner/sign/lifecycle调用总数=0，索引字节不变；每次判定读取readAll次数=1。Layer: L1。Output: [VERIFY] VC-002: refusal_side_effects=0。Source: AC-002。
VC-003: 对旧谓词的多种rows/requested组合，claimedPmKey结果完全一致；合法PM/worker和越权回归通过。Layer: L1。Output: [VERIFY] VC-003: authorization_equivalence=pass。Source: AC-003。
VC-004: 定向测试、受控副本npm run check及非作者独立复核留实际命令/日志/退出码，原key未重试QG/sign且未部署。Layer: L0/L1。Output: [VERIFY] VC-004: targeted_regression=pass。Source: AC-004。

## §8 AC → VC 映射
| AC ID | 对应VC |
|---|---|
| AC-001 | VC-001 |
| AC-002 | VC-002 |
| AC-003 | VC-003 |
| AC-004 | VC-004 |

## §9 验证与非功能
具体文件显式vitest，不跑全套/真实provider；faux provider与注入runner，遇索引变化时只在隔离fixture构造。新增测试必须运行。Biome只允许本次文件写格式化；PM保护副本根check保存全部输出，不回填他人代码。独立复核只写报告及证据，不改产品。原key正式QG/签收停等用户；本key源码验证不冒充已加载。

## §10 决策记录
接口复用/一次读来自RQ1；不改index-store由用户分工与同文件单写者约束决定。RQ2已完整吸收：evidence/research/spec-consumers-tests-20261112.md。采纳独立可选诊断、移除误导missing_fields、保留默认unavailable及fallback/retry早退。否决其裸跑根./test.sh建议（本机已知Windows环境约束）及任何index-store写面。
