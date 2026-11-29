# DP运行参考交付

## 系统行为变化

生产系统无变化。交付一套供当前值守/原PM读取的材料演练规范：冻结同一事件来源，先按参考准备理想请求，再和已有实际捕获做语义对照；逐项区分实现、设计、源材料、捕获缺口。先做一个真实事件，后续只跟随原工作自然事件和原预算追加，不凑八次DP、不新增轮询或业务动作。

八DP各有完整来源正文、46项拟议属性的本次值、逐叶子来源映射、单选criteria、本地配对表、冻结请求文件和四类语义反证场景。合成标准、历史回放、当前观察分开计数。当前实际样本数0、模型调用0；未接管任何窗口或key。提供window-prompt.md、runtime-template.json、review-template.md和6页/8DP页签动态HTML。

推演发现前版设计需要补steer具体计划、sign标准正文、QG发现结构，以及route角色、条件式依据、多原因映射、字段相关性等7项问题；design-findings.md提出修订，未更改原设计归档或生产合同。

## 验收证据

- AC-001：README.md、standards/八规范、cases/八reference.json和exact-request.json；8DP、46字段、角色/候选绑定现有注册表快照。QG分支前提另保存entry_choice_issues真实源码快照；合成推演未实际调用host。
- AC-002：window-prompt.md当前窗口说明、runtime-template.json未知模板、review-template.md同事件对照；来源/实际捕获完整性/语义复核分别报告。没有当前样本时保留not-observed。
- AC-003：evidence/check_reference.py对8参考检查字段、叶子溯源、正文/来源身份、候选覆盖、配对、fix多原因和请求字节；40个逐DP机械反例加2个QG专项反例均被检出。evidence/reference-check.log保存本PM自验。噪音/事实变化/语义压缩仅为待人评审场景，未冒充真实投影器或模型测试。
- AC-004：design-findings.md七项设计发现与continuity边界；HTML manifest无遗漏/重复，qa无锚点、脚本、桌面或窄屏横向溢出问题，连续阅读6页/8面板完整；evidence/first.png、overview.png、qg-top.png、qg-bottom.png目视核对。
- 正式命令自验通过evidence/codex-pm/self/落盘，覆盖全部AC。均为本PM自验，不含新增独立语义审核或生产入口验证。

## 遗留

本次交付参考规范与执行方式，不包括当前值守窗口实际演练、实现接入或模型裁决。下一步由当前合法主体按window-prompt.md采集真实事件，判断字段是否可取得、是否冗余/不足，获得同事件actual后才能评当前实现。生产修复、有效schema/host投影/monitor改造仍需独立实施和当前项目验收；七项修订待评审。保持现有授权、预算、独审和唯一writer，不引入额外审批或把材料未入模当成本地自决的新障碍。
