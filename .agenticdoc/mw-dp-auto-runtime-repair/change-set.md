# mw-dp-auto-runtime-repair · 修改面（写事件记录）

生成时间：2026-11-28T16:33:17.222608+00:00；工作区：`E:\gitlite\Multi-Workers`

记录来自宿主观察到的写事件与本 key 的结案声明，不是仓库对比；`.agenticdoc/` 全部排除。

| 文件 | 来源 | 工具 | 卡 | 结案时 sha256 |
| --- | --- | --- | --- | --- |
| `docs/decision-points.md` | pm-declared | declared | — | `2d61a97d1629` |
| `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts` | pm-declared | declared | — | `5817ce51c3b7` |
| `packages/coding-agent/src/extensions/agent-team-loop/shared/decide-policy.ts` | pm-declared | declared | — | `567314ceae49` |
| `packages/coding-agent/test/extensions/decide-default-off.test.ts` | pm-declared | declared | — | `6b6fee08722d` |
| `packages/coding-agent/test/extensions/dp-auto-minimal.test.ts` | pm-declared | declared | — | `52be76dc9610` |
| `packages/multi-workers/decision_drafts.py` | pm-declared | declared | — | `d582b217e4a5` |
| `packages/multi-workers/test_decision_drafts.py` | pm-declared | declared | — | `a7a81fd34ece` |

## coverage

- 机器记录来源：无
- 机器写事件数：0；无法解析路径的写：0
- 排除的 `.agenticdoc/` 写事件：0
- 机器记录里未被声明的路径：无
- 声明中缺少机器记录的路径：docs/decision-points.md, packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts, packages/coding-agent/src/extensions/agent-team-loop/shared/decide-policy.ts, packages/coding-agent/test/extensions/decide-default-off.test.ts, packages/coding-agent/test/extensions/dp-auto-minimal.test.ts, packages/multi-workers/decision_drafts.py, packages/multi-workers/test_decision_drafts.py
- 覆盖完整：否；仅 PM 结案声明；未列出的写入无法被发现，不能视为完整覆盖
