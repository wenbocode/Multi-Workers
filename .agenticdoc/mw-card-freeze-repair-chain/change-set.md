# mw-card-freeze-repair-chain · 修改面（写事件记录）

生成时间：2026-11-28T10:08:10.484602+00:00；工作区：`E:\gitlite\Multi-Workers`

记录来自宿主观察到的写事件与本 key 的结案声明，不是仓库对比；`.agenticdoc/` 全部排除。

| 文件 | 来源 | 工具 | 卡 | 结案时 sha256 |
| --- | --- | --- | --- | --- |
| `packages/coding-agent/CHANGELOG.md` | pm-declared | declared | — | `7fe35f740924` |
| `packages/coding-agent/src/extensions/agent-team-loop/pm/ui-bridge.ts` | pm-declared | declared | — | `204fc5d4d210` |
| `packages/coding-agent/test/extensions/dispatch-card-read-paths.test.ts` | pm-declared | declared | — | `df0615cd32e0` |
| `packages/multi-workers/CHANGELOG.md` | pm-declared | declared | — | `3062579b6971` |
| `packages/multi-workers/docs/plan-closure.md` | pm-declared | declared | — | `9fd5539de45c` |
| `packages/multi-workers/mw.py` | pm-declared | declared | — | `19f25ff4d9bb` |
| `packages/multi-workers/scope_review.py` | pm-declared | declared | — | `c8e4abd52bc4` |
| `packages/multi-workers/test_scope_review_card_refresh.py` | pm-declared | declared | — | `4ae09c366dcd` |

## coverage

- 机器记录来源：无
- 机器写事件数：2；无法解析路径的写：0
- 排除的 `.agenticdoc/` 写事件：2
- 机器记录里未被声明的路径：无
- 声明中缺少机器记录的路径：packages/coding-agent/CHANGELOG.md, packages/coding-agent/src/extensions/agent-team-loop/pm/ui-bridge.ts, packages/coding-agent/test/extensions/dispatch-card-read-paths.test.ts, packages/multi-workers/CHANGELOG.md, packages/multi-workers/docs/plan-closure.md, packages/multi-workers/mw.py, packages/multi-workers/scope_review.py, packages/multi-workers/test_scope_review_card_refresh.py
- 覆盖完整：否；仅 PM 结案声明；未列出的写入无法被发现，不能视为完整覆盖
