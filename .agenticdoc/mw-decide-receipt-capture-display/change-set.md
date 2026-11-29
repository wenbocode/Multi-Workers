# mw-decide-receipt-capture-display · 修改面（写事件记录）

生成时间：2026-11-25T17:59:26.265532+00:00；工作区：`E:\gitlite\Multi-Workers`

记录来自宿主观察到的写事件与本 key 的结案声明，不是仓库对比；`.agenticdoc/` 全部排除。

| 文件 | 来源 | 工具 | 卡 | 结案时 sha256 |
| --- | --- | --- | --- | --- |
| `packages/coding-agent/CHANGELOG.md` | pm-declared | declared | — | `0f35c74afe0e` |
| `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts` | pm-declared | declared | — | `b4f8442d9e19` |
| `packages/coding-agent/test/suite/decision-tool.test.ts` | pm-declared | declared | — | `d1d36207b9e9` |
| `packages/multi-workers/CHANGELOG.md` | pm-declared | declared | — | `8f33a44e019e` |
| `packages/multi-workers/decision_dashboard.js` | pm-declared | declared | — | `5dc01d6385ef` |
| `packages/multi-workers/decision_receipts.py` | pm-declared | declared | — | `651225987e4c` |
| `packages/multi-workers/decision_wire.py` | pm-declared | declared | — | `04ecd6d1d765` |
| `packages/multi-workers/test_decision_context_readable_ui.py` | pm-declared | declared | — | `4fb5f797a4a2` |
| `packages/multi-workers/test_decision_receipts.py` | pm-declared | declared | — | `edd071e525b6` |
| `packages/multi-workers/test_decision_wire_store.py` | pm-declared | declared | — | `ef26812c1653` |
| `packages/multi-workers/test_decision_wire_transport.py` | pm-declared | declared | — | `2de5f05efde5` |

## coverage

- 机器记录来源：无
- 机器写事件数：2；无法解析路径的写：0
- 排除的 `.agenticdoc/` 写事件：2
- 机器记录里未被声明的路径：无
- 声明中缺少机器记录的路径：packages/coding-agent/CHANGELOG.md, packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts, packages/coding-agent/test/suite/decision-tool.test.ts, packages/multi-workers/CHANGELOG.md, packages/multi-workers/decision_dashboard.js, packages/multi-workers/decision_receipts.py, packages/multi-workers/decision_wire.py, packages/multi-workers/test_decision_context_readable_ui.py, packages/multi-workers/test_decision_receipts.py, packages/multi-workers/test_decision_wire_store.py, packages/multi-workers/test_decision_wire_transport.py
- 覆盖完整：否；仅 PM 结案声明；未列出的写入无法被发现，不能视为完整覆盖
