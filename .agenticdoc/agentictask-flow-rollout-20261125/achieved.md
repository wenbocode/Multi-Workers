# AgenticTask 八项目发布交付

## 系统行为变化

- AgenticTask `master` 从 `679dbfb` 快进到 `1828e9882066facbae32191f395eceb56bc3d02f`。发布两笔既有提交，更新状态负例、C++/Unreal Engine 生命周期评审及按需 `[FLOW]` 日志规则。
- Multi-Workers、Bearing、Overcode、AssetsGate、Gaze、RenderPerformance、SceneProfiler、UEPerformanceFlow 的 Codex skill、Claude 适配器和框架清单均为 `1828e98`。
- 发布以官方安装器生成的 Claude 适配器为准。各项目 `.mw/agentictask-flow-rollout-20261125-backup/` 保存更新前的 Claude 文件、框架清单和 Codex skill 提交号。

## 修改面

- `.agents/skills/agentic-task/` 的已安装 Git 克隆。
- `.claude/skills/workflow-code-gen/SKILL.md`
- `.claude/skills/workflow-review/SKILL.md`
- `.claude/skills/workflow-structured-logging/SKILL.md`
- `.claude/skills/workflow-system-design/SKILL.md`
- `.agentic-framework`

## 验收证据

- AC-001。`git ls-remote` 返回目标完整提交。核对两个提交的 12 个文件、四组工作流镜像和脚本镜像。
- AC-002。对八个项目逐一验证 Codex clone 的 HEAD、远端跟踪提交、干净状态、官方 `diff-installed.py`、Claude 文件和框架清单。项目及备份见 `evidence/projects.json`。
- Codex 自验命令及完整结果见 `evidence/codex-pm/self/1795577357841524800-_2dvi5z0/result.json`。

## 遗留

- 已打开的会话在重新加载或重开后读取新版工作流。发布冻结源码保存在控制工作区 `.mw/agentictask-flow-rollout-20261125/source/`。
