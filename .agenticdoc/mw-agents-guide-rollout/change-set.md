# mw-agents-guide-rollout · 修改面（写事件记录）

生成时间：2026-11-25T06:33:54.548882+00:00；工作区：`E:\gitlite\Multi-Workers`

记录来自宿主观察到的写事件与本 key 的结案声明，不是仓库对比；`.agenticdoc/` 全部排除。

| 文件 | 来源 | 工具 | 卡 | 结案时 sha256 |
| --- | --- | --- | --- | --- |
| `[Unreleased] / Fixed` | pm-declared | declared | — | `（文件不存在）` |
| `packages/multi-workers/CHANGELOG.md` | pm-declared | declared | — | `b7b7aa158b61` |
| `packages/multi-workers/mw.py` | pm-declared | declared | — | `4db5d99e0557` |
| `packages/multi-workers/test/fixtures/AGENTS_guide_v3_legacy.md` | pm-declared | declared | — | `0150ac2a40a0` |
| `packages/multi-workers/test_active_projection.py` | pm-declared | declared | — | `acd6d71e53c6` |
| `packages/multi-workers/test_init_agents_guide.py` | pm-declared | declared | — | `9e903dd1087d` |
| `packages/multi-workers/test_window_claim_final_acceptance.py` | pm-declared | declared | — | `b3b4d94d1d0d` |

## coverage

- 机器记录来源：无
- 机器写事件数：1；无法解析路径的写：0
- 排除的 `.agenticdoc/` 写事件：2
- 机器记录里未被声明的路径：无
- 声明中缺少机器记录的路径：[Unreleased] / Fixed, packages/multi-workers/CHANGELOG.md, packages/multi-workers/mw.py, packages/multi-workers/test/fixtures/AGENTS_guide_v3_legacy.md, packages/multi-workers/test_active_projection.py, packages/multi-workers/test_init_agents_guide.py, packages/multi-workers/test_window_claim_final_acceptance.py
- 覆盖完整：否；仅 PM 结案声明；未列出的写入无法被发现，不能视为完整覆盖
