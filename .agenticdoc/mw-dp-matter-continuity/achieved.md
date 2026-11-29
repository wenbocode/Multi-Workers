# 决策事项与对账交付

## 系统行为变化

- dp-auto 发出请求后取消，保留原请求 ID 和草稿引用。重开窗口或补充同一事项的事实时先对账，结果未确认时不发送新请求。
- 同一个 key 内的不同问题各自累计三轮。通过草稿引用修正问题后，旧问题和修正后的问题仍关联原草稿。
- dp-QG 的失败票面通知通过持久化失败回放传递。dp-auto 已知发送的失败用正式传输计数表示。
- TS 和 Python 使用相同的配置键去空白与有效行规则，PM 提示随新回合刷新，签收文档使用当前入口。

## 验收与复核

- [命令日志](evidence/codex-pm/self/1795886919776540700-mw7ezagh/command.log)记录 57 项 Python、141 项 Vitest 以及 Biome、TypeScript 和静态依赖检查通过。独立只读复核通过。
- 跳过浏览器 smoke 打包。暂存区摘要保持 `b2e3e02ce0eb4aa69d345e7b325e869ac792cf42`，未构建或提交。

## 遗留

构建和部署留待用户安排。

## 修改面

- `docs/decision-points.md`
- `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts`
- `packages/coding-agent/src/extensions/agent-team-loop/shared/decide-policy.ts`
- `packages/coding-agent/test/extensions/decide-default-off.test.ts`
- `packages/coding-agent/test/extensions/dp-auto-minimal.test.ts`
- `packages/coding-agent/test/suite/decision-context-agent-materials.test.ts`
- `packages/multi-workers/README.md`
- `packages/multi-workers/decision_blocked.py`
- `packages/multi-workers/decision_drafts.py`
- `packages/multi-workers/mw.py`
- `packages/multi-workers/test_decision_drafts.py`
