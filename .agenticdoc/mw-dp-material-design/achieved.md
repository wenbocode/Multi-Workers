# DP material独立设计交付

## 系统行为变化

生产系统无变化。本次交付供用户评审的design.md、八DP共45个拟发送属性的来源/生成/组装/校验字典、property-contracts.json、Bearing历史转换草稿及8页动态HTML。没有改框架实现、Bearing、外部活key或配置，没有构建安装或模型请求。

设计从每个DP要区分的业务结果倒推属性，区分本地来源包、PM/Worker语义准备与冻结模型材料。逐属性说明实际来源、准备者、请求落点、缺口和限制；不再把旧五字段当兼容透传槽。文件先按用途选正文、去重和投影，再按完整请求预算压缩，保留反证/未知及本地来源。preparation元数据留本地，预制依据在选项内出现一次。与continuity、固定候选、真实来源、独立审核、原预算和唯一签收writer保持明确接口。

历史Bearing样例只反映冻结PM报告，保留reported及Unknown并标needs-material；缺当前预算、原独审及真实依赖时不包装成可发送请求。

## 验收证据

- AC-001：property-contracts.json、properties/八份字典；8DP/45属性、10项属性生产定义、同名请求落点及完整正文核对。
- AC-002：design.md来源接口、通用子属性、字段溯源、生产管线、请求结构、本地准备字段、文件预算及readiness衔接设计。
- AC-003：example-bearing-draft.json绑定历史原件sha256与真实JSON指针，8属性均有来源变换说明；明确缺口、0次模型请求；design.md含14项验收场景。
- AC-004：design.md与continuity/旧合同/历史版本及实施边界说明；不将文档检查当生产行为验证或用户批准。
- evidence/verify_design.py验证以上文档一致性；正式结果由Codex check保存在evidence/codex-pm/self/。HTML manifest无正文遗漏或重复，qa为8页/9面板（总表+8DP），锚点、连续阅读、桌面和窄屏无横向溢出。已目视首页、总览、请求管线及长属性页。

以上均为本PM自验；没有新增独立语义审核者。

## 遗留

属性名/类型和生成责任仍为设计提案，待用户评审。生产材料垃圾与单项候选问题尚未修复。实现需另立key，与活mw-pm-dp-continuity协调共享文件、现有接口及协议版本，再覆盖八DP入口、准备/发送/monitor和真实验收。历史样例并非当前Bearing业务核验；不能据此生成当前授权、预算或审查通过。
