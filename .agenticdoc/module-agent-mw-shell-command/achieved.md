# 交付结果

## 系统行为变化

Windows 的 mw install-cli 注册 checkout 内的 .mw/bin/mw.cmd，沿用现有 PATH 与 Python。当前机器的目录已在 PATH，裸 mw module-agent install 直接可用。重复注册校验文件内容，保留不同的现有 launcher。

## 验收证据

在无 profile 的 PowerShell 中解析裸 mw，运行为含空格路径的独立项目安装，首次安装返回 0，重复安装返回 1，重复注册 launcher 字节不变。见 evidence/codex-pm/self/1795181065744009600-3wuyt__l/command.log。Git 差异检查通过。

## 遗留

launcher 注册仅支持 Windows。沿用前次已知的全仓检查限制，此次使用聚焦 CLI 端到端验收。
