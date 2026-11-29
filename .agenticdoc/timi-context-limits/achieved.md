# timi-context-limits 实际交付（待全仓验收）

- 按用户最新指示将 timi 27 个模型的临时上下文默认值从 200000 改为 512000 tokens，并注明尚无逐模型已核实规格。
- 更新生成器、回归测试、Unreleased 变更记录；重新生成源码数据，同步本机 dist 模型数据及 manifest。其它 provider 数据、timi 协议和输出上限不变。
- 自验通过：2 项回归测试、pi-ai 包级 TypeScript 检查、测试文件 Biome、模型数据校验、源码/运行时目录一致性。证据：evidence/codex-pm/self/1795001820933603500-8q5o6tqw/。
- 遗留：npm run check 被其它任务快照中的嵌套 biome.json 阻断；单独全仓 TypeScript 检查也存在 coding-agent 既有未完成改动错误。证据：evidence/codex-pm/self/1795001753930304400-zjzoxax7/。保留 VERIFY，待对应任务修复后复验 AC-003。
- 无独立复核，无在途 Worker，未提交；已有 pi 会话需重新启动后读取新值。
