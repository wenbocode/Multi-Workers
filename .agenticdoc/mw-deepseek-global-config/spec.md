# Spec: mw-deepseek-global-config
## §0 Goal Alignment
对齐 goal.md 的 PM/worker 多项目协作，继承扩展实现、不改 pi 核心及凭证隔离约束。无冲突。预期收益：同用户各项目共用一份 DeepSeek provider 默认配置，仍可逐项目覆盖。
## §1 功能范围
前序 key 已 DONE，本次新 key 依赖 mw-deepseek-provider。新增用户 ~/.mw/deepseek.json 全局默认，以项目 .mw/deepseek.json 整份覆盖，不做字段混合。准备本机全局配置，保持认证由 DEEPSEEK_API_KEY 或 pi 登录管理。
## §2 约束
只在项目文件不存在时尝试全局文件。项目或全局配置损坏、不可读必须明确报错，不静默回退。双根 worker 项目优先级基于控制目录。缺失两层时仍无操作；不覆盖已有全局文件、不改角色默认、不构建安装。
## §3 验收标准
AC-001: 不同项目无局部配置时，PM/worker 均可使用同一全局配置注册 DeepSeek。
AC-002: 项目配置优先完整覆盖；非法项目配置明确拒绝，即使有合法全局配置；两者缺失时 no-op。
AC-003: 本机全局配置已准备且无 key，说明加载顺序、错误来源及更新方式；既有原生流和工具回归通过。
## §5 记忆前馈
### 可复用资产
_arch_snapshot.md 的 configureDeepSeek、controlRootFromTaskPath、原生 auth 及并发包装。
### 需规避坑点
_pitfalls.md 的共享认证改写和共享 dist 构建风险；全局文件仅存 provider 元数据，外部路径明确检查且不覆盖。
