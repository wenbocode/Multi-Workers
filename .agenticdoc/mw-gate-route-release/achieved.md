# 交付结果

## 系统行为变化

全局 Pi 已安装独立发布包 `dual-independent-20261120-gate-route`。PM 对无对应 framework gate 的 SPEC 审核会得到本地 `not-applicable`。Autopilot 未启用时，真实待审 gate 仍保持待审状态。发布包保留 Dual Engine 源码写保护、限定的 UBT 构建产物路径和 Python bearer 修复。

## 验收证据

- AC-001 和 AC-002 由 Codex 自验。43 个 TypeScript 测试、36 个 Python 测试和候选 bundle 加载通过。记录在 `evidence/codex-pm/self/1795187774952606200-z0tx4bt2/result.json`。
- AC-003 由 Codex 自验。扩展 SHA-256、Python 路径和新 Pi 进程加载通过。记录在 `evidence/codex-pm/self/1795187825856456600-nnqd33ul/result.json`。

## 遗留

现有 Pi 窗口和 MW 后端未重启。已有 Pi 窗口在下次重载时启用新扩展。旧安装文件保存在发布目录下的 `deployment-backup`。
