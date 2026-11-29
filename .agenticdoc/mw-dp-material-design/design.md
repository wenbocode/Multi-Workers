# DP material 独立设计稿

状态：供用户评审的 v1 设计；未实施，未更改旧合同或在途任务。

## 设计对象

当前问题是材料生产没有定义语义。把任务卡context填进task_goal、把要求全文和历史压缩串填进几个string，再装进JSON，不能产生合格决策材料。本设计从每个DP要区分的结论倒推输入，旧task_goal/task_requirements/task_deliverables/pm_decision_background/worker_execution不作为新模型合同透传。

设计交付包括：八DP逐属性字典、每层生产者与来源、请求组装、材料质量检查、文件证据选取、缺失处置、与选项/continuity的接口，以及Bearing历史输入的转换样例。本文字段名与结构均是提案，不代表已批准的新schema。

## 三种产品与责任

| 产品 | 谁产生 | 内容与用途 | 是否进入模型 |
| --- | --- | --- | --- |
| 来源包 | 框架读取器，在现有身份/读范围/预算内 | 已确认目标/验收范围、任务定义、运行结果、独立审查、gate条件、剩余资源；保留原件定位/版本/哈希及观察时间 | 不整体发送 |
| 准备稿 | 当前PM；worker专属DP由当前Worker | 按该DP字典写事实、提案、未知与所需证据，逐条绑定来源；完成相关性复核 | 不整体发送 |
| 冻结请求材料 | 框架按已注册DP投影器生成 | 本次问题所需的结构化事实、业务约束、必要证据正文；模型只判断这些材料 | 是；与真实请求一起完整保存 |

框架不从长日志自动推断目标，也不声称用正则验证了语义。PM/Worker负责语义准备，框架负责来源可访问/版本/类型/关联、闭集、预算和冻结。无需额外隐式摘要模型：语义准备发生在Agent已有正常准备环节，确定性读取与渲染由代码完成。

准备稿复用现有决策本及其快照，不另建决策数据库、权限配置源或后台调度服务。

### 本地字段溯源记录

每个拟发送属性及需要独立核对的数组项都记录一条field_sources；不存在“整包给一个路径就算所有字段有依据”。最少记录：属性路径、来源接口/原件定位、选段或结构选择、源版本/字节身份、事实性质、实际生成者、变换说明及遗漏。若属性来自多份来源，分别列出支持与反对来源；约束冲突由原可信host规则处理，准备方不能挑有利版本。

来源原件是Markdown且没有稳定结构时，PM显式选择原段落和相关条款，框架保存精确段落/行范围及版本；不得声称已经有一个能自动理解任意报告的事实提取器。Monitor同时显示“模型实际值”和“本地原文/生成过程”，后者不整体发给决策模型。

## 归一化来源接口

以下是待实现的读取接口名称，不是宣称现有文件已具备这些结构。

| 来源接口 | 实际依据 | 读取/归一化方式 | 可信边界 |
| --- | --- | --- | --- |
| ApprovedScope | 当前key已采纳的spec/AC、当前任务对应范围、明确用户变更及现有授权记录 | 框架定位所绑定版本；PM选择对应事实，记录确切条款，不复制全项目goal/历史授权流水 | 不能由PM材料新增目标、减验收或授予权限 |
| TaskIntent | 当前任务卡的工作项、目标产物与其绑定AC | 新任务准备时PM填写语义小表；旧任务由PM读卡和绑定AC后显式准备，不将context段落当目标 | source locator存在不证明语义正确；无法确定时先由PM补取/澄清 |
| RunFacts | 当前run的真实工具结果、run/output及已交付产物 | 结构化结果按现有字段读；自由文本报告只能形成reported事实，不能自动变成observed/verified | running不是done，作者自验不是独立review，test count不是覆盖 |
| ReviewFacts | 当前范围和源码版本对应的独立审查、复验结果 | PM逐条提取finding/对应条款/证据/未覆盖面；框架验证来源版本及既有独立性检查 | 不由PM自述代替独立审核；不从“没发现”推出全范围无缺陷 |
| GateFacts | 现有gate对象、适用策略、条件检查结果和真实外部授权 | 框架按已有policy读出条件及met/unmet/unknown；PM只提供待审动作与影响 | 不把PM note当授权来源；不另发明human-only规则 |
| ResourceFacts | 当前matter/run既有预算、deadline、实际占用、在途任务及工具/写面 | 框架在准备时读取剩余量和当前状态；模型只看影响本次比较的剩余量/依赖关系 | 无数据则unknown，不把旧run预算或PM估计当新额度 |
| PendingQuestion | 用户当前明确问题，或PM在处理当前事项时提出的一个未决问题 | 先写“现在需要判断什么、差异是什么”，再选DP；固定DP由注册表题干承接，临时问题显式给出 | worker_finished、await_gate等事件名不是业务问题 |

