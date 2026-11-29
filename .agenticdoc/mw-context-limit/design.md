# Design: MW 上下文上限与 Worker 自动压缩

> 状态：用户已确认设计并授权PLAN与执行；本文件不是实现或验收通过声明。

## §0 设计前提锚定

- spec_path: `.agenticdoc/mw-context-limit/spec.md`
- spec_locked_at: 2026-11-09T14:55:07+08:00
- ac_count: 12
- ac_ids: AC-001, AC-002, AC-003, AC-004, AC-005, AC-006, AC-007, AC-008, AC-009, AC-010, AC-011, AC-012
- ac_fingerprint: `03a7fd725f1c`（完整SHA与原始表行见 `evidence/spec-lock.json`）
- Goal约束：通过MW扩展，不改pi核心；保持工具/凭证/进程隔离；worker项目指控制工作区。
- 来源：`evidence/research/design-runtime-20261109.md`；可行性探针PASS只证明公开接口路径可用。

## §1 架构选型

| 决策 | 方案A及权衡 | 方案B及权衡 | 推荐与理由 |
| --- | --- | --- | --- |
| D-001 配置归属 | 修改pi设置/模型元数据：入口少，但触及核心或混淆模型能力 | 独立MW JSON策略：作用域清晰，但需配置读写与来源查询 | B：全局/项目/类型独立，不改变模型能力声明 |
| D-002 类型默认 | 永久硬编码回退：简单，但清除后会反复恢复256k | 可移除初始类型表：继承可控，但需区分缺文件与空表 | B：清除类型后可真正继承全局 |
| D-003 请求拦截 | context/onPayload抛异常：代码少，但runner捕获后会继续 | 统一provider协调器：可强制执行，但要管理刷新及策略组合 | B：前者不能作为强制拒绝点 |
| D-004 压缩 | ctx.compact并重启：复用原生持久化，但会abort活动agent | 请求边界摘要投影：不打断工具，但需维护checkpoint与统计 | B：不abort agent，不触发worker假终态/重复工具 |
| D-005 持久化 | 仅进程缓存：实现小，但重启丢失且可能重复摘要 | 分支checkpoint：可恢复，但需校验前缀并处理失效 | B：原始记录保留，resume可检查并复用 |
| D-006 拒绝 | 普通模型错误：复用错误UI，但会被归入exit3备用链 | 结构化策略终态：不换模型，但需增加worker结案分支 | B：确定性预算失败不走exit3备用链 |
| D-007 计量 | 塞入下一业务usage：现有统计可见，但歪曲响应且失败可能漏算 | 独立usage事件：逐次可追溯，但需扩展MW统计读取 | B：成功/失败都可追溯，不重复归算 |
| D-008 并发 | 分别套wrapper：模块各自独立，但重复安装可能叠层/套槽 | 单一协调器：顺序明确，但需整合现有limiter注册 | B：每个真实调用只占一次槽，摘要不在业务槽内再排队 |
| D-009 原生摘要协调 | 仅按prompt文字猜：接入少，但易误判且失败后状态难清 | 公开摘要事件的signal身份：精确作用域，但需登记两种事件 | B：原生摘要不再触发新的托管摘要 |

D-001～009均引用上述research note。尚未请求修改pi核心，也不以重新注册伪造模型窗口实现限额。

## §2 核心结构

单一协调器保存每个ModelRegistry的原始provider与策略集合。ContextController先准备本次发送上下文，再调用physicalDispatch；后者只负责已有并发限制和原provider调用。摘要和业务分别通过physicalDispatch，摘要不再进入ContextController。

每次physicalDispatch重新通过公开ModelRegistry认证接口获取当前auth/headers/env，遵循现有调用选项优先级；不永久缓存首次摘要之前的凭证，也不绕过当前provider认证。原生摘要的识别另见4.7。

实施澄清：公开options无法区分显式值恰好等于ModelRuntime入口注入认证值的情况。可区分的显式覆盖保持；若相同值在摘要期间发生轮换，则在业务调用前以AUTH_CHANGED停止，避免静默替换调用者凭证。此为公开API边界内的有界拒绝，不修改核心或锁定AC。

