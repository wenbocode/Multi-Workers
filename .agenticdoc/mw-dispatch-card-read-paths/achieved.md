# achieved · mw-dispatch-card-read-paths

## 系统行为变化

`dispatch_worker` 工具与 `/worker` 命令在派发前增加一项读取路径判断（拒绝码 `dispatch-card-paths`）：

- 卡片用「读动词 + 冒号」明确要求 worker 读取的反引号路径（如「必须亲自 read：`a`、`b`、`c`」），若在控制区（项目根、`.agenticdoc/`、key 目录）或目标工作区（`resolveWorkspaceConfig` 的 control / game / partition / parent 根及命名根，各自含 `.agenticdoc/` 与 key 目录；带目录前缀的路径另按工作区文件后缀解析，裸文件名另按 basename 解析）都解析不到，`review` / `research` 角色的派发在写入任何文件之前被拒绝，逐项点名 `card-path:<章节>:<路径>`；`coding` 等其它角色照常派发，回执追加一行 `[read-paths] advisory`。
- 拒绝与否按派发**实际解析出的角色**判定（显式 `type` 参数可覆盖卡头），判断点与 AC-005a 写意图拒绝并列；`readDispatchCard` 本身只记录「卡点名了哪些不存在的读取路径」。
- 只校验读取清单，不扫全文：1397 张历史卡校准，全文词法规则拒 52% 且误拒改正后的 T-009；本规则 16%，全部是真实缺失或跨工作区路径。 motivating 卡 T-008（三处证据路径写错，只读 worker 空跑 38.8 分钟）被拒并点名恰好三处；改正后的 T-009 放行。
- 既有 envelope / extras / seed / claims 的拒绝文本与拒绝码逐字节不变；无缺失路径时回执不多出任何字节。
- 生效条件：repo-only。发布版本与后端运行时未变；需 bundle 重建并窗口 `/reload` 后才在运行时生效。

## 验收证据

契约 `46a0ce13…`，源码快照 `7bc4def5…`，AC-001..AC-005 全部 `passed`（`codex_pm.py status`）。

| AC | 命令 | 证据 |
| --- | --- | --- |
| AC-001 | `run_checks.py ac001`（vitest `-t "gold"`，2 例） | `evidence/codex-pm/self/1795784999991783700-l_wuaj06` |
| AC-002 | `run_checks.py ac002`（vitest `-t "gate"`，6 例，经真实 `registerWorkerTools` 注册的 `dispatch_worker`） | `evidence/codex-pm/self/1795785005457020700-hupboucl` |
| AC-003 | `run_checks.py ac003`（vitest `-t "precision"`，2 例） | `evidence/codex-pm/self/1795785011778042000-1i8pxass` |
| AC-004 | `run_checks.py ac004`（injection 32/32；`npm run check` rc=0 `No fixes applied`；`git diff --check` rc=0） | `evidence/codex-pm/self/1795785017086867700-drp73b_d` |
| AC-005 | `verify --card review-dispatch-card-read-paths-followup --ac AC-005` | `evidence/codex-pm/cx-9d7683b2b9cc7947cd50/1795785581533500800-f_7s2pgk` |

独立评审：首轮 `cx-0135e7c41eb7ff843a34` `rework`（F-01）；follow-up `cx-9d7683b2b9cc7947cd50` `approve` / `无阻塞项`，F-01 处置「不成立」。PM 复核见 `evidence/pm-verification.md`。

其它证据：`evidence/calibration.md`（校准，附原始输出）、`evidence/gold-real-cards.txt`（TS 实现对 RenderPerformance 真实卡）、`evidence/red-then-green.txt`、`evidence/f01-mutant-check.txt`、`evidence/baseline-dispatch-tests.txt`。

真实入口调用：vitest gate 用例 6 次；`codex_pm.py dispatch` 派发两张评审卡各 1 次（均放行，无告警行）。

## 遗留

- 首轮评审 `cx-0135e7c41eb7ff843a34`：结论 `rework`，唯一发现 F-01（命名根未进入 `scanRoots`）。PM 与 follow-up 评审均核实为事实认定错误（`ui-bridge.ts:3304` 已 `roots.push(root)`），F-01 不成立，未改源码；采纳其「补命名根用例」建议，新增 gate 用例并经突变检查确认有判别力。该 worker 不再有后续动作，无 `verify --card` 通过记录，按本段处置。
- `normalizeReadToken` 把任意位置的 `~` 当通配符排除：8.3 短路径（`C:/Users/WENBOZ~1/...`）的绝对路径不进入判断，结果是漏报而非误拒。不在本 key 校准范围，未改。
- 既有 dispatch 测试 `dispatch-claims-render.test.ts`、`triage-dispatch.test.ts` 共 24 例在本机 HEAD 基线下即失败（fixture 缺 `target.yml` 触发 `target-config-required`），与本改动无关，失败集合逐项相同；属既有测试 fixture 债务，不在本 key。
- D6 相邻工作未做：review 卡默认要求 `worker_file report.md`；`amend` 输入收敛；`pm-state` 瘦身。
- `packages/coding-agent/dist/**` 为 2026-11-18 的旧构建产物（其它窗口/历史遗留，git 状态大量修改与未跟踪），不含本 key 改动，本 key 未运行 build。
- 评审 worker 行无法从本窗口 `ack_worker_result`（窗口无 PM claim）。

## 修改面

- `packages/coding-agent/src/extensions/agent-team-loop/shared/dispatch-card.ts`
- `packages/coding-agent/src/extensions/agent-team-loop/pm/ui-bridge.ts`
- `packages/coding-agent/test/extensions/dispatch-card-read-paths.test.ts`
- `packages/coding-agent/CHANGELOG.md`
