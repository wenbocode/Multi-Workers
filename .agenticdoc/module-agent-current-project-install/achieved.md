# 交付结果

## 系统行为变化

MW 的 module-agent install 可以从当前控制工作区直接运行，使用既有配置定位 single、dual 或 partition 开发目录，默认以目标目录名为模块名，并选择 Source 或 src。--module 指定开发目录内的插件或模块。原 --target 入口仍可显式安装。

## 验收证据

真实安装覆盖 single、dual、partition、相对插件路径和显式目标，验证目录可复现及 Ask，并验证越界路径和重复安装保护。包内检查通过。AC-001 至 AC-003 见 evidence/codex-pm/self/1795179348513266600-8typycru/result.json。

## 遗留

安装验证使用独立示例项目。MW 全仓 npm run check 会改写共享工作区，前次自动审批已拒绝该操作，只读全仓预检有既存嵌套 Biome 配置问题。本次 Git 差异检查和 Python CLI 端到端验收通过。
