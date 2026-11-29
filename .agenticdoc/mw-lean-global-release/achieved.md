# MW 精简全局安装

## 系统行为变化

- 用户级 `mw`、`pi`、MW 扩展和运行路径文件已切换到冻结版 `mw-lean-2395dd1af7`，pi 版本 `0.83.0`。旧入口和扩展的回滚副本位于新发布的 `deployment-backup`。
- Multi-Workers 的 `dev/AgentTeam` 提交 `606ee4014`，包括用量终态、Worker 交付、replan、PM 提示、规则与相关测试。AgenticTask 的 `master` 提交 `df8ecf6`，包括阶段建议规范源及两个镜像。按暂存的文件内容逐个核对提交，其他会话的改动保留在工作区。

## 验收证据

- 冻结候选在相同依赖下通过 `npm run check`、MW bundle 自验和 pi 编译。全检对候选中三个无关文件的格式化已还原后重建。候选源文件与所提交内容逐项核对，运行模型目录沿用前一个冻结版。
- 切换后复验 `mw`、`pi` 新进程、全局路径、扩展加载、replan 注册和回滚文件哈希。 [正式验收](evidence/codex-pm/self/1795519159497742300-uirvw8nh/result.json)

## 遗留

- 两个提交是本地提交。AgenticTask 的远端发布与其他项目的框架同步另行处理。
- 已运行的 pi 窗口与项目后台按各自生命周期切换。RenderPerformance 试点另立任务。