```mermaid
graph TD
    A["MW配置与实际任务类型"] -->|解析| B["ContextPolicy"]
    C["原始会话与分支checkpoint"] -->|校验覆盖前缀| D["ContextController"]
    B -->|预算与压缩参数| D
    D -->|摘要或业务请求| E["统一Provider策略协调器"]
    E -->|单次真实请求| F["已有并发限制"]
    F -->|取得槽| G["原生或本地Codex Provider"]
    G -->|响应用量| H["会话usage事件与MW统计"]
    D -->|验证后提交| C
```

## §3 模块划分与候选改动面

新增模块均在 `packages/coding-agent/src/extensions/agent-team-loop/shared/`：

| 文件 | 职责 |
| --- | --- |
| `context-policy.ts` | JSON读写、逐字段覆盖解析、来源、真实type与控制目录定位 |
| `context-budget.ts` | 可观察输入估算、输出预留、安全余量、软触发/硬预算判定 |
| `context-checkpoint.ts` | 完整工具批次分组、前缀指纹、摘要六字段、分支恢复与失效 |
| `context-controller.ts` | 有界摘要状态机、真实调用调度、usage与checkpoint提交、策略失败 |
| `provider-policies.ts` | 注册一次的provider门面，策略组合、刷新与新会话ctx绑定 |
| `context-extension.ts` | 事件接线、`/mw context`实现、状态显示及worker策略状态查询 |

候选修改：`index.ts`注册；`pm/ui-bridge.ts`转发context子命令；`shared/model-concurrency-extension.ts`把现有limiter交给协调器；`shared/codex-local.ts`暴露与实际JSON同源的预算包装估算；`worker/worker-mode.ts`增加策略失败的优先结案分支；`packages/multi-workers/usage.py`只读识别custom usage；相应独立测试及两个包CHANGELOG、`packages/multi-workers/docs/context.md`与README入口。

不修改 `core/`、`packages/agent/`、模型生成目录、依赖/锁文件及当前dist；不改launcher的模型备用链。大文件实施前须完整检查，按当前字节基线保留其他会话改动；计划阶段再逐卡授权具体写入面。

依赖方向：policy/budget/checkpoint为底层；controller依赖三者及physicalDispatch接口；协调器只接收策略回调，不导入具体concurrency/context模块；两个扩展分别向协调器提供策略，避免循环导入。

## §4 接口与集成

### 4.1 配置契约

全局：`~/.mw/context.json`；项目：`<控制工作区>/.mw/context.json`。worker用实际task控制根，PM用当前控制根。读取UTF-8并接受一个前置BOM；写入UTF-8无BOM。

初始有效全局文档（全局文件缺失时仅在内存生成，不自动写HOME）：

```json
{
  "version": 1,
  "defaults": {
    "maxTokens": 512000,
    "compaction": {
      "enabled": true,
      "triggerRatio": 0.8,
      "targetRatio": 0.5,
      "keepRecentTokens": 20000,
      "maxSummaryTokens": 4096,
      "timeoutMs": 120000
    }
  },
  "types": {
    "coding": { "maxTokens": 256000 },
    "research": { "maxTokens": 256000 },
    "review": { "maxTokens": 512000 }
  }
}
```

