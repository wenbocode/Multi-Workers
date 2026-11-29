# Achieved: local DP material validation diagnostics

## 系统行为变化
- 原先已提供但超长、空白或类型不合法的材料被统报成 missing_fields；现在 material_issues 提供具体规则与数值限额，missing_fields 仅用于真正缺失的材料。
- 原始 QG basis_issue 的 530 字节请求明确返回 max-bytes / actual=530 / limit=512，保持本地零调用阻塞。
- 诊断贯通 envelope、同步 triage、ask_decision、注册工具重查及反馈，不包含材料内容。上限与 QG 分支语义不变。

## 关键决策
以原始会话和权威 Python 纯校验结果确定根因，不改服务端、注册表或上限；实现缺陷对应 review_findings，basis_issue 仍保留其 reopen 依据问题含义。

## 触达面
shared/decide-policy.ts、pm/triage-client.ts、pm/decision-tool.ts、新材料诊断回归、既有材料测试的两处诊断断言、coding-agent CHANGELOG。

## 遗留
- 运行中 PM 尚未重新加载更新的扩展；运行时构建/安装由用户后续安排。本 key 不修改外部项目 blocked 状态，不代其生成裁决或解锁返修。
- 一个未修改的旧 triage-client-state 测试文件有 28 个退休协议断言失败，修改前/后完全一致；归原协议迁移维护范围，本 key 不改写该基线。

## 沉淀
证据位于本 key evidence/。用户于本次结案后明确确认更新共享架构快照，已于2026-11-15 23:04（Asia/Shanghai）增量纳入`_arch_snapshot.md`的1.12节、可复用资产及部署边界。未构建、安装、提交或发布。
