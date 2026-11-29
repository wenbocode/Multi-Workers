# mw-dispatch-review-recovery · 修改面（写事件记录）

生成时间：2026-11-28T17:29:49.928604+00:00；工作区：`E:\gitlite\Multi-Workers`

记录来自宿主观察到的写事件与本 key 的结案声明，不是仓库对比；`.agenticdoc/` 全部排除。

| 文件 | 来源 | 工具 | 卡 | 结案时 sha256 |
| --- | --- | --- | --- | --- |
| `packages/coding-agent/src/extensions/agent-team-loop/pm/ui-bridge.ts` | pm-declared | declared | — | `6faf3fa44db2` |
| `packages/coding-agent/src/extensions/agent-team-loop/shared/dispatch-card.ts` | pm-declared | declared | — | `f0dfc738ee53` |
| `packages/coding-agent/test/extensions/dispatch-card-read-paths.test.ts` | pm-declared | declared | — | `812ede456e6e` |
| `packages/multi-workers/mw.py` | pm-declared | declared | — | `edb899cfe301` |
| `packages/multi-workers/replan_tasks.py` | pm-declared | declared | — | `68d9a0ffe2d8` |
| `packages/multi-workers/scope_review.py` | pm-declared | declared | — | `a1b27580d052` |
| `packages/multi-workers/test_replan_tasks.py` | pm-declared | declared | — | `b31ebd71705d` |
| `packages/multi-workers/test_scope_review_card_refresh.py` | pm-declared | declared | — | `e0f92537c959` |

## coverage

- 机器记录来源：无
- 机器写事件数：0；无法解析路径的写：0
- 排除的 `.agenticdoc/` 写事件：0
- 机器记录里未被声明的路径：无
- 声明中缺少机器记录的路径：packages/coding-agent/src/extensions/agent-team-loop/pm/ui-bridge.ts, packages/coding-agent/src/extensions/agent-team-loop/shared/dispatch-card.ts, packages/coding-agent/test/extensions/dispatch-card-read-paths.test.ts, packages/multi-workers/mw.py, packages/multi-workers/replan_tasks.py, packages/multi-workers/scope_review.py, packages/multi-workers/test_replan_tasks.py, packages/multi-workers/test_scope_review_card_refresh.py
- 覆盖完整：否；仅 PM 结案声明；未列出的写入无法被发现，不能视为完整覆盖
