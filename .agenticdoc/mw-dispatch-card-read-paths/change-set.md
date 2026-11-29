# mw-dispatch-card-read-paths · 修改面（写事件记录）

生成时间：2026-11-27T13:20:48.633707+00:00；工作区：`E:\gitlite\Multi-Workers`

记录来自宿主观察到的写事件与本 key 的结案声明，不是仓库对比；`.agenticdoc/` 全部排除。

| 文件 | 来源 | 工具 | 卡 | 结案时 sha256 |
| --- | --- | --- | --- | --- |
| `packages/coding-agent/CHANGELOG.md` | pm-declared | declared | — | `7aee0dba37c4` |
| `packages/coding-agent/src/extensions/agent-team-loop/pm/ui-bridge.ts` | pm-declared | declared | — | `275d8f144a12` |
| `packages/coding-agent/src/extensions/agent-team-loop/shared/dispatch-card.ts` | pm-declared | declared | — | `27636302ae11` |
| `packages/coding-agent/test/extensions/dispatch-card-read-paths.test.ts` | pm-declared | declared | — | `8b0045862b81` |

## coverage

- 机器记录来源：无
- 机器写事件数：2；无法解析路径的写：0
- 排除的 `.agenticdoc/` 写事件：2
- 机器记录里未被声明的路径：无
- 声明中缺少机器记录的路径：packages/coding-agent/CHANGELOG.md, packages/coding-agent/src/extensions/agent-team-loop/pm/ui-bridge.ts, packages/coding-agent/src/extensions/agent-team-loop/shared/dispatch-card.ts, packages/coding-agent/test/extensions/dispatch-card-read-paths.test.ts
- 覆盖完整：否；仅 PM 结案声明；未列出的写入无法被发现，不能视为完整覆盖
