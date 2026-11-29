# Design: Native summary recovery

## §0 设计前提锚定
spec_path: spec.md; spec_locked_at: 2026-11-10; ac_count: 6
ac_ids: AC-001, AC-002, AC-003, AC-004, AC-005, AC-006

## §1 架构选型
D-001: provider-policies仅对nativeSummarySignals标识的请求应用独立生成策略，保留pi核心；不修改用户settings。调研：evidence/research/design-provider.md。
D-002: 初始摘要输出上限min(model.maxTokens,max(nativeMaxTokens,16384))，关闭摘要thinking（类型允许时通过省略reasoning使用provider off映射）；length或空stop最多一次重新生成，额度翻倍且要求简洁。拒绝标题/标点完整性猜测。
D-003: 每次重新走physicalDispatch，以当前策略认证获取独立槽；只在最终失败调用nativeSummaryFailure，成功时不残留失败；累计成功恢复usage供原生保存，校准按每次实际input。

## §2 模块与集成
shared/native-summary-policy.ts 封装摘要参数、有效性与安全report；shared/provider-policies.ts 编排有限重生。context-extension.ts 提供attempt/success/failure落盘接线，空摘要映射SUMMARY_INVALID。业务请求不变。核心compaction仅收到非空stop才能保存，length从不被当完整摘要。

## §3 Function Flow
```mermaid
graph TD
    A["原生摘要信号"] --> B["独立生成参数"]
    B --> C["检查当前预算认证并独立入槽"]
    C --> D{"非空正文且stop"}
    D -->|有效| E["交原生保存并继续任务"]
    D -->|无效| F{"可恢复且尚未重生"}
    F -->|是| G["简洁要求及扩大摘要额度"]
    G --> C
    F -->|否| H["安全诊断及有限终止"]
```

## §4 Coverage Matrix
| ID | 功能点 | 正常路径 | 边界 | 异常 | 层级 |
| --- | --- | --- | --- | --- | --- |
| F1 | 参数隔离 | 摘要关闭thinking | 模型小额度 | 业务不变 | L1 |
| F2 | 有限恢复 | length后stop | 仅一次恢复 | 连续length/空正文 | L1/L2 |
| F3 | 安全控制 | 两次独立槽 | 策略变化 | 取消/认证/error | L1/L2 |
| F4 | 持久化 | 成功后保存 | 恢复期间不结案 | 失败不保存 | L2 |

## §5 Verification Contract
VC-001: 原8192/high摘要实际关闭thinking，初始额度16384且受模型cap；业务原参数不变。
Layer: L1; Output: [VERIFY] VC-001: PASS; Source: AC-001
VC-002: length->stop最多两次摘要，重生要求简洁，真实session继续且副作用1。
Layer: L2; Output: [VERIFY] VC-002: PASS; Source: AC-002
VC-003: 连续length或空/纯thinking stop不保存compaction，次数有界，原始历史保留。
Layer: L2; Output: [VERIFY] VC-003: PASS; Source: AC-003
VC-004: 取消/预算/认证变化阻止不合法发送，每次物理调用独立槽；error遵循原生重试。
Layer: L1/L2; Output: [VERIFY] VC-004: PASS; Source: AC-004
VC-005: 安全attempt记录、成功恢复usage累计且不残留failure，无正文秘密。
Layer: L1/L2; Output: [VERIFY] VC-005: PASS; Source: AC-005
VC-006: 独立审查无open finding，专项测试及保护副本根check完整记录，2000策略未变。
Layer: L0/L2; Output: [VERIFY] VC-006: PASS; Source: AC-006

## §6 AC → VC 映射表
| AC ID | 对应 VC |
| --- | --- |
| AC-001 | VC-001 |
| AC-002 | VC-002 |
| AC-003 | VC-003 |
| AC-004 | VC-004 |
| AC-005 | VC-005 |
| AC-006 | VC-006 |
