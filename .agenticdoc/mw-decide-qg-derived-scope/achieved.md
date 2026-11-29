# mw-decide-qg-derived-scope · achieved

## 系统行为变化

- dp-QG 在 PM 零字段时派生评审范围，不再跳过缺 `path@sha256` 的 criterion 行。修复前，一份「AC-001 带 hash 的 PASS + AC-002 只有文字说明的 FAIL」的独立报告会派生出只含 AC-001 的评审范围，带 scope 的绑定只校验 scope 内的行，真实入口返回 `available: true, choice: "pass"` 且无 notice（`evidence/p1-repro.md`）。修复后同一输入在真实 `mw decide run --stdin` 入口返回 rc=2、`reason=input-incomplete`、`transport_attempts=0`，`detail` 点名报告路径与 `AC-002 (FAIL)`。
- 全部行都缺 `path@sha256`（试点形态：裸 sha256、文字说明）时同样点名每一行后拒绝，不再落到通用的“没有带证据的报告”。
- 候选报告里有一份每一行都带 `path@sha256` 时，选用第一份这样的报告；字典序靠前的残缺报告不再抢在完整报告之前被选中。
- 未变：全部行带 `path@sha256` 时的票面、`pass` 资格、`basis_catalog`、`reasons = {}`、篡改证据扣下 `pass`、其它 DP 的 envelope 契约；TS 工具、`mw.py`、`decision.py`、`decision_signoff_result.py`、`_qg_ballot_choices` 未改。
- 验证：`test_decision_qg_minimal.py` 12 passed（9 条既有 + 3 条新增，新增三条在修复前 3 failed）；`test_decision_qg_real_binding.py` 8 passed；`decision-tool.test.ts` 35 passed；`cmd /c npm run check` rc=0；`git diff --check` rc=0。AC-001..AC-005 均为 `verdict=passed`，basis `contract 2052c12ec7fb…` / `source 040318001a4d…`。独立评审 `cx-bc9153a48b1b45fcddc6` 结论 approve、无阻塞项，PM 复核见 `evidence/pm-verification.md`。

## 遗留

- 运行环境未生效：改动只在仓库工作树，未提交、未发布、未重启后端。全局 `mw` / `pi` 命令与后端进程所用的两份 release 均不含前序 key 与本 key 的任何改动。
- 行契约的残留边界（派生器与绑定链共有，不在本 key 范围）：criterion ID 不在第一格或写成小写的行不是机器行；只写在 Quality Gate 表格之外的 FAIL 不被识别；同一 criterion 出现多行且都带证据时派生器不单独诊断，由绑定拒绝重复 ID。
- 全部行带 `path@sha256` 但存在 FAIL 行时，零字段模式仍不从 FAIL 行派生 `model_context.reasons`，结果是零调用的 `qg-review-incomplete` 拒绝，PM 需回退到手写决策本才能拿到 `fix` 票。这是 `mw-decide-qg-minimal-trigger` 的既有行为（D3）。
- 前次复评审出的 P2（按字典序选报告，不是最新或绑定链认可的那份）、P3（零字段加 `preview=true` 本地被拒）、P4（`window_text` 为空时的默认文本与脱敏未验证）、P5（零字段模式无端到端测试）仍开放。
- 评审 worker `cx-bc9153a48b1b45fcddc6` 的终态行需在有该 key 认领的窗口 ack；本窗口以 `codex` 认领，无 PM 认领可 ack。

## 修改面

- `packages/multi-workers/decision_qg_minimal.py`
- `packages/multi-workers/test_decision_qg_minimal.py`
- `packages/multi-workers/CHANGELOG.md`
