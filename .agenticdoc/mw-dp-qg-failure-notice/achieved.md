# mw-dp-qg-failure-notice 交付记录

## 系统行为变化

- dp-QG 的 Python 回复携带合法 ballot_notice 时，失败结果首行 JSON 与工具详情都包含同一结构化字段。同事项重放保留通知和失败状态，只复用一次已取得的回复。
- 通过现有解析器过滤无效格式，票面诊断仅用于 dp-QG。既有失败原因与反馈保留。

## 验收与复核

当前源码快照上 66 项 TypeScript、8 项 Python 定向测试和 npm run check 通过。独立复核通过。未构建、提交或部署，暂存区原始清单哈希仍为 `b2e3e02ce0eb4aa69d345e7b325e869ac792cf42`。

## 遗留

本次验收使用离线调用和真实本地 CLI 测试。

## 修改面

- `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts`
- `packages/coding-agent/test/suite/decision-tool.test.ts`
