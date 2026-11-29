# mw-dp-auto-repair-limits · 修改面（写事件记录）

生成时间：2026-11-28T17:05:07.720965+00:00；工作区：`E:\gitlite\Multi-Workers`

记录来自宿主观察到的写事件与本 key 的结案声明，不是仓库对比；`.agenticdoc/` 全部排除。

| 文件 | 来源 | 工具 | 卡 | 结案时 sha256 |
| --- | --- | --- | --- | --- |
| `docs/decision-points.md` | pm-declared | declared | — | `99f9f67f5eca` |
| `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts` | pm-declared | declared | — | `387eb0cf69b9` |
| `packages/coding-agent/test/extensions/dp-auto-minimal.test.ts` | pm-declared | declared | — | `aa5e771f58f8` |
| `packages/multi-workers/decision_drafts.py` | pm-declared | declared | — | `8c918b543eb4` |
| `packages/multi-workers/decision_receipts.py` | pm-declared | declared | — | `ca204156a114` |
| `packages/multi-workers/test_decision_drafts.py` | pm-declared | declared | — | `b77b94b762e1` |
| `packages/multi-workers/test_decision_receipts.py` | pm-declared | declared | — | `2a246eff970a` |

## coverage

- 机器记录来源：无
- 机器写事件数：0；无法解析路径的写：0
- 排除的 `.agenticdoc/` 写事件：0
- 机器记录里未被声明的路径：无
- 声明中缺少机器记录的路径：docs/decision-points.md, packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts, packages/coding-agent/test/extensions/dp-auto-minimal.test.ts, packages/multi-workers/decision_drafts.py, packages/multi-workers/decision_receipts.py, packages/multi-workers/test_decision_drafts.py, packages/multi-workers/test_decision_receipts.py
- 覆盖完整：否；仅 PM 结案声明；未列出的写入无法被发现，不能视为完整覆盖
