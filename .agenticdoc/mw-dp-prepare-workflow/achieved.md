# desc与DP prepare Worker设计交付

## 系统行为变化

生产实现无变化。已按用户反馈交付v0.4参考与prepare Worker接口设计，保持本地决策本/完整payload/返回检查三部分和所有8DP覆盖。统一state.desc由原PM/实际Worker或受托准备Worker起草，原主体确认，覆盖目标/偏差/事件/证据和未知，规范限制10句和1000tokens；jev仍只返回单选。

八份desc均4—5句，估计预检最大158tokens，不假称精确计量。QG样例先有明确合成独审/完整AC→VC核对，逐AC发送not-met/unverified及VC fail/not-run，不把review核对完成等同AC通过。sign样例带目标、差额、同范围同版本合成QG业务fix及未关闭面，不借用导入适配器的旧QG或旧jev响应。

proposal.md和prepare-worker-contract.json设计可指定现有模型的受限prepare profile、绑定→取源→核前提→起草→校验→发布→原主体工具吸收；原主体可直接准备轻量DP或委托重证据DP。任务卡model选择是现有能力，专用受限工具/顺序守卫/发布与吸收尚需实现。材料接受、jev真实结果和业务执行分别记录；不新增用户审批，不冒充独审/原Worker，不持有jev密钥，不刷新原预算。

针对低置信用v0.3真实分布定位配对/方案歧义：QG的概率集中fixA/fixB，不将概率之和冒充confidence，auto两个方案均合理且取舍未知。未为提高数字删除候选、编造偏好或重复模型请求。本轮没有新API/Worker，旧真实请求与回包原件hash保持不变。

## 验收证据

- AC-001：v04八DPdesc.txt、payload.json、local-book.json逐句来源/计量状态，desc-stats.json；句数和估计溢出反例通过，精确token meter明确为实施验收项。
- AC-002：QG review-fixture、ac_completion完整覆盖与VC状态；缺独审、漏AC、失败VC误标AC满足均被文档检查拒绝。全部为合成规范案例，不是本次生产review或VC执行。
- AC-003：sign的delivery_binding与qg_fixture绑定artifact/version/criteria_version/scope_ac_ids，goal/deviation/qg_summary在完整payload；错产物、旧版本、缺目标反例被拒绝。
- AC-004：proposal.md与prepare-worker-contract.json区分既有/拟新增接口，说明模型/工具/产物/吸收、独审/Worker身份与continuity/原预算；未创建实际worker或修改生产接口。
- AC-005：v03-wire-manifest.json逐件验证旧wire、response、result与snapshot身份；22个离线文档反例通过。v04图表9页24面板，manifest无遗漏/重复，qa锚点/连续阅读/桌面及窄屏无横向溢出；已目视首页、总览、Worker工作流、QG/sign输入页。
- evidence/verify_v04.py正式Codex check覆盖AC-001..005；均为本PM文档自验，无新增独立语义审核或实际Worker工具测试。

## 遗留

专用prepare Worker、host阶段/工具约束、限定产物writer、PM吸收接口、可靠token计量、真实AC/VC/QG来源适配尚未实施。不能声称已满足运行时硬token上限、严格工具顺序或新版真实API效果。后续生产任务需与活continuity协调热文件并保持原角色、独审、授权/预算与唯一writer；新API验证按新版本另存，不把v0.3响应套给v0.4。
