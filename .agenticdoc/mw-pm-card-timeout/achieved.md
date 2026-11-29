# MW PM 拆分规则与任务卡超时传递

## 系统行为变化

PM 以独立验收结果与下游依赖拆 key，以首个可验证结果、验证操作和证据写任务卡。同一修改配套定点自验，独立执行或验收工作可单独派发。现有 dp-w-type 协议继续承担 worker 类型选择。

dispatch_worker、/worker 和 autopilot 均将有效原卡 timeout 带入最终 task.md 头部。autopilot 的原卡值优先于项目配置，worker 按头部预算执行，正文示例不参与解析。

实现者自验通过 41 项交互派发与分类器回归、17 项 autopilot 回归及 3 项既有 PM/worker 定向用例。完整 npm run check 在已提交基线加本轮源码与测试的隔离副本上通过。证据路径见 codex_doc.md。

## 遗留

共享工作区根检查被历史 key 的嵌套 Biome 配置阻断，当前所有在途源码合并检查另有既存 lint 报错，归相关 key 维护。本次交付为框架源码，三个业务项目均未修改，未部署或提交。