每个来源选择都要说明它支持哪条材料事实。仅为留痕的PID、运行目录、preview/catalog哈希和历史错误说明保留本地；当某个标识/路径本身就是本次待判断的业务对象时才作为明确业务值发送，不能用统一正则删掉业务语义。

## 通用属性结构

下面结构用于逐DP字典中的类型引用，所有子属性也有固定生产规则。结构不要求每个DP都带一份所有通用对象。

| 类型.属性 | 语义/产生方式 | 模型形式/检查 |
| --- | --- | --- |
| Statement.id | 框架在本次冻结材料中分配短ID，供交叉引用 | F1等短标识；不带logical_id、路径或hash |
| Statement.text | PM/Worker从选定来源写一条可区分事实，不能塞整份背景 | 明确自然语言，不写PM已决定的结论；一条事实可回到来源 |
| Statement.kind | 框架按来源保留observed/reported/inferred/proposed；PM推断不能升级成实测 | 模型看条目性质；reported/inferred/proposed均不能充作验证通过，提案不是已发生事实 |
| Statement.evidence_ids | 框架把已选中的支持材料映射为本次证据ID | E1等；必须存在，不能用字段名“worker_execution”代替证据 |
| Check.criterion_id | 从已确认审核范围里的条款分配/保留标识 | C1或实际有业务意义的AC编号，与条款文本同现 |
| Check.status | 来自真实检查结果；未测显式unknown，不由PM填pass | pass/fail/unknown；不能把命令exit0直接升级为整项验收pass |
| Check.observation | 原检查观测值/失败点及范围，结构化结果确定性提取，自由文本标reported | 与对应criterion逐项关联，不发无关JUnit用例全集 |
| Check.evidence_ids | 框架绑定检查原件的有意义正文选段/结构化结果 | 不能仅引用标题、目录、文件存在或左花括号 |
| WorkItem.id | 准备方给剩余工作分配本次短标识 | W1等；不使用run/key流水作为模型任务描述 |
| WorkItem.outcome | 从绑定目标/验收项提取该项还要得到的可观察结果 | 业务结果，不是“写output.md/完成流程” |
| WorkItem.depends_on | PM基于真实接口/产物关系准备依赖，框架核当前版本；未核时省略并在该DP的dependencies标Unknown | 工作项短ID；空数组仅表示已核无依赖；计划依赖标作proposed，不能冒充已存在的接口 |
| WorkItem.estimate | 准备方的工作量估计；与Resource剩余额度分开 | 明确estimate，可省略；不当成已授权预算 |
| Resource.remaining | 框架读取当前scope真实剩余数；读取失败不默认0/无限/旧额度 | 数值或unknown；只在比较确实需要时发送 |
| Resource.unit | 对应原预算字段的单位，不自行换算刷新 | minutes/tool_calls/steps等原单位 |
| Resource.scope | 当前额度作用的事项/run范围，实际绑定留本地 | 可读范围名；不含进程标识及长matter hash |
| Constraint.rule | 从已有范围/能力/权限/停止/资源事实归一化出的本次相关约束 | 简明可执行约束；真实host约束优先于PM文本 |
| Constraint.status | 从原检查得出known/unknown，不在material中制造批准 | unknown若影响当前受控动作，回PM补取；不自动问用户 |
| Evidence.id | 框架分配本次E1等ID | 用于Statement/Check/选项依据引用 |
| Evidence.label | 原来源性质＋与本次问题有关的内容名 | 例如“独立审查：版本冲突覆盖缺口”；不是绝对路径 |
| Evidence.text | 原文有意义选段，或已支持结构化适配器提取的观测事实 | 逐字选段保留否定和未验证；结构化提取明确不是原文 |
| Evidence.limit | 源段落范围/未读未测/摘要遗漏会影响判断时的限制 | 模型可见限制；全路径/行号/hash/版本映射留本地可展开 |
| Probe.unknown | Worker指出影响下一步的一个真实未知点 | 不能写笼统“再调查一下” |
| Probe.resource | 当前授权可读来源的业务标签，由本地source handle绑定真实路径 | 模型不获得任意文件读取权 |
| Probe.expected | 读到何种事实可以区分继续/终止/补证 | 可观察结果，非预设通过 |
| Probe.limit | 从当前Worker原有一次有界读取和剩余预算确定 | 不能扩大读范围或另开额度 |
| Probe.stop_when | Worker准备且host核预算/停止信号 | 明确停止条件，不是无限重试 |
| Option.id | PM为dp-auto本次真实方案分配稳定局部ID | wire别名映射留本地，不能靠缺依据删方案 |
| Option.action | 准备方写实际将做的动作 | 不接受只有“继续/处理/按计划”而无对象和结果 |
| Option.outcome | 该方案预期产生的不同结果 | 与其它方案可区分；不是同一计划换名字 |
| Option.cost | PM估计的资源/依赖代价 | 标作估计，不伪装剩余预算 |
| Option.risks | 准备方按实际已知事实给出失败/影响 | 不编造反对项来硬凑选项 |
| Option.conditions | 真实适用条件及未知条件 | 条件与现有授权检查分开；不能由PM文本授予权限 |

