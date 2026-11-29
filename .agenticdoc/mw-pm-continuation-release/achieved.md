# MW 签收与后继修复发布

## 系统行为变化

用户级 `mw`、`pi` 和 MW 全局扩展已切换至冻结版 `mw-pm-continuation-bbfe38d74a`。发布清单绑定 `dev/AgentTeam` 的提交 `90ace0f6f942ff8b6f2cc51cf6f0cb5456b45fba`。提交包含经隔离验证的 10 个源码与测试文件。旧版及五个入口回滚文件保留在该发布下的 `deployment-backup`。

## 验收

- 隔离工作树 140 项 Python 与 19 项 pi 回归通过，构建和扩展加载自检通过。
- 提交补丁、已安装源码、全局入口和清单均已核对，AC-001 至 AC-003 通过。证据 `evidence/codex-pm/self/1795510442321535200-97xbob4s/result.json`。

## 遗留

`npm run check` 与原基线具有完全相同的 58 条类型诊断，已由用户批准本次提交例外。UEPerformanceFlow 现有后台仍记录旧版，本次范围为 MW 全局安装与本地 Git 提交。
