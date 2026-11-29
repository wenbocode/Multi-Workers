# mw-decide-qg-minimal-trigger · 修改面（写事件记录）

生成时间：2026-11-26T15:00:42.527386+00:00；工作区：`E:\gitlite\Multi-Workers`

记录来自宿主观察到的写事件与本 key 的结案声明，不是仓库对比；`.agenticdoc/` 全部排除。

| 文件 | 来源 | 工具 | 卡 | 结案时 sha256 |
| --- | --- | --- | --- | --- |
| `packages/coding-agent/CHANGELOG.md` | pm-declared | declared | — | `110bcd837c66` |
| `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts` | pm-declared | declared | — | `b8aad9eac033` |
| `packages/coding-agent/test/suite/decision-tool.test.ts` | pm-declared | declared | — | `5e49afaba164` |
| `packages/multi-workers/CHANGELOG.md` | pm-declared | declared | — | `5898d42b3756` |
| `packages/multi-workers/decision_drafts.py` | pm-declared | declared | — | `cba0e3b9239e` |
| `packages/multi-workers/decision_qg_minimal.py` | pm-declared | declared | — | `cc53575fe7bf` |
| `packages/multi-workers/mw.py` | pm-declared | declared | — | `59017e692ac4` |
| `packages/multi-workers/test_decision_qg_minimal.py` | pm-declared | declared | — | `39aa7f5e2c61` |

## coverage

- 机器记录来源：无
- 机器写事件数：2；无法解析路径的写：0
- 排除的 `.agenticdoc/` 写事件：2
- 机器记录里未被声明的路径：无
- 声明中缺少机器记录的路径：packages/coding-agent/CHANGELOG.md, packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts, packages/coding-agent/test/suite/decision-tool.test.ts, packages/multi-workers/CHANGELOG.md, packages/multi-workers/decision_drafts.py, packages/multi-workers/decision_qg_minimal.py, packages/multi-workers/mw.py, packages/multi-workers/test_decision_qg_minimal.py
- 覆盖完整：否；仅 PM 结案声明；未列出的写入无法被发现，不能视为完整覆盖
