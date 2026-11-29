# mw-decide-qg-ballot-core · 交付与遗留

## 系统行为变化

- D4 收窄：零 findings、没有当前独立评审绑定、已准备 fix 依据时，`fix` 不再上票面；`_qg_ballot_choices` 返回空票面，发送前以 `qg-independent-review-required` 拒绝，零次模型调用。判定只使用 `dp == "dp-QG"`、`qg_review`、`qg_zero_findings`、binding 与 `entry_choice_issues`，不读模型自报。`decision_backends.py` 的零 findings 兼容规则（`fix` 已入选时不跳过）与 `eligible_choices is None` 旧行为、`mw.py` 的 pass 后置校验一字未改。
- 核心功能：有真实 `current_scoped_qg_binding` 时，即使零 findings，`pass` 与 `fix` 两个独立结论都上票面；正式 `mw decide run --json` 可以选 `pass` 并通过后置绑定重算。新增 `test_decision_qg_real_binding.py` 不 mock 绑定读取函数，用 spec/design/goal/contract freeze、worker task/run/queue 行、带 `path@sha256` 证据的 Quality Gate Report 和 live claim 构造宿主能接受的独立评审工件；另有证据字节被篡改后绑定消失的破坏性负例。
- 通知完整：`_qg_ballot_notice` 区分两种原因——`qg-review-incomplete`（PM 自己的 review 缺失或有非 met 项）与 `qg-independent-review-required`（review 全 met 但无当前绑定）。四条发送后失败路径（传输输入契约、传输不可用、响应解码失败、后置 choice/basis 校验）以及快照拒绝路径都透传 `ballot_notice`；`basis_issue`、空票面、其它 DP 仍不产生该字段。notice 是诊断，不改 `available`、`choice`、答案或回执。
- TS 侧：`parseQgBallotNotice` 只接受两个冻结 code 与字符串数组加字符串 reason，其它形状丢弃；`AskDecisionAvailable` 只在解析成功时新增该可选字段；工具说明与 dp-QG guidance 写明「零 findings 无绑定发送前零调用拒绝」「有绑定 pass + fix 双结论」。
- 影响面：dp-QG 候选资格、票面渲染、诊断透传、PM 提示文字与测试。不改决策请求构造、脱敏、账本、传输、注册机、签署或任何其它 DP；不改 key 1 已提交的回执/捕获/显示代码。

## 修改面

- `packages/multi-workers/decision.py` — D4 收窄、两种通知原因、发送时失败路径透传
- `packages/multi-workers/test_decision_material_semantics.py` — 零 findings 改回发送前拒绝，新增有绑定双结论用例
- `packages/multi-workers/test_decision_qg_real_binding.py` — 新增：真实独立评审绑定、证据篡改负例、通知原因与失败路径
- `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts` — 两个通知码、解析器、工具说明与 guidance
- `packages/coding-agent/test/suite/decision-tool.test.ts` — guidance、解析器与结果透传用例
- `packages/multi-workers/CHANGELOG.md` — Unreleased / Fixed 条目
- `packages/coding-agent/CHANGELOG.md` — Unreleased / Fixed 条目

共 7 个文件（其中 1 个新增）。本 key 相对上一个 key 的工作树增量保存在 evidence 目录；与上一个 key 的 9 个未提交文件合计仍是未提交状态。未发布、未重启任何后端。本 key 其余写入都在本 key 的 .agenticdoc 目录（主记录、门禁凭证、评审卡、证据脚本与结果），不计入代码修改面。

## 验收证据

| AC | 证据 | 结果 |
|---|---|---|
| AC-001 | `evidence/codex-pm/self/1795677567639373300-q5np_w0x/`、`evidence/checks/ac001-tests.log` | passed，43 passed |
| AC-002 | `evidence/codex-pm/self/1795677572301944700-938_p0uk/`、`evidence/checks/ac002-real-binding.log` | passed，8 passed（真实绑定，无 mock 读取器） |
| AC-003 | `evidence/codex-pm/self/1795677582646544600-kqlbqrbs/`、两条 ac003 日志 | passed，6 passed / 2 deselected；vitest 29 passed |
| AC-004 | `evidence/codex-pm/self/1795677595586511900-ly8r4pwj/`、六条 ac004 日志 | passed；npm run check rc=0（1365 files，第二次运行无自动修复）、vitest 29 passed、git diff --check rc=0 |
| AC-005 | `evidence/codex-pm/cx-…/`，两张只读评审卡 `cx-fd0e764910ad872e6496`（rework）与 `cx-012c2941367000a03f7d`（approve） | 两次 verify --card 均 passed；复核卡确认首卡三条发现全部已解决 |
| 独立基线 | `evidence/stale-dashboard-baseline.txt`、`evidence/baseline-comparison.json` | 8 条陈旧面板用例在基线 718ce1f11 与当前树是同一批；current-only failures 为空 |

五条 AC、两张评审卡的验收共用同一份 basis（contract 6df058972485… / source 8b23adbba67c…）。完整命令清单与时间线在 `evidence/checks/README.md`：首批四条 check 因参数写成带连字符的 ac-001 等只输出 usage、exit 2；更正为 ac001 等后四条全部 passed、exit 0，失败记录保留未删。首张评审卡只看到失败记录并给出 rework，补正证据后第二张复核卡给出最终 approve；两张报告都保留。第一次 `npm run check` 的 Biome 自动格式化改了 decision-tool.ts 一处排版，之后所有 check 与验收都在该最终源码上运行，第二次 npm run check 显示 No fixes applied。

## 遗留

- 本 key 与上一个 key 的改动合计仍在仓库工作树，未提交、未发布、未重启后端；试点期间冻结全局版。提交范围（是否把两个 key 合并为一个提交）、发布版本与重启时机由用户决定。
- 核心功能只做到「有真实绑定时票面出现 pass + fix 并可选 pass」。绑定本身如何由流程生成（`decision_signoff_result.current_scoped_qg_binding` 要求的独立评审工件、contract freeze、hash 证据）不在本 key；试点 10/10 review.status=met 却没有绑定的流程/签署面问题仍未修。若要 PM 一键生成绑定，需另立 key。
- D4 收窄后，「零 findings、无绑定但有 prepared fix 依据」回到发送前拒绝；这是用户「D4 先按建议」的裁决，不是把 prepared fix 能力删掉——有绑定时仍可零 findings 上双结论。
- AC-004 排除了 8 条陈旧面板用例（基线同样失败）；广义测试集基线 664 failed / 2873 passed、当前 662 failed / 2907 passed，current-only 失败 0。这些既有失败的根因（退役 DP id、夹具、循环导入等）不在本 key。
- 两张评审卡的 worker 终态行本窗口无法 ack_worker_result（窗口未持有该 key 的 PM claim，且 codex 认领不能切换），留待窗口对齐。
- `mini-spec.md` 只是宿主实现门禁需要的最小凭证，不替代 codex_doc.md 的 spec_goal 与验收标准；宿主不识别 codex 认领这一现象本身是框架流程问题，未修。
- 评审明确未覆盖：独立评审工件生成/发布流程、PM 侧一键生成绑定、key 1 显示回退、广义既有失败根因，以及提交/发布/重启后的运行状态。源码如此不等于已生效。
