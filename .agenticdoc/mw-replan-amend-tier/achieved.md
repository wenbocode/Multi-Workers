# Achieved: mw-replan-amend-tier

## 系统行为变化

- 新增 L1 轻量修订动作 `plan.action=amend`：worker 第一次 `failed` / `needs-clarification` / `lost` 后，PM 可以用一次 `replan_tasks preview` → `apply` 发布一张只改正文文本的后继卡，绑定失败 run、父卡与修订卡哈希、原 coverage、不可变章节哈希，不需要在 `scope-review.json` 里预写 `replans[version]` 或 `cards[ref]` 审批；派发准入按机器修订记录重算哈希放行。
- 新增 L2 升级：同一卡家族（根卡 + amend 后继卡）累计两次不达预期时，`amend` 返回 `escalation-required:` 并点名 `narrow`/`split`；换 `task_key` 不重置计数，重派同一卡仍被 `replan-required` 拒绝。
- L0 正常接续、worker 成功、现成卡可派路径未改；`scope_review.py` 与 PLAN→TASKS 的人审文件语义未改，`scope.check_plan()` 对 amend 仍然执行。
- 反绕过约束：除 `parent_worker_run` 外的表头、`写入允许面`、`写入禁止面`、`验收命令` 逐字相同，`covers` 等于原覆盖、`retained` 为空、依赖与 resources 与父卡一致、reason 必须写明具体缺陷；不满足时在发布卡之前拒绝。

## 验收证据

- 真实 `replan_tasks.py` stdin/stdout CLI 的 `inspect` → `preview(amend)` → `apply` 成功，机器 amendment 记录与已发布卡哈希一致：`evidence/run_checks.py ac001`；`codex_pm.py check --ac AC-001` 记录见 `evidence/codex-pm/self/`。
- 范围、表头、写面、依赖、resources、父 run、源状态逐条拒绝：`evidence/run_checks.py ac002`；同一批用例在 HEAD 版模块下 `3 failed`（`unknown disposition`），工作树版通过，见 `evidence/baseline-comparison.md`。
- 一次失败放行、第二次失败 `escalation-required:`、重派仍被拒：`evidence/run_checks.py ac003`。
- `test_replan_tasks.py` 全量 `91 passed`、`replan-context.test.ts` `7 passed`、`cmd /c "npm run check"` rc=0（`No fixes applied`）、`git diff --check` rc=0：`evidence/run_checks.py ac004`。
- 独立评审首轮 `workers/cx-18c202945832933d1aa1/report.md` 为 `rework`（F-01）；PM 复核 `evidence/pm-verification.md`；修复后复核卡 `tasks/review-amend-tier-followup.md` 的 `workers/cx-7f166b62d734d7eafead/report.md` 给出 `approve` / 无阻塞项；`codex_pm.py verify --card review-amend-tier-followup --ac AC-005` 通过。
- 五条 AC 共用同一 `contract_sha256` / `source_sha256` basis，记录见 `evidence/codex-pm/`。

## 遗留

- D1 相邻工作另开 key：派发前校验卡内路径存在性、review 卡默认要求 `worker_file` 写 `report.md`、`pm-state.md` 瘦身与机器字段工具托管。
- 本机未提交、未发布、未重启后端；release 与后端仍运行旧代码，改动只在仓库工作树中，需另行授权才能生效（`mw build --install` + 窗口 `/reload`，后端重启）。
- `immutable_sections_sha256` 是冗余证据字段，派发准入未单独校验它（整卡哈希已绑定不可变章节）；两轮独立评审均认为不构成放行面。
- 首轮 rework 报告保留，不改写；其 F-01 已在 `evidence/pm-verification.md` 中说明并修复。worker `cx-18c202945832933d1aa1` 的处置：结论由复核 worker `cx-7f166b62d734d7eafead` 的 `approve` 覆盖，F-01 已修复并复验通过，历史报告仅作追溯，不阻塞结案。

## 修改面

- `packages/multi-workers/replan_tasks.py`
- `packages/multi-workers/test_replan_tasks.py`
- `packages/coding-agent/src/extensions/agent-team-loop/pm/replan.ts`
- `packages/coding-agent/test/extensions/replan-context.test.ts`
- `packages/multi-workers/docs/task-replanning.md`
- `packages/multi-workers/CHANGELOG.md`
- `packages/coding-agent/CHANGELOG.md`
