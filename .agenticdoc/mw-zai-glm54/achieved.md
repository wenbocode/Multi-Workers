# 交付记录

## 系统行为变化

`zai-coding-cn` 与 `zai` 两个直连 provider 现在都提供 `glm-5.4`（1,000,000 上下文 / 131,072 输出、text+image、reasoning、订阅制零单价）。
`glm-5.4` 打开 `supportsReasoningEffort`，`thinkingLevelMap` 只把 pi 的 low/high/max 映射到同名 effort，minimal/medium 为 null
（不会臆造等价档位）；`zaiToolStream` 保持开启，工具调用按增量流式返回。

pi 侧可用 `/model` 选 `Z.AI Coding CN / GLM-5.4`；MW 侧可用 `model: zai/glm-5.4`（task.md）、
`/mw model set <role> zai/glm-5.4`，或 `/worker pi --model zai/glm-5.4`。路由仍是直连 `open.bigmodel.cn`，不经过 mw 代理端口。

## 验收证据

| 标准 | 结果 | 证据 |
|---|---|---|
| AC-001 目录条目 | 通过：`zai-coding-cn` 与 `zai` 均有 glm-5.4，context 1000000 / max 131072 / image / cost 0 | `evidence/model-entry-20261124.json`、`evidence/codex-pm/self/*/command.log`（verify_glm54.py） |
| AC-002 compat 与 thinkingLevelMap | 通过：`thinkingFormat=zai`、`supportsReasoningEffort=true`、`zaiToolStream=true`，map 仅 low/high/max | 同上 |
| AC-003 pi 代码路径实跑 | 通过：`getBuiltinModel` + openai-completions 流式；chat 返回 thinking「17*23 = 391」+ 文本 391，reasoning tokens > 0；带 `read` 工具时流式返回 toolCall 且参数正确 | `evidence/pi-stream-20261124.log`、`evidence/probe_pi_stream.ts` |
| AC-004 MW 前缀解析 | 通过：`zai -> zai-coding-cn`，`model_value_compatible` 为真，`resolve_dispatch_model` 返回 `('zai/glm-5.4','task')`，角色默认返回 `('zai/glm-5.4','config:coding')` | `evidence/prefix-resolve-20261124.log` |
| AC-005 范围内 Biome | 通过：`biome check --error-on-warnings packages/ai` exit 0（272 files） | `evidence/codex-pm/self/*/command.log` |
| VC-001 仓根 `npm run check` | 未达成，非本次引入：`.tmp/qg-*` 残留快照导致嵌套 biome 配置报错；`tsgo` 58 处错误来自上游目录漂移，用提交版生成器复现结果完全相同 | `evidence/check-baseline-20261124.md`、`evidence/check-20261124.txt` |

## 遗留

1. **需要一次构建/安装才能在运行时生效**：当前全局 `pi`（`~/.local/share/multi-workers/bin/pi.cmd`）
   的模型目录仍是旧快照，`pi --list-models` 没有 `glm-5.4`；派发层的 `validateModelValue` 读同一份注册表，
   因此在重新构建前 `model: zai/glm-5.4` 会被拒绝（fail-closed，不会误发请求）。下一步是执行 `/mw build`
   （或走发布流程）后重开窗口；本次按要求未运行构建。
2. `mw serve`（PID 78056）仍是 2026-11-22 的旧代码，需要 `/mw restart` 才能加载今天的扩展改动。
3. 仓根 `npm run check` 的两处既有失败（`.tmp/qg-*` 残留、`packages/ai/test/*` 陈旧模型字面量）建议另开任务清理，
   不属于本 key 范围。
