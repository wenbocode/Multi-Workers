# achieved.md · mw-decide-qg-minimal-rollback

## 系统行为变化

回退并删除未提交的「零字段 dp-QG 派生」，使工作树与 HEAD 的变更说明自洽。

1. `ask_decision(dp="dp-QG")` 不再接受零字段调用：`material` 与 `preparation` 缺省时回到 `input-incomplete` 拒绝，即已提交的 `a109f9cc3` 的行为。`ask_decision` 不再从会话分支取最后一条 assistant 文本。
2. `mw decide run --stdin` 与 `decide draft` 不再派生 dp-QG book；草稿字段集合里不再有 `window_text`。
3. 两个 CHANGELOG 的 `[Unreleased]` 去掉了对上述能力的四条描述（multi-workers 三条、coding-agent 一条）。
4. 未变：票面绑定（`a109f9cc3`）、回执 / 捕获 / 显示（`893d7d200`）、replan 分层（`1ca78b920`）、读路径门禁的未提交改动。

删除依据（只读实测）：两个仓库 1410 份 worker 报告里只有 9 份带 `## Quality Gate Report`，全部是 decide 时代的产物，decide 关闭后的 key 派生恒拒绝；真实案例派生出的判据是错位的交叉引用和占位符，未覆盖面是写死的一句话。

## 验收证据

- AC-001..AC-004 全部 `passed`，同一契约 `7142744dcb87…`、源码 `8d0a7c2b2c58…`（`evidence/codex-pm/self/`）。
- AC-001：源码与测试中没有 `decision_qg_minimal`、`derive_qg_book`、`window_text`；两个未跟踪文件已删除。
- AC-002：四个还原文件与 HEAD 逐字节一致；`shared/dispatch-card.ts` 仍 +497/−0、`pm/ui-bridge.ts` 仍 +118/−2、读路径测试文件仍在。
- AC-003：两个 CHANGELOG 的 `[Unreleased]` 不含零字段派生的描述；读路径条目、`amend` 条目、`a109f9cc3` 的票面条目仍在。
- AC-004：pytest 239 passed（real binding、material semantics、receipts、wire store、replan）；vitest 95 passed（decision-tool 29、dispatch-card-read-paths 27、replan-context 7、dispatch-card-injection 32）；`npm run check` 输出 `No fixes applied`。
- 独立复核：无。本次是对 HEAD 的纯还原加删除，没有新的逻辑路径。

## 遗留

- 未提交。四个还原文件相对 HEAD 无差异，两个删除的文件原本未被跟踪，所以提交时实际需要暂存的只有两个 CHANGELOG。提交、push、发布、重启后端都需要用户明确指示。
- 被删除代码的备份在 `evidence/zero-field-backup/`（未提交差异 patch 与两个文件的 `.bak` 副本）。dp-auto 新设计如果需要「窗口输出摘录」的管线，可以从这里取回会话分支取文本的实现。
- 已结案 key `mw-decide-qg-minimal-trigger`、`mw-decide-qg-derived-scope` 的记录保持原样，没有改写；它们的交付物已由本 key 回退。
- dp 入口整体方案（dp-QG 移出收尾路径、所有 dp 默认关闭且关闭时不影响现有流程、dp-auto 新设计、dp-w-type 简化）另立 key。

## 修改面

- `packages/multi-workers/CHANGELOG.md`
- `packages/coding-agent/CHANGELOG.md`
- `packages/multi-workers/mw.py`
- `packages/multi-workers/decision_drafts.py`
- `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts`
- `packages/coding-agent/test/suite/decision-tool.test.ts`
- `packages/multi-workers/decision_qg_minimal.py`
- `packages/multi-workers/test_decision_qg_minimal.py`