### Unknown与其余子属性

`Unknown={status:"unknown",missing:string,affects:string[]}`：status由未取得/未建立的实际状态产生；missing由准备方写具体缺口；affects列受影响的属性/判断。Unknown不是默认空值；没有记录不等于已知不存在。来源未取得会导致哪种readiness由逐属性合同决定。

| 属性组.子属性 | 怎么产生/进入请求 | 检查 |
| --- | --- | --- |
| work_items.action/object_kind/expected_change | PM从本次工作定义写动作/对象类别/预期变化，各自进入同名成员 | 不以角色预选或保存路径替代动作/业务变化 |
| output_expectations.kind/content | 从交付定义提取产物类型和应表达的内容 | kind不是output.md，content不是“按要求完成” |
| image_requirement.needed/use | PM准备是否必须识图及用途，host核输入和既有能力；needed=false时use可省略 | 缺事实用Unknown，不默认false；true必须有实际识图目标 |
| review_scope.subject/criterion_ids | 本次受审对象的可读名称＋绑定的适用标准ID | 本地绑定真实产物版本；不能只给一个目录/阶段名 |
| delivery_scope.subject/criterion_ids | 当前交付承诺及适用标准ID | 标准集合完整性由原范围/适用性核对，不由PM自由删减 |
| criteria.id/text、conditions.id/rule | 框架定位已采纳条款/既有gate条件，正文与短ID一起进入模型 | 不把标题/原文件定位当作条款正文 |
| uncovered.criterion_id/unknown/impact | 框架比对已覆盖标准，PM写具体未覆盖事实和影响 | 不从缺记录生成通过；保留反例与未知 |
| criteria_disputes.criterion_id/conflict/evidence_ids | PM绑定具体标准、双方矛盾及有意义来源 | 泛化“有依据问题”不支持reopen；不授改标准权限 |
| proposed_action.action/expected_result | PM送审计划的动作及预期结果 | 明确proposed，不填“已经批准”或用gate编号代替 |
| effects.outcome/resource_cost/risks | PM预测后果/成本/风险，相关当前资源来自host | 预计成本不是已获额度；未知不得伪精确 |
| verification.criterion_id/check/review_status | 从交付标准、真实Check、独立审核来源形成对应关系 | 无原独审记录不能标独立审核通过 |
| remaining_impact.unfinished/impact/resolution_scope | PM从未完成标准写剩余结果、影响及需要哪种后续范围 | 遗留豁免不能由模型或PM自批 |
| external_questions.condition/question/evidence_ids | host确认真实外部缺口，PM写可回答的具体问题及依据 | 可自取资料/服务故障不冒充外部问题 |
| unknowns.unknown/affects/evidence_needed | PM指出具体未知、影响哪种比较和补什么证据 | 不把unknown作为空泛“升级人”理由 |
| decision_object.kind/description | 当前问题的对象类别与具体对象描述，由准备方给出 | 类别是业务对象，描述不是事件名/任务路径 |

Statement条目只有在确实需要跨属性或依据引用时保留短ID；否则投影器可直接呈现一条带性质和来源标签的内容，避免无用途编号。新数据结构本身也必须经过相关性检查，不能用更多结构化字段重造一份垃圾材料。

