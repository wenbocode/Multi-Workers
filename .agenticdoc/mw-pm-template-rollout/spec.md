# 正式交付 PM 协作模板

## §0 Goal Alignment
对齐项目 goal 中 PM 管理 worker、以文件协调并按项目目标验收的目标。继承目标由用户确立、阶段门禁和按 key 保留证据的约束。预期收益是初始化后的项目可以明确选择 MW 或 Codex PM，并在同一 key 下完成派工和验收。

- AC-001 新项目初始化获得正式 AGENTS.md 和可复制到 key 的 Codex 专属模板，说明完整的 spec、design、plan、tasks 和质量流程。
- AC-002 已有项目的原文字节及用户编辑保留，旧版协作说明可追加新版一次，重复和并发初始化保持幂等。
- AC-003 Codex PM 的同 key 转派经真实 dispatch、launcher、status 和 verify 进程验证，PM mode 保持 codex，任务卡与证据属于原 key。

### 可复用资产
cmd_init、项目说明安装锁、codex_pm.py、已有离线 launcher 集成测试和已评审的两份草案。
### 需规避坑点
pi 优先读取 AGENTS.md，需继续提示已有 Claude 规则。默认临时目录在沙箱中不可创建，测试使用项目内专用目录。共享 cwd 有其他开发窗口。
