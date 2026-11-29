# Design: material_refs

## §0 设计前提

spec_path: spec.md；ac_count: 5；ac_ids: AC-001, AC-002, AC-003, AC-004, AC-005。用户在当前聊天明确批准方案与验证，无需再次确认。

## §1 方案

D-001：保留 preparationProblems 判定与所有入口的拒绝结果。让其可选收集结构化 material_refs 问题；prepareDecisionEnvelope 的失败分支携带诊断供 decision-tool 在文本反馈中呈现，保持既有 JSON payload 字段集。每项诊断包含失败字段、规则与根据同一 material 和 registry 计算的可引用字段。避免输出材料值。否决放宽 path:line 或猜测字段映射。

D-002：schema 与提示语明确引用路径；scaffold_preparation 增加独立占位常量，从生成源同步 decide_book_template.json。占位仍不可直接提交。调研：evidence/research/design-contract.md。

## §2 验证合同

VC-001: schema/工具提示说明 material 字段路径、无 material. 前缀且非文件位置。Layer: L1。Source: AC-001。
VC-002: 八个 scaffold 与生成模板一致，refs 与 text 占位不同且仍被拒绝。Layer: L1。Source: AC-002。
VC-003: path:line/未知/空/非法类型引用准确报告，保留 missing_fields 且 runner=0。Layer: L1。Source: AC-003。
VC-004: 顶层/嵌套/顶层容器引用通过；文件位置证据值保持；既有定向回归通过。Layer: L1。Source: AC-004。
VC-005: 最终 npm run check 完整日志与退出码已保存，本次文件静态检查无新增问题。Layer: L0。Source: AC-005。

## §3 AC → VC

| AC | VC |
| --- | --- |
| AC-001 | VC-001 |
| AC-002 | VC-002 |
| AC-003 | VC-003 |
| AC-004 | VC-004 |
| AC-005 | VC-005 |
