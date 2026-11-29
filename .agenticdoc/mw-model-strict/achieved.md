# mw-model-strict · 交付记录

## 系统行为变化

- `/mw model strict on|off` 和 Python CLI 将开关保存在项目的 `.mw/dispatch.yml`。`model show` 显示状态，默认关闭。
- 开启后，兼容当前 CLI 的角色模型在 PM 派发校验和 launcher 启动时优先。关闭时恢复普通优先级。
- 配置写入保留角色、备用链和 thinking 等其他 YAML 值。图片自动路由和故障备用链继续按原规则解析。

## 验收

- AC-001 至 AC-003 由 Codex 自验。模型配置、launcher 和备用链通过 160 项 Python 测试，证据见 [结果](evidence/codex-pm/self/1795315762668504600-3v1ah_d9/result.json)。
- 18 项定向 TypeScript 测试通过，覆盖窗口命令、两个派发入口和图片路由计划，见 [结果](evidence/codex-pm/self/1795315827606766200-j912jus0/result.json)。改动文件通过 Biome，`tsgo --noEmit` 通过。
- 无独立执行者复核。

## 遗留

- 整仓 `npm run check` 在工作区已有的嵌套 Biome 配置处退出。扩大运行两份 TypeScript 测试时，已有工作区夹具和快照断言报错。
- 本次交付为源码改动。现有安装的扩展和 launcher 仍需在发布或安装时更新。