- 若真实全局文件存在，其`types`为完整显式表，缺少的类型不从内置类型表补回；未写`types`等价空表。全局`defaults`缺字段按内置全局defaults补齐。
- 项目文档只包含显式覆盖，不注入内置types；`types:{}`不会清除全局仍存在的类型条目。
- 每个策略字段均按项目类型 > 项目defaults > 全局类型 > 全局defaults逐级解析，保留逐字段source；不是任一层存在就整对象覆盖。
- 清除全局内置类型时，将当前有效全局文档显式化并删除该条目；其余类型保留。之后该类型继承全局defaults。清除项目类型只移除项目覆盖，恢复下层继承。
- type读取复用`readTaskType`，缺失按worker现有`default`，不是coding；`phase-writer`/`verifier`/自定义类型无精确条目时继承，不做角色别名归桶。PM类型为pm。
- 拒绝未知字段、非正安全整数、负/空/布尔数值、非法JSON、非对象types；`0 < targetRatio < triggerRatio < 1`。保留量和摘要输出为正整数，若具体模型预算不足则返回可定位策略错误，不悄悄放宽。
- 设置/清除使用同目录短时文件锁、写临时文件后原子替换；锁冲突不偷锁。读取不写配置；无法读取/损坏时阻止请求，不沿用旧宽松值。
- 每次业务/摘要请求前读一份一致配置快照。新值影响后续请求，不中止已经发出的请求；摘要结束后、业务发送前重读，必要时拒绝，但不在同一事件反复压缩。
- 并发槽排队可能跨越配置更新，因此取得实际槽后再次按当前策略只验预算；托管自动摘要还须确认自动开关仍开启。此点不生成新摘要，不在持槽时递归排队。

### 4.2 命令与观察

```text
/mw context show [--type TYPE] [--json]
/mw context set maxTokens N --global|--project [--type TYPE]
/mw context set compaction.enabled true|false --global|--project [--type TYPE]
/mw context clear maxTokens --global|--project [--type TYPE]
/mw context clear type --global|--project --type TYPE
```

其他compaction数值可按同一字段白名单设置。变更命令必须恰有一个作用域；worker仅允许show，不通过worker模型输出调预算。查询支持TUI和已有RPC/命令通路，不要求新增Python配置写入镜像。输出包含原模型窗口、configured/effective上限、inputBudget、实际类型、逐字段source与当前状态；状态文字不含prompt或凭证。

合法配置若对当前模型无输入余量，查询仍展示已解析值和来源，并附预算错误code/details；set已落盘的事实不得因预算展示失败而隐藏。非法配置仍明确拒绝，不降级成无限制。

本期不为原生codex_cli/claude_cli提供强制执行，也不声称原生pi `/session`已统计扩展摘要；摘要账单以`/mw stats`及本扩展状态为准。

### 4.3 预算计算

```text
E = min(model.contextWindow, policy.maxTokens)
R = max(16384, 本次明确输出预算；未指定时用model.maxTokens)
S = max(4096, ceil(E * 0.02))
B = E - R - S
Trigger = floor(B * triggerRatio)
Target = floor(B * targetRatio)
```

- E/R/S/B均可查；若E未知、R无合法数值或B不足承载固定系统/工具/当前任务，则拒绝。不能通过降低原本所需输出预算掩盖错误配置；普通provider明确传本次输出上限。
- 请求准备估算覆盖systemPrompt、tools、消息正文、工具调用参数/结果、模型实际会接收的thinking及必要协议开销。v1文本基值为`ceil(UTF8字节数/3)`，模型无关协议余量1024；图片优先用已有尺寸估算，未知时每张按4096估算并标明image-fallback，不把base64字节直接当token或当0。不能把chars/4宣称对中文始终保守。
- 对同一provider/model/包装，校准系数初始1，收到合法真实usage后更新为`max(当前系数, 实际输入四分量中除output之和/对应请求基值)`；预检取`ceil(基值*系数)`再与B比较。不把缓存读取当成不占窗口，不从旧模型或不匹配包装继承系数；首次、零usage、切模型、原生compact后的回退均需测试。
- 本地Codex基值使用与实际发送同源的完整JSON包装，另计16384的CLI附加提示估算，再适用校准及S。CLI本身不受调用方maxTokens硬控制这一现有限制必须明示：这里是外层保守请求预算，不保证CLI内部精确硬窗口或解码截断。不得声称仅传maxTokens就完成硬限制；返回usage若超过规划值，记录偏差并在下一请求重新估算/拒绝。
- 无法精确预知各provider tokenizer；上限是可诊断的客户端预算控制，保留服务端overflow检测，不以估算通过冒充绝对实际token上界。

### 4.4 Worker任务内压缩

推荐在统一provider门面内部、真正业务调用前执行。此时上一完整工具批次已结束；不调用`ctx.abort()`/`ctx.compact()`，不结束或重启Agent。

