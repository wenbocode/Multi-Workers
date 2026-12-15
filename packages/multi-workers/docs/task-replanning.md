# PM 重规划

## 执行中手动 trim

- 在持有当前 key 的空闲 MW PM 窗口运行 `/mw trim <任务 ID 或卡名>`。PM 读取当前运行和证据，执行能验证拟保留路径或可复用产物的最小检查。原卡仍适用时，向同一个 Worker 排队发送收窄指令，保留必要交付和证据。Worker 在已有的接续或收尾节点消费指令，每次运行最多接收一条。
- `/mw trim` 检查当前 key 的剩余工作，先收窄或合并可选工作，再压缩接续上下文。PM 保留当前阶段、已交付和待验证项、在途任务、阻塞、取舍、证据和下一步。现有 PM 状态压缩命令负责归档，pi 在工具批次结束后处理会话压缩。进入 VERIFY 后可收敛接续上下文。
- 每个目标都先读取最新状态并完成最小验证。验证通过就推进，快照或认领变化时重新检查。需要改卡时沿用下方的 replan，等待该卡的旧 Worker 退出后发布后继卡。

## 改卡

在已认领 key 的 MW PM 窗口输入 `/mw replan` 检查剩余工作。输入 `/mw replan <任务 ID 或卡名>` 检查一张卡。PM 在 spec 阶段按可独立验收的结果划分 key，在 design 阶段核对接口、共享资源和集成验收的归属。执行中的重规划沿用该 key 已确认的目标和验收标准。

正常接续、worker 成功和继续派发现有任务沿用当前计划，不例行调用重规划。剩余工作确需调整、重派被 `replan-required` 拒绝或用户要求重划时，优先检查具体 `task`。同一任务证据未变时复用已有 `issue` / `snapshot`；只有提出计划变更才调用 `preview`，来源变化或工具报告快照失效后重新检查。

### 静态契约与运行信封分离

- `tasks/<card>.md` 是静态契约，由 PLAN 或 `replan_tasks apply` 冻结；`workers/<task>/task.md` 是宿主每次派发时合成的运行信封。
- 非 `worker-deadline`、非 L1 `amend` 的普通后继卡不在表头手写或修改 `parent_worker_run`；前置 `depends_on`（支持行内列表、YAML 块列表与 `T-001` 前缀别名）完成后直接 L0 派发，宿主自动解析经 `card_sha256` 校验的 `upstream_runs`（`direct-exec` 证据接手标为 `evidence:<path>`）与 `replan_source_run` 并注入运行信封。
- L0 派发可通过可选参数 `context_refs`（`dispatch_worker` 的 `context_refs`、`/worker --context-ref`、`codex_pm.py`/`mw_lite.py dispatch --context-ref`）附加最多 5 条本 key `.agenticdoc/<key>/evidence/**` 下的只读证据路径；校验由 Python 单一事实源执行，宿主仅写入路径与只读约束声明，不内联正文、不修改冻结卡，也不得覆写 `write_face`、验收命令或 AC/FLOW/VC。
- 被已 `applied` / `publishing` 非 `schedule` replan 替代的源卡状态收敛为 `superseded`，自动移出 `ready` 集合与 `[parallel]` 提示；key 级 `inspect(section="cards")` 每项返回 `{"card": "<stem>", "status": "<status>"}`。冻结卡漂移拆分为 `frozen-card-modified`（正文偏离冻结版本）与 `card-concurrent-change`（派发期 `card_hash` 竞态）。

## 三级重规划（L0 / L1 / L2）

> **核心分层原则**：`replan` 的本质是**原计划假设被现实推翻、需要改变路线**；只要原卡目标、写面、验收命令与技术路线未变，执行层的局部纠错、环境重试与有界探索一律留在 L1 原地闭环，不裂变新卡号。

| 层级 | 触发 | PM 动作 |
| --- | --- | --- |
| L0 | worker 成功、正常接续、计划里还有现成可派卡 | 沿用当前计划直接派发，不调用 `replan_tasks` |
| L1 | 原计划假设未破，仅需原地局部纠错（实现/评审发现局部缺陷）或修卡文本笔误 | **优先 `authorize_in_card_retry`**（每卡最多 2 次，基础设施重试不计入）：不改冻结卡、不造新卡，以 `correction` 摘要原地重派同一冻结卡（新任务 ID）；仅当缺陷在卡文本笔误时用 `preview(action=amend)` |
| L2 | 原计划假设被现实推翻（方案证伪需切换路线、需重划 AC/范围/依赖/资源/写面、或 L1 卡内纠错配额耗尽） | `narrow` / 纵向 `split`（必须按不同 AC/FLOW 拆分，禁止把同一目标横切为 `prep → review → runtime` 串行阶段卡，建议填写 `invalidated_assumption`）；`escalate` 仍需匹配的 `dp-pm-steer` 裁决 |

`amend` 只发布一张后继卡。`parent_worker_run` 必须等于失败运行的 `run_id`。其余表头、`写入允许面`、`写入禁止面` 与 `验收命令` 必须与父卡逐字相同。`covers` 等于原覆盖，`retained` 为空，依赖与 `resources` 沿用父卡。`reason` 写明具体缺陷。前置依赖仍引用原计划中的卡片。预览、应用和派发都按当前证据检查前置项，前置项未满足时后继卡等待。

父卡的规范化 SHA-256 必须匹配失败运行派发时记录的 `card_sha256`，受范围审批约束的 key 还须匹配父卡的现有审批。`preview` 将父卡、新卡、失败运行和覆盖绑定写入 `evidence/replan/<issue>.json` 的 `amendment` 块。`apply` 和派发准入重新核对绑定。后继卡沿用机器修订记录作为审批，父卡和计划原有的审批仍须有效。

