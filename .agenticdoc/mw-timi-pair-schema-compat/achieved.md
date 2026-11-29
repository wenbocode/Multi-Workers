# Timi 工具参数兼容

## 系统行为变化

- `auto_comparison.pairs[].candidates` 使用同质字符串数组的 JSON Schema，最少及最多均为两项。
- 36 项 TypeScript 定向回归通过。安装后的新 Pi 进程使用完整 21 个 PM 工具调用 Timi `deepseek-v4.1-flash`，返回 `OK`。探针仅使用合成提示，禁止执行工具。
- 全局版同时包含阶段冻结修复。重复使用 Bearing 原合同副本通过冻结及缺独审阻塞复验。静态检查在隔离副本临时沿用已有的基线测试修正。
- [A/B 对照](../mw-scoped-qg-flow-anchor/evidence/timi-400.md) · [真实探针](evidence/timi-full-toolset.log) · [安装清单](evidence/global-install.json)

## 遗留

- 正常的全局新进程已验证，之前已启动的 Pi 进程需要重新启动以加载最新构建。
