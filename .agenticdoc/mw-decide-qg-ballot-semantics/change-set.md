# mw-decide-qg-ballot-semantics · 修改面（写事件记录）

生成时间：2026-11-25T18:51:15.646271+00:00；工作区：`E:\gitlite\Multi-Workers`

记录来自宿主观察到的写事件与本 key 的结案声明，不是仓库对比；`.agenticdoc/` 全部排除。

| 文件 | 来源 | 工具 | 卡 | 结案时 sha256 |
| --- | --- | --- | --- | --- |
| `packages/coding-agent/CHANGELOG.md` | pm-declared | declared | — | `0d9d151f8c10` |
| `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts` | pm-declared | declared | — | `91af551d973d` |
| `packages/coding-agent/test/suite/decision-tool.test.ts` | pm-declared | declared | — | `70d426601b80` |
| `packages/multi-workers/CHANGELOG.md` | pm-declared | declared | — | `4a91848d367e` |
| `packages/multi-workers/decision.py` | pm-declared | declared | — | `fef8e54389c8` |
| `packages/multi-workers/decision_backends.py` | pm-declared | declared | — | `526ccddcd6c3` |
| `packages/multi-workers/mw.py` | pm-declared | declared | — | `3725e637387e` |
| `packages/multi-workers/test_decision_material_semantics.py` | pm-declared | declared | — | `39238c5b2b72` |
| `packages/multi-workers/test_prepared_pair_selection.py` | pm-declared | declared | — | `968e6bf3d1ac` |

## coverage

- 机器记录来源：无
- 机器写事件数：2；无法解析路径的写：0
- 排除的 `.agenticdoc/` 写事件：2
- 机器记录里未被声明的路径：无
- 声明中缺少机器记录的路径：packages/coding-agent/CHANGELOG.md, packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts, packages/coding-agent/test/suite/decision-tool.test.ts, packages/multi-workers/CHANGELOG.md, packages/multi-workers/decision.py, packages/multi-workers/decision_backends.py, packages/multi-workers/mw.py, packages/multi-workers/test_decision_material_semantics.py, packages/multi-workers/test_prepared_pair_selection.py
- 覆盖完整：否；仅 PM 结案声明；未列出的写入无法被发现，不能视为完整覆盖