1. 从当前分支取最新有效checkpoint，将其摘要与未覆盖尾部投影为待发送Context；首次没有checkpoint时保留原Context。
2. 在全量system/tools和最新消息基础上估算。低于Trigger可继续；达到Trigger且开启压缩时规划一次压缩，禁用且尚未超过B仍允许请求，超过B则拒绝。
3. 首个任务user消息及当前system/tools作为固定锚点。按完整assistant工具批次及对应全部toolResult分组，不在未完成调用中切点。尽量保留最近20k；若一个完整批次大于保留目标，可把已完成的整批纳入摘要，不能半截截断。
4. 摘要输入为旧摘要+新增被覆盖完整批次，作为待总结资料而非执行指令；同模型、同凭证、无工具可调用，请求摘要输出预算4096并验证最终摘要估算不超过该值，单次上限120s且服从父取消/任务期限。普通provider传输出限制；本地Codex不虚称CLI已接受解码硬上限，输出超规划记实际usage并拒绝应用。摘要请求先独立校验其自身B；装不下时拒绝，不无限提高预算或递归分块。
5. 摘要采用六个非空语义字段：goal、constraints、decisions、changes、verification、remaining。允许明确none，不允许缺键；固定锚点不依赖摘要自行重复。摘要里工具调用文字永不解析成可执行toolCall。
6. 摘要产生响应后先落usage事件，再验证结构与新Context预算。只有`after < before`且`after <= Target`时提交checkpoint并发下一业务请求；失败或不达目标立即报告，不循环追求压缩。
7. 当前批次最多一次摘要；摘要调用通过physicalDispatch跳过ContextController自身，但仍受预算和并发限制。不会持业务槽再申请摘要槽。

默认启用同一请求层策略供PM/worker使用，验收重点是worker任务内部；原生手动compact保留。关闭compaction.enabled仅关闭自动摘要，不关闭上限。

### 4.5 checkpoint与原始记录

`pi.appendEntry('mw-context-checkpoint', data)`保存schemaVersion、checkpointId、覆盖消息数、规范化消息前缀SHA-256、摘要六字段、模型信息及before/after估算。摘要由当前分支custom条目恢复；不从所有分支或旧worker目录搜索。

- 哈希基于实际发送语义的稳定消息投影，省去usage/cost/时间等非语义字段；算法和版本固定。同一前缀任何内容或工具参数变化即不匹配。
- 恢复时验证完整覆盖前缀，而非仅最后一条消息；原始Context前缀匹配才复用。分支切换、新会话、原生compact造成不匹配时放弃旧投影，从当前真实消息重新规划；若无法合法压缩则报告。
- 模型切换可以复用来源仍匹配的摘要，但必须用新模型重新计算E/R/B；不能复用旧较大窗口放行。
- checkpoint只在摘要有效且持久写入成功后生效；写入失败或取消不得先把内存标为成功。原始消息与工具结果均保留，派生Context只用于发送。
- 不修改核心raw会话，因此不承诺解决进程内原始历史内存增长；本key针对请求token预算。

### 4.6 错误、worker结案与usage

策略终态产生`mw_context_policy`结构化diagnostic，带code、数字、source及`noProviderRequest=true`，外加已有`provider_retry_boundary`且`outerRetryEligible=false`。面向Agent的错误文本使用稳定策略码，不包含导致核心overflow重试的provider错误句式；原始原因只存脱敏诊断。

worker-mode在现有MODEL_ERR分支之前识别策略终态，按既有五段交付契约写partial/needs-clarification报告并exit2，保留改动与证据；不推进phase、不自检追问模型、不exit3、不触发launcher备用链。用户取消保持aborted，不伪装预算失败。该行为要通过真实worker结案路径验证，不能只测错误分类函数。

原生摘要会把provider错误展平成普通Error，且取消未必生成新的assistant消息。扩展以ModelRegistry为键暂存本run的typed策略详情和原生signal；worker在settled时原子消费，父取消优先，完整策略数字与来源写run元数据。新run/会话及原生成功事件清除旧状态。现有RunStatus无aborted枚举，取消沿用failed+exit1并显式记录aborted:true及原始stopReason。

