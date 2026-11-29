# dp-auto可区分性规范与真实验证

## 系统行为变化

已交付v06 dp-auto规范、完整有界路径样例、通用prepare可区分性步骤及机器合同，逐字段标记发送/本地用途和来源。缺证/等价不新增假的业务候选，原角色、QG/sign前提、原累计预算和continuity边界保留。

旧例缺少优先级，留为needs-evidence反例。新增合成正例的目标、观察和来源范围明确声明为新设前提，不冒充UEPerformanceFlow/Bearing现状。单次真实jev调用选择retryA，confidence=1.0，概率retryA=1.0/diagnoseA=0.0；不是同事实对照或正确率证明。

## 验收证据

验收由本轮作者自验，无独立复核。21个反例及请求/回包/快照/hash/引用/字段追溯校验通过；9页动态HTML正文完整性与桌面/窄屏检查通过，首页/总览/修改页/长页底部已查看。证据见evidence/local-checks.json、delivery-checks.json和live/dp-auto/。完整回放见../mw-dp-runtime-reference/v06/replay.md及dp-auto可区分性_动态演示.html。

## 遗留

遗留：专用prepare Worker与生产工具守卫未实施；真实身份/权限/取消/当前执行预算检查未运行。目标模型精确desc token计量不可得，现仅估计预检。全仓npm run check因其它任务9个快照嵌套Biome根配置失败，未执行后续阶段，完整日志见evidence/npm-check.log；需由相关证据/扫描治理工作处理。未修改生产源码、未派工/执行恢复动作或写业务QG/签收，未提交。
