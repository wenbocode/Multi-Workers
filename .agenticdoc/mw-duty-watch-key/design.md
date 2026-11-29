# Design: mw-duty-watch-key

> Key: mw-duty-watch-key
> 依据: spec.md §0 spec_goal、§3 AC-001..AC-004

## 决策

- D-001 入口解析：`/duty-on <key>` 单参数 → `project = ctx.cwd`；保留 `<project path> <key>` 与 `<shift.json>` 两种既有形式。单参数只在「参数恰好是一个合法 key 名且不是现存文件」时成立，避免把 shift 文件误判为 key。
- D-002 文件优先判定：`StopWatch` 增加构造选项 `requirePm`（默认 `true` = 现有语义，完全不变）。`requirePm=false` 时 `sample()` 先读 worker queue / run.json 得 `waiting-for-worker` / `worker-lost` / `idle` / `unobservable`，再叠加 PM 心跳：心跳 `working` 且队列空闲时升级为 `working`；无心跳时不返回 `offline` 遮蔽结果，而是在 `detail` 附注 `PM offline`。`phase=DONE` 仍返回 `finished`。既有调用方（Codex `pm_duty.ts`、`DutyFollowup`、`pm_watch.ts --status`、现有测试）全部走默认路径。
- D-003 观察 pin：观察模式只固定 `{project, key}`，不固定 claim/binding/session；`dutyStatus.pinnedTargets` 明示三项未固定，`observedStates` 来自 `watch.sample()`。保留 `lockDutyTarget(channel.dir, key)` 的 monitor 租约防重复提醒。因为观察只读，不调用 `receiverSettings`、不进 `waiting`、不因「当前 session 就是原 PM」而拒绝。
- D-004 升级不解禁：`/duty-followup-on` 仍走 `connectedTarget()` 的 `connected / status=active / phase≠DONE / claim live / 非当前 session` 全量校验；观察无 PM 时改为明确的「原 PM 不在线，无法跟进」错误。`mw_duty_followup` 发送前逐次重验 claim/binding/session 不变。班次 `dutySource` 与 `mw_duty_decide` 逻辑不变。
- D-005 失败诊断：key 不在 `_index.parallel` → 从权威行取最接近的 1 个 key 名写进错误；`phase=DONE` → 报 phase 并拒绝。两条路径都不 `session=`、不创建租约、不产生通道文件。

## Function Flow

```mermaid
flowchart TD
    A[用户输入 /duty-on 参数] --> B{参数形式}
    B -->|现存 shift 文件| Z[既有班次路径 不变]
    B -->|project path + key| Y[既有 dutySource 路径 不变]
    B -->|单个 key| C{key 在 _index.parallel?}
    C -->|否| D[诊断: 最接近 key 名 / 保持 inactive]
    C -->|是| E{phase = DONE?}
    E -->|是| F[诊断: 已完成 / 保持 inactive]
    E -->|否| G[StopWatch requirePm=false + monitor 租约]
    G --> H[mode=observation, pinnedTargets=project+key]
    H --> I[5s sample: worker queue/run.json 优先]
    I --> J{worker-lost?}
    J -->|是| K[notify worker-lost 一次]
    J -->|否| L{心跳存在且 working?}
    L -->|是| M[working]
    L -->|否| N[idle / waiting-for-worker + PM offline 附注]
    H --> O[用户执行 /duty-followup-on key]
    O --> P{connectedTarget 全量校验}
    P -->|不在线| Q[拒绝: 原 PM 不在线 / 无 request 文件]
    P -->|在线且身份匹配| R[mode=followup 保留 monitor 租约]
```

### 必要功能路径