失败次数按「原卡 + 由 `amend` 发布的后继卡」这一卡家族累计，换 `task_key` 不重置。累计达到 2 时 `preview(action=amend)` 返回 `escalation-required:`，点名 `narrow`/`split`；同一张修订卡的重派仍被 `replan-required` 拒绝。机器修订记录被改动或卡被改字时，派发准入返回 `scope-review` 拒绝，不会静默放行。

key 级 `inspect` 默认只返回 `issues` 的一页（需处理事项优先）和各列表的 `counts`。需要时指定 `section: issues | cards | workers | applied_plans`，以 `offset` / `limit` 翻页，默认 20 条，上限 50 条。`page` 返回总数与 `next_offset`。单任务检查使用 `evidence_refs` 提供项目相对路径，PM 只在需要时读取原卡、报告或其他证据。后端继续根据完整材料计算快照，preview 和派发校验仍检查全部在途任务。

| PM 工具操作 | 输入 | 结果 |
| --- | --- | --- |
| `replan_tasks inspect` | 当前 key，可选任务。清单用 section / offset / limit | 默认返回复盘摘要页和数量。指定任务返回任务 ID、状态、分类、AC/FLOW/VC 覆盖、`issue/snapshot` 和证据引用。 |
| `preview` | 相同 key、issue、snapshot，以及 PM 提出的 plan | 校验 AC、必要 FLOW 和 VC 的去向，以及卡片、写入范围、资源和依赖。返回版本、裁决依据 ID、可先派发的卡及等待原因。 |
| `apply` | 相同 key、issue、snapshot、version。`escalate` 必须附匹配的 `decision_id` | 发布后继任务卡并持久化依赖。恢复时使用相同版本重试。正常派发入口仍负责投递队列和执行时检查。 |

每张后继卡提供新卡名、完整 Markdown、`covers`、`depends_on`、`resources`、可复用产物、首个验证动作和预期证据。资源数组为空表示明确没有独占资源。两个单元都要写同一文件或使用同一独占资源时，PM 应写明先后依赖。

原卡及 PLAN 闭环覆盖中归属原卡的每个 AC、FLOW、VC 都要有去向。由后继卡承担的 ID 放进 `covers`。已经验证或已有归属的 ID 放进 `retained`，值是 key 内的 `evidence/<文件>.md` 或已有未派发的 `tasks/<卡名>.md`。证据同一行写明 ID 和 `PASS`，并记录验证命令与观察结果。已有卡须已负责该 ID，且仍可派发。有后继依赖的前置卡要用后继卡继续承担或提交已通过的证据。发布时复核快照及引用。

PM 可以直接 `apply` 已预览的 `split`、`narrow` 和 `direct-exec`，结果记录 `source=pm`。接手工作完成后用 `retained` 附上已通过的验收证据。单纯调整已有独立卡的顺序使用 `schedule` 和 `ready_existing`。

需要建议时可调用 `ask_decision(dp-pm-steer)`。`escalate` 必须使用匹配的裁决。准备裁决时，将 `preview` 返回的 `basis_id` 放入对应分支的 `basis_catalog`，并提供真实材料与引用。已有运行使用 `facts.task` 作为 `task_key`，未开工卡使用 key 级裁决。传入 `decision_id` 时，`apply` 会核对项目、key、任务、选择和依据。裁决支持其他分支时，按该分支重新预览。凭裁决接手或上抛时先执行动作，记录 `executed` 回执，并将其 `event_id` 作为 `action_evidence`。

Launcher 为当前运行已确认的 wall 或 idle 硬超时保存复盘事项。启动补扫和 PM 检查可恢复离线期间的事项。队列锁内的检查覆盖交互派发和 autopilot。原卡改派任务 ID、已发布卡重复派发、未就绪依赖及半发布版本都会被拦截。只排其它工作或确认已读会保留原任务的阻塞。模型不可用（`model-unavailable`）、进程启动失败（`spawn-failed`）或环境前置检查暂不可用（`preflight-deferred`）可在 PM `inspect` 后换新的任务 ID 原地重派同一冻结卡，无需 `replan preview/apply` 裂变新卡号。

### `preflight-deferred` 环境暂不可用重入契约

- 仅当 Worker 在执行业务前于前置检查失败退出（`status=failed`），并在本次运行目录 `workers/<task>/preflight-deferred.json` 写入结构化 JSON 时生效：
  - 必填字段：`status: "deferred"`、`reason`（封闭枚举：`ram_low` | `gpu_vram_low` | `port_busy` | `external_editor_running` | `build_lock_held`）、非空 `measured` 对象（如实测值、阈值或占用进程）；若提供 `run_id`，须与 `run.json` 一致；可选 `detail`。
  - 零副作用不变量：`trace.log` 不得含任何 `[WRITE_UNRESOLVED]`，且不得含 `.agenticdoc/` 之外的任何 `[WRITE_FILE]`。
- 满足契约的失败在 `replan_tasks inspect --task <task>` 归类为 `preflight-deferred` 并标记 `reviewed_infrastructure`；环境就绪后允许沿用同一冻结卡（同一 `card_sha256`）以新任务 ID 直接重派。不满足契约或已产生产品写入的运行仍按普通 `failed` 拦截。

每次运行的复盘记录在对应 key 的 `evidence/replan/`，原始 worker 产物可继续复核。
