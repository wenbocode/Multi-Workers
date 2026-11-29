# Design: mw-worker-thinking-command

## §0 设计前提锚定
- spec_path: `.agenticdoc/mw-worker-thinking-command/spec.md`
- spec_locked_at: 2026-11-10T12:33:00Z
- ac_count: 6
- ac_ids: AC-001, AC-002, AC-003, AC-004, AC-005, AC-006
- 并行分析：RQ-1 Python 与 RQ-2 TS 独立只读研究；Python CLI/测试与TS封装/测试是独立写面，可同时实现；文档归PM，最终集成验证串行。不得并行修改同一文件。

## §1 架构选型
### D-001 单一 Python 配置语义
选择：Python实现show/set/clear，窗口只做token/arity/role/level校验并转发argv。
替代：窗口直接编辑YAML。优点是少一次spawn，缺点是重复严格解析和写入规则，容易与launcher漂移。沿用用户已确认的Python权威方案。
### D-002 保留式原子写
选择：读完整YAML mapping，校验thinking，更新副本、序列化、同目录临时文件原子替换；不重新生成models。level和role来自已有常量/映射；复用resolver校验或提取共用验证入口，禁止两套不同规则。
替代：文本正则修改。可保留注释，但难覆盖嵌套、引号、alias，容易误改其他字段。语义保留其他配置数据而非保证注释布局；show和幂等clear必须字节不动。
### D-003 文件边界
尽量将配置逻辑放独立小模块，mw.py仅cmd_thinking与argparse接线，避免扩大大文件变动；TS可独立thinking-command.ts使离线测试容易，但必须真实registerMwCommands路由测试，不能只测试新helper。
调研来源：`evidence/research/spec-python-cli-20261110.md`、`evidence/research/spec-window-command-20261110.md`；设计映射见`evidence/research/design-command-20261110.md`。

## §2 核心结构
terminal -> mw.py thinking -> config validator/mutator -> dispatch.yml -> existing resolve_worker_thinking -> existing launcher
window /mw -> ui-bridge -> thin command parser -> mw-runner thinkingMw -> same Python CLI
无新增运行服务、全局配置或依赖。

## §3 模块划分
- W1 Python：worker持有worker_thinking.py（只为共享严格验证所需）、thinking_config.py、test_thinking_cli.py；PM唯一持有mw.py薄cmd/argparse/dispatch接线。
- W2 TS：worker持有shared/mw-runner.ts、pm/thinking-command.ts、test/extensions/agent-team-loop-thinking.test.ts；PM唯一持有pm/ui-bridge.ts薄import/route/help接线。
- W3 PM文档：docs/worker-thinking.md、两个package CHANGELOG的Unreleased；集成验收与质量证据。
既有dirty diff基线位于evidence/before，不得覆盖。

## §4 接口与集成
`mw thinking [show] [--project DIR]`
`mw thinking set <default|coding|review|research|vision|decide_prepare> <off|minimal|low|medium|high|xhigh|max> [--project DIR]`
`mw thinking clear <default|coding|review|research|vision|decide_prepare|all> [--project DIR]`
窗口同义，无额外shell或YAML语义；projectDir固定控制根。
show输出config path、default和五个role的有效level及config:role/config:default/unset；未设置为pi native。成功mutate提示next worker spawn，不影响当前PM/worker。
读失败、非mapping顶层、坏thinking、非法参数、replace失败：非零退出且原bytes不变，临时文件清理，不能漏出配置中的凭证。不存在文件的show和clear不创建目录；空或comment-only配置允许set。坏thinking不允许clear all偷偷修复。

## §5 Function Flow
```mermaid
graph TD
    T["Terminal input"] -->|argv| V{"Arguments valid"}
    W["Window input"] -->|tokens| P{"Window validation"}
    P -->|valid argv| T
    P -->|invalid| E["Usage error no subprocess"]
    V -->|invalid| E
    V -->|valid| R["Read config mapping"]
    R -->|read or validation error| F["Nonzero no target change"]
    R -->|show| S["Effective levels and sources"]
    R -->|mutate| M["Update thinking only"]
    M -->|no change| N["Success no write"]
    M -->|changed| A["Serialize and atomic replace"]
    A -->|failure| F
    A -->|success| O["Next spawn notice"]
```

## §6 Coverage Matrix
| 功能 | 正常 | 边界 | 异常 | 层级 |
|---|---|---|---|---|
| show | override/default/unset sources | absent/BOM/empty | malformed/read failure | L1+L2 offline subprocess |
| set | every role and level | quoted off; preserve unrelated nested data | bad args/YAML/write failure | L1+L2 offline subprocess |
| clear | role/default/all | absent target no write | invalid config never overwrite | L1+L2 offline subprocess |
| /mw | real registered handler forwards argv/control root | bare thinking; whitespace | bad args no subprocess; runner errors | L1 mocked subprocess |
| next-spawn | CLI output consumed by existing resolver | role inheritance | PM/model untouched | L1 integration |

## §7 Verification Contract
VC-001: absent/default/override show renders five roles, correct sources and path; input bytes and file existence unchanged.
Layer: L1/L2 offline CLI. Output: pytest assertions. Source: AC-001.
VC-002: every accepted target+level round trips through resolver; other top-level data equal; off remains str.
Layer: L1/L2 offline CLI. Output: pytest assertions. Source: AC-002, AC-006.
VC-003: clearing role returns default, clearing default retains overrides, clearing all yields unset; absent clear performs no write.
Layer: L1/L2 offline CLI. Output: pytest assertions. Source: AC-003.
VC-004: bad arguments/config/read/replace failures return nonzero, original bytes same, no traceback or sensitive YAML content.
Layer: L1/L2 offline CLI. Output: pytest assertions. Source: AC-004.
VC-005: actual /mw registered handler uses thinking argv at control root; invalid shape/target/level calls runner zero times; success/error notifications and help mention thinking.
Layer: L1 mocked child process (not full TUI deployment). Output: vitest assertions. Source: AC-005.
VC-006: CLI roundtrip preserves models/fallback/rag, no launcher or PM model changes; docs state roles,levels,precedence,clear,next-spawn,extension reload versus serve restart.
Layer: L1 integration + L0 docs/diff. Output: pytest, targeted regression logs and review report. Source: AC-006.

## §8 AC → VC 映射表
| AC | VC |
|---|---|
| AC-001 | VC-001 |
| AC-002 | VC-002 |
| AC-003 | VC-003 |
| AC-004 | VC-004 |
| AC-005 | VC-005 |
| AC-006 | VC-002, VC-006 |

## §9 非功能实现方案
无网络推理，不启动真实worker测试。命令每次读取，next spawn沿用既有resolver；不修改现有服务调度。root npm check在保护副本运行（其biome --write不能碰共享工作区）；全仓基线红与新增专项绿分别记录。

## §10 决策记录
D-001 Python权威、TS薄封装；D-002 YAML语义保留加原子替换；D-003按Python/TS文件组并行、PM串行汇总。并发修改同一dispatch配置的问题遵循现有配置命令边界，不新增中心调度；若已有可复用锁则复用，不改变其他命令协议。
