# mw-decide-receipt-capture-display · 交付与遗留

## 系统行为变化

- 回执：之前 `decision_receipt` 的 `check_only` 只接受 JSON 布尔值，传 `"true"` 被拒 `invalid-field`，试点里连续 47 次、约 72 分钟。现在 `"true"` / `"false"`（不区分大小写、允许首尾空白）和 `null` 与对应布尔值等价；数字、数组和其它字符串仍拒绝，文案不变。PM 持久回执分支的工具参数同时声明为 boolean，调用方一开始就发布尔值。
- 捕获：之前请求体超过读取窗口且切点落在多字节字符中间时，严格 UTF-8 解码失败，整段按 latin-1 存储。现在只丢弃读取头尾部那个不完整序列（最多 3 字节）再严格解码，结果是 UTF-8；本身不是 UTF-8 的请求体仍是 latin-1 逐字节视图。脱敏、段内截断、哈希、RQ5 不变。
- 面板：之前原样显示存储字符串，latin-1 视图显示成乱码。现在 DAG 详情、日志详情和 playground 的捕获块对 `encoding: "latin-1"` 的捕获按 UTF-8 还原显示，状态行标「latin-1 字节视图，按 UTF-8 还原显示」；存储字符串、哈希、「复制原始捕获」结果都不变。
- 影响面：MW 自己的回执入口、wire 捕获存储和决策面板显示。不改 QG 候选规则、不改决策请求构造、不回写历史账本。
- 真实结果：试点记录（`decisions-wire.jsonl` 第 436 行，78,096 B / 24,576 B）经真实 `MonitorInstance` 和真实面板脚本显示为 `{"model": "jev-latest", "state": {"material": {"review_requirements": "原锁定四项AC（spec.md:58-63，…`，0 个替换字符；同一存储字节走新捕获路径得到 `encoding=utf-8`，修复前的解码路径在同一读取切点下仍判为 latin-1。

## 修改面

- `packages/multi-workers/decision_receipts.py` — check_only_of，operate 用它判定
- `packages/multi-workers/decision_wire.py` — _cut_at_utf8_boundary，WireScope.capture 对读取头的处理
- `packages/multi-workers/decision_dashboard.js` — decodeUtf8Bytes、captureViewText、状态行提示、三处渲染点
- `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts` — PM_RECEIPT_PARAMETERS 的 check_only 改为 Type.Boolean
- `packages/multi-workers/test_decision_receipts.py` — 真实 CLI 的字面量断言，两组参数化用例
- `packages/multi-workers/test_decision_wire_store.py` — 读取切点 1/2/3 字节、字符边界、默认上限中文请求体、非 UTF-8 保持 latin-1
- `packages/multi-workers/test_decision_wire_transport.py` — 真实回环 HTTP 下的中文请求捕获
- `packages/multi-workers/test_decision_context_readable_ui.py` — DAG（完整、截断）与日志详情的 latin-1 显示和原始复制用例
- `packages/coding-agent/test/suite/decision-tool.test.ts` — decision_receipt PM schema 断言
- `packages/multi-workers/CHANGELOG.md` — Unreleased / Fixed 条目
- `packages/coding-agent/CHANGELOG.md` — Unreleased / Fixed 条目

共 11 个文件，+410/−10（diff 见本 key 的 evidence 目录）。未提交、未发布、未重启任何后端。本 key 其余写入都在本 key 的 .agenticdoc 目录（主记录、评审卡、证据），不计入代码修改面。

## 验收证据

| AC | 证据 | 结果 |
|---|---|---|
| AC-001 | `evidence/codex-pm/self/`，`test_decision_receipts.py`（真实 `mw.py decide receipt` 子进程） | passed，25 passed |
| AC-002 | `evidence/codex-pm/self/`，vitest `decision-tool.test.ts` | passed，26 passed |
| AC-003 | `evidence/codex-pm/self/`，`test_decision_wire_store.py` + `test_decision_wire_transport.py` | passed，124 passed |
| AC-004 | `evidence/codex-pm/self/`，捕获显示用例 30 passed；面板资产与 playground 129 passed | passed |
| AC-005 | `evidence/real-record.json`、`evidence/verify_real_record.py` | passed，`AC-005 PASS` |
| 全局质量 | `evidence/npm-check.txt`（`npm run check`，1365 files，No fixes applied） | rc 0 |
| 独立复核 | `workers/cx-dacbff1f36626a964443/report.md`、`evidence/codex-pm/cx-dacbff1f36626a964443/` | approve，`verify --card` passed |

五条 AC 与评审卡验收以同一份 basis（`contract 0f5e8287…` / `source 5607a4ca…`）在最终主记录上重新验证通过。

## 遗留

- 改动未提交、未发布；试点期间冻结全局版，是否提交和随哪一版发布由用户决定。
- monitor 看不到近期决策：历史只来自归档 `decisions.jsonl`，PM 工具路径的决策记为 `archive: not-attempted`。各项目归档最后写入停在 11-20 到 11-24，RenderPerformance 的 88 次调用里 84 次未归档，包括试点当天的 dp-QG。因此用户在 monitor 里看到的「乱码」不可能是试点这条 QG 记录；具体是在哪个界面看到的尚未确认。本 key 修的是所有捕获块的显示路径，若乱码出现在别处需要用户指出界面。
- `test_decision_context_readable_ui.py` 有 8 条陈旧用例失败（引用已退役的 `dp1-dispatch-type` 等、`materialValue` 为空、`book-editor` 焦点），在未改动的发布副本 `mw-agents-guide-rollout-4c1165a04` 上同样失败，与本改动无关，未修。
- 先导入 `decision_monitor` 或 `decision` 会触发 `decision_material_sources` ↔ `decision_model_context` 循环导入（`decision_model_context.py:75` 在导入期读取 `decision_material_sources.CONTRACT_ID`）；全目录收集不受影响，单独跑面板测试需要把 `test_decision_wire_store.py` 放在前面。未修。
- `check_only` 的拒绝分支不经过 `repair()` 的 `REPAIR_LIMIT` 无进展暂停，仍是无限重试；本次只放宽了取值，没有加上限。
- 读取头回退残缺字符后若恰好不超过段上限，会出现 `truncated=False` 而 `read_capped=True`、`byte_exact=False`，面板归为「非逐字节原文」；既有语义，生产 `read_window` 为 4,096 时不会出现，未改。
- AC-005 的复核在临时副本上做了两处脚手架（wire 行 `project_id` 改写、用真实归档写入器补一行 `decide`），B 部分请求体尾部是合成填充；试点文件未改动。
- QG 票面只有一个候选的问题（`decision.py` 候选资格）按用户意见另立 key，语义待用户决定：申报了 findings 时 `pass` 是否留在票面、没有 findings 时 `fix` 是否留在票面。
