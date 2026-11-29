# Spec: 摘要失败诊断与分类

> Key: mw-context-summary-diagnostics
> 状态: 用户确认实施建议的下一步；2026-11-10

## §0 Goal Alignment
来源：`.agenticdoc/goal.md`（已确立）。
- 对齐：使PM/隔离Worker的上下文摘要失败可诊断、可追溯，不改变文件驱动协作。
- GC-1: 仅修改MW扩展，不修改pi核心、模型/provider或凭证隔离。
- GC-2: 保留原预算、超时、取消、usage记账与checkpoint安全边界。
- 冲突：无。
- 预期收益：失败可关联同一次摘要的usage记录，区分上游错误、截断与取消，且不把秘密或原始任务内容持久化。

## §1 范围
用户授权先修摘要失败可观测性和分类，再考虑Worker thinking指令。本key仅覆盖受管自动摘要的错误生产、脱敏诊断、现有消费链验证、离线测试和必要说明。
不实现thinking指令；不改全局/项目运行配置、模型、预算或超时；不重试/换模、不重启/构建/安装/提交，不做真实付费推理，不重新解释历史记录。

## §2 约束
复用现有MwContextPolicyError/details与mw-context-compaction-usage，不增加原始响应日志。上游文本不可信，采用白名单结构化诊断而非原样透传；原始errorMessage/诊断任意字段/请求正文/headers/URL/stack不得直接落盘。保持原生父取消语义与单次摘要行为。其他会话文件只读。

## §3 验收标准
> AC Locked at 2026-11-10；范围由用户“按你建议的下一步”确认。

| AC | 描述 |
| --- | --- |
| AC-001 | 在摘要返回error或抛异常时，失败诊断含与usage一致的attemptId与attemptStartedAt及provider/model，不再仅有裸SUMMARY_FAILED。 |
| AC-002 | 在摘要返回length时，诊断明确为SUMMARY_TRUNCATED并保留summaryStatus=length、配置输出上限及已知实际输出量，不与上游error混淆。 |
| AC-003 | 在摘要独立返回aborted且父signal未取消时，诊断为SUMMARY_ABORTED；父取消继续传播原取消，超时继续SUMMARY_TIMEOUT，无新增重试。 |
| AC-004 | 在errorMessage/异常/诊断携带已知HTTP状态和错误类型时，输出安全结构化原因，至少区分quota、rate limit、auth、context、network及unknown；无可靠证据时明确unknown，不推断状态或额度。 |
| AC-005 | 在恶意或带秘密的上游文本/诊断输入时，持久化诊断不含API key、Bearer、URL/query、请求/响应正文、任务秘密、stack或任意上游字段；大小有明确上限。 |
| AC-006 | 在摘要失败/截断/取消/超时时，业务请求数=0、checkpoint数=0，usage保留真实started/status/known与unknown，晚到usage仍使用同attemptId且不能写checkpoint。 |
| AC-007 | 在合法摘要与格式不合法摘要时，分别保持原成功路径和SUMMARY_INVALID；预算、模型、超时与配置文件不变。 |
| AC-008 | 在真实ModelRuntime/SessionManager以及Worker终态消费的离线夹具下，新诊断到达最终assistant diagnostics/现有持久化面，不导致模型重试或换模。 |
| AC-009 | 在定向回归与独立审查后，证据区分自验/独立复核；执行仓库check于保护副本，既有失败单独披露，不冒称部署或全仓通过。 |

## §4 风险
历史SUMMARY_FAILED未保留原始错误，无法追溯补齐；新诊断仅作用于加载新版后未来失败。安全结构化投影不能保证重建任意上游错误全文，这属于有意隐私边界。

## §5 记忆前馈
### 可复用资产
_arch_snapshot.md §1.8的ContextController、provider-policies、native终态桥、usage与checkpoint；现有Controller/Integration/Worker fake provider测试。
### 需规避坑点
P-002不写全局配置；P-007有界审查输出；P-017只在保护副本运行根check；P-023以生产路径测试诊断传递；P-025不用回执代替机器证据。

## 并行性分析（spec/design）
RQ-1只读研究错误/usage/终态契约，RQ-2只读研究脱敏资产/风险；各写唯一research证据，不共享文件。PM串行维护相位文档。调研同时读取相关源码，尚不写产品。