## 逐DP属性字典

八份字典见properties/。每个属性都列出：它区分什么、类型/必需条件、权威来源、生成责任、提取/组合规则、发送落点、检查和缺失处置。没有来源和用途的属性不允许因为“模板有这个字段”就发送。

| DP | 拟发送的material属性 | 不再搬运的旧内容 |
| --- | --- | --- |
| dp-w-type | objective、work_items、output_expectations、image_requirement、constraints | 任务卡context/历史运行/验收流水 |
| dp-pm-steer | objective、decision_problem、progress、remaining_work、blockers、dependencies、resources、constraints | 密集历史摘要、preview/hash、预先指定split的论证串 |
| dp-w-check-task | objective、completed、remaining_work、reachability、resources、probe | 整份任务/日志、泛化PM流程背景 |
| dp-QG | review_scope、criteria、findings、checks、uncovered、criteria_disputes | 作者通过宣言、无关历史审批、整份原始测试清单 |
| dp-gate-approve | proposed_action、conditions、condition_results、effects、authority_constraints | gate文件名/PM note作为批准证明、全部审批流水 |
| dp-sign-key | delivery_scope、requirement_results、verification、remaining_impact、external_questions | 完成任务计数、过程记录替代交付证据 |
| dp-auto | question、objective、facts、unknowns、constraints、options | 通用无实义菜单、流程失败原因冒充业务选项 |
| dp-route | actor_role、question、decision_object、minimal_facts | 事件类型/阶段名替代具体问题、目标DP的全量材料 |

## 从来源到实际请求

```text
当前事项与host绑定
  → DP对应来源读取器：只读取本次字段需要的来源
  → PM/当前Worker填写该DP语义小表，绑定每条来源
  → 框架检查类型、范围/版本、引用、事实性质与相关性提示
  → 解析必要证据：明确正文选段或结构化观测
  → 该DP投影器生成state.material和必要state.evidence_sources
  → 独立的选项/依据渲染器生成questions；不从材料生成器删固定选项
  → 核完整请求预算、缺口、停止与来源新鲜度
  → 冻结同一份请求字节＋字段溯源；交给真实HTTP发送
```

实施时每个DP必须有单独的prepare/project接口；不再让所有DP共用“取卡片三段＋可选背景字符串”的搬运器。来源读取器返回确定性事实，语义准备接口接受明确草稿；二者之间不隐藏另一次模型调用。接口应返回ready/needs-material/invalid/stop及具体字段缺口，而不是自动补文本。

### 请求结构提案

```json
{
  "model": "jev-latest",
  "state": {
    "material": {"按本DP属性字典生成": "此处仅示意，不是实际请求"},
    "evidence_sources": [{"id": "E1", "label": "独立审查：具体缺口", "text": "必要原文或结构化观测", "limit": "仍未验证的相关边界"}]
  },
  "questions": {"decision_selection": {"type": "choice", "instructions": "本DP题干", "criteria": {"合法配对别名": "业务选项与必要依据说明，只出现一次"}}}
}
```

这是拟议的模型投影结构。正式实施需与现有/evidence_sources格式及外部decisions协议逐项对齐、版本化；不能直接把该示意JSON放进现有接口。

### 本地准备字段如何处理

| 当前字段 | 来源/职责 | 新发送规则提案 |
| --- | --- | --- |
| prepared_at | 框架实际准备时间，不由PM手填未来时间证明新鲜 | 留本地；实际来源版本及观测时间由host核验 |
| basis_catalog[].id | 本地依据身份 | 留本地映射；模型看短wire选项别名 |
| basis_catalog[].text | PM准备的可复核依据说明 | 只在对应选项标签出现一次，明确是预制依据；不在state再复制 |
| material_refs | 本地绑定到新属性/事实和源段 | 留本地验证；模型仅在需要交叉引用时看短Statement/Evidence ID |
| applies_to | 固定业务枚举下的配对兼容关系 | 留本地校验，不是PM删除业务候选的开关；不直接发送数组 |
| meta、claim、hash、完整路径、原始卡/日志 | 当前已有身份、来源和审计接口 | 本地保存并在monitor展开；本身是待判断业务值的除外 |

材料生成与选项生成各自有合同。完整固定候选的语义、合法分支前置和动态dp-auto至少两个真实方案由选项合同保证；material不会通过少填依据、已有PM预选角色或特定计划把模型结论锁死。只有一条合法处理路径时由既有host/PM本地来源处理，不生成伪DP回答。

