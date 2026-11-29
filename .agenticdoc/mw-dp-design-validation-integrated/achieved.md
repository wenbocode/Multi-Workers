# v0.5完整设计验证文档

## 系统行为变化

文档统一在v05原HTML路径，已合入最新dp-auto有界路径/可区分性材料及真实API返回、prepare工具顺序/模型与权限预算合同、八DP职责和开发接入/验收清单。第2页直接展示完整API原始返回，第9页当前auto页签也先显示响应再显示请求，避免长payload埋住返回。

当前八DP三部分使用七份原v05加一份新dp-auto；旧auto设计/低置信回包留历史页，原cases/dp-auto与原API捕获保持原字节。来源正文、捕获副本和来源清单集中在v05，CURRENT.md指向统一入口。本轮没有新调用API。

## 验收证据

作者自验，无独立复核。evidence/validation.json核八份当前完整body/响应、配对反解、usage、原件副本/历史hash及HTML正文一致性通过。13页、34页签的覆盖、锚点、深链接、连续阅读与窄屏检查通过；浏览器核API响应首屏确实可见，截图在evidence/。旧文档/HTML备份在evidence/before。

## 遗留

生产prepare工具/专用Worker/守卫、来源自动提取/压缩及精确desc token计量仍待实施，文档明确区分设计、合成API证据与生产能力。未执行真实权限/预算/取消、QG/签收业务动作。npm run check因其它任务9个证据快照嵌套Biome根配置失败，后续阶段未运行；日志在evidence/npm-check.log，未改动其它证据来规避。未提交。