每次摘要响应独立追加`mw-context-compaction-usage` custom entry：version=1、唯一attemptId、provider/model、purpose=summary、usage四分量、状态及当前任务关联。成功摘要的checkpoint不再带第二份可计费usage。失败响应有usage也计量；完全未知时保留unknown，不造0。

`usage.py`明确识别这一customType，只读取元数据与usage，不读取checkpoint摘要正文；以attemptId去重。策略自身未发请求的终态assistant从MW实际请求计数排除；已发生的摘要仍保留。无新台账token副本，仍从会话查询时聚合。

摘要记录还带providerRequestStarted事实；排队取消/超时或取槽后预检拒绝时为false，保留尝试证据但不计实际调用。真正已发且usage未知的请求仍计一次、token保持unknown。取消后晚到已知usage仅更正同attemptId，去重先于时间窗过滤并沿用稳定attemptStartedAt；不因更正产生跨窗口双计。

### 4.7 与原生compact及tree摘要协调

- 对启用托管策略的会话，`session_before_compact`的reason=threshold返回cancel，将自动阈值压缩统一交给本Controller，避免agent_end后再对完整原始历史重复压缩。此为替换触发所有权，不禁用新的任务内自动压缩。
- 用户关闭自动压缩时，对原生reason=overflow也返回cancel并设置明确策略原因；不能关闭新机制却仍由旧机制自动生成摘要。手动reason=manual仍允许按上限执行。
- 开启时保留原生overflow恢复和手动compact。`session_before_compact`及`session_before_tree`在真正生成原生摘要前，把事件的`signal`登记到WeakSet。现有completeSummarization保持该signal身份；wrapper识别同一signal的原生摘要，只做该请求预算与并发检查，不应用托管checkpoint、不再生成摘要，也不靠prompt文字推断身份。
- 原生摘要成功仍由原生compaction/branch_summary条目记录usage，不再额外追加托管usage造成双计；本期新增custom usage用于Controller自己产生的摘要。原生旧失败摘要的计量语义不在此另造第二份账。
- 原生compact/tree成功后，托管checkpoint按当前分支/前缀校验自然失效；失败信号的WeakSet身份不会污染后续不同signal的业务请求。原生摘要被本策略预算拒绝时，同样标记策略失败，worker不误入模型备用链。
- 原生overflow只保留核心现有的有界恢复次数，不新增循环；所有实际摘要请求都受预算检查，配置拒绝带outerRetryEligible=false。

## §5 Function Flow

### 请求、压缩与拒绝

```mermaid
graph TD
    A["首次请求或工具批次后请求"] -->|读取| B["配置和当前分支"]
    B -->|有效| C["应用有效checkpoint并估算"]
    B -->|非法或不可读| Z["策略终态并保留证据"]
    C -->|低于触发阈值| P["并发限制后真实业务调用"]
    C -->|达到触发阈值| D{"自动压缩开启"}
    D -->|关闭且预算内| P
    D -->|关闭且超预算| Z
    D -->|开启| E["规划完整批次与摘要预算"]
    E -->|无法构造合法请求| Z
    E -->|合法| F["独立并发槽执行一次摘要"]
    F -->|成功或失败响应| G["记录摘要usage并验证"]
    F -->|无可记录响应或父取消| Z
    G -->|失败空缺无进展或超预算| Z
    G -->|有效且达到目标| H["提交分支checkpoint"]
    H -->|持久化失败| Z
    H -->|成功| I["重读配置并重验预算"]
    I -->|满足当前预算| P
    I -->|配置变严或仍超预算| Z
```

失败响应的已知usage同样先记录；父取消单独标aborted。图中P每个实际调用单独取得/释放槽，Z不做模型备用重试。

### 恢复与配置入口

