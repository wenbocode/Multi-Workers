# mw-dp-qg-failure-notice · 修改面（写事件记录）

生成时间：2026-11-28T16:49:37.022118+00:00；工作区：`E:\gitlite\Multi-Workers`

记录来自宿主观察到的写事件与本 key 的结案声明，不是仓库对比；`.agenticdoc/` 全部排除。

| 文件 | 来源 | 工具 | 卡 | 结案时 sha256 |
| --- | --- | --- | --- | --- |
| `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts` | pm-declared | declared | — | `680967da12a3` |
| `packages/coding-agent/test/suite/decision-tool.test.ts` | pm-declared | declared | — | `9b22b0d21220` |

## coverage

- 机器记录来源：无
- 机器写事件数：0；无法解析路径的写：0
- 排除的 `.agenticdoc/` 写事件：0
- 机器记录里未被声明的路径：无
- 声明中缺少机器记录的路径：packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts, packages/coding-agent/test/suite/decision-tool.test.ts
- 覆盖完整：否；仅 PM 结案声明；未列出的写入无法被发现，不能视为完整覆盖
