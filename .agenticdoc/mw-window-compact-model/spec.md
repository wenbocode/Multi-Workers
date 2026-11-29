# Spec: Window compact model

## §0 Goal Alignment

来源：`.agenticdoc/goal.md`。对齐：提高长上下文会话压缩的可靠性，让 PM 可以继续管理任务。
继承约束 GC-1：通过 MW Extension API 实现，不改 pi 核心，不引入共享调度或凭证文件。
冲突：无。预期收益：当前窗口可以用独立模型完成压缩，并识别上游 400 的安全原因分类。

## §1 功能概述

用户已确认采用独立 compact 模型方案，并明确收窄为当前窗口配置和最小实现。
新增 `/mw context compact-model [provider/model|clear]`，无参数查看、指定模型设置、clear 恢复跟随任务模型。
只保存进程内窗口配置，不保存到 key、项目或全局配置，不传给 worker；不新增自动模型 fallback。
适用手动压缩、MW 自动触发和原生 overflow 恢复。摘要生成后继续使用原任务模型。
依据：`evidence/research/spec-existing-pipeline.md`。

## §2 约束

复用现有原生压缩持久化、取消、重试及预算流程。独立解析目标 provider 的认证，不将任务模型凭证转发给其他 provider。
400 分类只返回固定枚举和 HTTP 状态，禁止输出上游错误原文、参数值、URL、凭证、堆栈或请求内容。
不改依赖，不运行 build 或完整测试套件，不提交。

## §3 验收标准

AC-001: 在当前窗口执行配置命令时，查询显示有效 compact 模型，合法设置只影响该窗口，clear 恢复跟随，非法模型拒绝且原设置保持不变。
AC-002: 在配置不同 compact 模型后，手动、自动和 overflow 压缩请求均使用目标模型及其认证和限制；普通任务请求仍使用原任务模型。
AC-003: 在摘要生成失败、取消或超出目标模型预算时，不提交失败摘要，保留原上下文及现有错误语义。
AC-004: 在收到具有明确原因的 HTTP 400 时，错误投影区分参数、模型、上下文和请求格式原因；仅有状态码时返回 bad_request，输出只含允许字段。

## §4 风险

目标模型上下文可能小于任务历史，沿用预算拒绝，不静默裁剪。第三方错误格式不统一，无法识别的原因只报告 bad_request。

## §5 记忆前馈

### 可复用资产

复用 `_arch_snapshot.md` 所述 MW 扩展和 provider 管线；具体复用 registerContextPolicy、installProviderPolicies、原生 compact 的提交及事件路径。

### 需规避坑点

沿用 `_pitfalls.md` 的 Windows 脚本及 pm-state 保护约定；保持取消信号、认证隔离、失败不提交，不以空摘要或硬裁剪掩盖压缩失败。
