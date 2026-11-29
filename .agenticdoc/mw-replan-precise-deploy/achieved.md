# Replan 精确安装

## 系统行为变化

当前 pi 为 0.83.0，CLI 使用 E:/gitlite/Multi-Workers/packages/coding-agent/dist/cli.js。全局扩展和内置副本含基线候选未包含的决策运行功能。实际安装从各自原文件提取并替换精确位置：全局 7 处，内置 orchestrator 5 处，内置 replan 2 处。反向逐字节还原与旧件一致。真实 MW sidecar 指向 E:/gitlite/Multi-Workers/packages/multi-workers/mw.py，replan_tasks.py 已与修复版同 SHA-256，未覆盖。原文件备份、候选和哈希在 evidence/deployment.json 对应路径。

安装后使用当前 pi 加载器在隔离的新进程分别装载全局扩展及内置工厂，并通过实际 replan_tools 的 Python 子进程调用。65 张卡、30 条复盘记录时，默认返回 20 条摘要，卡片第 51 至 65 张可单独分页，指定卡详情和非法分页拒绝正常。验证成功回读只推进现有计划，失败回读带任务 ID 并复用未变检查，正常接续提示避免例行重规划。AC-001 至 AC-003 自验记录在 evidence/codex-pm/self/1795018514124115800-2m5jdb54/result.json 和 command.log。无独立复核。

## 遗留

已打开的 pi 窗口加载的是进程内旧代码，重新加载扩展或重启窗口后生效。本次验证使用新进程，未重启现场会话或 MW 服务。保留仓库内 packages/multi-workers/dist/extensions 的待提交 bundle，以免改动其他会话产物。内置文件维持原有行号，改动行的源映射列位置可能有偏差，常规源码构建会重新生成映射。
