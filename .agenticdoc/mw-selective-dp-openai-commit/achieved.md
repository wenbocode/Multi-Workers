# 定向提交 MW 改动

## 系统行为变化

- `8f1184ce6` 提交 `mw model` 的 OpenAI 前缀、凭证路由、运行文件及测试。
- `e61268571` 提交 DP 阻塞回执、分支当前决策工具的接入、查询说明及测试。

## 验收证据

AC-001 由 Codex 自验。隔离快照的 `npm run check`、98 项 Python 测试和 2 项定向 TypeScript 测试通过。两次提交的路径和内容逐字节比对通过，暂存区为空。核验见 `evidence/codex-pm/self/1795087278066660400-uuu28c7n/result.json`。

## 遗留

其它未提交改动保留在工作区。没有推送或部署 DP 回执。
