# Achieved: mw-window-claim-isolation

## 系统行为变化

- 当前窗口认领新 key 时，仅将自身持有的其他 active key 降为 idle；不再全局降级别的窗口。TS 与 Python 在共享锁内重新检查冲突，拒绝未授权抢占及损坏/歧义输入，保留真实人工 force 边界。
- `_index.parallel` 是身份和 active 状态唯一权威。owner/watch、ask/receipt 只使用合法唯一 active 行与真实窗口身份；Markdown 展示值不会授予权限，不以第一项/最新项猜 owner。
- `_index.md` 完整投影全部 active key，零 active 为 `[]`。统一 TS/Python/conductor/init 与可达工作流及脚本镜像；保留无关窗口字节与用户自有内容，非法结构写前拒绝，跨文件部分失败明确报告。
- 影响面：多 pi 窗口切换、PM/worker owner 解析、离线决策身份链、项目初始化、conductor 状态写入与 AgenticTask 工作流入口。未修改 pi 核心、未新增身份字段。

## 关键决策

- 身份权威与 Markdown 投影分离；拒绝旧 scalar 授权或集合取首猜身份。
- junction 别名按物理文件核算；七个逻辑脚本路径实际对应四个物理文件，不改历史快照冒充运行镜像。
- 分开报告实现者执行、另一执行者静态审查、独立执行及 PM 补证；端点 hash 相同不代表连续冻结，不合并不同版本为全树通过。
- 原门禁 FIX 和 worker 失败历史不可抹去；当前事实补充不补造遗失 ledger/preimage，也不追溯批准违规。最终外部质量判定和原生签收分别完成。

## 触达面

- `packages/coding-agent/src/extensions/agent-team-loop/shared/index-store.ts`，`pm/ui-bridge.ts` 的 owner/new 认领路径，以及对应窗口隔离/决策身份回归。
- AgenticTask canonical `update_index.py`、实际可达镜像及工作流 Markdown。
- `packages/multi-workers/autopilot/{index_parallel,active_projection}.py`、`mw.py` 的 init 路径，以及跨语言锁竞争、字节保全、坏表/混合换行回归。
- 详细验证与作用域见 `evidence/quality-gate-report-20261112-followup-pass.md`、`evidence/verification/current-integration/06-pm-readback.md`；正式签收由 CLI 写入 `evidence/review/sign-final.md`，不是 PM 手工签名。

## 遗留

- **运行部署：另行授权后执行。** 源码交付完成不等于当前 bundle/dist/常驻 Python 已更新。按 `packages/multi-workers/README.md:458–466`，需要 `python packages/multi-workers/mw.py build --install`，然后更新相关 pi 窗口（重开；仅扩展热重载可用 `/reload`）并 `/mw restart` 加载 Python 修改。该命令默认也重建 coding-agent dist；本次未执行构建、安装或重启。多窗口脏树应先核对构建输入，不自行添加 `--allow-dirty` 纳入他窗未审改动；无需为这次修复重新安装 npm 依赖。
- **历史审计限制：保留，不可恢复部分不伪造。** 原违规重试/PM 延迟停报、stale worker 报告、遗失 ledger/preimage/被覆盖日志、failed/lost/needs-clarification 原状态均留档。当前门禁与签收已在披露后接受限定源码交付，不表示历史流程合规或已实现新的违规阻止机制。
- **验证范围：按已签收边界保留，不扩需求。** 独立完整检查只适用于保护副本的记录输入；当前定向回归为三 TS 文件33P与 Python1P/四 init 场景。未宣称全 live 树/全套绿、真实 force UI、全部 shell 层级或部署验证。旧扩展三项历史基线失败及该测试后来变更后的未知结果仍保留。
- **采集/调用教训：本 key 文档沉淀，未授权产品整改不在本 key 新增。** T26 wrapper 首行 sentinel 假阴性及未生成可选 event 文件保留原记录；签收后错误附带 `task_after` 的问题记录于 `evidence/sign-receipt-input-incomplete.md`，不重签/重试，不把参数拒绝当作签收失败。
- **框架镜像传播：另行维护同步。** 标准推进工具优先使用的 `.claude/scripts/advance_phase.py` 仍只认旧签收词表；本次保留其拒绝后，使用 `detect_root` 定位的当前框架等价 CLI 执行原生 finalize/依据/档案哈希等完整门禁，实际通过 DONE 并同步索引/项目日志。证据见 `evidence/done-framework-mirror-mismatch.md`。未修改门禁、旧镜像或签名；`build --install` 只更新扩展及 dist，不应视为已经同步所有框架镜像。
- 生成 task 未带卡片 timeout、反复 idle 来源未知等运行期观察已留原 ledger；本次不热改 launcher/config/service，不推断未核实根因。未来如需修复，应先建立独立 key 和可验证复现。

## 沉淀

- Pattern：无新增通用 pattern；本 key 保留原始命令、静态审查、实际门禁、签收与短篇调用教训供后续检索。
- 共享记忆：沿用已读 `_arch_snapshot.md` / `_pitfalls.md`；本轮只补本 key 短文档和结案入口，不为修正 PM 调用而改共享全局记忆或他窗文件。跨 key 摘要由正式 DONE 脚本写入 `_project_log.md`。
