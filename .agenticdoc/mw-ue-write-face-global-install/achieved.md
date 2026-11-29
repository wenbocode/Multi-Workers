# Dual UE 写面全局安装

## 系统行为变化

以此前全局部署为基线，保留严格模型策略并移植 Dual UE 写面修复。新 pi 和 MW 已构建。全局 agent-team-loop、两个 Python 路径记录和 pi/mw 启动器指向 `mw-ue-write-face-global-20261122`。RenderPerformance 服务继续运行。

## 验收证据

AC-001～003 通过。证据见 `evidence/codex-pm/self/1795318395076881800-x68hay7s/result.json`。用原版 pi 加载器在同一进程验证重载，使用全局安装的 bundle 字节确认加载新版规则。实际 T019 两处声明通过 Python 预检，Engine 源码和整个 Epic 目录仍被拒绝。此为 Codex 自验。

## 遗留

用户负责在原 PM 窗口执行 /reload。实际 T019 派发和 Editor 启动由业务 PM 接续。既有全局文件备份在 `.mw/releases/mw-ue-write-face-global-20261122/deployment-backup`。
