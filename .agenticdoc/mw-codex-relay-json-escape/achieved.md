# 本地 Codex 工具参数转义修复

## 系统行为变化

CLI 的结构化输出约束覆盖工具参数的实际值。relay 只解析一次 JSON，递归还原对象与数组，拒绝重复键、非法成员和未知工具。pi 仍收到普通工具参数对象。

## 验收证据

- AC-001 和 AC-002 自验通过。Python relay 和管理器 33 项通过，记录见 evidence/codex-pm/self/1794908647743197600-v_pq76tr/result.json。pi ModelRuntime 经 HTTP、假 CLI、工具结果回传到最终回复的 Vitest 通过。
- 独立进程的真实 gpt-6.1-sol CLI 用合成输入返回预期工具、Windows 路径和正则表达式，参数逐字符比对通过。没有执行该工具。
- 在旧代理无在途调用时通过管理接口 drain，恢复后 PID 36020、登录正常。切换期原 PM 有两次 fetch failed，随后该会话于北京时间 17:45:45 成功发出 read 工具调用。无人工重派。

## 遗留

全仓 npm run check 在隔离副本的 Biome 阶段退出 1，已有 runtime-host-adapter.ts 和 dp-continuity-runtime-integration.test.ts 中合计一项错误、两项警告。后续检查未执行。完整输出见 evidence/npm-check.log。本次修改的 TypeScript 测试单文件 Biome 通过。现场原始失败 payload 未保留，故无法还原历史触发字符串。本次为实现者自验。