| 路径 | 入口 | 可观察结果 | VC |
| --- | --- | --- | --- |
| FLOW-001 | `/duty-on <key>`（单窗口、key 存在且未完成） | `mode=observation`，pinnedTargets 仅含 project/key，5s 只读轮询 | VC-001, VC-005 |
| FLOW-002 | 无 PM 心跳 + worker `run.json` 心跳超 90s 且 pid 已退出 | 报 `worker-lost`（不是 `offline`），同一停点 1 次通知 | VC-002, VC-003 |
| FLOW-003 | `/duty-on` 未知 key / `phase=DONE` key | 明确诊断，`mode` 保持 inactive，无租约无消息 | VC-004 |
| FLOW-004 | 观察模式 `/duty-followup-on <key>`（无在线原 PM） | 拒绝，通道目录不新增 `.request.json` | VC-006 |
| FLOW-005 | 原 PM 上线后 `/duty-followup-on <key>` | `mode=followup`，claim/binding/session/未 DONE 校验通过 | VC-006 |
| FLOW-006 | 既有 `/duty-on <shift.json>`、`mw_duty_decide`、`pm_watch.ts --status` | 行为不变，既有用例全部通过 | VC-007, VC-009 |
| FLOW-007 | 真实 pi TUI 窗口 `/reload` 后 `/duty-on <key>` | 窗口显示 observation 通知 | VC-008 |

## Coverage Matrix

| AC / FLOW | 设计决策 | 验证层 |
| --- | --- | --- |
| AC-001 / FLOW-001 | D-001, D-003 | L1 harness + L2 真实窗口 |
| AC-002 / FLOW-002 | D-002 | L0 node --test |
| AC-003 / FLOW-003 | D-005 | L1 harness |
| AC-004 / FLOW-004/005/006 | D-004, D-002 默认路径 | L0 + L1 回归 |
| FLOW-007 | D-001, D-003 | L2 |

## Verification Contract

| VC | 层 | 断言 |
| --- | --- | --- |
| VC-001 | L1 | harness 真实 slash-command 入口 `session.prompt('/duty-on <key>')` 在无 PM/无第二会话的 fixture 下成功，`mw_duty_status{}` 的 `mode="observation"` 且 `pinnedTargets` 长度 1、`project` 等于窗口 cwd。 |
| VC-002 | L0 | `requirePm=false` 时无心跳 + `run.json` 心跳超 90s + pid ESRCH → `sample().state === "worker-lost"`，`detail` 含 taskKey；负例：`requirePm=true` 时同条件仍为 `offline`。 |
| VC-003 | L0 | `observe()` 在 45s 稳定停点后只发 1 次事件；worker 队列恢复 working 后重新布防。 |
| VC-004 | L1 | 未知 key 的错误文本含最接近 key 名；DONE key 的错误文本含 phase；两种情形 `mode="inactive"`、通道目录无新文件、租约未创建。 |
| VC-005 | L1 | 观察模式调用期间不写 `_index.parallel`、不调用 `ctx.ui.confirm`、不调用 `pi.sendMessage`、不产生 `*.request.json`。 |
| VC-006 | L1 | 无在线 PM 时 `/duty-followup-on` 拒绝且通道无 request；有在线 PM 且 claim/binding/session 匹配时进入 `mode="followup"`。 |
| VC-007 | L1 | `test_window_duty.ts`、`mw-duty-followup.test.ts`、`test_duty_followup.ts` 既有用例全通过；`node packages/multi-workers/pm_watch.ts --status` 输出结构不变。 |
| VC-008 | L2 | 工作树 pi 窗口执行 `/reload` 后 `/duty-on <key>` 生效；留窗口输出/截图或终端日志到 `evidence/`；未做则注明未验证，不得声称自动监督已恢复。 |
| VC-009 | L0 | `requirePm` 默认 `true` 的既有 1 条 `test_pm_watch.ts` 生命周期用例逐断言不变（含 `publish(..., 60000) → offline` 与 `binding-changed`）。 |

## 风险与回归面

- `StopWatch.sample()` 是 Codex 值守与 followup 共用的状态源：默认路径一行不改，新增分支只由 `requirePm=false` 进入，避免跨链路语义漂移。
- 单参数解析与 shift 文件判定必须先判「现存文件」，否则 `/duty-on <shift.json>` 会被误解析成 key。
- 真实窗口加载：工作树 `.pi/settings.json` 指向本仓源码，但已开窗口须 `/reload`；离线测试通过不代表窗口已生效。
