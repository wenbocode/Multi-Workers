# Spec: material_refs contract and diagnostics

## §0 Goal Alignment

来源：`.agenticdoc/goal.md`。对齐：减少 PM/worker 决策准备错误及无效重试，使多 Agent 协作的门禁反馈可以直接修正。继承约束 GC-1：只修改扩展与 MW，不修改 pi 核心；GC-2：身份、角色、写面与字段引用校验保持原判据。冲突：无。预期收益：合法字段引用通过，文件位置引用被准确解释并在零子进程调用下拒绝。

## §1 范围

用户已确认最小方案并授权实施、回归与验证，不提交。修改工具 schema/提示、决策本占位及生成模板、无效 material_refs 诊断。依据必须引用本次 material 的字段路径，不带 material. 前缀。文件 path:line 放在证据字段值中。保持 missing_fields、reason 与既有门禁语义，不新增自动修复或放宽引用。源码交付，不构建安装、不调用付费服务、不提交。

## §2 验收标准

AC-001: 在调用方读取 ask_decision schema/提示时，material_refs 明确为当前 material 字段路径且包含合法示例和文件位置反例。
AC-002: 在生成全部八个决策本骨架时，material_refs 使用独立字段路径占位，与 text 区分，已发布模板与生成结果一致且占位仍不可发送。
AC-003: 在字段引用不存在、误填 path:line、带 material. 前缀或非字符串时，准备校验维持原拒绝并返回具体位置、规则与当前可引用字段；missing_fields 原路径和 input-incomplete 保持不变，runner 调用数为 0。
AC-004: 在合法顶层、嵌套字段与整个顶层容器引用下，既有校验通过，合法文件位置作为证据字段值仍被保留；回归测试与相关现有测试通过。
AC-005: 在最终代码上执行 npm run check，完整保存输出，修复本次新增问题，区分既有问题与运行环境限制，不修改其他会话的工作。

## §3 证据与风险

调研：evidence/research/spec-contract.md。主要风险是相关 TS 文件已有其他会话修改；仅在已确认锚点上增量改动并保存初始副本。错误诊断必须不将材料值或文件存在性作为授权来源。

## §5 记忆前馈

### 可复用资产
复用 decide-policy preparationProblems、generated registry、triage-client prepareDecisionEnvelope、decision-tool 公共返回和 decision_book scaffold_preparation。沿用原校验事实，不另建允许规则。

### 需规避坑点
遵守 builtin B-001：先计算后写并回读；避免将 path:line、材料内容与引用字段混淆。先保存已有 diff，根 check 的 --write 不得覆盖其他会话更改。schema/check 提示不能替代既有 runtime gate。