## 文件内容与预算的准备规则

1. 由准备方显式声明“哪个属性需要哪个事实、哪份来源的哪段能支持”，框架不再为了看到路径就把文件内容一律附给模型。目录和未来产物路径不算证据。
2. 对:1这种导航锚，先检查是否只取得标题/花括号/声明；这些内容不能支撑“已实现/已验证/某行为成立”。由PM指定正文范围、相关结构化字段或已支持的报告适配器，不盲目读整文件。
3. JUnit只向需要测试覆盖判断的DP送相关检查、失败、缺失和范围，不把18KB单行用例全集装进worker类型分类。数量/exit0不推导覆盖；仍需条款→实际断言/证据关系。
4. 证据初选、去重和字段投影先于压缩。保留本次范围内失败、未知、相反事实和限制；不能为了省token删掉不利事实。
5. 沿用实际发送上限，不新增凭空字段字数门槛。原文必要选段超限时，由准备方在原预算内重选或给出有来源的摘要；框架可作显式机械摘录，但不宣称语义完整。最小充分材料仍超限则needs-material，不能悄悄截断或额外收费总结。
6. 受限Worker的来源通过现有host读工具采集并计入其原累计预算；不能借Python隐式读取重新获得一份额度。可信材料交接尚未建立时沿用已授权内联材料，明确缺口。
7. 本地保留原文件字节身份、精确行段/结构选择、变换及省略范围。模型得到相关正文/观测和影响判断的限制。文件变化令旧准备失效，先重取，不把重发当作未发生。

预算检查以完整序列化请求为对象，包含题干、全部选项、材料、证据和协议开销。限额取现有host配置与提供方真实限制中更严格者；文件读取安全上限不是请求长度额度。若缺少可靠token计量，必须说明采用的计量单位和保守余量，不能把字节数冒充token。超限时先去重复和无关内容，再由准备方作有来源的语义压缩；压缩前后保留属性映射、支持/反对事实及遗漏限制。必要内容仍装不下时返回具体缺口，不通过删候选、隐藏失败或静默截尾来满足限额。

## 材料检查与缺失处理

| 检查 | 可自动检查的部分 | 必须由准备方完成的语义责任 |
| --- | --- | --- |
| 属性用途 | 本DP闭集/类型/必需条件；禁止旧五字段当兼容透传槽 | 说明此项影响哪个判断；不为填模板写无意义字符串 |
| 来源 | 引用存在、范围允许、版本/哈希一致、source映射无悬空 | 所选内容确实支持该主张，不能拿同文件任意行充数 |
| 事实/推断/提案 | 来源类型与kind不可升级；Check必须关联真实检查 | 不把作者报告、自评、计划或aggregate green写成独立验证 |
| 决策相关性 | 提示复制整卡、哈希/PID密集、重复段、单行巨大日志等风险 | 逐项解释保留原因；必要业务代码/标识不能被启发式误删 |
| 证据有效性 | 空内容、缺字段、标题/符号片段和已知结构化结果完整性 | 足够支撑具体结论；相反事实和未测项未被遗漏 |
| 不确定性 | unknown与空数组区分；必需字段不能伪默认 | 已知未知可用于fix/continue/investigate，不是一律阻断材料 |
| 选项联系 | 与独立选项合同交叉核对，非退化由最终criteria复核 | 不把“PM更喜欢split”写成所有事实的唯一解释 |

缺目标定义、来源不可信、当前约束不明且影响受控动作时，不发DP；把具体字段和可自取来源交回原PM。已有合法未知事实足够作当前选择时可发送，例如明确未验证项支持继续补证，不能要求每项都先验证通过才允许判断。普通重备/读取/调查沿用continuity的当前事项与剩余预算，不新增人工确认，不重置预算，不停全局PM。

### 准备结果与现有反馈的衔接

| 准备结果提案 | 含义与后续 | 不得混淆 |
| --- | --- | --- |
| ready | 字段/来源/语义准备完成；仍由原身份、启用、停止、预算与选项门决定是否发送 | material ready不是DP available、业务批准或已执行 |
| needs-material | 返回具体属性、缺失事实及可自取来源，由continuity按input-gap承接准备 | 不是自动问用户，不是无限重试同一事实 |
| invalid | 来源错绑、矛盾/漂移或结构不符；按原binding/integrity分类核对 | 不默认选第一个值，不把来源不可信升级成权限 |
| stop | 真实host停止或预算到界，在原scope收尾 | 不以换DP/新卡/重准备刷新资源 |

