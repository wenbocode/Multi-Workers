# mw-dp-material-audit 交付

## 系统行为变化

本次只读审计，无框架或Bearing生产源码修改、构建安装、PM接管或模型请求。交付audit.md、decision-books/八份DP发送面审计、DP材料审计_动态演示.html（8页/8DP页签）及完整提取/归因证据。

指定h-4b1b1c5a037ff84849ac关联真实dp-pm-steer:f5a67a9f-d991-46ff-a9d9-aa370bab02ef；实际完整8644B请求只含splitA，API完整300B响应splitA/confidence1.0。冻结Bearing5份账本1097行，30份完整work-memory快照中25份单项；21/21w-type、4/8steer、0/1QG，其余5DP无实际完整样本。25次均confidence1.0，API实际usage累计75514 input tokens。

八个有效离线仓库样例在prepared_request_issues=[]时均可把最终配对题缩成单项，包含保留3个handling_options的dp-auto。HEAD AST比较确认固定业务枚举、MODEL_STATE_FIELDS、必需字段与原验证函数未变；新增配对过滤构造造成候选空间回归。旧材料规范及task_goal=context、发送preparation本已存在，不混同归因。

材料审计区分必要业务事实与控制面噪音：实际引用只含标题/函数签名/{的4份正文135B，以及分类题带整行约18KB JUnit。原执行事实和约束不能全部删去；应按DP决策目的投影。报告明确preparation为预制依据/时间戳，不是隐藏思维链；依据文本与选项重复，元数据可留本地。

与mw-pm-dp-continuity原则兼容，但实际DP候选被basis收窄、本地offer候选仍由registry/handling_options决定，存在完整候选语义和接口衔接问题。修复需保持真正固定候选/合法分支、材料分层和DP/local来源及摘要版本；不弱化独立审核、权限、预算或唯一签收writer。未修改该活key。

## 验收证据

- AC-001：evidence/target-rows.json、target-actual-request-captured.json、target-actual-book-captured.json、target-actual-response.json；原始请求/响应byte_exact及hash通过；正式opaque-id算法对应正确。
- AC-002：evidence/all-dp-contracts.json、bearing-work-memory-summary.json、bearing-snapshots-enriched.json、all-eight-single-choice-counterexamples.json；八DP覆盖、30/25统计及3/1动态退化反例核验通过。
- AC-003：audit.md问题/归因/continuity矩阵及建议实施范围；evidence/HEAD-comparison.json、source-manifest.json固定源码证据。验证时11个源码面无漂移，Bearing旧账本前缀hash未改。
- 正式Codex自验覆盖全部AC：evidence/codex-pm/self/1794930349121361600-_2qqlcmv/result.json，exit0；源码快照206c9d76b3c4235c0437eea48928eb5d131d41d945702af40b538c4d0d77e2de。
- HTML manifest正文完整覆盖；qa验证8页/8页签、锚点/连续阅读/移动端无溢出及SVG正常；已目视首、总览、统计、长决策本及continuity矩阵。均为本PM自验，无新增独立语义复核者。

## 遗留

候选覆盖/非退化、材料语义投影、有效文件选段以及相关monitor/continuity衔接均未修复；用户本轮只要求审计总结，不把分析变成未授权实施。建议另立实施key并与活continuity PM协调热文件及协议摘要版本。未观测5DP的影响来自共享源码和有效离线样例，不宣称生产已发生；不以此次统计推断其它项目/缺失历史记录。
