# mw-replan-amend-provenance 交付记录

## 系统行为变化

- L1 只发布一张后继卡，沿用父卡的前置依赖。预览和应用按派发的完成判据展示就绪或等待，实际派发重新验证。
- L1 预览、应用和派发核对父运行、派发卡片哈希和父卡现有内容。存在范围审批时也核对父卡审批。父运行已变为 done 或原审批缺失时拒绝派发。
- 第二次失败仍进入 L2。原依赖增加、遗漏或前置完成证据失效，均有回归覆盖。

## 验收与复核

- 当前源码快照上 Python 114 项通过、1 项跳过。跳过项需要宿主符号链接权限。npm run check 通过，TypeScript replan-context 7 项通过。
- 独立复核要求补查原范围审批丢失和父运行已完成的场景，并复核了最终审批快照与原 preview 返回格式。
- 未构建、未提交或部署。暂存区原始清单哈希仍为 `b2e3e02ce0eb4aa69d345e7b325e869ac792cf42`。

## 遗留

- 旧的无范围审批 L1 记录若缺少原审批状态证明，派发时保守拒绝。

## 修改面

- `packages/multi-workers/replan_tasks.py`
- `packages/multi-workers/test_replan_tasks.py`
- `packages/multi-workers/docs/task-replanning.md`