```mermaid
graph TD
    A["用户show set clear"] -->|合法用户操作| B["全局或项目配置"]
    A -->|worker变更或非法值| X["拒绝并说明"]
    B -->|下一次请求| C["解析实际type和字段来源"]
    R["resume fork reload或模型切换"] -->|当前分支| D["校验checkpoint前缀"]
    D -->|匹配| E["摘要和当前尾部"]
    D -->|不匹配或无checkpoint| F["当前原始消息"]
    C -->|有效策略| G["按当前模型重算预算"]
    E -->|输入| G
    F -->|输入| G
    G -->|预算足够或可压缩| H["进入请求流程"]
    G -->|无法满足| X
```

## §6 Coverage Matrix

| ID | 功能点 | 正常路径 | 边界 | 异常路径 | 层级 |
| --- | --- | --- | --- | --- | --- |
| F1 | 全局与类型默认 | 512k/256k/512k | 清除类型、自定义type | 非法类型配置 | L1/L2 |
| F2 | 逐字段覆盖 | 四级优先级 | 项目空types/缺字段 | 非法JSON/读错误 | L1/L2 |
| F3 | 模型与输出预算 | min窗口并预留 | 小模型/大输出 | 固定锚点无法容纳 | L1 |
| F4 | 请求拦截 | 首次与每工具轮检查 | 等于B/Trigger | 超预算零业务调用 | L2 |
| F5 | dual/partition | 控制根配置 | 多目标cwd/缺type | 目标同名配置干扰 | L2 |
| F6 | 自动摘要 | 同run摘要后继续 | 大批次原子分组 | 摘要失败/无进展 | L2 |
| F7 | 取消与持久化 | 提交后应用 | 取消发生于提交前 | 写失败不宣称成功 | L2 |
| F8 | 分支恢复 | 前缀匹配复用 | fork/原生compact | 被覆盖内容变化 | L2 |
| F9 | 多策略provider | 真实provider和本地relay | refresh/重复安装 | 租约泄漏/递归 | L2 |
| F10 | 统计与终态 | 业务及摘要各计一次 | 失败usage/unknown | 策略拒绝误算请求 | L2 |
| F11 | 用户配置入口 | set/show/clear | 热更新、类型清除 | worker改配置被拒 | L2 |
| F12 | 禁用与切模型 | 当前上限重算 | 小于固定预算 | 不放行旧大窗口 | L2 |

## §7 Verification Contract

VC-001: 初始配置下pm/default=512000、coding/research=256000、review=512000。
       Layer: L1
       Output: [VERIFY] VC-001: defaults=matched
       Source: AC-001

VC-002: 清除全局coding类型后coding等于当前全局defaults，自定义类型同样继承，重启后不恢复256000。
       Layer: L2
       Output: [VERIFY] VC-002: removed_type_reseeded=0 inherited=1
       Source: AC-001, AC-009

VC-003: 四级逐字段覆盖及依次清除的值和source均与冻结矩阵一致。
       Layer: L1
       Output: [VERIFY] VC-003: precedence_mismatches=0
       Source: AC-002

VC-004: 大小模型/明确输出上限矩阵中E=min(M,C)，R符合约定，原模型对象及目录字节无变化。
       Layer: L1
       Output: [VERIFY] VC-004: budget_math_errors=0 model_mutations=0
       Source: AC-003

VC-005: 非法JSON/类型/数值/未知字段/读取失败全部给出路径及字段，新增业务请求为0，缺配置才用初始文档。
       Layer: L2
       Output: [VERIFY] VC-005: invalid_policy_calls=0 missing_defaults=matched
       Source: AC-004

VC-006: 输出预留或固定system/tools/任务锚点无法容纳时拒绝，自动缩输出或放宽预算为0。
       Layer: L1
       Output: [VERIFY] VC-006: impossible_budget_rejected=1 hidden_budget_changes=0
       Source: AC-003, AC-004

VC-007: 首次请求及B边界正反例中合法请求到fake provider，超预算且不可压缩时业务调用为0并带来源数字。
       Layer: L2
       Output: [VERIFY] VC-007: boundary_admitted=matched over_budget_calls=0
       Source: AC-005

VC-008: 一个prompt内多工具轮使上下文增长，第二及后续请求逐次检查，不依赖agent_end触发。
       Layer: L2
       Output: [VERIFY] VC-008: unchecked_continuations=0
       Source: AC-005, AC-007

