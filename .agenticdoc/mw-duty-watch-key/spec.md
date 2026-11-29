# Spec: mw-duty-watch-key

> Key: mw-duty-watch-key
> 创建时间: 2026-11-25T00:50:00+08:00
> 状态: draft
> deps: mw-duty-followup（历史值守能力，不修改其交付物）

## §0 Goal Alignment

> 来源：`.agenticdoc/goal.md`（legacy established，无 status 行但 Goal/Context/Key Constraints 三段有真内容）

- 对齐：goal「文件驱动的去中心化协调：_workers.parallel、_index.parallel、goal.md」与「不修改 pi 核心：所有功能通过 Extension API 实现」。
- 继承约束（GC 编号，供 design/plan 引用）：
  - GC-1: 不修改 pi 核心；改动限于本仓 `packages/multi-workers/*.ts` 及其测试、文档。
  - GC-2: 不引入中心化调度器或常驻服务；观察只读 `_index.parallel`、`_workers.parallel`、worker `run.json` 与既有 PM 通道心跳。
  - GC-3: Worker 超时看门狗判据沿用现有 `hasExited`（心跳 90s + pid ESRCH），本 key 不得改写丢失判据。
  - GC-4: 工具白名单与授权边界不变；观察模式不发消息、不批准任何门禁/预算/阶段。
- 冲突：无。本 key 只放宽「开始观察」的前置条件，不放宽「发送方向或跟进」的前置条件。
- 预期收益：原 PM 窗口关闭或从未认领时，用户仍能在单窗口看到 worker 丢失与空闲停点；判定方式为新增 harness 用例与 `node --test` / vitest 退出码 0，收口时真实 pi 窗口 `/reload` 后执行 `/duty-on <key>` 得到 observation 通知。

### spec_goal

Goal ID: mw-duty-watch-key/GOAL-01
目标: 让使用本仓的 PM 在任意一个 pi 窗口输入 `/duty-on <key>` 就能只读观察该 key 的 worker 与 PM 状态，把文件驱动的协调能力从「必须双窗口在线且原 PM 先认领」简化为单窗口可用，推进项目目标中「文件驱动的去中心化协调」的用户路径。
范围边界: 交付单窗口观察入口和文件优先的状态判定；班次授权与例外裁决（WindowDuty / mw_duty_decide）、Codex 桌面常驻监听（pm_duty.ts --supervise）、收件端心跳协议另有归属，本 key 不改动它们的授权边界与账本。
停止条件: 单窗口进入观察、无 PM 时 worker-lost 仍可见、升级发消息时身份校验仍生效这三项在真实扩展入口可观察，且既有班次与 Codex 值守回归通过。

## §1 功能概述

### 1.1 目标
现状：`/duty-on <project path> <key>` 在观察模式下仍要求目标 key `status=active`、claim 进程存活、恰好一个 active key、且不是当前 session；任一不满足即抛 `No connected original PM ...`，用户必须先在原 PM 窗口 `switch_key`、再开第二个 pi 窗口。本 key 把「开始只读观察」与「向原 PM 发消息」解耦：观察只需要 key 存在且未完成，发消息（跟进/班次）仍在那一刻校验身份。

### 1.2 技术栈 / 语言
TypeScript（Node 24 strip-only）、pi Extension API、`node --test`（packages/multi-workers）与 vitest harness（packages/coding-agent/test/suite，faux provider，无真实模型调用）。

### 1.3 核心用户场景
1. 场景 A：用户只开一个 pi 窗口（cwd 即项目），输入 `/duty-on <key>`，立即进入只读观察；窗口提示 key 的 worker 丢失、等待 worker、持续空闲等状态变化，不调用模型、不发消息。
2. 场景 B：原 PM 窗口已关闭、worker 进程已死但 `_workers.parallel` 仍为 running；值守仍报 `worker-lost`，不被 `offline` 遮蔽。
3. 场景 C：用户在观察窗发现停点，尝试升级 `/duty-followup-on <key>`；若原 PM 不在线则被明确拒绝，在线且身份匹配时才进入跟进。

### 1.4 范围说明（不做什么）
- 不包含：班次卡登记、`mw_duty_decide` 裁决逻辑、账本/预留/结算协议、`pm_duty.ts` Codex 链路、`codex-channel.ts` 收件端心跳协议的改动。
- 不包含：新常驻后台进程、新的通知渠道、模型调用、自动推进原 PM 的业务工作。
- 不移除旧的 `/duty-on <project path> <key>` 双参数形式（仍按既有语义工作）。

## §2 业务约束

### 2.1 平台 / 环境
Windows + PowerShell，pi 交互式 TUI（`ctx.mode === "tui"`）。工作树 `.pi/settings.json` 直接加载 `packages/multi-workers/window_duty_extension.ts`；真实窗口验收需 `/reload` 后才加载新实现。

### 2.2 性能指标
观察轮询沿用 5s 间隔；`StopWatch.sample()` 只读有界文件（worker queue、选中 worker 的 run.json），不递归扫描项目全树；单次 sample 不得新增对整个项目目录的枚举。

