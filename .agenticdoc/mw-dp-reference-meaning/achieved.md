# 全DP达意规范及真实API验证

## 系统行为变化

生产实现无变化。按用户要求更新mw-dp-runtime-reference现有路径为v0.3-draft，全部8DP分开显示本地决策本、完整最终模型payload、返回反解和检查。每个属性标发送/按需发送/仅本地，子成员继承规则并逐叶子保留映射。steer不再预造四套action_plans；auto方案只在单选criteria表达一次；QG/sign保留标准正文、发现/结果与必要限制，gate明确具体待准入动作，route仅给入口判断信息。原身份、来源hash、准备过程、pair-map和执行步骤留本地。

全部案例另存local-book.json、exact-request.json、pair-map.json、field-trace.json、post-return-example.json；同步README、设计修订、窗口说明、对照模板、字段清单、生成/检查入口及9页动态HTML（四组8DP页签，共32面板）。旧v0.2基线保存在evidence/v02-baseline/，未改更早设计归档或活continuity。

用户追加授权8份请求真实发给timi/jev。沙箱DNS受限的8份连接尝试没有HTTP响应，保留evidence/live/；只读DNS/TCP诊断确认沙箱外可达后，在获准网络环境完成8次POST，全部HTTP200，官方解码与本地反解有效。每次实际Request.data与规范body逐字节一致，完整请求/响应与来源快照保存evidence/live-approved/。无模型重试、业务派工、gate/QG/sign writer或生产DP receipt。

真实选择：codingA、splitA、investigateA、fixB、approveA、continueA、retryA、route4，分别对应coding/split/investigate/fix/approve/continue/retry/dp-QG。QG fixB反解全部F1/F2；confidence0.52和选项概率0.68分别保留。auto retryA confidence0.44、选项概率0.72；不以参考预期匹配当高置信或业务采纳。实际usage共6745 input / 426 output tokens。

## 验收证据

- AC-001：standards/八规范的三个独立章节，field-policies.json、cases/本地本/完整请求/返回示例和逐叶子字段表。模型body只包含model/state/questions。
- AC-002：无强制action_plans、按需plan_comparison；auto单处表达真实方案；来源原件本地保存，必要正文按需投影，不重复附全文。八案例均完整达意并成功真实调用。
- AC-003：57项离线负例覆盖未知别名、多个回答、非单值、低置信、绑定过期、本地字段/执行计划泄漏及多原因遗漏；示例返回和真实回包分开。正式策略和业务host检查未伪造执行。
- AC-004：最新窗口/运行/对比模板、原路径HTML、v0.2基线hash；manifest无遗漏/重复，qa为9页/32面板，锚点/连续阅读/桌面及窄屏无横向溢出。已目视首页/总览/steer payload/QG返回底部/真实汇总/真实QG回放底部。
- AC-005：evidence/live-approved/summary.json和每DP下request.json/response.json/reference-snapshot.json/result.json；8份真实HTTP200，body/hash/usage和反解逐项核验。规范中live-validation.md、live-cases/八份实际完整body/原始响应/反解提供可阅读回放。
- evidence/verify_delivery.py只读复核参考、基线、真实请求/回包、全部usage、字段/HTML一致性；正式Codex check覆盖AC-001至005，结果保存在evidence/codex-pm/self/。

以上为本PM自验，没有新增独立语义审核者。

## 遗留

参考规范仍为待实现/评审设计；本次真实调用验证接口可接收、返回及本地反解，不证明所有场景设计充分。当前值守窗口真实事项、来源自动提取、生产DP入口与实际writer未运行；不得将合成输入或模型选择当当前独审、权限、预算或业务完成证据。后续按最新window-prompt在原范围内采自然真实事件，生产实现另立任务。QG/auto的不确定性已记录，不通过重试抬高置信度；conf/prob均未套用业务采纳阈值。
