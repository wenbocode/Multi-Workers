# mw-duty-watch-global-release 交付记录

## 系统行为变化

- 用户级发布 `mw-duty-watch-20261125-95bdcd94e` 包含 `mw-duty-watch-key` 的八个工作区交付文件。发布以前一冻结版为基底，清单单独记录未提交的值守源码哈希。
- 全局 `mw`、`pi` 和 pi 的 MW 扩展切换到本次冻结版。未配置独立值守扩展的 pi 会话从全局注册 `/duty-on`，已有项目值守配置优先。`pi --version` 为 `0.83.0`。
- 发布清单保存在 `C:/Users/wenbozhou/.local/share/multi-workers/releases/mw-duty-watch-20261125-95bdcd94e/release-manifest.json`，切换前的全局入口和扩展保存在同目录的 `deployment-backup/`。

## 验收证据

- AC-001。隔离副本 `npm run check` 通过，MW 扩展和 pi 构建通过，Node 回归 45 项、Vitest 回归 22 项全部通过。候选版源码逐项校验与工作区匹配。`evidence/codex-pm/self/1795575824118067700-29nbu2ih/command.log`。
- AC-002、AC-003。切换后另起进程运行 `mw version`、`pi --version` 及 `/mw version`，核实全局入口、当前 pi CLI、MW Python 和扩展路径。全局与项目配置场景各只注册一个新版 `/duty-on`。值守回归使用隔离工作区和 faux provider 验证单 key 观察。`evidence/codex-pm/self/1795576063731591400-mk9unaqe/command.log`。
- 独立复核确认会话内去重和动态工具注册路径，并提出切换失败时继续回滚其余文件的改进。切换前已落实。

## 遗留

- 已打开的 pi 窗口需要重开才能启动新版 CLI。这次验收使用新进程。项目后台服务的记录仍为 `61e40b1988`，运行中的后台版本不在本次用户级入口验收范围内。
- 后续冻结版若替换用户级发布目录，需要随入口切换更新值守扩展的引用。工作区值守源文件仍由原任务管理。
