# Spec: mw-concurrency-monitor-codex-models
## §0 Goal Alignment
来源 goal.md（legacy established）。对齐 PM 管理 workers 的可靠调用与状态可见性。GC-1 不修改 pi 核心；GC-2 文件协调；GC-3 不改认证文件。冲突无。预期收益：PM 与用户能识别请求排队，Codex 本地可选模型随本机目录更新。
## §1 功能概述
前序并发 key 已 DONE，新建依赖 key。用户要求 monitor 展示 provider/model 上限、活跃数、排队数，解释 PM 是否发现排队，并修复本地 Codex 缺少 GPT-6。将队列归属写到共享状态并在 monitor/list_tasks 显示；不增加自动重派或模型消息注入。Codex 模型使用本机 CODEX_HOME/models_cache.json 中可见元数据，保留内置目录作缺失/损坏回退，显式刷新入口显示来源。模型目录不代表账号权限保证。调研 evidence/research/spec-local.md。
## §2 约束
只读观察不得改变限流策略或 worker 生命周期；同用户全机范围与前序一致。数据缺失显示 unknown/unavailable，不伪造零值。模型名称和上下文大小来自元数据，不硬编码 GPT-6 列表，不读取认证文件、不执行付费模型探测。源码交付，不构建安装或提交。
## §3 验收标准
AC-001: 配置精确/平台规则及活跃模型时，monitor 显示各行 limit/active/waiting，平台与模型规则同时可见，刷新后计数更新。
AC-002: worker 排队时，真实 writer 记录项目/task 路径，monitor 和 list_tasks 显示对应 worker 的模型与等待秒数，不能串到同名异项目任务。
AC-003: 在队列不存在或损坏时，monitor 保持可用，明确显示未配置或错误；读取零文件变更，不更改 worker 状态。
AC-004: 在本机目录含可见 GPT-6/隐藏模型时，local provider 注册可见条目且过滤隐藏/非法条目，遵守 CODEX_HOME；缺失/损坏回退并可诊断。
AC-005: 在选择/派发缓存新增 Codex 模型时，PM 与 worker 的本地路由校验接受，模型 id 原样发送；未知模型仍拒绝。
AC-006: 在显式 /mw proxy models 刷新时，缓存新条目进入 registry、输出目录来源，无推理；既有代理/并发回归通过。
## §4 风险
Codex 缓存不是稳定公开协议，解析边界严格且可回退。缓存不证明账号权限，官方 model/list 也可能为缓存目录。旧运行进程需更新扩展，旧在途条目无 attribution 时显示 PID/unknown。
## §5 记忆前馈
### 可复用资产
_arch_snapshot.md 的 model-concurrency 文件状态、monitor 4 秒采集、ModelRegistry 与本地 Codex adapter、WorkerEntry.taskPath。
### 需规避坑点
P-001 apply_patch 避免编码问题；P-002 共享认证不可写；P-005 真实 writer→reader 测试；P-042 不构建共享 dist。
