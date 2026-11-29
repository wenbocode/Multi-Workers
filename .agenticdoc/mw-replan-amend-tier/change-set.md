# mw-replan-amend-tier · 修改面（写事件记录）

生成时间：2026-11-27T10:22:36.749058+00:00；工作区：`E:\gitlite\Multi-Workers`

记录来自宿主观察到的写事件与本 key 的结案声明，不是仓库对比；`.agenticdoc/` 全部排除。

| 文件 | 来源 | 工具 | 卡 | 结案时 sha256 |
| --- | --- | --- | --- | --- |
| `packages/coding-agent/CHANGELOG.md` | pm-declared | declared | — | `4df549878aca` |
| `packages/coding-agent/src/extensions/agent-team-loop/pm/replan.ts` | pm-declared | declared | — | `fb1919eac593` |
| `packages/coding-agent/test/extensions/replan-context.test.ts` | pm-declared | declared | — | `f406aaf4a329` |
| `packages/multi-workers/CHANGELOG.md` | pm-declared | declared | — | `52a00427ef28` |
| `packages/multi-workers/docs/task-replanning.md` | pm-declared | declared | — | `82e8b9796ce2` |
| `packages/multi-workers/replan_tasks.py` | pm-declared | declared | — | `8b753df76079` |
| `packages/multi-workers/test_replan_tasks.py` | pm-declared | declared | — | `4d503bd3c5ab` |

## coverage

- 机器记录来源：无
- 机器写事件数：2；无法解析路径的写：0
- 排除的 `.agenticdoc/` 写事件：2
- 机器记录里未被声明的路径：无
- 声明中缺少机器记录的路径：packages/coding-agent/CHANGELOG.md, packages/coding-agent/src/extensions/agent-team-loop/pm/replan.ts, packages/coding-agent/test/extensions/replan-context.test.ts, packages/multi-workers/CHANGELOG.md, packages/multi-workers/docs/task-replanning.md, packages/multi-workers/replan_tasks.py, packages/multi-workers/test_replan_tasks.py
- 覆盖完整：否；仅 PM 结案声明；未列出的写入无法被发现，不能视为完整覆盖
