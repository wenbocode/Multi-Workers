# Design: Summary diagnostics

## §0 设计前提锚定
spec_path: spec.md; spec_locked_at: 2026-11-10; ac_count: 9. 用户本轮授权接手并解决，沿用已锁范围。

## 架构决策
D-001: 新增纯函数 context-summary-diagnostics.ts，白名单输出 category、httpStatus、errorType。只扫描有界固定输入字段，不复制原始文本。否决通用redaction后透传：不能保证任务秘密消除。
D-002: Controller 保留 attemptId/attemptStartedAt/provider/model、summaryStatus、maxSummaryTokens、已知summaryOutputTokens，并在非stop及catch路径附加安全原因。length为SUMMARY_TRUNCATED，独立aborted为SUMMARY_ABORTED。父取消/超时优先，usage/checkpoint顺序不变。
D-003: 现有 MwContextPolicyError / assistant diagnostics / Worker context_policy_details 消费链承载新增字段，不改核心或重试边界。PM错误文字仅由固定安全分类生成，不能拼入上游原文。
依据 evidence/research/design-contract.md；主工作区大量并行改动，根check仅在保护副本运行。

## Function Flow
摘要物理请求 → 原有usage落盘 → 成功则原有验证及checkpoint；失败则安全投影 → typed policy error → assistant diagnostics / Worker终态。父取消直接传播；晚到结果仅更正同attempt usage。

## Coverage Matrix / Verification Contract
| AC | VC | 路径与断言 |
| --- | --- | --- |
| AC-001 | VC-001 | error/throw，attempt身份与usage完全相同，provider/model明确 |
| AC-002 | VC-002 | length=SUMMARY_TRUNCATED，输出规划及已知量准确 |
| AC-003 | VC-003 | 独立aborted分类；父取消传播；timeout不变 |
| AC-004 | VC-004 | quota/rate_limit/auth/context/network/unknown固定分类，明确状态才保留 |
| AC-005 | VC-005 | 恶意文本、字段、URL、key、正文、stack不能进入输出；输出大小固定有界 |
| AC-006 | VC-006 | 全部失败业务0/checkpoint0；晚到usage身份不变 |
| AC-007 | VC-007 | 成功及SUMMARY_INVALID原行为不变，预算配置不改 |
| AC-008 | VC-008 | 真实runtime/session及Worker持久化夹具诊断一致，无重试换模 |
| AC-009 | VC-009 | 定向回归、独立review及保护副本check分别留证 |

VC-001..009 对应上表同号AC，Layer分别L1/L1/L1/L1/L1/L1/L1/L2/L0。证据采用测试断言、完整命令输出及独立审查报告；每项必须逐条勾销，不以测试总数代覆盖。

## Explicit VC bindings

VC-001: 在摘要返回error或抛异常时，失败诊断含与usage一致的attemptId与attemptStartedAt及provider/model，不再仅有裸SUMMARY_FAILED。
Layer: L1
Output: [VERIFY] VC-001: evidence=PASS
Source: AC-001

VC-002: 在摘要返回length时，诊断明确为SUMMARY_TRUNCATED并保留summaryStatus=length、配置输出上限及已知实际输出量，不与上游error混淆。
Layer: L1
Output: [VERIFY] VC-002: evidence=PASS
Source: AC-002

VC-003: 在摘要独立返回aborted且父signal未取消时，诊断为SUMMARY_ABORTED；父取消继续传播原取消，超时继续SUMMARY_TIMEOUT，无新增重试。
Layer: L1
Output: [VERIFY] VC-003: evidence=PASS
Source: AC-003

VC-004: 在errorMessage/异常/诊断携带已知HTTP状态和错误类型时，输出安全结构化原因，至少区分quota、rate limit、auth、context、network及unknown；无可靠证据时明确unknown，不推断状态或额度。
Layer: L1
Output: [VERIFY] VC-004: evidence=PASS
Source: AC-004

VC-005: 在恶意或带秘密的上游文本/诊断输入时，持久化诊断不含API key、Bearer、URL/query、请求/响应正文、任务秘密、stack或任意上游字段；大小有明确上限。
Layer: L1
Output: [VERIFY] VC-005: evidence=PASS
Source: AC-005

VC-006: 在摘要失败/截断/取消/超时时，业务请求数=0、checkpoint数=0，usage保留真实started/status/known与unknown，晚到usage仍使用同attemptId且不能写checkpoint。
Layer: L1
Output: [VERIFY] VC-006: evidence=PASS
Source: AC-006

VC-007: 在合法摘要与格式不合法摘要时，分别保持原成功路径和SUMMARY_INVALID；预算、模型、超时与配置文件不变。
Layer: L1
Output: [VERIFY] VC-007: evidence=PASS
Source: AC-007

VC-008: 在真实ModelRuntime/SessionManager以及Worker终态消费的离线夹具下，新诊断到达最终assistant diagnostics/现有持久化面，不导致模型重试或换模。
Layer: L2
Output: [VERIFY] VC-008: evidence=PASS
Source: AC-008

VC-009: 在定向回归与独立审查后，证据区分自验/独立复核；执行仓库check于保护副本，既有失败单独披露，不冒称部署或全仓通过。
Layer: L0
Output: [VERIFY] VC-009: evidence=PASS
Source: AC-009
