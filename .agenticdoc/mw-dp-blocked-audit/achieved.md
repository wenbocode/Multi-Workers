# DP 阻塞回执

## 系统行为变化

`ask_decision`、`mw decide run`、`mw decide sign` 和 Autopilot prepared gate 的阻塞回执写入控制项目的 `.agenticdoc/_autopilot/dp-blocked/`。回执记录时间、阶段、原因和可用的 key、任务或决策关联字段。重复阻塞可各自追溯。CLI JSON 和工具详情可提供回执 ID。

## 验收证据

- AC-001、AC-002 Python 自验（92 项通过） `evidence/codex-pm/self/1795086460422601100-9gsbqi1x/result.json`
- AC-001、AC-002 TypeScript 自验（25 项通过） `evidence/codex-pm/self/1795086501974124600-qm7u2303/result.json`
- 改动文件的 Biome 检查和 TypeScript 类型检查通过。未安排独立复核。

## 遗留

仓库已有任务快照包含嵌套 Biome 根配置，阻止全仓 `npm run check`。运行中的 MW 和已安装扩展需在常规发布或重载时使用本次源码变更。