### 2.3 安全约束
观察模式对 `_index.parallel`、`_workers.parallel`、`duty-*` 账本只读；命名管道租约（monitor）继续防同一 key 双窗口重复提醒。升级到 followup 时 `connectedTarget()` 的 claim/binding/session/未 DONE/非当前 session 校验一条不少。

### 2.4 集成依赖
复用 `PmChannel.status`、`StopWatch`、`DutyFollowup`、`lockDutyTarget`、`receiverSettings`（仅班次/跟进路径）与现有 duty 账本；不新增外部依赖。

## §3 验收标准（AC）

> 🔒 AC Locked at 2026-11-25T00:50:00+08:00，编号永不回收

| AC 编号 | 描述 |
|--------|------|
| AC-001 | 在单个 pi TUI 窗口、目标 key 存在于 `_index.parallel` 且 `phase≠DONE`、`status=idle`、无心跳文件、无第二个会话的条件下，`/duty-on <key>` 处理函数把 `mw_duty_status{}` 置为 `mode="observation"` 且 `pinnedTargets` 含且仅含 `{project:窗口 cwd, key}`，不写 `_index.parallel`、不调用 `ctx.ui.confirm`、不调用 `pi.sendMessage`；验收 `node --test packages/multi-workers/test_window_duty.ts` 与 `node ../../node_modules/vitest/dist/cli.js --run test/suite/mw-window-duty.test.ts` 新增用例退出码 0。 |
| AC-002 | 在无 PM 心跳、key 的 `_workers.parallel` 有一条 `status=running` 且其 `run.json` 的 `last_heartbeat_at` 超过 90 秒且 pid 已不存在的条件下，`StopWatch.sample()` 返回 `state="worker-lost"` 且 `detail` 含该 taskKey（不得返回 `offline`），`observe(45s)` 产生 1 次事件且同一停点不重复；验收 `node --test packages/multi-workers/test_pm_watch.ts` 退出码 0。 |
| AC-003 | 在 key 不存在于 `_index.parallel` 的条件下，`/duty-on <key>` 拒绝并给出含最接近 key 名的诊断、`mode` 保持 `inactive`；在 key 的 `phase=DONE` 的条件下拒绝且 `mode` 保持 `inactive`；两者都不创建租约、不发消息；验收同上两个测试套件的新增负例退出码 0。 |
| AC-004 | 在观察模式且无在线原 PM 的条件下，`/duty-followup-on <key>` 拒绝且通道目录不新增 `.request.json`；在原 PM 上线并持 active 认领后重试进入 `mode="followup"` 且 claim/binding/session 校验通过；既有 `/duty-on <shift.json>` 班次模式、`mw_duty_decide` 与 `node packages/multi-workers/pm_watch.ts --status` 的既有用例全部通过；验收 `node --test packages/multi-workers/test_window_duty.ts packages/multi-workers/test_duty_followup.ts packages/multi-workers/test_pm_watch.ts` 与 `vitest --run test/suite/mw-duty-followup.test.ts` 退出码 0。 |

## §4 风险与未决项

- 风险：放宽观察前置后，`offline` 语义变化可能让现有 Codex 值守误判。`pm_watch.ts` 的默认路径保持原语义，新增选项只由新观察入口使用（design D-002）。
- 风险：工作树源码改动不会自动进入已打开的 pi 窗口；真实入口验收必须显式 `/reload`，否则离线测试通过不代表窗口已加载新实现。
- 待确认：无。用户已明确「开个窗口后指定 key 就可以 watch」并确认按本 spec 实施。

## §5 记忆前馈（对接项目级记忆门禁）

### 可复用资产
- `_arch_snapshot.md` 记录的 `PmChannel` / `IndexStore` 文件驱动通道与 `StopWatch` 有界抽样：`sample()` 已实现 `waiting-for-worker` / `worker-lost` / `idle` / `offline` / `binding-changed` / `finished` 判定及 `observe(45s)` 去重，本 key 复用并加「无 PM 时继续读 worker 队列」分支，不另写一套状态机。
- `window_duty_extension.ts` 的 `dutyStatus` / `connectedTarget` / `lockDutyTarget`：观察与升级的身份校验已有实现，复用而非重写。
- `packages/coding-agent/test/suite/mw-window-duty.test.ts` 与 `mw-duty-followup.test.ts` 的 harness + faux provider：真实 slash-command 入口的离线回放，新增用例沿用，不使用真实模型或付费 token。

### 需规避坑点
- `_pitfalls.md` 中「源码/离线测试通过 ≠ 当前窗口已加载新实现」：收口必须写明 `/reload` 后的真实窗口观察结果，未做则不得声称自动监督已恢复。
- 「值守身份漂移静默改绑」：观察可以无 PM，但 `mw_duty_followup` / `mw_duty_decide` 每次发送前仍按固定 claim/binding/session 重验，禁止为让命令通过而放宽。
- 「worker-lost 判据漂移」：沿用 90s 心跳 + pid ESRCH，不因本 key 调整阈值。
- 「跨窗口同文件并发写」：卡片按文件划分写面，先做状态判定再做扩展入口，两者不并发改同一文件。
