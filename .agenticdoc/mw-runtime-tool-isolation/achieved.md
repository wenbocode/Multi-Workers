# 交付：MW runtime 日期与工具隔离修复

## 系统行为变化

- 日期：runtime-budget 接受卡片入口已接受的 UTC 秒或三位毫秒格式；校验真实日期，保留原始时刻、deadline、预算计数和漂移检查，不修改已签发数据。
- 绑定：提交期间仅使用临时 source 完成 store 验证，finally 清理；只有真实成功的新 selection 才更新活动 local_ref/source/授权单元。失败、抛错及重复提交保留原成功绑定；多 source 按授权单元精确查找。
- 工具：read/ls/find/grep 不受本 runtime 的预算故障连带拦截，其他扩展读面守卫仍生效。失败 selection 不允许 write/edit/bash；活动选择下的停止、过期、预算、写面检查保持拒绝，未支持的 edit 不作为受控 write 放行。
- 触达：runtime-budget.ts、runtime-host-adapter.ts、新 runtime-tool-isolation.test.ts 和 coding-agent CHANGELOG 的新增条目。保留同工作区所有其他会话改动。

## 验收证据（实现者自验）

- AC-001..004：`evidence/codex-pm/self/1794973044906944000-px5hnab_/result.json`，最终检查接口 passed，绑定主记录合同及源码指纹。
- `evidence/verification-summary.json`、`evidence/final-tests.json`：新增回归 16/16，通过相关测试 401/404，无新增失败。
- `evidence/baseline-tests.json`：在隔离源码副本撤去本次修复，对照复现相同 3 项旧失败；两项旧 PM adapter 夹具断言，一项旧 finite-card 重复写入计数断言。仅运行构造的隔离 fixture，无旧业务调用或历史输入重放。
- `evidence/final-lint.log`：本次三个 TS 文件 lint/format 通过；`evidence/final-types.log`：全仓 tsgo 通过。
- `evidence/final-npm-check.log`：根 npm run check 实际执行，因历史证据/worker 快照里的 9 个嵌套 Biome root 配置退出，未进入格式化及后续检查。完整输出已保存。
- 另在源码快照运行检查链：固定依赖、相对 TS imports、shrinkwrap、install-lock、全仓类型、browser smoke 均通过；快照完整 npm run check 还暴露已有 integration 测试的 unused parameter 和 assignment-in-expression lint，不修改其原文件。根工作区分项检查链亦执行通过。

未进行独立执行者复核；未运行 full vitest、npm test 或 npm run build。

## 遗留

源代码修复及验证已交付；运行中的 MW bundle 未构建、安装或重载，因此不声称原窗口已恢复。旧 grant/deadline、卡片、原会话和账本未修改，未签收原业务、未推进其 key、未提交代码。部署与既有 3 项测试/仓库 lint、嵌套配置治理分别后续安排，不计为本次修复通过。
