# Spec: DP material validation diagnostics

Key: mw-qg-material-diagnostics
Created: 2026-11-15

## §0 Goal Alignment
- 对齐：PM/worker 协作中，决策输入拒绝必须准确报告原因，避免材料合法性错误被误认为服务字段丢失。
- GC-1: 不修改 pi core，不改变 DP 权限、业务枚举、输入限额或失败后停止规则。
- GC-2: 保留多会话已有改动，不提交，不写 UEPerformanceFlow 业务源码或流程状态。
- 冲突：无。
- 预期收益：530 字节 basis_issue 被准确解释为超过 512 字节，而不是缺失；合法输入依旧逐字传递。

## §1 功能概述
UEPerformanceFlow 的 PM 在 2026-11-14T20:54:54.044Z 调用 ask_decision(dp-QG) 后被本地校验拒绝。原始 basis_issue 有 530 个 UTF-8 字节，注册表上限 512。validateDecisionMaterial 把缺失、类型和限额错误合并为 missing or invalid，包装层又全部改为 missing_fields，造成误导。修复诊断，不放宽入参契约，不自动重试。事实来源见 evidence/research/spec-session.md。

## §2 约束
诊断只包含注册表字段名、规则、类型、计数和限额，不泄露材料内容。现有 material_refs 专用诊断、认领诊断和 unavailable 指令仍有效。定向测试使用 suite/harness.ts 和 faux provider，不调用付费服务。不运行 build、npm test 或完整 vitest，不提交。

## §3 验收标准
AC-001: 在提交原始 530 字节 basis_issue 时，工具零 child/网络调用，保持 input-incomplete/blocked-ask-human，并明确提供 max-bytes 规则与 actual=530、limit=512，不再把该字段描述为缺失。
AC-002: 在提交 512 字节合法值、超界 ASCII/多字节值及错误类型/空值时，验证结果符合既有注册表约束；缺失与非法诊断可区分，材料内容不出现在诊断中。
AC-003: 在使用注册工具、同事项缓存和合法 QG fix/reopen/pass 分支时，诊断能到达 PM，合法材料原样传递，现有裁决约束、停止指令、认领及 material_refs 诊断保持有效。

## §4 风险
多个会话同时编辑 decision-tool.ts/decide-policy.ts/triage-client.ts。只做小范围补丁并保留其它改动。外部项目原始请求不重新提交，源码修复与该项目裁决状态分开报告。

## §5 记忆前馈
### 可复用资产
复用 DECIDE_REGISTRY 从 Python 导出的字段上限、validateDecisionMaterial、prepareDecisionEnvelope、已有 material_refs 诊断与 suite harness；不增加第二份限额表。
### 需规避坑点
P-005 字段生产者/消费者都须接通；P-004/P-010 注意 Windows 路径与 LF；P-006 证据使用可见输出；P-009 不因诊断修复而自动重试真实 DP。既有 claim diagnostics 仅作只读诊断的先例。
