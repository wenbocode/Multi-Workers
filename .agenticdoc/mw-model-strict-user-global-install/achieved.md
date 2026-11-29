# MW Windows 用户级全局安装

## 系统行为变化

- 已在 `C:/Users/wenbozhou/.local/share/multi-workers` 安装独立运行包。专用 `bin` 是当前 Windows 用户 PATH 的首项。全局 pi 扩展的 MW 和 PM-state 运行入口均指向该安装。
- 迁移源为操作期间已生效的 `mw-ue-write-face-global-20261122`。保留该版的 UE 更新以及 strict 提交 `07353fb1b`。复制运行依赖，重建 10 个用户安装目录内的工作区链接。
- 安装清单记录产物校验、全局扩展烟测和原 PATH、扩展运行入口的回滚备份。

## 验收

- 从仓库之外重建 Windows PATH 并启动新进程，`pi` 和 `mw` 都优先解析到用户目录，pi 版本为 0.83.0。
- pi 原生加载器调用 `/mw model strict on` 和 `off`，隔离任务分别选择角色模型与 PM 指定模型。
- Codex 自验，见 [安装后复验](evidence/codex-pm/self/1795318572683574400-n54n9odg/result.json)。无独立执行者复核。

## 遗留

- 之前启动的终端可能仍持有旧 PATH。已有 pi 窗口需要重载扩展，新窗口使用已安装版本。
