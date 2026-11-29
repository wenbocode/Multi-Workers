# mw-spec-goal-scope 交付

## 系统行为变化

常规 MW SPEC、命令补写和 autopilot 提示使用四行目标格式。MW 计划阶段、交互与 autopilot 派发、启动复验和 replan 检查目标与计划摘要、任务归属及内容复核。目标方向、范围与停止条件明确引用；只有对实际入口、可观察失败及最小工作完成复核的提案可以通过。

## 验收证据

- AC-001 由 Codex 使用当前模型的 faux 测试和计划入口用例自验。
- AC-002 与 AC-003 由 Codex 使用定点 Python 测试自验。T43 错哈希修复放行，挂同一 AC 的公共 C++ API 扩张阻断，复核后插入额外内容也阻断。
- 变更 TypeScript 文件的 Biome 检查、coding-agent 源码类型检查及 diff 检查通过。

## 遗留

- 本机全仓检查受历史快照及发行目录中已有的嵌套 Biome 配置阻断。直接全仓类型检查另有 AI 测试模型 ID 错配。
- 外部原生 AgenticTask 由独立仓库维护，CLI 已提供 MW 带复核的阶段推进入口。有效的语义判断由 PM 完成，门禁校验其复核记录。
- 原 UEPerformanceFlow key 只读核对，回归使用隔离夹具。全局 mw/pi 未部署切换。
