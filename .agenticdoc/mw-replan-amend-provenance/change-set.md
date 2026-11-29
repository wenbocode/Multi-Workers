# mw-replan-amend-provenance · 修改面（写事件记录）

生成时间：2026-11-28T16:45:30.592751+00:00；工作区：`E:\gitlite\Multi-Workers`

记录来自宿主观察到的写事件与本 key 的结案声明，不是仓库对比；`.agenticdoc/` 全部排除。

| 文件 | 来源 | 工具 | 卡 | 结案时 sha256 |
| --- | --- | --- | --- | --- |
| `packages/multi-workers/docs/task-replanning.md` | pm-declared | declared | — | `6c082866ec11` |
| `packages/multi-workers/replan_tasks.py` | pm-declared | declared | — | `e42f3033bb61` |
| `packages/multi-workers/test_replan_tasks.py` | pm-declared | declared | — | `534bbb25939b` |

## coverage

- 机器记录来源：无
- 机器写事件数：0；无法解析路径的写：0
- 排除的 `.agenticdoc/` 写事件：0
- 机器记录里未被声明的路径：无
- 声明中缺少机器记录的路径：packages/multi-workers/docs/task-replanning.md, packages/multi-workers/replan_tasks.py, packages/multi-workers/test_replan_tasks.py
- 覆盖完整：否；仅 PM 结案声明；未列出的写入无法被发现，不能视为完整覆盖
