# Design: local material diagnostics

## §1 Architecture
保留 DECIDE_REGISTRY 唯一契约权威。由 validateDecisionMaterial 对现有拒绝添加规则和 UTF-8 字节计数；prepareDecisionEnvelope 将结构化问题传给 decision-tool，注册工具公开结果与缓存均保留诊断。未知字段不得输出原始字段名或材料值。此前 material_refs/claim 诊断保持可用。没有新的授权、网络请求、重试或限额修改。小范围 patch 必须保留已有未提交工作。

## §2 Function Flow
```mermaid
graph TD
    A["Original material"] --> B["Registry validation"]
    B -->|legal| C["Unchanged prepared envelope"]
    B -->|invalid| D["Field rules and counts"]
    D --> E["Local blocked result"]
    E --> F["Registered tool and cached feedback"]
```

## §3 Coverage Matrix
| Path | Coverage | Level |
| --- | --- | --- |
| 530 byte original request | precise size issue, zero runner calls | L1 |
| ASCII and UTF-8 boundary | accept 512, refuse beyond 512 | L1 |
| Missing, null, wrong type, blank | distinct missing versus invalid diagnostics | L1 |
| Registered tool/cache | faux provider/harness visible diagnosis | L2 local |
| Legal fix/reopen/pass | unchanged material and branch contracts | L1 |
| Diagnosis privacy | no submitted values or arbitrary field text | L1 |

## §4 Verification Contract
VC-001: 原始 530-byte basis_issue 触发 max-bytes 诊断，actual=530 limit=512，spawned=false；不称该字段 missing。Layer: L1. Source: AC-001.
VC-002: ASCII/多字节边界、错误类型/空白输入保持注册表既有判定，诊断不含输入值。Layer: L1. Source: AC-002.
VC-003: 注册工具及缓存保留诊断；合法材料原样传递，分支/停机/已有诊断回归通过。Layer: L2 local harness. Source: AC-003.

## §5 AC → VC
| AC | VC |
| --- | --- |
| AC-001 | VC-001 |
| AC-002 | VC-002 |
| AC-003 | VC-003 |

## §6 Validation
从 packages/coding-agent 跑特定 suite 测试：node ../../node_modules/vitest/dist/cli.js --run test/suite/material-validation-diagnostics.test.ts，加现有 material-refs-diagnostics、decision-tool、dp-continuity 相关定向回归。修改后从仓库根跑 npm run check 完整输出。用 Python 现有 QG validator 只读对照 maxBytes；不调用真实服务。PM 独立复核差异、测试输出，记录不能证明的运行时安装和外部任务状态。