VC-009: 同一控制项目的不同目标cwd均采用控制根配置，目标同名文件不改变type与最终值。
       Layer: L2
       Output: [VERIFY] VC-009: target_config_overrides=0
       Source: AC-006

VC-010: 达到Trigger后至agent_end之前产生一次摘要，after<before且after<=Target，同一任务后续业务请求成功。
       Layer: L2
       Output: [VERIFY] VC-010: in_run_summary=1 target_met=1 continued=1
       Source: AC-007

VC-011: 工具副作用计数与原计划相同，worker未新建尝试，摘要期间没有假done或提前退出。
       Layer: L2
       Output: [VERIFY] VC-011: duplicate_tools=0 extra_attempts=0 false_terminals=0
       Source: AC-007, AC-011

VC-012: 真实ModelRuntime与fake HTTP local relay两条路径的凭证/事件/工具对保持正确，拒绝时真实业务传输为0。
       Layer: L2
       Output: [VERIFY] VC-012: routes=2 auth_errors=0 refused_business_transports=0
       Source: AC-008

VC-013: 并发limit=1下摘要再业务各只占一次；重复安装/模型刷新后层数不增长，最终lease=0。
       Layer: L2
       Output: [VERIFY] VC-013: nested_leases=0 wrapper_growth=0 remaining_leases=0
       Source: AC-008

VC-014: TS生产appendEntry生成的会话经Python真实usage内核聚合，业务+摘要四分量精确相加，重复attempt不双计，策略未发请求不计calls。
       Layer: L2
       Output: [VERIFY] VC-014: accounting_errors=0 duplicate_usage=0 phantom_calls=0
       Source: AC-008

VC-015: 实际命令入口set/show/clear在临时HOME和项目中落盘/回读，清除只影响指定覆盖，下一请求采用新值及source。
       Layer: L2
       Output: [VERIFY] VC-015: command_roundtrip=1 unrelated_changes=0 stale_policy_calls=0
       Source: AC-009

VC-016: 空摘要/缺字段/错误/未缩小/未达到Target各负例只进行最多一次摘要、零超限业务调用、零递归。
       Layer: L2
       Output: [VERIFY] VC-016: unbounded_summaries=0 over_budget_business=0
       Source: AC-010

VC-017: 提交前取消或持久化失败时没有生效checkpoint，原始消息完整；已知摘要usage仍按事实记账。
       Layer: L2
       Output: [VERIFY] VC-017: false_checkpoint_commits=0 lost_original_messages=0
       Source: AC-010

VC-018: resume/fork/原生compact及被覆盖前缀改动时，只有当前分支匹配摘要被复用；无效摘要放行=0。
       Layer: L2
       Output: [VERIFY] VC-018: stale_checkpoint_uses=0 valid_resume=1
       Source: AC-010, AC-012

VC-019: 两个并行工具的不同完成次序下，仅全部结果就绪后生成摘要，工具调用/结果孤项=0。
       Layer: L2
       Output: [VERIFY] VC-019: compactions_during_tools=0 orphan_tool_pairs=0
       Source: AC-011

VC-020: 六字段摘要与固定任务约束中的已知哨兵事实全部保留，原始工具文本不会被当新toolCall执行。
       Layer: L2
       Output: [VERIFY] VC-020: missing_fixture_facts=0 executable_summary_tools=0
       Source: AC-011

VC-021: 禁用自动压缩时，Trigger到B内仍允许，超过B则零摘要/零业务调用并提示手工处理。
       Layer: L2
       Output: [VERIFY] VC-021: disabled_summaries=0 over_budget_business=0
       Source: AC-012

VC-022: 切换小模型或配置变严后重新计算预算，不复用旧窗口；热更新发生于摘要中时也在业务前重验。
       Layer: L2
       Output: [VERIFY] VC-022: stale_window_admissions=0
       Source: AC-012

