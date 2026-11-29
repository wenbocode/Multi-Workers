# 结案修改面留痕的提交与全局安装

## 系统行为变化

- `dev/AgentTeam` 提交 `a903f6636` 将本次留痕功能、覆盖率和认领修复、测试与文档一起纳入历史。只提交了交付范围内的 14 个文件，已核对其他暂存项逐项一致。
- 全局 `mw`、`pi` 和 MW 扩展切换到 `mw-write-journal-a903f6636`。当前 pi 版本号为 `0.83.0`，区分本次发布使用构建标识和提交。
- 用已安装的 Codex PM 入口跑通临时 key 的全流程。声明中的 `b.py` 缺少机器观察，结案将其列为覆盖缺口，并保存修改面记录的指针。新启动的 pi 中 `/mw version` 报告本次发布的 CLI 和 MW Python 路径，`duty-on` 仅注册一次。

## 修改面

无改动。

本任务提交此前两个 key 已交付的修改，并在隔离目录构建和安装。提交的文件可由 `git show --stat a903f6636` 查询。

## 验收证据

- AC-001 的范围和暂存项核对见 [提交日志](evidence/codex-pm/self/1795579681066581700-ec_1q2vn/command.log)。
- AC-002 的完整检查、45 项 Python 回归、15 项 Vitest 回归和两项构建见 [候选版验证日志](evidence/codex-pm/self/1795579550661418900-dkeni4cz/command.log)。
- AC-003 的结案、值守和版本实跑见 [安装验证日志](evidence/codex-pm/self/1795579702361834600-0p0zhq0c/command.log)。安装前的入口文件备份在发布目录的 `deployment-backup` 下。

## 遗留

- 运行中的旧 pi 窗口和后端在重新启动后加载全局默认版本。
- 本地提交未推送。
