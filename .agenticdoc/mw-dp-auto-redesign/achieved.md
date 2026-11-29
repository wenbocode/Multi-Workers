# mw-dp-auto-redesign · 交付记录

## 系统行为变化

dp-auto 显式开启时，PM 现在只写一个问题、三个背景事实和 2–5 个候选动作；注册窗口从当前会话分支取最新 assistant 文本尾部作为 `window_excerpt` 观察（UTF-8 字节与 code point 双限），把候选适配成既有 prepared-request 引擎要求的内部基目录，一次判定后返回固定的 `selection / rationale / next`。服务不可用或修复三轮仍无进展时一次返回 `decide-locally`，不再分波补材料、不重试、不阻塞 PM 主线；需要新授权、预算或改目标的事仍由用户决定。其它七个决策入口与原 prepared 契约、默认关闭机制、派发/收尾/门禁均未改动。

PM 指令也按开关收敛：只有 dp-auto 开启时不再要求 `basis_catalog`/`model_context`/`auto_comparison`；其它入口开启或全关时通用协议原样保留。

## 验收证据

| AC | 证据 | 结果 |
| --- | --- | --- |
| AC-001 | `evidence/ac001-python.txt`、`evidence/ac001-vitest.txt`；`gen_decide_registry_ts.py --check` | 最小材料通过 Python 与 TS 校验、真实 hydration 与 faux 判定；其它七入口缺 `preparation` 仍拒绝 |
| AC-002 | `evidence/ac002.txt` | `window_excerpt` 由宿主派生、双限幅、不可伪造；伪造零 spawn |
| AC-003 | `evidence/ac003-vitest.txt`、`evidence/ac003-python.txt` | 一次列全缺口；服务不可用一次 `decide-locally`；`REPAIR_LIMIT=3` / `status=paused` 为机器判据 |
| AC-004 | `evidence/ac004-vitest.txt`、`evidence/ac004-python.txt` | 固定三字段结论；`check_only` 词形归一、错误点名字段；真实 `mw decide receipt --stdin` 用例 150 例通过 |
| AC-005 | `evidence/ac005-vitest.txt`、`evidence/ac005-baseline.txt`、`evidence/ac005-npm-check.txt`；`workers/cx-5944d693285356d125e8/report.md` | 7 个核心 vitest 套件 186/186；65 文件 pytest 全量 509 failed / 1614 passed（基线 508 / 1605），剔除 2 个 cp936 环境解码失败后新增失败 0；`npm run check` rc 0 且 `No fixes applied`；最终源码独立评审 `approve` / `无阻塞项` |

两次评审：`workers/cx-67414fbd9eb02152ad9a/report.md` 先判 `rework`（F-01：`project()` 无条件读 `auto_comparison`），PM 同意并修复；`workers/cx-5944d693285356d125e8/report.md` 复核最终源码判 `approve`。详见 `evidence/pm-verification.md`。

## 遗留

- 首轮独立评审 worker `cx-67414fbd9eb02152ad9a` 的处置：其 `report.md` 判 `rework`（唯一阻塞 F-01），PM 同意并修复 `decision_model_context.project()`，补真实 hydration 回归；该卡的验收命令 `check_review_report.py` 绑定的是最新报告，故未把它误记为 `passed`，改由 `evidence/check_first_review_report.py` 直接核验其 rework 证据（rc 0），最终源码由 `cx-5944d693285356d125e8` 复核 `approve` 并经 `verify --card` 记录。

- 默认关闭且不启用外部服务，没有真实 DP 网络调用；`decision_result` 由离线 faux runner 与真实 Python CLI 用例覆盖。
- 第 4 轮 `draft_ref` 的 `decide-locally` 由单元判据 + Python `REPAIR_LIMIT` 覆盖，未拉真实四轮草稿会话。
- 未做发布、`mw build --install`、窗口 `/reload`、后端重启；源码在目标运行时生效前不算部署。
- 其它 dp 的退役、关闭时不注册决策工具、dp-sign-key 与签收的关系，按用户批复暂缓。
- 既有 `decision_material_sources` / `decision_model_context` 循环导入（单独跑部分测试文件时报 `AttributeError`）未修。
- 65 文件 pytest 集合的既有失败基线（约 508 例 retired-id / runtime / Windows 环境失败）与 42 文件 vitest 集合的 121 例既有失败均未在本 key 处理。
- 未提交、未发布、未重启后端。

## 修改面

- `packages/multi-workers/decision_points.py`
- `packages/multi-workers/decision_model_context.py`
- `packages/multi-workers/decide_registry.json`
- `packages/multi-workers/decide_book_template.json`
- `packages/multi-workers/test_decision_auto_minimal.py`
- `packages/multi-workers/CHANGELOG.md`
- `packages/coding-agent/src/extensions/agent-team-loop/shared/decide-policy.ts`
- `packages/coding-agent/src/extensions/agent-team-loop/shared/decide-registry.generated.ts`
- `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts`
- `packages/coding-agent/test/extensions/dp-auto-minimal.test.ts`
- `packages/coding-agent/test/extensions/decide-default-off.test.ts`
- `packages/coding-agent/test/suite/decision-tool.test.ts`
- `packages/coding-agent/test/suite/decision-context-agent-materials.test.ts`
- `packages/coding-agent/CHANGELOG.md`
- `docs/decision-points.md`