VC-023: 真实worker策略失败路径写needs-clarification/exit2，MODEL_ERR/exit3/模型备用链及自检重问次数为0；父取消保持aborted。
       Layer: L2
       Output: [VERIFY] VC-023: policy_exit=2 model_retries=0 false_success=0
       Source: AC-005, AC-010

VC-024: 摘要timeout或父取消后及时释放槽且不再发业务调用；完整会话/证据可查。
       Layer: L2
       Output: [VERIFY] VC-024: leaked_leases=0 calls_after_cancel=0
       Source: AC-007, AC-010

VC-025: 原生手动compact/overflow/tree摘要按事件signal识别且不会递归托管压缩，原生阈值不另做重复摘要；关闭自动压缩后无原生自动摘要，成功usage只计一次。
       Layer: L2
       Output: [VERIFY] VC-025: native_summary_recursion=0 duplicate_native_usage=0 disabled_native_auto=0
       Source: AC-008, AC-012

## §8 AC → VC 映射表

| AC ID | 摘要 | VC | 路径 |
| --- | --- | --- | --- |
| AC-001 | 初始类型与继承 | VC-001, VC-002 | 正常/清除 |
| AC-002 | 四级覆盖 | VC-003 | 正常/边界 |
| AC-003 | 模型和输出预算 | VC-004, VC-006 | 正常/异常 |
| AC-004 | 配置校验 | VC-005, VC-006 | 缺失/非法 |
| AC-005 | 每次请求预算门 | VC-007, VC-008, VC-023 | 首次/连续/拒绝 |
| AC-006 | 控制目录 | VC-009 | 多cwd |
| AC-007 | 任务内压缩继续 | VC-008, VC-010, VC-011, VC-024 | 正常/超时 |
| AC-008 | provider及统计组合 | VC-012, VC-013, VC-014, VC-025 | 正常/刷新/拒绝/原生摘要 |
| AC-009 | 命令与文档 | VC-002, VC-015 | 设置/查询/清除 |
| AC-010 | 有界失败与保留 | VC-016, VC-017, VC-018, VC-023, VC-024 | 失败/取消/恢复 |
| AC-011 | 工具配对和摘要 | VC-011, VC-019, VC-020 | 并行/切点 |
| AC-012 | 禁用及新窗口 | VC-018, VC-021, VC-022, VC-025 | 禁用/切换/原生摘要 |

## §9 非功能与验证实施策略

- 不增加依赖或跨进程任务调度；配置事务很短，provider调用期间不持配置锁。摘要最多一次、默认120s；以父signal限制实际等待，晚到响应不提交checkpoint。
- 每次决策记录策略版本/来源、预算分量、before/after、summary attempt及状态；不回显原prompt、凭证或完整工具输出。摘要内容仅存在原会话及其checkpoint，不复制到usage台账。
- 持久化checkpoint可能包含代码和任务信息，沿用会话权限与本地存储；不是权限授予材料，不能替代当前写入面/PM认领/工具限制。
- 测试使用临时HOME、fake provider、假HTTP/CLI及已有faux harness；先验证wrapper/恢复/拒绝等真实路径，再按VC验收。生成的生产测试文件均需定向运行。不跑真实模型、全vitest、npm test或build。
- 代码实施后按AGENTS要求执行完整`npm run check`并保留完整输出。该命令含全仓`--write`，多会话下须先建立保护基线与隔离检查安排，不允许为了green改其他key源码或把失败降级为通过；具体安排在PLAN中明确。
- fake摘要只证明管线与可机械事实，不能证明所有真实模型的摘要忠实度；实施审查需逐项检查提示、六字段验证与固定锚点。尚不宣称token节省或解决原始历史内存增长。

## §10 决策与审核状态

- spec已确认；用户“可以，进行plan 和执行”批准D-001～009并授权后续计划/实施。
- 用户审核后已通过PLAN/TASKS/EXECUTE/VERIFY/DONE；实施、自验与独立复核分别留存，25条VC结论以evidence/quality-gate-report-20261109.md为准。设计探针不是产品验收证据。
- 本key任务范围独立review/QG通过，仓库完整根check的既有告警单列且未豁免；源码未安装/部署，范围与估算局限保持不变。
