# Design: mw-decide-window-controls

## §0 并行分析与状态
- spec_path: `.agenticdoc/mw-decide-window-controls/spec.md`
- spec_locked_at: 2026-11-11T19:59:08+08:00
- ac_count: 5；ac_ids: AC-001, AC-002, AC-003, AC-004, AC-005
RQ-1窗口/测试与RQ-2授权/CLI只读并行，输出各自唯一文件；PM串行维护相位文档。实施分为窗口源码/测试与用户文档两个不重叠写面；测试冻结后另一个worker独立复核。两项实施无需共享文件，根check由PM在受控快照中独占执行（根check含全库biome --write）。原key保持VERIFY。
本稿依据已全文读取相关代码段及既有会话证据；两路研究继续并行，最终报告须在实施冻结前吸收。核心授权与CLI合同已由PM直接源码核对（design-cli-controls-20261111.md）；不把待交报告作为已确认事实或阻断等价薄桥实现。

## §1 范围与非目标
新增五类窗口命令：on、off、probe、dp on <id>、dp off <id>。仍由Python既有函数写配置、锁/原子替换、变更审计。无依赖、核心、guard或Python授权策略修改；不实际启停任何点，不调用真实模型，不构建/安装/重启，不commit。旧show/sign含headless语义不变；monitor/dp list/show/export仍只读。

## §2 接线和信任边界
在既有parseDecideArgs闭集合增加三种传输动作与两种点动作；每个分支严格数量校验，不接受flags、输出路径、--project或任意tail。dp写id限制为安全单token（与现有registry命名一致，拒绝控制字符/空白/引号/分号等shell字符）；registry存在性与tier不在TS复制，由dp show <id> --json读取。合法语法但未知id只允许这个只读预检，不能进入写入。
handleDecideCommand在watched-key要求之前处理项目级命令；控制根沿用pmActivate→registerMwCommands传入的projectDir闭包，decideMw附加--project，不另取ctx.cwd（原getControlDir(ctx.cwd)是不存在的设计命名，RQ1已核实）。argv由常量和验证id组成，runner使用既有spawnSync argv（不经shell），不清除或伪造agent身份env。
**新增五类命令先要求ctx.mode === "tui"且ctx.hasUI**（probe也遵守窗口入口边界）；RPC即使hasUI=true且能返回confirm=true也拒绝并零runner，不把hasUI等同于人类窗口。旧show/sign、dp list/show/export、monitor的headless行为保持不变。所有新增写命令还必须调用ctx.ui.confirm等待人类确认，不是只检查hasUI；取消、undefined、抛错或无UI绝不写。on/off确认注明只改传输开关、不改任何点；dp首先确认指定id、开关状态；P0开启再单独展示registry p0_consequences与高风险提示，第二次确认也明确true才在CLI argv加--i-understand-p0（落实spec§5二次确认，不将输入命令本身计作确认）。P0开启所需后果说明缺失/空白视为无效metadata而拒写。调用者不能输入此flag绕过确认。新命令不修改已有Agent工具保护；不创建任意CLI代理工具。

## §3 固定CLI映射与结果
| 窗口 | Python decide argv（runner另附project） | 结果规则 |
| --- | --- | --- |
| on | set --json enabled=true | 只允许确认后一次调用；显示CLI原文；非0/异常为error |
| off | set --json enabled=false | 同上 |
| probe | probe --json | 无确认/无写；显示每条原文诊断，任何非ok/异常形状/空结果必须warning/error，exit0不等可用；声明非业务裁决 |
| dp on <id> | 先dp show <id> --json，确认后dp on <id>；P0才加--i-understand-p0 | 校验返回id、tier∈P0/P1/P2；无效metadata fail closed；P0开启两次显式确认且后果说明非空；写结果保留审计warning |
| dp off <id> | 先dp show <id> --json，确认后dp off <id> | 未知点或畸形metadata不写；无需P0开启flag |

CLI持有的配置路径/原子实现为mw.py _decide_set:2370、_dp_set_enabled:3934、_dp_write_raw:3666及_append_authority_change；probe出口mw.py:2257、decision_backends.py:1148。dp show JSON取registry tier而非不可信配置行tier（mw.py:3825）。窗口不读写授权文件。
默认runner 30s；probe支持单目标20s默认，多个目标超出窗口timeout时必须如实报错而不是成功。不扩大本次超时策略。

## §4 验证与失效出口
离线stubs覆盖精确argv、controlDir/cwd、无key项目命令、确认yes/no/无UI/异常、P0/nonP0、未知id、metadata错误、CLI非0/throw、probe exit0却status失败/空结果、多余参数/注入零spawn。定向运行decide-command、decision-dashboard-command、decision-signoff、dp-consolidation-projection；新增suite文件必须用test/suite/harness.ts＋faux provider（不得真实模型）。保留原有签收安全断言，更新已证实落后的fixture而非改产品协议。
PM基线见evidence/baseline/decide-command-20261111.md：9pass/3fail，旧continue/narrow/revoke fixture与现有finalize/continue/user-confirm协议不符，不是Windows baseline；修fixture仍须保留等价成功签收及preview断言。
根npm run check在包含当前源码和workspace依赖的临时受控快照运行，完整输出保存，避免biome改其它key的fixture。不得把快照验证冒充原树全文件扫描：报告精确输入、排除范围和实测结果。失败仅修本key可写面，既存其它问题明确报告。最后git diff --check与独立源码审计。

