# dual-ue-editor-ui-global-release 交付记录

## 系统行为变化

本机用户级发布 `mw-ue-editor-ui-22e293536` 从当前冻结版叠加该提交。全局 MW、pi 启动入口与扩展 Python 路径切换到新发布目录。沿用 pi 0.83.0 和既有编译产物。全局入口的原始文件备份位于新发布目录的 deployment-backup。

## 修改面

无改动

本次只安装全局运行产物和维护任务记录。

## 验收

候选版与安装后由 Codex 使用隔离的已有 dual 配置验证。同步在控制根和游戏根部署完整技能，保留原 target.yml。新 pi 会话检查技能命令及 MW 版本。

自验证据 `evidence/codex-pm/self/1795578226922948200-sfshbe0y/result.json`。

## 遗留

具体试用项目由用户自行选择，已有项目可运行 mw target skills-sync。此次验证使用隔离项目，现有项目与会话按其自身状态继续运行。
