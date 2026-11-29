# toa/hy4-flash 实际交付

已在 MW 的 TOA provider 注册 hy4-flash：文本/图片输入、1048576 token 上下文、65536 token 最大输出，思考参数 high/no_think，沿用 TokenLink 路由、请求追踪、缓存及凭证隔离。

变更涉及 toa-provider.ts、provider 定向测试、Python dispatch 定向测试、TOA 使用文档、MW Unreleased changelog。

验证均为实现者自验，无独立复核：provider 3 项通过，dispatch 84 项通过，tsgo --noEmit 通过，改动 TS 文件 Biome 检查通过。命令及结果由 codex_doc.md 引用 evidence/codex-pm/self 下的证据。

完整 npm run check 因其他 key 的证据快照存在嵌套根 biome.json 而失败；AC-003 未完全完成，保留 VERIFY，不结案。快照所属任务修复扫描问题后继续验证。未构建安装、未修改运行中服务、未改变默认模型、未提交。构建安装后可通过 /model toa/hy4-flash 和 /mw model set coding toa/hy4-flash 使用。
