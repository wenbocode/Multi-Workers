# mw-dp-auto-redesign · 修改面（写事件记录）

生成时间：2026-11-28T11:10:00.746885+00:00；工作区：`E:\gitlite\Multi-Workers`

记录来自宿主观察到的写事件与本 key 的结案声明，不是仓库对比；`.agenticdoc/` 全部排除。

| 文件 | 来源 | 工具 | 卡 | 结案时 sha256 |
| --- | --- | --- | --- | --- |
| `docs/decision-points.md` | pm-declared | declared | — | `b7d6f11ccce5` |
| `packages/coding-agent/CHANGELOG.md` | pm-declared | declared | — | `e00c134a0d15` |
| `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts` | pm-declared | declared | — | `c8297ae3096b` |
| `packages/coding-agent/src/extensions/agent-team-loop/shared/decide-policy.ts` | pm-declared | declared | — | `bde1c1354267` |
| `packages/coding-agent/src/extensions/agent-team-loop/shared/decide-registry.generated.ts` | pm-declared | declared | — | `db1a272872e7` |
| `packages/coding-agent/test/extensions/decide-default-off.test.ts` | pm-declared | declared | — | `e804c3345b53` |
| `packages/coding-agent/test/extensions/dp-auto-minimal.test.ts` | pm-declared | declared | — | `5ae251c3e8ff` |
| `packages/coding-agent/test/suite/decision-context-agent-materials.test.ts` | pm-declared | declared | — | `e781ee07ea2d` |
| `packages/coding-agent/test/suite/decision-tool.test.ts` | pm-declared | declared | — | `30f1b5db5d26` |
| `packages/multi-workers/CHANGELOG.md` | pm-declared | declared | — | `ac036db29b3e` |
| `packages/multi-workers/decide_book_template.json` | pm-declared | declared | — | `96b85c10656e` |
| `packages/multi-workers/decide_registry.json` | pm-declared | declared | — | `641118cb61d5` |
| `packages/multi-workers/decision_model_context.py` | pm-declared | declared | — | `1d04bea084ff` |
| `packages/multi-workers/decision_points.py` | pm-declared | declared | — | `cf5e4c542c28` |
| `packages/multi-workers/test_decision_auto_minimal.py` | pm-declared | declared | — | `a156cbe15087` |

## coverage

- 机器记录来源：无
- 机器写事件数：3；无法解析路径的写：0
- 排除的 `.agenticdoc/` 写事件：3
- 机器记录里未被声明的路径：无
- 声明中缺少机器记录的路径：docs/decision-points.md, packages/coding-agent/CHANGELOG.md, packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts, packages/coding-agent/src/extensions/agent-team-loop/shared/decide-policy.ts, packages/coding-agent/src/extensions/agent-team-loop/shared/decide-registry.generated.ts, packages/coding-agent/test/extensions/decide-default-off.test.ts, packages/coding-agent/test/extensions/dp-auto-minimal.test.ts, packages/coding-agent/test/suite/decision-context-agent-materials.test.ts, packages/coding-agent/test/suite/decision-tool.test.ts, packages/multi-workers/CHANGELOG.md, packages/multi-workers/decide_book_template.json, packages/multi-workers/decide_registry.json, packages/multi-workers/decision_model_context.py, packages/multi-workers/decision_points.py, packages/multi-workers/test_decision_auto_minimal.py
- 覆盖完整：否；仅 PM 结案声明；未列出的写入无法被发现，不能视为完整覆盖
