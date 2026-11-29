# mw-dp-auto-runtime-repair 交付记录

## 系统行为变化

- 子进程或服务超时及 `transport-unknown` 进入原请求对账。同一事项的重放不再发送，持久化恢复沿用原决策 ID 与准备快照。
- 删除配置表、启用行或启用字段会使旧成功结果失效。退出后续调用不会发起新请求。
- 草稿保留最小入口模式。续填会重新生成候选依据，随后保留正常三字段结论、服务降级和回执提示。
- 新授权、新预算和目标变更可交 dp-auto 选择处理方案，确认通过对应入口。服务预算耗尽和用户停止仍会挡住调用。

## 验收与复核

- npm run check 通过，4 个 Vitest 文件共 68 项通过，无回环依赖的 Python 定向测试 152 项通过。命令和结果见 codex_doc.md。
- 独立复核发现实际 HTTP 超时分支和持久化重放的观察漂移。最终实现与复核均覆盖，补有真实草稿 CLI 和离线后端回归。
- 暂存区变更清单 SHA-1 为 `4445310b118d18769fc592d3d683e08470e5c467`，与开始时一致。未构建、提交、安装或切换运行版本。

## 遗留

- replan `1ca78b920` 两处 P1。依赖兄弟任务的失败卡不能用 L1 amend 修复，真实 CLI 已复现。L1 校验以当前磁盘父卡为基线，尚缺与原派发及审批哈希的绑定。
- dp-QG `a109f9cc3` 未发现新引入的 pass 绑定绕过。发送后失败的 ballot_notice 仅出现在原始反馈，未提升为结构化字段。
- 回执和中文捕获 `893d7d200` 的已提交 schema 拒绝字符串 check_only，工作树已有归一化改动。普通中文捕获和离线 UI 用例通过，异常字节的显示仍与标准 UTF-8 解码存在差异。旧 UI 的回环 HTTP 用例受 Windows 沙箱拦截。

## 修改面

- `docs/decision-points.md`
- `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts`
- `packages/coding-agent/src/extensions/agent-team-loop/shared/decide-policy.ts`
- `packages/coding-agent/test/extensions/decide-default-off.test.ts`
- `packages/coding-agent/test/extensions/dp-auto-minimal.test.ts`
- `packages/multi-workers/decision_drafts.py`
- `packages/multi-workers/test_decision_drafts.py`
