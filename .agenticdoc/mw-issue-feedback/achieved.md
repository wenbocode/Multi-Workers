# Achieved: mw-issue-feedback

## 归档性质

2026-11-16，用户要求先停止当前 key、剩余工作以后另开 key，并进一步要求写归档、推进 DONE。本文件归档已实现行为与明确遗留，不将行政结案意图等同于产品验收通过。阶段只能由 `advance_phase.py` 门禁推进；本文件不修改 Phase，也不产生 QG PASS 或签收。

完整交接及历史证据索引：`stop-handoff-20261116.md`。本轮不继续开发、不派 worker、不创建后继 key、不构建安装、不重启服务、不提交代码。

归档后的实际推进结果：`advance_phase(done)` 返回 **GATE BLOCKED**，缺少 `evidence/quality-gate-report-*.md`；Phase 仍为 EXECUTE。本轮未写未执行的 QG 报告、未伪造 PASS、未通过空报告绕门禁。若用户明确接受全部未验收项作为 override，须如实记录 override 并按质检流程处理后再推进，不能把本次失败写成已 DONE。

## 系统行为变化

- 新增同机、跨 MW 项目的 pi `/mw issue` 工作流：用户确认脱敏后的现场卡，向开发仓权威文件提交，并在原项目使用同一 ID 查询状态、重试、补充信息和回复开发侧问题。
- 新增开发侧 inbox 读取与分诊、进展维护及问答时间线。项目只枚举自身反馈，开发修复状态与本地是否安装生效分开表示。
- 修正安全展示文本与可信项目身份混用：合法含方括号的项目不再因显示转义而被误拒；显示标签可相同，存储身份仍精确隔离。
- 补充开发 inbox 多种身份组合测试；Windows 不合法文件名场景通过真实 host/store 接缝验证，不冒充真实文件路径。
- 修正锁预检 lstat→realpath 间文件正常消失所致 ENOENT：缺失返回原原子 `wx` 获取路径，其余异常与安全检查保持。已保留确定性交错回归、修前真红和修后独立验证证据。
- 影响面为 issue 的文本/身份、权威存储、pi 命令及窗口接线、开发 inbox 和相关测试。上述为源码实现与定向验收，不表示整仓检查、安装版本或真实使用项目运行态已验证。

## 关键决策

- 首期仅 pi 窗口、同机跨项目、单一 TypeScript 存储；不采用 Python issue CLI、新后台服务或 GitHub 权威存储。
- 现场准确性、显式确认、敏感信息不自动收集、同 ID 幂等与项目隔离保持原要求；不以展示标签替代可信身份。
- 修锁仅接受已复现路径的最小补丁，不放松断言、不将历史未知并发失败归为 Windows 噪声，也不将确定性复现等同于早先丢失现场的根因。
- 独立 review 与作者自验分开；测试/静态检查/哈希一致/阶段审计均不冒充最终 QG 或安装签收。
- 用户授权的 `.mw/wci-check` 仓外迁移已执行，保留原归档；只核验文件数、总字节及两份配置哈希，不宣称逐文件全树一致。

## 触达面

- `packages/coding-agent/src/extensions/agent-team-loop/shared/issue-{text,model,root,store}.ts`
- `packages/coding-agent/src/extensions/agent-team-loop/pm/issue-command.ts`、`pm/ui-bridge.ts`（共享写面，未来仍需协调其他 key）
- `packages/coding-agent/test/extensions/issue-*.test.ts` 与 `test/suite/mw-issue-*.test.ts`
- `.agenticdoc/mw-issue-feedback/` 下的任务卡、原始 worker 产物、baseline、runs、review 及本归档；完整来源以 `stop-handoff-20261116.md` 为入口。

## 遗留

以下均交由用户未来另开 key 处理；本轮不自动建 key、不追加旧预算、不接受为已通过：

1. 精确根 `npm run check` 从未在本记录中通过；历史只读诊断涉及其他 key 的格式/import WIP，未来需重新核对字节、协调写者后执行，不能直接全仓格式化。
2. 最终全量 QG、逐项证据闭合及适用的决策签收未完成；只有受控定向验收和独立审查证据，不以本归档替代。
3. 构建、安装、加载产物身份与真实独立项目 pi TUI 闭环未验证；本地生效保持 `not-verified`。
4. 历史 11 月 13 日 12:31 并发失败根因仍 UNKNOWN；保留失败事实，不用后续绿色结果覆盖。
5. 独立 store review 留存的低优先级/信息项：非协作删除导致 seq>1 残链的可能性、替换竞态错误分类及消失读取目标语义。精确边界见 `evidence/review/store-post-fix-review-20261114.md`；不在结案时扩大修复。
6. 确定性回归最后一个事件尚无后续 store replay/SHA 重算，当前 `chainOk` 为结构性检查；更强 oracle 留后续 key 评估。
7. 仓外 `E:\gitlite\_mw-archive\wci-check-20261114` 的老 manifest 绝对路径已失效；保留归档，不自动删除或恢复进根扫描。

## 沉淀

- Pattern：本次归档未新增 pattern 文件。
- 记忆更新：本次不改共享 `_arch_snapshot.md` / `_pitfalls.md`；结案跨 key 摘要仅在 DONE 门禁成功时由框架写 `_project_log.md`，不得预写成功。
- 历史独立验证与三份冻结 SHA256 已收录 `stop-handoff-20261116.md`；本轮归档未重跑测试，哈希相同不延长测试有效范围。
