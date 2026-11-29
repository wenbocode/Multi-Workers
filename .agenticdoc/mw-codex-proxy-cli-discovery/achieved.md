# Windows Codex CLI 查找和 UEPerformanceFlow 恢复

## 系统行为变化

受管代理优先通过 PATH 或显式参数解析 Codex CLI。Windows 的默认命令查找失败时，管理器查询当前用户已注册的 Codex 包并定位随附 CLI。后台进程使用解析出的绝对路径。

在 UEPerformanceFlow 可重现旧错误。PM 从 PATH 排除桌面 CLI 后，通过 pi 的 /mw proxy start 完成冷启动，7011 返回 ready，ChatGPT 登录和 gpt-6.1-sol 的实际调用通过。定向测试 29 项通过。

## 遗留

根 npm run check 由 mw-pm-dp-continuity 既有快照的嵌套 Biome 配置阻断，归该工作区维护者处理。
