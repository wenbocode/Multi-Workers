# 历史超时恢复

## 系统行为变化

PM 可通过重规划工具读取历史恢复所需的证据，再以确认后的快照签发单独批准。派发仍检查真实超时 run、正式重规划回执、当前认领及新阶段预算。失败历史保持原样。

## 验收证据

- 80 项 Python 回归通过，覆盖旧格式、失效和新预算。现有 TypeScript 超时预算集成用例通过。[Python 自验](evidence/codex-pm/self/1795425736152744900-n7pay7y2/result.json)
- 编译并切换用户级 `mw`、`pi` 和扩展至 `mw-historical-deadline-recovery-20261123`。全局启动和 T118 真实链只读复核通过。[安装验收](evidence/codex-pm/self/1795425879592427000-l8xse1jd/result.json)
- 主工作树全仓检查遇到已有嵌套 Biome 配置。隔离候选包临时修正已有 PM 状态测试调用签名后全仓检查通过，临时调整在构建前还原。

## 遗留

UEPerformanceFlow 的现任 PM 负责批准历史恢复和取得新执行预算。此次验收未改项目记录或派发 T118，已打开的 pi 窗口需重新加载新包。
