# achieved.md：mw-duty-watch-key

## 系统行为变化

- 值守观察不再要求第二个窗口、原 PM 认领或在线：在项目里开一个 pi 窗口执行 `/duty-on <key>`（project = 启动目录）立即进入 `mode="observation"`；`pinnedTargets` 只固定 `{project,key}`，claim/binding/session 未固定。观察只读：5s 抽样、不写 `_index.parallel`、不发消息、不调用模型、不弹首次接入确认。
- 原 PM 没有心跳时，状态判定改为文件优先：`_workers.parallel` 与 worker `run.json` 仍被观察，`worker-lost` 不再被 `offline` 遮蔽；无心跳只在 `detail` 附 `PM offline`。`hasExited()` 的 90s 心跳 + pid ESRCH 判据未改，默认 `requirePm=true` 路径（Codex 值守、followup、`pm_watch.ts --status`）语义逐行未变。
- 失败路径明确：未知 key 报最接近的权威 key 名；`phase=DONE` 报 phase 并拒绝；两者 `mode` 保持 `inactive`、不建租约、不产生通道文件。
- 授权边界不变：`/duty-followup-on` 的 connected / active / 非 DONE / claim+binding / 非当前 session / claim live 校验与 `mw_duty_followup` 发送前逐次重验全部保留；班次 `/duty-on <shift.json>`、`mw_duty_decide`、`/duty-report-on` 与账本/预算/截止规则未改。首次接线登记（`receiverSettings`）从 `/duty-on` 迁到 `/duty-followup-on` 的一次显式确认，接受才写目标项目 settings。
- 两参数 `/duty-on <project path> <key>` 仍可用；已登记班次且在线时单参数入口仍走 shift。

## 验收证据

| 项 | 证据 |
| --- | --- |
| 最小验证（改前） | `.agenticdoc/mw-duty-watch-key/evidence/research/design-minimal-watch-probe-20261125.md`：`offline` 遮蔽 worker-lost 实测，基线 38 pass / 19 pass |
| PM 复核（改后） | `.agenticdoc/mw-duty-watch-key/evidence/verify/pm-verification-20261125.md`：实际 diff 生命周期与授权不变量复核，node --test 四文件 45/45、vitest 两套件 22/22、`npm run check` exit 0（全量输出 `evidence/verify/npm-check-20261125.log`） |
| 真实命令入口 | `packages/coding-agent/test/suite/mw-window-duty.test.ts:183-256` 用 harness + faux provider 经 `session.prompt('/duty-on <key>')` 验证 observation、cwd pin、零 agent turn、无 request 文件 |
| 回归 | `test_pm_watch.ts:169-177` 默认路径仍 `offline`；`test_window_duty.ts` 历史回放 7 步逐字未改；班次 registration+connected 仍走 shift |
| 独立评审 | `.agenticdoc/mw-duty-watch-key/workers/t-004-independent-review/report.md`：`approve`，AC-001..004 / FLOW-001..007 / VC-001..009 逐项核对 |
| 范围复核 | `.agenticdoc/mw-duty-watch-key/scope-review.json`：4 张保留任务与整卡 sha256 均 approve |

改动文件（8 个）：`packages/multi-workers/pm_watch.ts`、`test_pm_watch.ts`、`window_duty_extension.ts`、`test_window_duty.ts`、`docs/mw-window-duty.md`、`CHANGELOG.md`、`packages/coding-agent/test/suite/mw-window-duty.test.ts`、`mw-duty-followup.test.ts`。未提交（无授权）。

## 遗留

1. **VC-008 / FLOW-007 未验证**：当前 pi 窗口在改动前启动，加载的是旧扩展实例。工作树 `.pi/settings.json` 的 `../packages/multi-workers/window_duty_extension.ts`（相对 `.pi/` 解析，已核对 `docs/settings.md:237`）指向新源码，但必须在该窗口执行 `/reload` 才生效。离线 harness 通过不等于窗口已加载，按 design VC-008 规则不声称自动监督已恢复。
   用户侧验证：窗口 `/reload` → `/duty-on agent-team-loop`（示例取 phase=EXECUTE 的现存 key；本 key 结案后 phase=DONE，按 VC-004 应被拒绝，不要拿它做正例）→ 应出现 `Observing ... (read-only; no PM heartbeat required)`，`mw_duty_status {}` 返回 `mode="observation"` 且 `pinnedTargets` 只含 project/key。
2. 卡上 `npx biome check <两 multi-workers 文件>` 因根 `biome.json` 的 `files.includes` 不含 `packages/multi-workers/*.ts` 而被忽略；已用 `--stdin-file-path` 单文件实检（exit 0），且 PM 收口 `npm run check` 全量 exit 0。未改 `biome.json`（不在写面）。
3. 未运行 `npm test` / `npm run build`（按项目约定）；未做 Codex 值守链路、`mw_duty_decide` 的真机验证（本 key 未改其逻辑，既有回归用例通过）。
