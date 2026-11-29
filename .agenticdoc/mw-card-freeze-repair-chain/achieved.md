# achieved.md · mw-card-freeze-repair-chain

## 系统行为变化

PM 改完已冻结的任务卡后，从「只有一句 `reviewed content changed`」变成一条可执行的修复链，且刷新不会扩大授权：

1. `scope_review.Scope.review()` 在 cards 哈希不符时给出 `mw scope-review --project <项目> --key <key> --approve-card tasks/<卡>.md` 与当前 `sha256`；plan/replans 组文案不变。
2. 新增 `scope_review.refresh_card()`：重新校验目标与计划哈希、要求该卡已有 `verdict=approve` 且锚点/entry/failure/minimum 合法、拒绝非 `tasks/` 引用与符号链接卡，只把 `cards.<ref>.sha256` 改成当前值；不创建审批、不改锚点、不改其它字段。
3. 人写面命令 `mw scope-review --project … --key … --approve-card …`（`mw.py` 与 `scope_review.py --approve-card` 两个真实 CLI）：成功 rc 0，缺审批/坏引用/过期复核 rc 1 且零写入；幂等重复执行不写文件。
4. `dispatch-card-paths` 拒绝只在该 key 的 `scope-review.json` 冻结了这张卡时追加一行刷新提示；无复核、损坏 JSON、非 `tasks/` 卡时安全省略，其余拒绝文本逐字节不变。
5. 文档 `packages/multi-workers/docs/plan-closure.md` 与两个 `[Unreleased]` CHANGELOG 记录了上述行为。

未变：卡片格式、`scope-review.json` 结构、派发门禁顺序、replan amend、decide 默认关闭的既有实现；未提交、未发布、未重启后端。

## 验收证据

主记录 `codex_doc.md`「执行与验收」列出全部 `result.json` 路径；本处只给结论。

- AC-001：`evidence/ac001.txt`，2 例通过；真实派发准入拒绝含完整命令与新哈希。
- AC-002：`evidence/ac002.txt`，10 例通过 + `mw.py scope-review --help` rc 0；只改一个哈希，六类非法输入零写入。
- AC-003：`evidence/ac003.txt`，分组用例 + 一次不中断的端到端链（改卡 → 拒绝 → 一条命令 → 同入口准入）。
- AC-004：`evidence/ac004.txt`，vitest 3 文件 63 用例通过、`npm run check` rc 0 且 `No fixes applied`。
- AC-005：`tasks/review-card-freeze-repair.md` → `workers/cx-e284c288f0d5e4684f08/report.md`（`最终结论: approve`、`无阻塞项`），`codex_pm.py verify --card review-card-freeze-repair --claim-id codex --ac AC-005` 通过；PM 复核与补修见 `evidence/pm-verification.md`。
- 补充：python `test_scope_review_card_refresh.py` + `test_scope_review.py` 15 例通过；`scope_review.py` 直接 CLI 也实测 rc 0 / rc 1。

## 遗留

- 一次 AC-004 记录因外部写入未跟踪的 `packages/multi-workers/templates/dispatch.example.yml` 而标 `stale`（命令本身 rc 0）；源码稳定后全部 AC 已按同一快照重跑。
- `dispatch_worker` 的「只检查不写入」参数仍待用户确认；scope-review 的 plan 行刷新统一入口属相邻工作。
- 两个 CHANGELOG 与 `ui-bridge.ts`、读路径测试文件同时带有其它未提交 key 的改动；提交时须按实际 diff 逐条确认，不整文件代提交。
- 本窗口运行版本 `95bdcd94e` 的写日志未生效，`change-set.json` 的 coverage 以本页 `## 修改面` 为准。

## 修改面

- `packages/multi-workers/scope_review.py`
- `packages/multi-workers/mw.py`
- `packages/multi-workers/test_scope_review_card_refresh.py`
- `packages/multi-workers/docs/plan-closure.md`
- `packages/multi-workers/CHANGELOG.md`
- `packages/coding-agent/src/extensions/agent-team-loop/pm/ui-bridge.ts`
- `packages/coding-agent/test/extensions/dispatch-card-read-paths.test.ts`
- `packages/coding-agent/CHANGELOG.md`
