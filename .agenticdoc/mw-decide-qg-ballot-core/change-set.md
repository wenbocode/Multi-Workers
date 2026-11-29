# mw-decide-qg-ballot-core · 修改面（写事件记录）

生成时间：2026-11-26T07:33:54.167582+00:00；工作区：`E:\gitlite\Multi-Workers`

记录来自宿主观察到的写事件与本 key 的结案声明，不是仓库对比；`.agenticdoc/` 全部排除。

| 文件 | 来源 | 工具 | 卡 | 结案时 sha256 |
| --- | --- | --- | --- | --- |
| `packages/coding-agent/CHANGELOG.md` | pm-declared | declared | — | `07505fff5041` |
| `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts` | pm-declared | declared | — | `8b4bb797cc85` |
| `packages/coding-agent/test/suite/decision-tool.test.ts` | pm-declared | declared | — | `182004ea8a07` |
| `packages/multi-workers/CHANGELOG.md` | pm-declared | declared | — | `1837eb693511` |
| `packages/multi-workers/decision.py` | pm-declared | declared | — | `2b6465f0c5a5` |
| `packages/multi-workers/test_decision_material_semantics.py` | pm-declared | declared | — | `46f1f88711d8` |
| `packages/multi-workers/test_decision_qg_real_binding.py` | pm-declared | declared | — | `60710cac4c9a` |

## coverage

- 机器记录来源：无
- 机器写事件数：4；无法解析路径的写：0
- 排除的 `.agenticdoc/` 写事件：4
- 机器记录里未被声明的路径：无
- 声明中缺少机器记录的路径：packages/coding-agent/CHANGELOG.md, packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts, packages/coding-agent/test/suite/decision-tool.test.ts, packages/multi-workers/CHANGELOG.md, packages/multi-workers/decision.py, packages/multi-workers/test_decision_material_semantics.py, packages/multi-workers/test_decision_qg_real_binding.py
- 覆盖完整：否；仅 PM 结案声明；未列出的写入无法被发现，不能视为完整覆盖
