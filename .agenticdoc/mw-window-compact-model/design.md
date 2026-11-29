# Design: Window compact model

## §0 设计前提锚定

spec_path: `.agenticdoc/mw-window-compact-model/spec.md`
spec_locked_at: 2026-11-14；用户本轮已确认窗口最小实现与 400 分类。
ac_count: 4；ac_ids: AC-001, AC-002, AC-003, AC-004。

## §1 架构选型

D-001：在 context-extension 的窗口 ModelRegistry WeakMap 保存 provider/id；命令检查精确模型和认证，非法操作不更新。
D-002：在 provider-policies 入口仅对 nativeSummarySignals 中且有原生 compact attempt 标识的请求路由到目标 provider wrapper，tree summary 不应用 override。丢弃源认证与模型参数，仅保留摘要所需的取消、session、cache 和输出预算设置；目标 wrapper 执行原有认证、并发、预算和摘要策略。
D-003：在已有错误投影函数加入固定 code 映射与 400 文本模式，通用 invalid_request_error 不能覆盖更具体原因，未知 400 分类 bad_request。安全性沿用描述符读取、有界文本和固定输出。
调研：`evidence/research/design-routing.md`。

## §2 模块及接口

- context-extension.ts：`/mw context compact-model [provider/model|clear]` 和 show 报告，内存配置与 hook。
- provider-policies.ts：可选 nativeSummaryModel hook；仅摘要改变路由，保持核心完整持久化路径。
- context-summary-diagnostics.ts：parameter/model/request_format/bad_request 分类，保留原分类。

## §5 Function Flow

```mermaid
graph TD
 A["Context command"] -->|valid model| B["Store window override"]
 A -->|invalid input| C["Reject without change"]
 D["Provider request"] -->|native summary and override| E["Target provider authentication and limits"]
 D -->|ordinary request or follows task| F["Existing provider pipeline"]
 E -->|success| G["Native summary commit"]
 E -->|failure or cancel| H["Safe failure without commit"]
 F -->|summary failure| H
```

## §6 Coverage Matrix

| 功能 | 正常 | 边界和异常 | 层级 |
| --- | --- | --- | --- |
| 命令 | set/show/clear | 无效 ID、认证缺失、窗口隔离 | L2 faux |
| 路由 | manual/automatic/overflow | 同 provider、跨 provider、源凭证隔离、预算和取消 | L2 faux |
| 分类 | 明确 400 类型 | generic 400、嵌套错误、敏感内容和 hostile getters | L1/L2 faux |

## §7 Verification Contract

VC-001: 命令设置后当前窗口报告目标模型，另一窗口仍跟随；clear 后原窗口跟随。
Layer: L2; Output: [VERIFY] VC-001: windowIsolation=PASS; Source: AC-001
VC-002: manual/automatic/overflow 摘要仅由目标模型处理；任务模型不变，跨 provider 不包含源凭证，maxTokens 不超目标限制。
Layer: L2; Output: [VERIFY] VC-002: routing=PASS; Source: AC-002
VC-003: 摘要错误、预算拒绝和取消不追加 compaction entry。
Layer: L2; Output: [VERIFY] VC-003: failurePersistence=PASS; Source: AC-003
VC-004: 明确错误和通用 400 返回允许枚举与状态，序列化不包含秘密。
Layer: L1/L2; Output: [VERIFY] VC-004: safe400=PASS; Source: AC-004

## §8 AC → VC 映射表

| AC | VC |
| --- | --- |
| AC-001 | VC-001 |
| AC-002 | VC-002 |
| AC-003 | VC-003 |
| AC-004 | VC-004 |

验证：定向 vitest + npm run check。仅本地 faux provider，不调用真实模型。
