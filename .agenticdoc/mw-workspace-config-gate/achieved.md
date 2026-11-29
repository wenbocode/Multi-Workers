# Achieved: mw-workspace-config-gate

## 系统行为变化
PM与conductor派发现在必须有显式工作区配置，缺文件或空配置不能把原定dual/partition的项目默认为single并入队。single项目也须明确选择模式；普通只读查询仍能显示single/default，有效目标环境变量可建立dual/partition。拒绝包含控制根、配置路径、模式/来源与修复指导；Python无timeline调用也可读detail。
配置快照供profile与写面共同消费，锁等待或vision异步验证期间配置丢失/改变也会拒绝。初始化只提示三模式配置方法，不自动创建single。文档、clear/off提示和既有测试前提同步。

## 关键决策
缺省查询值不等于派发授权；不从散文猜模式，不引入另一份可能同漏的模式marker。有效文件和完整目标env仍是事实源。新增62个门禁回归两语言各31独立通过；真实入口、无副作用、正例与查询默认均覆盖。

## 触达面
coding-agent的shared/target-config.ts、shared/workspace-write-face.ts和pm/task-dispatcher.ts；multi-workers的workspace_dispatch.py、autopilot/dispatch.py及mw.py指导文字。相关测试、两个包changelog、README和Codex PM文档。

## 遗留
- 仅交付源码与文档，本次无构建安装或重启；bundle/serve加载由后续部署动作处理，不声称已上线。
- 原工作区full check被其它key的.mw/wci-check两份嵌套Biome配置阻断；隔离源码完整check已通过，不删除或修改其它key产物。
- 历史TS语料/注册表/锚点4条及旧Python决策注册表10条基线失败交回原任务；Python已用HEAD对照复现。junction沙箱限制已由PM安全升权复跑13项TS/2项Python通过消除；可选跨盘夹具未配置，保持明确skip。

## 沉淀
用户在结案后确认增量更新架构快照，已将显式工作区配置门禁、配置快照复验、诊断、可复用回归及未部署边界写入`_arch_snapshot.md`的1.11及相关模块/资产条目，保留其它key内容。goal.md未改。Pattern候选：缺省展示值不能授予执行资格；未新增正式pattern文件。证据见本key的质量报告与独立复核。
