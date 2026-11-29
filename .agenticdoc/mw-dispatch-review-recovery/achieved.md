# 派卡与复核恢复交付

## 系统行为变化

- 硬门禁只判断卡片列出的真实必读输入，处理示例围栏、否定指令和嵌套列表。重派重新核对已增删的证据。
- 两张卡的范围复核摘要可并发刷新，锁内重读并原子替换，保留两次更新。
- 部分发布的同版本恢复沿用冻结的裁决 ID 和动作证据，补齐执行和结算回执。

## 验收与复核

- [命令日志](evidence/codex-pm/self/1795886919929742900-6lpyitf_/command.log)记录 112 项 Python 通过、1 项跳过及 31 项 Vitest 通过。独立只读复核通过。
- 暂存区摘要保持 `b2e3e02ce0eb4aa69d345e7b325e869ac792cf42`。未构建或提交。

## 遗留

构建和部署留待用户安排。

## 修改面

- `packages/coding-agent/src/extensions/agent-team-loop/pm/ui-bridge.ts`
- `packages/coding-agent/src/extensions/agent-team-loop/shared/dispatch-card.ts`
- `packages/coding-agent/test/extensions/dispatch-card-read-paths.test.ts`
- `packages/multi-workers/mw.py`
- `packages/multi-workers/replan_tasks.py`
- `packages/multi-workers/scope_review.py`
- `packages/multi-workers/test_replan_tasks.py`
- `packages/multi-workers/test_scope_review_card_refresh.py`
