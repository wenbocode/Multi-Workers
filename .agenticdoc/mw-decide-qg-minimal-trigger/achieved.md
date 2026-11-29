# mw-decide-qg-minimal-trigger · 实际交付

## 系统行为变化

需要 QG 时，PM 可以不填任何 `material` / `preparation` 字段：`ask_decision` 工具从当前会话分支的最后一条 assistant 文本取有界窗口事实，`mw decide run --stdin`（以及 `decide draft`）在 `dp == "dp-QG"` 且两个业务层同时缺省时，从当前 key 的独立评审工件派生完整决策本，再走原有发送路径。

派生只把 `workers/<worker>/report.md`（或 `output.md`）里 `## Quality Gate Report` 表格的 criterion ID、verdict 和 `path@sha256` 证据作为机器判据来源；窗口输出只进入 `material.review_findings`，带 `[window-output: ...]` 来源标记和截断说明，不生成 `model_context.review`，不创建绑定对象。显式 envelope、其它七个 DP、dp-route、注册表、`_qg_ballot_choices`、`mw.py` 的 `pass` 后置校验、`current_scoped_qg_binding`、freeze / `path@sha256` 链、正常 `pass + fix` 多 choice 均未改。

三处实现决定：D7 —— `context` 是固定五槽白名单（dp-QG 只允许 `error_excerpt`），故窗口文本用 envelope 顶层专用键 `window_text`，并同步加入 `_DECIDE_PREPARED_KEYS` 与 `decision_drafts.FIELDS`；D8 —— PM-free 时 TS 本地没有 `basis_catalog`，结果对象采信后端已校验的 D-036 权威键 `choice` / `basis_id` / `basis_text`，并断言 `answers` 一致，不一致即 `bad-response`；D9 —— 独立评审 F-01（major）指出 `reviewed_signoff_candidates()` 会 yield 被 worker 报告反引号引用的 `evidence/*.md`，已用 `_WORKER_REPORT` 正则把主报告限定为 worker 报告，并补两条来源边界负例。

## 验收证据

五条 AC 全部 `verdict=passed` / `exit_code=0`，共用同一 basis：

- `contract_sha256 = ec896987667a3cb51704a15b0528972c52e29bd2e08c4ba6a0700fb0f831c5ca`
- `source_sha256 = e690d13137613633b2b921b5166d631811d1584302579f339b70b2b3c4385476`

| AC | 命令 / 结果 |
|---|---|
| AC-001 | `run_checks.py ac001`：`test_decision_qg_minimal.py` 9 passed；真实 `mw decide run --stdin` 与 `decide draft` 入口下派生 envelope 与手写 envelope 票面、答案一致 |
| AC-002 | `run_checks.py ac002`：`decision-tool.test.ts` 35 passed（29 原有 + 6 新增），含 `ctx.sessionManager.getBranch()` 注入窗口文本 |
| AC-003 | `run_checks.py ac003`：6 passed / 3 deselected；无合格报告零调用拒绝、证据篡改扣下 `pass`、超界截断、其它 DP 原契约、单字段不派生、伪 evidence 表不能成为来源 |
| AC-004 | `run_checks.py ac004`：4 passed + `test_decision_qg_real_binding.py` 8 passed；双结论、显式 envelope 原路径、绑定链回归 |
| AC-005 | `run_checks.py ac005`：`cmd /c npm run check` rc=0（`No fixes applied`）、9 passed、35 passed、`git diff --check` rc=0、`check_review_report.py` rc=0 |

日志在 `evidence/checks/`，逐条 `check --ac` / `verify --card` 记录在 `evidence/codex-pm/`。S0 探针结论见 `evidence/s0-result.txt`、`evidence/s0_probe.py`。

## 独立评审

- 首张只读评审 `workers/cx-571c66c896692f5cefd9/report.md`：`rework`，F-01（major）为 QG 报告来源边界。PM 核实 `decision_signoff_result.py:1473-1484` 后确认成立，按 D9 修复；评审另称 `evidence/checks/` 无可读取日志，实际派发前已有 5 份日志，已在复核卡中逐条指认。
- 复核卡 `workers/cx-7a42b30be2825771988b/report.md`：最终 `approve`，`F-01：已解决`，`无阻塞项`；逐条核对了两条新负例、修复后的 AC 记录与共同 basis。
- 两张卡均经 `verify --card ... --ac AC-005` 记录 `verdict=passed` / `exit 0`。首轮 `source c7bd89c1…` 的 AC 记录保留但在源码修复后失效，已由新 basis 的 4 条记录取代；历史记录未删除。

## 回归对照

`evidence/baseline-comparison.json`：基线 `a109f9cc3` 导出树与当前树在 3 个 pytest 模块上失败 ID 完全相同（2 个 signoff fixture 的 `finalize` + 8 个 retired-id / dashboard 历史用例），`current_only_failures: []`。这是聚焦对照，不是全量 broad set；10 条共享失败为已记录基线。

## 遗留

- repo-only：未提交、未发布、未重启后端；源码改动只有重新安装/重启后才会在运行中的服务生效。1519 条 `.agenticdoc/*` staged deletions 与其它窗口文件未动。
- 路线 A/B（窗口输出是否直接支撑 `pass` 生效）仍由用户挂着，本 key 采用 A 默认：`pass` 资格仍由当前独立评审绑定链决定。
- 未覆盖全量 83 文件 broad regression、真实外部决策服务、部署后运行态、运行中后端重启。
- 独立评审未现场执行 npm check / pytest / vitest，AC-005 的命令由 PM 执行并留证。
- 后续独立工作（不属本 key）：key1 显示回退、框架 `done` / `finalize` / 写日志过程缺陷、陈旧测试清理、PM 一键生成独立评审绑定、窗口输出支撑 `pass` 的路线 B。

## 修改面

- `packages/multi-workers/decision_qg_minimal.py`
- `packages/multi-workers/mw.py`
- `packages/multi-workers/decision_drafts.py`
- `packages/multi-workers/test_decision_qg_minimal.py`
- `packages/multi-workers/CHANGELOG.md`
- `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts`
- `packages/coding-agent/test/suite/decision-tool.test.ts`
- `packages/coding-agent/CHANGELOG.md`
