# MW 模型 strict 本机发布

## 系统行为变化

- `dev/AgentTeam` 的 `07353fb1b` 提交仅包含 strict 功能的 9 个实现、测试和文档文件。提交验收逐字核对暂存内容，提交后共享工作树文件字节一致。
- 用户级 pi 扩展及本机 `pi`、`mw` 启动器已切换为 `mw-model-strict-20261122`。发布清单位于 `.mw/releases/mw-model-strict-20261122/release-manifest.json`，原安装入口备份在同一目录的 `deployment-backup/`。
- 安装后通过 pi 原生加载器调用 `/mw model strict on`、`off` 和 `show`。隔离任务的 launcher 分别选中了角色配置与 PM 指定模型，启用与关闭均已验证。

## 验收

- 待提交补丁的独立源码快照通过完整 `npm run check`。本机发布候选通过 coding-agent 构建、MW bundle 构建和新进程运行验证。
- AC-001 至 AC-003 由 Codex 自验。安装后重新检查提交内容、安装入口、回滚备份和新进程，见 [验收记录](evidence/codex-pm/self/1795316548303435000-cjeqickm/result.json)。无独立执行者复核。
- 共享源码更新后，重新校验已提交补丁和本机安装入口，并通过实际启动器复测两种模式，见 [复验记录](evidence/codex-pm/self/1795316649247488700-qyzujfrp/result.json)。

## 遗留

- 活动安装的原发布基线带有两处 `dp-continuity-verify-closure.test.ts` 的测试类型错误。独立构建只叠加 strict 功能，保留了该基线的测试文件。
- 已运行的 pi 窗口需要重新加载扩展才能使用新增命令。项目服务原本处于停止状态。
