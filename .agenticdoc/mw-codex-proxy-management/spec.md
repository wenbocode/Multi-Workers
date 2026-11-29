# Spec: mw-codex-proxy-management

## §0 Goal Alignment
来源：.agenticdoc/goal.md（legacy established）。对齐 PM 管理多 worker 的可靠调用能力。
GC-1：只使用 Extension API，不修改 pi 核心。GC-2：项目文件协调，worker 进程隔离。GC-3：不修改共享认证文件。
冲突：无。预期收益：用户在 pi 内启动代理后，PM 和新启动 workers 可发现同一服务，调用失败有界返回并可观测。

## §1 功能概述
用户已明确授权按上一轮方案实现，无待决需求。新增 /mw proxy start、stop、status、check，接入现有 monitor；模型选择、每次请求前、请求中、turn_end 检查。复用既有 Codex CLI 转发协议，不实现新任务调度器。
技术栈：Python 标准库和 TypeScript 扩展。独立新 key，依赖已 DONE 的 mw-codex-local-relay。
范围：源码、回归测试和文档；不构建安装、不重启当前用户任务、不提交。

## §2 业务约束
轻量检查不调用模型，深度检查仅显式 check --deep 执行。loopback + bearer token；日志和 monitor 不泄露 token、prompt 或账号认证。启动幂等，停止拒绝新请求并等待在途调用排空。请求检查超时 3 秒、心跳失联 10 秒、总调用保持有界。未启用项目及其他 providers 不受影响。

## §3 验收标准
AC-001: 在未启动或已启动条件下，start 成功返回同一个可鉴权服务；并发启动不产生两个受管服务。
AC-002: 在有在途请求条件下，stop 进入 draining、拒绝新请求并在请求结束后停止；status 不将离线显示为在线。
AC-003: 在代理配置存在条件下，PM 与控制目录不同的 pi worker 均发现配置并将 codex 模型请求路由到本地；旧 OAuth 文件字节不变。
AC-004: 在服务不可达或认证错误条件下，请求前检查有界返回错误；请求中无心跳 10 秒则取消，持续心跳也不能突破总超时。
AC-005: 在选择模型及 turn_end 条件下，轻量检查刷新状态且不增加模型调用；monitor 显示活跃调用、年龄、最近成功/失败及离线。
AC-006: 在用户 check 条件下，轻量检查区分服务和登录状态；仅 --deep 发出一条模型验证请求，错误不泄露认证和上下文。

## §4 风险与未决项
旧 OAuth 优先于扩展 key：通过独立本地 provider 身份隔离认证，并将 codex 选择路由过去；不改写 auth.json。服务活着不代表模型有进展。无未决项。

## §5 记忆前馈
### 可复用资产
_arch_snapshot.md 的 codex_local.py、codex-local.ts、HTTP 假 CLI 测试、controlRootFromTaskPath、mw-runner 和 monitor。
### 需规避坑点
_pitfalls.md P-002 共享认证禁止修改；P-001 使用 apply_patch 避免 PowerShell 编码损坏；B-001 状态原子写。已有嵌套 Biome 配置阻断单独记录，不修改其他 key。
调研：evidence/research/spec-local.md。
