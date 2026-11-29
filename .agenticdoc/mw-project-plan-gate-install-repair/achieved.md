# 已修复项目计划门禁

## 系统行为变化

Gaze 和 Bearing 的项目脚本恢复原生 PLAN → TASKS 检查。备用 AgenticTask skill 快进到 ea4a95b。项目安装的既有签收逻辑保留。

## 验收证据

安装自验从每个项目的两类安装脚本调用实际 check_gate。Gaze 当前计划通过，不完整的隔离计划被门禁拒绝。原脚本备份位于 .tmp/agentictask-plan-gate-6zb6_y9x。

## 遗留

Gaze 仍在 PLAN，由原窗口重试原操作。
