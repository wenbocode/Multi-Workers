# mw-decide-qg-ballot-semantics · 交付与遗留

## 系统行为变化

- 候选资格：`fix` 不再由 `model_context.reasons` 非空决定，只要 PM 准备了 `applies_to` 含 `fix` 的 basis 就上票面；显式 `reasons: {}`（零 findings）且已准备 basis-fix 时，`fix` 也上票面。`pass` 仍要求当前独立评审绑定且无 `basis_issue`，`reopen` 仍要求 `basis_issue`。registry 的 `pass/fix/reopen` 与 `basis_catalog` 覆盖校验未改。
- 零 findings 兼容：`prepared_selection_options` 只在 `fix` 未列入 `eligible_choices` 时沿用旧的 `zero_findings` 跳过。`eligible_choices is None`（没有 QG 绑定事实的调用方）行为不变；`qg_zero_findings`、basis 覆盖豁免和 `finding_ids` / `remaining_ids` 校验未改。
- 诊断：无当前独立评审绑定、`pass` 因此被扣下时，`request_prepared` 的结果、预览、`mw decide run --json` 和 PM 的 `ask_decision` 结果行都带 `ballot_notice`（`code=qg-independent-review-required`、`withheld: ["pass"]`、`eligible`、具体原因）。因 `basis_issue` 排除 `pass`、空票面（已有独立评审拒绝）和其它 DP 都不产生该字段。notice 是诊断，不改 `available`、`choice`、答案或回执。
- 防伪门禁保留：`_decide_qg_review` 仍要求 `review` 全部 `met` 且返回真实 `current_scoped_qg_binding`；`reviewed_criterion_ids` 校验与 `mw.py` 的 `pass` 后置校验（无绑定时改判 `needs-review`）一字未改。
- 试点记录复核：真实 `book-snapshot`（`book_sha256=2457b119…`，10/10 `review.status=met`）旧票面只有 `fixA`、模型 confidence 1.0。新规则在无绑定时票面仍是 `fixA`，但带 `ballot_notice`；注入当前独立评审绑定（仅内存模拟）时票面为 `passA + fixA`。试点文件未改动。
- 影响面：dp-QG 候选资格、票面渲染、PM 提示文字与结果透传。不改决策请求构造、脱敏、账本、传输、注册机或任何其它 DP。

## 修改面

- `packages/multi-workers/decision.py` — 冻结结果字段、候选资格与通知计算、正式结果与预览透传
- `packages/multi-workers/decision_backends.py` — fix 入选时不再被零 findings 跳过
- `packages/multi-workers/mw.py` — decide run 与 decide draft 结果透传 notice
- `packages/multi-workers/test_decision_material_semantics.py` — 零 findings、绑定、通知与 basis_issue 分区用例
- `packages/multi-workers/test_prepared_pair_selection.py` — 零 findings 下 prepared fix 用例及旧行为断言
- `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts` — QgBallotNotice、解析器、PM guidance 与工具说明
- `packages/coding-agent/test/suite/decision-tool.test.ts` — guidance、解析器与 dp-QG 结果透传用例
- `packages/multi-workers/CHANGELOG.md` — Unreleased / Fixed 条目
- `packages/coding-agent/CHANGELOG.md` — Unreleased / Fixed 条目

共 9 个文件，+292/−20（diff 保存在本 key 的 evidence 目录）。未提交、未发布、未重启任何后端。本 key 其余写入都在本 key 的 .agenticdoc 目录（主记录、评审卡、证据脚本与结果），不计入代码修改面。

## 验收证据

| AC | 证据 | 结果 |
|---|---|---|
| AC-001 | `evidence/codex-pm/self/`，`test_decision_material_semantics.py` + `test/test_dp_material_pipeline_l2.py`（真实 `mw.py decide run` 与回环后端） | passed，49 passed |
| AC-002 | `evidence/codex-pm/self/`，`test_decision_material_semantics.py` | passed，含零 findings 与 notice |
| AC-003 | `evidence/codex-pm/self/`，`test_decision_material_semantics.py` + `test_prepared_pair_selection.py` | passed，42 passed |
| AC-004 | `evidence/codex-pm/self/`，vitest `decision-tool.test.ts` 与 `npm run check`（`cmd /c`） | passed，29 passed；check rc=0 |
| AC-005 | `evidence/codex-pm/self/`，355 passed 回归子集 + `evidence/replay_qg_ballot.py` / `evidence/real-record.json` | passed，两次 check 均 rc=0 |
| 全局质量 | `codex_doc.md` 记录 `npm run check` rc=0、1365 files；`git diff --check` rc=0 | 通过 |
| 独立复核 | `workers/cx-74f2a50b4a2b0443c341/report.md`、`evidence/codex-pm/cx-74f2a50b4a2b0443c341/` | approve，`verify --card` passed |

五条 AC、评审卡验收与结案共用同一份 basis（`contract 25d74baa…` / `source 172cb8c0…`）。一次 AC-004 的 `npm run check` 因 Windows 下 `npm` 不是可执行文件返回 127，随即用 `cmd /c npm run check` 重跑通过；该失败记录保留在证据目录，未删。

## 遗留

- 改动未提交、未发布；试点期间冻结全局版。是否提交这 9 个文件、随哪一版发布、何时重启后端由用户决定。
- A 的语义决定保留独立评审预检，因此**没有当前绑定的 QG 仍是单选项 `fix`**，只是不再无声（带 `ballot_notice`）。要让 `pass` 在无绑定时也上票面（B）或让单候选一律拒绝（C），需另立 key 并承担相应影响。
- 独立评审绑定本身如何生成（`decision_signoff_result.current_scoped_qg_binding`）不归本 key。试点 10/10 `review.status=met` 却没有绑定，是流程/签署面的问题，未修。
- 基线对照：把本 key 改的三个 Python 模块临时换成 `HEAD` 跑同一批 6 个测试文件，`edited` 28 failed / 267 passed，`baseline` 30 failed / 265 passed，无只在本 key 出现的失败。28 个共同失败是既有问题（`decision_material_sources` ↔ `decision_model_context` 循环导入、Windows 控制台编码、signoff QG proof 夹具），未修。
- `test_prepared_cli_source_snapshot.py::test_signoff_binds_file_evidence_and_refuses_a_changed_source[False]` 在 HEAD 单独跑也失败，与本改动无关。
- 评审 worker `cx-74f2a50b4a2b0443c341` 的终态行本窗口无法 `ack_worker_result`（窗口未持有该 key 的 PM claim），留待窗口对齐后处理。
- 真实记录复核中的「当前独立评审绑定」是内存模拟，不是试点真实发生的票面；`evidence/real-record.json` 已用 `simulation_only: true` 标明。
