# mw-dp-auto-repair-limits 交付记录

## 系统行为变化

- 草稿按同一修复周期累计三轮。初检及宿主复核为零轮，部分进展保留已使用轮数。第三轮通过可继续判定，第三轮仍有问题则返回 `decide-locally`，附草稿编号和轮数。
- 旧超时对账记录只可为其对应草稿的替换启动一次新计数。临时不可用后可重新校验。已封顶的事项可凭绑定原草稿的人工批准开启新的修复周期。
- 已绑定的 PM 回执通过原事件锁统计非法 `check_only`。初次报告问题，后续三次失败触发暂停。保留原事件、待对账状态和有效纠正入口。

## 验收与复核

- [验收日志](evidence/codex-pm/self/1795885440383949100-xesfbcpi/command.log)记录 Python 53 项、Vitest 66 项和 `npm run check` 通过。
- 独立复核通过。暂存区摘要为 `b2e3e02ce0eb4aa69d345e7b325e869ac792cf42`，与开始时一致。没有提交或运行 `npm run build`。检查自带的浏览器 smoke 在临时目录打包，已清理。

## 遗留

无。

## 修改面

- `docs/decision-points.md`
- `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts`
- `packages/coding-agent/test/extensions/dp-auto-minimal.test.ts`
- `packages/multi-workers/decision_drafts.py`
- `packages/multi-workers/test_decision_drafts.py`
- `packages/multi-workers/decision_receipts.py`
- `packages/multi-workers/test_decision_receipts.py`