这些是待实现的准备接口状态，不直接新增一套业务执行状态机。DP关闭时不为获取一次失败答复而发送；合法本地判断继续按continuity自身材料要求和原业务门执行，不能把DP传输预算和本地授权混在一起。

## Bearing转换样例

见example-bearing.md和example-bearing-draft.json。此样例只基于已冻结h-4b1b1c5a037ff84849ac原请求，演示如何分离业务事实、PM报告、剩余工作和约束。它不是新事实核验，也不是已可发送的新生产请求。

原材料足以提取五类具体缺口，但没有提供可核的当前matter剩余额度、独立review的直接原文身份及完整的host当前写面/依赖观察。因此样例保留这些为本地readiness缺口，PM应从既有接口补取；不会把D1估计35分钟当成剩余35分钟，也不把旧run结束预算当新预算。不得为了样例完整编造“已授权/已验证”。

## 与continuity及旧合同的接口

- 本设计负责“材料是什么、从哪里来、如何入请求”；continuity继续负责“谁合法准备/提交、如何补证/自决/回收结果”。不另建恢复流程或第二账本。
- 旧material的完整原卡要求需明确修订；仅换提示词、沿用旧validator/field白名单不能完成本设计。旧完整卡及证据仍保留本地追溯，新模型属性必须重新注册并导出TS/Python一致规则。
- 本地事实/原输入摘要、拟发送材料摘要、basis/候选摘要区分记录并绑定同一冻结版本。continuity的offer、local submit、followup、sign writer/validator和monitor引用该版本，不把“模型没收到的本地字段”误当已送审事实。
- DP/local来源保持真值。关闭或无价值单项调用时不伪造available/model call/DP receipt。真实独立审查、权限、停止、budget、唯一签收writer不因材料变短而弱化。
- 新准备只使当前未发送草稿重备；历史book/wire/结论按原版本只读。未知旧版本的新请求明确拒绝，不做旧噪音五字段的静默兼容或回填。
- 首先对八DP各建立一份新属性定义与投影器，再接入ask/dispatch/worker/QG/gate/sign/preview/monitor全部入口。共享热文件与活continuity PM协调实施，不在本设计任务中写代码。

## 设计验收场景

| 场景 | 期望准备/发送行为 |
| --- | --- |
| 把整段context塞进objective | 不自动接受为新合同；指出来源应是工作意图/绑定条款，PM重写有来源的语义稿 |
| 背景充满PID/hash/预览历史 | 留本地；只有明确影响本次判断的业务事实进入模型 |
| goal.md:1仅标题、JSON:1仅左括号 | 对需要其内容的事实报具体不足；不冒称已提供目标/JSON证据 |
| JUnit单行18KB用于类型分类 | 不自动附加；分类用工作/产物/图片事实；QG则选相关检查与缺失映射 |
| 来源报告说完成，实际run未知 | 只能reported；不得升为verified/done |
| 五项缺口中两项未测、存在反例 | 保留unknown/反例，不压缩成“整体通过” |
| PM只为split写依据 | 材料可准备，但最终候选合同拒绝单项锁死；不发伪选择题 |
| 有fixA/fixB但无其它可评结论 | 按业务结论空间而不是pair数量检查；不把两个理由当独立结论 |
| 未取得剩余额度却给了方案时长估计 | 两者分开；需资源比较时先由PM读取当前额度，不代填或新开预算 |
| gate授权撤销、来源/任务范围变化 | 旧草稿失效，按原host/continuity路径重备；模型材料不能覆盖真实撤销 |
| 素材充分但DP关闭/预算或停止到界 | 分别走合法本地来源或原scope停止；不为了材料齐备启动DP |
| 超限仍需保留失败/限制 | 返回具体最小材料/缩减来源要求；无静默截断和隐式第二模型调用 |
| 字段生成后文件被修改 | 发送前版本复核失败；旧冻结事实原样保留，不套当前文件伪回放 |
| monitor查看任一字段 | 能同时看到实际模型值、谁生成、来源段落、变换及为何保留；不只显示一个路径 |

## 实施边界

本任务完成的是可评审设计稿。字段名称/类型与生产责任需用户评审，之后单独规划实现及各DP真实材料验收。未改生产代码、活配置、continuity状态或Bearing，未重试任何DP。
