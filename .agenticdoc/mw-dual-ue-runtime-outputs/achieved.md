# Dual UE 原生生成写面

## 系统行为变化

Dual 的任务重规划、派发、并发校验和 Worker 使用同一组 UE 生成路径规则。Windows 本地 UE Saved、共享 DDC、UBT 日志和现有空的无人值守错误报告 opt-out 标记可写进任务声明。Editor 自行维护该标记，显式工具写入被拒绝。Engine 内允许列明的构建和运行产物、插件生成目录和 .NET 编译目录。源码、构建脚本和输入配置仍受保护。

## 验收证据

AC-001～003 的 Codex 自验见 `evidence/codex-pm/self/1795316682061386600-6ydicqzp/result.json`。Python 127 项、TypeScript 43 项及全仓 TypeScript 类型检查通过。RenderPerformance 按现有配置用新源码执行只读预检，T019 两处通过。同期根 `npm run check` 被既有嵌套根 Biome 配置阻断。无独立复核。

## 遗留

RenderPerformance 进程仍使用旧版。候选构建、宿主切换和真实 Editor 启动留待部署授权及业务 key 的验收。
