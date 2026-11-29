# MW PM 计划裁剪和闭环检查

## 系统行为变化

- 交互式 MW PM 在授权范围内先执行最小验证，通过后直接推进，再按原 AC 和 VC 完成验收。
- MW 的 `PLAN → TASKS` 推进在阶段写入前检查计划裁剪记录、保留任务、全部 AC、必要功能路径、VC 及已有能力证据。检查失败时保留 `PLAN`，并给出缺口。
- Autopilot 对同一缺口走现有 L2 修复，通过后按保留任务拆卡。`TASKS` 审计发现未保留的卡时会阻止进入 `EXECUTE`。

## 验收证据

AC-001 至 AC-003 均由 Codex 自验。21 项 Python 定点测试与 8 项扩展测试通过，包含真实阶段脚本的正反向测试。详细命令和日志见 [验收记录](evidence/codex-pm/self/1795059336422856500-7srivx9f/result.json)。本地 stub worker 的真实 autopilot 全链路也通过，见 [命令日志](evidence/codex-pm/self/1795059199370341800-lo_ul4ft/command.log)。

## 遗留

根目录 `npm run check` 受其他任务快照的嵌套 Biome 配置阻断。修改文件的定点 Biome 格式和 lint 检查通过，独立 TypeScript 类型检查通过。较广 conductor 测试的 40 个失败在隔离对照中复现。交付为源码改动，运行中 MW 实例未重载。
