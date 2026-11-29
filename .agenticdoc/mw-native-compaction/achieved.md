# Achieved: mw-native-compaction

## 系统行为变化
MW自动压缩改为请求pi原生compact。MW保留预算、开关和触发比例，pi负责生成参数、近期历史、重试、持久化及活动上下文恢复。原MW六字段JSON摘要和自定义checkpoint不再进入新业务路径。

PM和worker在完整工具批次后的安全边界压缩，并在原任务生命周期续行。print/RPC等待压缩和后续业务；已有phase子续行纳入父调用等待，任一子失败也须等待其他已启动子终态。离线真实生产链验证两轮压缩、四项工具副作用各一次、worker不提前推进阶段或结案。

## 关键决策
用户明确批准本key最小pi核心接口例外，新增通用requestCompaction，复用原生执行体；未修改Agent内核。公开compact回调加分离续行的方案经真实print反例证伪，故未采用。原生尾部大toolResult切点保留所属assistant和完整工具批次，不改变生成提示词或参数。旧MW生成参数明确标注由pi接管，设置时明确拒绝，避免静默无效。

## 触达面
coding-agent的AgentSession、原生cutpoint、扩展类型/绑定和TUI上下文；MW shared/context-controller、context-extension、provider-policies、context-policy、context-budget；对应核心、预算、worker、集成、print/RPC生命周期测试；docs/context.md与coding-agent CHANGELOG。

## 遗留
- 初次源码交付后用户已授权构建安装：2026-11-10 20:12同步更新pi dist与全局MW bundle，554map匹配src，实际全局CLI新进程加载核心接口与唯一MW扩展通过。后续获准拆分提交：前置06ff4a157，原生compact c7ff68440；未push。已有窗口需退出重启，未强制终止用户任务。部署事实见evidence/build-install/report.md；提交事实见../mw-native-compaction-commit/report.md。
- 原生失败/重试尝试用量尚非完整stats账本；已知失败用量仅保留安全诊断，成功原生用量单计，历史MW用量继续读取。此原生计量边界明确接受为本次范围限制；完整attempt账本需独立需求。
- 完整根check仍有改前已存在的其他MWOC测试3warnings/2infos，未修改其他任务文件；所有后续检查单独通过，详见质量报告。既有诊断由原任务维护。
- 无真实付费provider验证；采用真实session/print/RPC/worker与离线faux及本地HTTP链路。

## 沉淀
Pattern：原始反例及修复证据保存在本key evidence，未另建pattern。
记忆更新：由官方DONE脚本追加项目时间线；用户确认后于2026-11-10 20:07增量更新_arch_snapshot.md，刷新原生压缩职责、安全边界/子续行资产及未部署和计量边界，保留其他模块记录。
