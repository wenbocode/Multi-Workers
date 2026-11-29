# mw-lean-followup · 交付记录

## 系统行为变化

- 只读交付识别（`shared/deliverable-evidence.ts`）统一采用 `fs.realpathSync.native` 与 `isSameOrUnder` 校验 `evidence/` 根目录、目标父目录与目标文件身份，修复 Windows 8.3 短路径与长路径混用导致的误拒，同时保持越界路径、目录自身及内外链接逃逸拦截。
- PM 文档门禁提示（`pm/ui-bridge.ts`）移除过时的 `+ evidence/research notes` 文案。
- 用量统计（`packages/multi-workers/usage.py`）在 `by delivery status` 分组中为缺少 `worker_run_id` 的记录保留真实终态标签（`<status> (no worker run id)`），既单列无 ID 样本又不掩盖失败率。
- 项目协作模板（`packages/multi-workers/templates/AGENTS.md`）补齐 `### Key 和任务卡规模` 小节，与根目录 `AGENTS.md` 对齐。
- AgenticTask 随包指引（`workflow-requirements`、`workflow-system-design`、`pm-mind`）移除与按需调研直接冲突的“强门禁 / 缺失即 exit 1 / 零调研不豁免”表述，并同步至 `references/`、`core/`、`claude/skills/`、`.tmp/agentic-task` 与本仓 `.claude/skills/`。

## 验收证据

- AC-001：`evidence/codex-pm/self/1795529372980329100-b0c5vfov/result.json`（默认 Windows `TEMP` 下 `agent-team-loop-checkpoint-wiring.test.ts` 与 `dispatch-recovery-terminal.test.ts` 全绿，含长短路径混用回归）。
- AC-002：`evidence/codex-pm/self/1795529408405917700-ca5a0l52/result.json`（`test_usage.py`、`test_init_agents_guide.py`、`test_launcher_run_ledger.py` 105 passed）。
- AC-003：`evidence/codex-pm/self/1795529446759789400-4u7y94q7/result.json`（三份指引及三套镜像逐字节一致，零冲突残留）。
- AC-004：`evidence/codex-pm/self/1795529467798597200-olhq6s4l/result.json`（根目录 `npm.cmd run check` 退出码 0）。

## 遗留

- Multi-Workers 与 AgenticTask 仓库的 `git commit` / `push`、用户级全局 MW/pi 冻结版重发（替换含 Windows 路径缺陷的 `mw-lean-2395dd1af7`），以及向 RenderPerformance 等外部项目同步 AgenticTask 技能和 `AGENTS.md` 规模节，按项目规则待用户明确授权后执行。
- RenderPerformance 竖切试点与批 3 结构瘦身仍按 `docs/mw-lean-design-plan-20261124.md` 后续单独推进。
