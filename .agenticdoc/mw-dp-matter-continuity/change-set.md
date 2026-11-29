# mw-dp-matter-continuity · 修改面（写事件记录）

生成时间：2026-11-28T17:30:19.665278+00:00；工作区：`E:\gitlite\Multi-Workers`

记录来自宿主观察到的写事件与本 key 的结案声明，不是仓库对比；`.agenticdoc/` 全部排除。

| 文件 | 来源 | 工具 | 卡 | 结案时 sha256 |
| --- | --- | --- | --- | --- |
| `docs/decision-points.md` | pm-declared | declared | — | `57fd25e6b82d` |
| `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts` | pm-declared | declared | — | `07ea6d507069` |
| `packages/coding-agent/src/extensions/agent-team-loop/shared/decide-policy.ts` | pm-declared | declared | — | `1d90e4272695` |
| `packages/coding-agent/test/extensions/decide-default-off.test.ts` | pm-declared | declared | — | `d1e4cffb5a80` |
| `packages/coding-agent/test/extensions/dp-auto-minimal.test.ts` | pm-declared | declared | — | `7deebdd52b2b` |
| `packages/coding-agent/test/suite/decision-context-agent-materials.test.ts` | pm-declared | declared | — | `0f6cda280dcc` |
| `packages/multi-workers/README.md` | pm-declared | declared | — | `9e21dc56744f` |
| `packages/multi-workers/decision_blocked.py` | pm-declared | declared | — | `4c7bdf2ae558` |
| `packages/multi-workers/decision_drafts.py` | pm-declared | declared | — | `5ccd817404dc` |
| `packages/multi-workers/mw.py` | pm-declared | declared | — | `edb899cfe301` |
| `packages/multi-workers/test_decision_drafts.py` | pm-declared | declared | — | `447b01b072cf` |

## coverage

- 机器记录来源：无
- 机器写事件数：0；无法解析路径的写：0
- 排除的 `.agenticdoc/` 写事件：0
- 机器记录里未被声明的路径：无
- 声明中缺少机器记录的路径：docs/decision-points.md, packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts, packages/coding-agent/src/extensions/agent-team-loop/shared/decide-policy.ts, packages/coding-agent/test/extensions/decide-default-off.test.ts, packages/coding-agent/test/extensions/dp-auto-minimal.test.ts, packages/coding-agent/test/suite/decision-context-agent-materials.test.ts, packages/multi-workers/README.md, packages/multi-workers/decision_blocked.py, packages/multi-workers/decision_drafts.py, packages/multi-workers/mw.py, packages/multi-workers/test_decision_drafts.py
- 覆盖完整：否；仅 PM 结案声明；未列出的写入无法被发现，不能视为完整覆盖