## §5 AC映射

### Function Flow
```mermaid
graph TD
    A["用户窗口命令"] -->|严格解析| B{"输入有效"}
    B -->|否| E["拒绝且零调用"]
    B -->|只读或原有命令| R["既有处理及诊断"]
    B -->|新写命令| C{"存在交互UI"}
    C -->|否| E
    C -->|点写预检通过或传输写| D{"人类明确确认"}
    C -->|预检失败| E
    D -->|取消或错误| E
    D -->|同意且P0标识受控| F["固定argv调用Python"]
    F -->|成功| G["保留实际结果与警告"]
    F -->|非零或异常| H["显示错误不称成功"]
    R -->|诊断或结果| G
```

### 必要功能路径
| FLOW ID | 真实入口或触发 | 可观察结果 | VC |
| --- | --- | --- | --- |
| FLOW-001 | 用户TUI输入on/off并明确确认 | 固定set argv仅改变传输总开关并显示原始结果 | VC-001 |
| FLOW-002 | 用户TUI输入probe | 只读诊断；空、坏、失败响应不伪称可用 | VC-002 |
| FLOW-003 | 用户TUI输入dp on/off有效id | registry预检及确认后仅写指定点；P0开启需两次确认 | VC-003 |
| FLOW-004 | 非法输入、取消、无UI、非TUI或无效metadata | 拒绝；非法输入零runner，其它拒绝路径零写 | VC-001,VC-003,VC-004 |
| FLOW-005 | 固定CLI非零或抛错 | 原样显示错误或warning而不声称成功 | VC-001,VC-002,VC-003,VC-004 |
| FLOW-006 | 旧show/sign、dp只读、monitor及Agent工具入口 | 保持旧行为与授权写保护 | VC-005 |

### Coverage Matrix
| 面 | 正常 | 边界 | 异常 | 层级 |
| --- | --- | --- | --- | --- |
| 传输 | on/off | 无key/取消/无UI | 非零/throw | L1 |
| 诊断 | ok列表 | 空/坏JSON | exit0且失败verdict | L1 |
| 点授权 | P1/P2启停 | P0确认、unknown id | metadata失败/取消 | L1 |
| 入口/旧面 | 用户handler | 闭集/安全id | 注入零spawn/Agent拦截 | L1 |

### Verification Contract
VC-001: 新on/off确认后，set调用仅一次且enabled精确匹配；取消或无UI写调用为0。 Layer: L1. Output: [VERIFY] VC-001: transport=pass. Source: AC-001.
VC-002: probe调用仅probe --json，坏/空/非ok响应不得声称可用，配置写调用为0。 Layer: L1. Output: [VERIFY] VC-002: diagnostic=pass. Source: AC-002.
VC-003: dp开关预检返回id/tier有效，人类确认后仅目标点写；P0开启flag只由确认后生成，取消/无UI/坏metadata写为0。 Layer: L1. Output: [VERIFY] VC-003: authority=pass. Source: AC-003.
VC-004: 非法参数/注入在解析时拒绝且runner调用0；CLI失败输出错误，不吞stderr警告。 Layer: L1. Output: [VERIFY] VC-004: rejection=pass. Source: AC-004.
VC-005: 旧窗口与guard定向回归通过；新help/README说明命令、P0确认及probe边界。 Layer: L1/L0. Output: [VERIFY] VC-005: regression=pass. Source: AC-005.

| AC ID | VC | 路径 |
| --- | --- | --- |
| AC-001 | VC-001 | 正常/边界/失败 |
| AC-002 | VC-002 | 正常/诊断失败 |
| AC-003 | VC-003 | 正常/拒绝/确认 |
| AC-004 | VC-004 | 拒绝/异常 |
| AC-005 | VC-005 | 回归/文档 |

AC-001→固定set argv＋确认/失败/controlDir测试；AC-002→probe固定argv＋返回诊断失败不伪绿；AC-003→registry只读预检＋全写确认＋P0flag；AC-004→闭集解析、恶意输入及CLI失败断言；AC-005→旧四个suite回归＋guard测试＋帮助/README/Unreleased。

## §6 风险与回退
不能将exit0或HTTP200称为QG通过；probe仅一次用户显式诊断，可能使用付费请求，帮助注明。Python写后审计失败会warning而不回滚，窗口保留原文，不谎称无副作用。配置本身拒写或坏JSON也不转成成功。源码交付未构建安装，当前已运行窗口不会自动支持新命令；使用需用户另行授权同步部署。撤回本次源码改动不应撤销任何用户授权配置，窗口不自动迁移配置。
