# 重规划依赖解析修复

## 系统行为变化

合法应用的纯证据 direct-exec 作为原前置卡的完成依据，按 split/narrow 链传递给后卡。派发门禁检查决策依据、执行及结算回执、原始运行快照、义务覆盖和 PASS 证据版本，并继续要求前置依赖满足。原 Worker 终态保存在已有队列与运行记录中。

## 验收

- AC-001 和 AC-002 由 Codex PM 自验，定点回归 52 项通过。证据见 [result.json](evidence/codex-pm/self/1795142745518130700-u8brc878/result.json) 和 [command.log](evidence/codex-pm/self/1795142745518130700-u8brc878/command.log)。
- 使用当前框架源码和 Bearing 实际任务卡、运行记录及决策台账只读调用 admission，禁止 capture 写入，原 I-T020 后卡返回 None。此结果仅覆盖依赖准入。

## 遗留

原 Bearing PM 持有 work-memory，在线派发仍由该窗口执行。全仓 npm run check 被 mw-pm-dp-continuity 证据快照中的嵌套 Biome 根配置阻断，归该证据维护范围。
