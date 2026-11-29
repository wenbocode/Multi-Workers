# Design: Worker thinking level

## §0 设计前提锚定
- spec_path: .agenticdoc/mw-worker-thinking/spec.md
- spec_locked_at: 用户本轮 option 1 授权的交付范围；AC-001..006
- ac_count: 6
- ac_ids: AC-001, AC-002, AC-003, AC-004, AC-005, AC-006

## §1 架构选型
D-001：选独立 Python `worker_thinking.py` helper；不改共享 `load_dispatch_config` 返回形状，不改 TS、pi 核心、provider 或全局设置。事实与方案权衡见 `evidence/research/design-placement-20261110.md`。
D-002：仅当前控制项目显式设置 high；没有 thinking 块的其他项目保持原生默认（不注入参数）。角色优先于 default。错误 fail-soft，stderr 明确 warning，整个无效块不消费，禁止非法值进 argv。
D-003：不增加 task.md thinking 头或工具参数；本次用户只需后续 Worker 的项目默认和角色配置。避免修改 producer 合同。

## §2 模块划分与接口
- 新增 `packages/multi-workers/worker_thinking.py`：只读 `.mw/dispatch.yml`，无外部请求、无写入、无缓存。
- 接口 `resolve_worker_thinking(project_dir: pathlib.Path, task_type: str) -> tuple[str | None, str, str | None]`：返回 level/source/error。缺文件或未配置 `(None, "unset", None)`；default 来源 `config:default`，角色来源 `config:<role>`；非法配置 `(None, "invalid", diagnostic)`。
- 有效档位常量 `THINKING_LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh", "max")`。严格字符串校验（YAML off 须加引号），拒绝 bool/null、未知字段和未知角色。`thinking` 如存在必须 mapping；仅键 default 和 roles，roles 是 mapping，角色采用 `mw_common.DISPATCH_ROLES` 去掉 main。任务类型复用 `TASK_TYPE_TO_ROLE`，未知/空按已有 coding 桶处理。
- schema:
```yaml
thinking:
  default: high
  roles:
    research: "off"
```
- `launcher._build_command(entry, session_id=None, *, thinking=None)`：只有 pi 消费可选参数；三个 pi provider 分支均注入恰好一次 `--thinking LEVEL`，位于 `-p` 前。None 时原 argv 不变；session-id、provider/model、starter语义保持。
- `launcher._spawn` 和 `_dry_run`：仅 pi 从控制 project_dir 读取 task header 类型并调用 helper，error 警告；新配置每次 spawn 读取，fallback 复用此路径；输出 `thinking=<level or native default> thinking-source=<source>`（不覆盖原 model source）。非pi不读取和应用配置。
- 模型能力 clamp 交给 pi 原生；明确 --thinking 优先于模型后缀（沿用 pi CLI）。本次模型 toa/hy4 支持 high/off。

## §3 Function Flow
```mermaid
graph TD
    A["New spawn or dry run"] -->|pi| B["Read control project thinking config"]
    A -->|other CLI| F["Existing CLI command"]
    B -->|valid role or default| C["Add thinking once"]
    B -->|unset| D["Keep native default"]
    B -->|invalid| E["Warn and omit override"]
    C -->|argv ready| G["Spawn or display"]
    D -->|argv ready| G
    E -->|argv ready| G
    F -->|argv ready| G
```

## §4 Coverage Matrix
| ID | 功能点 | 正常 | 边界 | 异常 | 层级 |
| --- | --- | --- | --- | --- | --- |
| F1 | policy读取 | default/roles | 缺文件、空配置、BOM、任务别名 | YAML错误、类型错误、非法档位/角色 | L1 |
| F2 | argv消费 | 三pi路由high/off | None、不支持档位原生处理 | 非pi不得注入 | L1 |
| F3 | 生产接线 | 捕获Popen argv | fallback/reload、dry-run、控制根与cwd分离 | 错误warning无非法参数 | L2 fake process |
| F4 | 本地配置 | models不变、high | 不改运行Worker | 不重启/不写全局 | L0 |

## §5 Verification Contract
VC-001: 当 default high 新 pi spawn 时，fake Popen argv 的 --thinking 数量为1且下一项为 high。Layer: L2. Source: AC-001.
VC-002: 当逐档位/非法配置输入时，合法值精确传递，非法值不进入argv且有诊断。Layer: L1/L2. Source: AC-002.
VC-003: 当角色/default/缺失输入时，分别解析角色值/default/None；连续spawn读取新值。Layer: L1/L2. Source: AC-003.
VC-004: 当codex/claude运行时，不含--thinking且路由参数不变。Layer: L1. Source: AC-004.
VC-005: 当写入当前配置后，原models字典精确相等，thinking.default=high；不声称共享服务已加载。Layer: L0. Source: AC-005.
VC-006: 当定向pytest及保护副本npm run check后，记录原始日志、退出码及基线差异。Layer: L0/L1. Source: AC-006.

## §6 AC → VC 映射表
| AC ID | 对应 VC |
| --- | --- |
| AC-001 | VC-001 |
| AC-002 | VC-002 |
| AC-003 | VC-003 |
| AC-004 | VC-004 |
| AC-005 | VC-005 |
| AC-006 | VC-006 |

## §7 并行性分析（plan/tasks）
W1 policy helper及其独立测试；W2 launcher及独立新测试可在固定接口后并行，各自不同文件。W2 测试若 W1 未落地可先实现但必须等待后实跑。PM 独占本地配置、文档和CHANGELOG，相位文档 PM 串行。独立复核必须在两个 writer 终态后，PM 再串行跑集成回归。root check 在保护副本，不能格式化其他会话源码。

## §8 非功能与生效边界
每spawn一次只读小YAML，无新增依赖和付费调用。保留凭证、claim与写面硬门。源码变更需共享服务后续重启加载，本次不做；配置可在已加载新版的launcher下于下次spawn生效。不安装bundle或改全局设置。
