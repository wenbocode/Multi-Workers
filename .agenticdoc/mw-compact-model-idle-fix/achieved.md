# 交付与遗留

源码修复完成：任务运行中允许设置和清除 compact 模型；session_before_compact 按 AbortSignal 固定本次选择，进行中的压缩及重试保持原模型，后续压缩应用新选择。作用域、worker 只读、认证失败保留旧配置、普通任务模型均保持原语义。使用文档已同步。

## 实现者自验

- AC-001、AC-002：`evidence/codex-pm/self/1794924708394860500-ti4tj3mt/result.json`，真实命令入口与 faux 模型测试 13/13 通过。新增三个回归在旧实现上失败、修复后通过。
- 改动文件 Biome 检查通过；根 TypeScript `tsgo --noEmit` 通过。
- 单独运行 `check:pinned-deps`、`check:ts-imports`、`check:shrinkwrap`、`check:install-lock:coding-agent`、`check:browser-smoke` 均 exit=0。
- 无独立执行者复核，无真实模型 API 调用。

## 未完成验收

AC-003 的原始 `npm run check` 未通过。证据：`evidence/codex-pm/self/1794924633400161000-2xrhq6rx/result.json` 和同目录完整 `command.log`。Biome 扫描其他 key `mw-pm-dp-continuity` 的九处证据快照时发现嵌套 root biome.json，在格式和类型检查前退出。未改动这些既有快照，也未宣称完整门禁通过。

保留 VERIFY，释放认领；后续由快照所属任务处理扫描边界后，重新执行 AC-003，检查源码证据有效性并 done。本次没有在途 worker。

未提交、未构建安装。用户需按现有流程更新安装扩展 bundle 并重载窗口，运行中的旧 bundle 不会自动获得源码修复。
