# Achieved: mw-summary-truncation-recovery

## 系统行为变化
- 原生摘要单独关闭thinking并提供至少16384输出额度（受模型上限约束），业务thinking保持原设置。
- 摘要截断或空正文先有限重新生成；有效正文生成成功后原生保存并在同一任务继续，已完成工具不回放。
- 连续失败仍有限停止，保留原始历史；逐次预算/认证/并发限制与父取消优先保持。
- 尝试诊断可追踪额度、thinking、状态、用量和正文长度；成功恢复用量计入原生压缩，安全错误状态与类型不会丢失。

## 关键决策
- 扩展provider边界实现，不改pi核心，不猜length语义完整性；不修改2000字符工具结果策略。
- 每个原生摘要调用最多两次，失败正文不提交；扩大输出预留仍遵守现有硬窗口预算。

## 触达面
shared/native-summary-policy.ts、provider-policies.ts、context-extension.ts；原生摘要单元与PM/worker生命周期测试；context.md及coding-agent CHANGELOG。

## 遗留
后续用户已授权构建安装和提交，均完成，见deployment.md；提交6476784cb。已运行pi窗口仍需重启加载新版本。工具结果2000字符策略依用户要求留待独立工作，本key不改。

## 沉淀
Pattern：无新文件。证据见evidence/quality-gate-report-20261110.md；既有架构方向保持，新增恢复边界见本记录。
