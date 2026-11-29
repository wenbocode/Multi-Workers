# Achieved: mw-context-limit

## 系统行为变化

MW 扩展为 pi PM 与 worker 增加独立上下文预算配置，支持全局、控制项目及精确任务类型逐字段覆盖、查询、设置和清除。初始全局512000 tokens，coding/research各256000、review512000；类型项删除后真实继承，不会重新补回初始值。

每个实际模型请求前按模型能力、配置、输出预留和估算余量验预算。完整工具批次后可在同一Agent任务内自动摘要，以分支checkpoint投影发送历史，保留原始会话与工具副作用。失败/无进展/超预算有界停止；原生摘要诊断展平与取消仍能正确到达worker终态，不误走模型备用链。

MW stats纳入托管摘要的真实用量，按attempt去重并保持原始时间归属；排队未发请求不计调用，已发未知用量保留unknown。原生摘要保留各自原生记录。

## 关键决策与触达面

源码实现限制在agent-team-loop扩展、MW usage内核、专属测试及文档；未修改pi核心源码、依赖或锁文件。后续用户明确授权构建安装，已更新生成dist和全局扩展；未改真实HOME中的凭证/策略配置。统一provider协调上下文与并发，实际取槽和认证解析后再验当前策略。公开认证接口存在显式值等于注入值的歧义时，用AUTH_CHANGED明确停止，避免混用认证。

源码操作手册：packages/multi-workers/docs/context.md。用户后续授权后于2026-11-09 16:17完成扩展构建/全局安装及pi dist重建；源哈希零漂移、550份sourcemap匹配，等待用户重启现有pi窗口。

## 验证与交接

PM最终8文件155项定向测试通过；另一执行者独立复跑133项功能TS断言、117项Python测试通过，两个条件生产夹具已在TS实际触发。实际Agent、ModelRuntime、SessionManager、native AgentSession、worker settle及本地假HTTP路径均有验证。独立复核发现的四项问题已修复，无open功能缺陷。详细质检与根检查限制见evidence/quality-gate-report-20261109.md。

## 遗留

- 仓库完整npm run check仍因三个既有mwoc测试文件的3条warning、2条info退出1；前后基线及源SHA一致，未改写这些文件。其余六个根检查通过。后续提交/合入前，由对应仓库维护任务消除这些既有告警；本key结案不豁免全仓门禁。
- 用户已另行授权并完成构建安装；现有pi窗口由用户重启后生效。未提交或重启任何服务，安装证据见evidence/build-install/output.md。
- 本地Codex是外层估算预算，无法控制CLI内部精确解码上限；未加载扩展的原生CLI、原始历史内存增长均不在此交付。真实模型摘要忠实度和节省比例待运行维护阶段用实际stats测量，不以fake结果冒充。

## 沉淀

- 原生summary的signal身份及typed终态桥、排队后预算重验、真实传输started计量已有定向回归。
- 未新增项目级pattern；用户Y确认后增量更新_arch_snapshot.md，纳入本key模块/六项资产及验证边界，并同步后续已安装/待窗口重启状态；未提交。
