# Replan 上下文与触发收紧

## 系统行为变化

key 级 inspect 默认只输出最多 20 条复盘事项与各清单数量，不附全部卡名、worker 和已应用计划；按需 section/offset/limit 分页，limit 上限 50。指定 task 保留该任务材料、验收项和稳定 issue/snapshot，live_workers 仅在公开 inspect 输出中分页；内部 preview/派发仍检查全部在途任务。

PM 常驻规则明确正常接续和成功终态沿用当前计划，不再例行 inspect。成功回读只提示验收、推进和确认已读；异常回读带具体 key/task，仅在需要改变计划、重派被门禁拒绝或用户要求时引导 inspect，并复用证据未变的已有检查。原 DP、重派门禁与生命周期语义不变。

AC-001 至 AC-004 的实现者自验证据：evidence/codex-pm/self/1795005210679524800-0ldfwp2a/result.json 和 command.log。29 项 Python、38 项 TS 定点回归、3 项已有终态/并行提示用例、本次 3 个 TS 文件 lint 和全仓类型检查通过。含未展示的第 60 个在途 worker 写面冲突检出用例。无独立执行者复核。

根 npm run check 已执行，但被历史证据目录的 9 个嵌套 Biome 根配置阻断，不能声称根检查通过。单独源码目录检查的其它会话文件另有 9 error / 1 warning，未改原件；本次文件检查通过。依赖固定版本、相对 import、shrinkwrap、install-lock 和 browser-smoke 分项命令均通过。

## 遗留

运行扩展未构建/安装/重载，部署需另行执行；共享检查的历史目录与其它会话 lint 归对应维护任务治理。本次未提交，无未完成 Worker。
