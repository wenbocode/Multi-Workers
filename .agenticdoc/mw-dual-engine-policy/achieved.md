# 实际交付（VERIFY，未结案）

dual 的 Game 保持开发写入面；Engine 缺省只读，仅显式 engine_writable: true 授权，仍受任务卡限制。TS 与 Python 派发、PM 与 Worker 的系统规则一致，要求在 Game 包装并引用原引擎实现，禁止复制后修改。常见显式复制、直接文件写入和静态可识别 shell/detached 写入被拦截。Windows junction、8.3 短路径和长路径使用同一身份；read deny 与 write scope 的相对基准一并规范化。

AC-001～003/005 的最新实现者自验：evidence/codex-pm/self/1794920903203452200-sfaj72pg/result.json（TypeScript 177 项、Python 162 项通过）。无独立复核。完整 npm run check 被其他 key 的已有快照 biome.json 根配置冲突阻断，因此 AC-004 未完成，key 保留 VERIFY。

实现与规则说明：packages/multi-workers/docs/dual-engine-policy.md。按用户追加授权已构建安装当前共享工作树的 bundle 与 coding-agent dist，并将 UEPerformanceFlow target.yml 显式设为 engine_writable: false。其余项目配置、Game/Engine 和存量副本未改；未提交。

安装产物自验见 evidence/codex-pm/self/1794921222592202900-gv4bz81j/result.json 与 evidence/deployment/installed-runtime-smoke.json：全局 bundle 与内置 dist 均实际激活 PM 注册，用 mock 工具事件验证 false→true→false；没有模型调用或实际引擎写入。10 个相关 dist 模块源码映射相符，仓库与全局 bundle 哈希一致。配置与安装前备份位于 evidence/deployment。

当前 UEPerformanceFlow 仍有 Worker s2-v106-plugin-csv-session 在途，未为安装而中断它或重启服务；旧 pi 窗口需在任务结束后执行 /mw restart、/reload，computer-use 技能禁止自动操作终端且该窗口无 RPC 入口。后续由本 key 的 Codex PM 解决完整检查环境与旧测试夹具；ueperf-platform 的 PM 负责存量副本审计/迁移与真实目标编译。任意程序的间接复制和源码语义不能靠命令扫描绝对证明；必须结合 OS 隔离与代码审查。
