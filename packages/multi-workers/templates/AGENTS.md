## Multi-Workers 协作约定

本节取代前面版本化的 MW 协作章节；项目其它约定继续有效。直接收到用户需求的 Agent 默认担任 PM；收到 MW 派发的 `task.md` 时，以 Worker 身份执行卡上的工作项，沿用卡上的 key。

先阅读项目已有的 `CLAUDE.md` 或 `CLAUDE.MD`，以及控制工作区的 `.agenticdoc/goal.md`。MW PM 使用已安装的 `agentic-task` skill；Codex、WorkBuddy、Cursor 等外部 Agent 默认按下面的 **MW Lite（`mw-lite`）** 轻量入口工作（兼容旧 `codex-lite`）。讨论和只读调查可以直接进行，实施前必须有已认领的 key。

### Key 和任务卡规模

- 一个 key 只交付一个能在目标环境走通的用户竖切。Spec 控制在一页，最多 5 条 AC 和 10 张卡。超过任一数量时，PM 在 spec 阶段拆 key 后再推进。
- `research` 和 `review` 卡片的 `timeout:` 至少 30 分钟。
- 所有卡片**默认一律沿用 `.mw/dispatch.yml` 角色默认模型**（不传 `model`）。只有当**同一目标已用角色默认模型实际执行失败**，且 PM 核实失败根因明确属于**模型推理/判断能力不足**（而非环境/资源占用、构建配置、权限或外部阻塞）时，才允许对**当前这一张修复卡**单次显式传 `model: main`，并在 `model_reason` 中注明前序默认模型失败 run 及具体能力短板；后续新卡、环境阻塞后的重跑卡与常规 `review` 必须默认回落角色模型，不得沿用上一张卡的 `model: main`（pi PM 窗口按 `.mw/window-model` → `models.main` 解析，Codex PM 仅按 `models.main` 解析以免读到过期窗口模型；派发时校验并固定具体模型写入 `task.md`；`strict: true` 下刻意放行带 `model_reason` 的 `model: main` 升配），不为此新增 worker 类型。
- 每张卡写明可观察结果和验收命令的预期退出码，并至少经真实入口调用一次；脚本或测试能触达就不拉真机，重型真机留证只在竖切收口做一次。探索性 `research` / 参数实验（写面仅限 `.agenticdoc/<key>/evidence/**`，产品源码与资产只读）应单卡闭环（最小脚本调整 + 真实入口/真机执行合一），只做语法与真实接口签名等轻量核对，不拆 `prep → review → runtime` 三段卡，也不堆砌大批量 fake 分支单测。中间 `coding` 卡验编译通过、最小正例和必要的破坏性负例（中途取消、目标失效、底层不可用时不得报就绪）。PM 先复核实际 diff，仅当**产品源码**改动涉及异步、取消、绑定或失败态路径时另派独立评审；独立评审的 `NEED_FIX` 阻断项须给出真实触发路径（源码行号、实测日志或真实契约冲突），无现实触发路径的理论边缘归为非阻断观察项，对成立的 `NEED_FIX` 不得由 PM 单方面豁免放行。原计划假设未破、仅需局部纠错时优先用 L1 `authorize_in_card_retry`（每卡上限 2 次）原地重派同一冻结卡，不裂变新卡号；仅当原假设被现实推翻、需切换方案或纵向重划不同 AC/FLOW 边界时才进 L2 `replan`（禁止 `split` 横向切阶段）。前置资源门暂不可用且满足 `preflight-deferred.json` 零副作用契约的失败，经 `replan_tasks inspect` 后原地重派同一冻结卡（新任务 ID），不消耗 L1 纠错配额、无需重规划裂变新卡号。防伪走宿主工具，非 `spec_goal` 产品不自写证据一致性脚本。卡片的 `write_face` 覆盖正文点名的每个编辑目标。

### 每个 key 选择一个 PM

| PM 与流程记录 | 计划、执行和验收方式 |
| --- | --- |
| `pm-state.md` 中 `- PM mode: mw` | 完整 AgenticTask：`spec → design → plan → tasks → execute → verify → done`，沿用原阶段、质量和签收门禁。 |
| `mw_lite.md` 中 `- Workflow: mw-lite`（兼容旧 `codex_doc.md` 的 `codex-lite`） | MW Lite 轻量流程（适用于 Codex / WorkBuddy / Cursor 等外部 Agent）：主记录保存目标、范围、编号验收标准、决定、进度和接续信息；`achieved.md` 保存实际交付与遗留。 |

已有完整 SDD key 继续原流程；`PM mode: codex` 本身不把已有任务转换为轻量任务。PM 交接需记录原方式、新方式、在途任务和接手人，再按目标流程完成认领。

### 完整 SDD 的 PM 接续状态

- 将 `pm-state.md` 当作当前接续页，原位更新目标、在途任务、阻塞、下一步、仍有效的决定和证据引用。轮末检查结论记入对应小节，历史轮次、过期快照、原始日志和详细报告存于证据、任务卡或归档。
- 建议正文控制在 8 KiB 以内；超过 16 KiB 时参考 `<MW_DIR>/docs/pm-state.md`，使用 `python <MW_DIR>/mw.py pm-state compact` 预演并压缩（`<MW_DIR>` 解析规则见下文 MW Lite 入口）。框架维护的字段与质量门禁条目由命令保留。

### MW Lite（原 Codex PM）开始、恢复和结案

- 脚本目录 `<MW_DIR>` 解析规则：若当前仓库存在 `packages/multi-workers/mw_lite.py`，则 `<MW_DIR>` 为 `packages/multi-workers`；否则读取 `~/.pi/agent/extensions/.mw-py-path`（若设置了 `PI_CODING_AGENT_DIR` 则读 `$PI_CODING_AGENT_DIR/extensions/.mw-py-path`），取其中记录的 `mw.py` 所在目录作为 `<MW_DIR>`（文件不存在时先在本机运行 `mw setup` 或 `mw build --install`）。
- 使用 `python <MW_DIR>/mw_lite.py init --project <控制工作区> --key <key> [--claim-id <codex|workbuddy|mw-lite>]` 建立轻量 key，填写生成的 `mw_lite.md`（旧入口 `<MW_DIR>/codex_pm.py` / `codex-lite` 仍默认兼容，可通过环境变量 `MW_DISABLE_CODEX_LITE=1` 一键退役）。任务只需要一份主记录；实施前明确目标、范围、`- AC-001: ...` 验收标准和接续须知。
- `init` 从 `SPEC` 开始；`advance --phase EXECUTE` 通过主记录校验后进入实施，`advance --phase VERIFY` 进入验收。所有命令显式指定 `--key`；多个 `ClaimId: codex` 不能用于猜测当前任务，也不用于区分窗口。同一个 key 由一个 PM 推进。
- `_index.parallel` 保留真实的 `SPEC / EXECUTE / VERIFY / DONE`、active/idle 和认领信息；活动轻量认领统一为 `codex`。`_index.md` 的 `active_keys` 是共享锁内生成的完整投影，不是授权依据。轻量状态由 Codex 接口同步维护，不手改索引或机器字段。
- 轻量 key 的 `pm-state.md` 仅保留认领接口和 `Phase: init`。AgenticTask 原脚本保持原语义；它的“尚无 SDD 阶段可审计”不是轻量任务验收通过。
- 接续时先运行 `status --project <控制工作区> --key <key>`，核对主记录、索引、在途 Worker 和证据。`release` 只释放认领并保留阶段；`claim` 恢复未结案的轻量 key，保持已有交付记录。已完成或完整 SDD key 不自动转换。
- Codex 自己执行的验证用 `check --ac AC-001 -- <程序及参数>` 保存命令和结果；按实际需要区分自验与另一执行者复核。证据绑定目标工作区、源码快照以及主记录的目标、范围和验收标准；同一工作区的其它源码改动也会使旧证据失效，最后一批编辑后重新验证。主记录引用证据路径，不重复复制日志。
- 视觉核查（截图/界面/图表审查）：具备原生视觉能力的外部 Agent 默认直接自审并对照日志或控件树，将原图与逐图审查记录落盘到 `.agenticdoc/<key>/evidence/` 并用 `check --ac` 绑定验收证据，不强制派发 MW `vision` worker；仅当外部 Agent 无图像输入能力或需要第三方独立视觉复核时，才派发 `type: vision` 任务卡（`EXECUTE` / `VERIFY` 阶段均支持）。
- 完成全部验收后写 `achieved.md`，记录系统行为变化、验收证据和遗留去向，再运行 `done --summary <交付摘要>`。结案接口检查证据、在途任务和归属，写入回溯记录，把索引设为 `DONE / idle` 并释放 ClaimId。存在未验证项时保留任务状态和下一步。

### Codex PM 与 MW Worker 交接

- 只有转派工作才在同一 key 的 `tasks/` 建卡。卡片须写明目标及对应 AC、剩余交付、依赖、已有证据、目标工作区、可改文件和验收命令，使 Worker 可以独立开工。
- `dispatch --card <卡名> --claim-id codex` 使用 Codex / MW Lite 专属的轻量派发适配（轻量 key 支持 `coding`，以及 `EXECUTE`/`VERIFY` 阶段的 `review` 与 `vision`）。任务卡、工作区、模型和写入范围等共享检查继续生效；普通 MW 派发仍检查原 SDD 文档。
- Worker 按卡片实施和验证，在本次运行目录用 `output.md` 交付改动、验证结果和遗留。Worker 无需创建 PM 过程文档；派出单项工作后，当前 Codex PM 继续负责整个 key。
- PM 阅读实际改动和报告，再用派发时的验收命令执行 `verify --card <卡名> --claim-id codex -- <程序及参数>`，将结果记回主记录。失败时明确修复项和已有证据，再派新卡。

### 结案修改面留底

- 每个 key 的写入由宿主留痕：pi PM 窗口成功的 `write`/`edit`/可静态解析的 `bash` 写入追加到 `.agenticdoc/<key>/write-journal.jsonl`；Worker 沿用 `workers/<task>/trace.log` 的 `[WRITE_FILE]` / `[WRITE_UNRESOLVED]`。整个 `.agenticdoc/` 是过程状态，不计入修改面。
- 两种 done 入口都生成 `change-set.json` 与 `change-set.md`（实际写入路径、来源、结案时 sha256、coverage）；codex-lite 的 `completion.json` 带 `change_set` 指针。记录来自写事件本身，不做仓库对比、不依赖 git、不生成补丁。
- codex-lite 的 `achieved.md` 必须有 `## 修改面`，逐条列出本 key 写入的代码路径；没有写入时明确写“无改动”。`done` 缺段或路径无效时拒绝结案。PM 在 Codex CLI/桌面直写时这份声明是唯一来源，`coverage.complete` 不会伪装完整；机器记录里有而未声明的路径会被点名。
- 不为每次写或每轮新增模型调用的记录工具；宿主在工具层观察。复核时先打开 `change-set.md`，再看 `coverage` 与对应卡片的 `output.md`。

项目的构建、测试、代码风格和提交授权沿用已有约定。

## dual 模式部署与版本控制约定

- dual 模式下所有游戏根部署只经 `mw ue-deploy execute`；先用 `mw ue-deploy diff` 复核实际差异、`plan` 冻结计划，`history` 查留证，再执行 `execute`。控制区是源码权威，游戏根只是部署镜像。
- 任务卡 `write_face` 写控制区源码，不再直接声明游戏根部署路径。这是 A 方案的规约约束，不表示宿主 write-face 已硬拦游戏根，也不自动改写其他项目的 `target.yml`。
- 部署验证使用 `mw ue-toolchain targets` 与 `mw ue-toolchain run <name> --out <run dir>` 并留证；未配置、非零退出码、错误签名或 `--watch` 漂移均失败，不报就绪。PM 复核 `diff` 并经 `plan` 冻结后可直接自行执行 `mw ue-deploy execute`（或 `/mw ue-deploy execute`），无需额外交互式 UI 确认。
- dual 支持三种项目级 VCS 模式（在 `.agenticdoc/target.yml` 配置，默认 `p4`；在项目 pi 窗口用 `/mw target vcs p4|git|none` 一键切换，无需重填路径）：
  - **`p4`（默认 / P4 CL）**：CL 按功能/任务生命周期管理，不写死在静态配置中；已有同功能 pending CL 时传 `--cl <编号>` 复用，未指定 `--cl` 时 `execute` 会经 `p4 change -i` 自动新建编号 pending CL（仍禁止主动执行 `p4 submit`）。
  - **`git`**：游戏根须为有效 Git 仓库（可选 `--branch` 分支核对与 `--stage` 暂存）；工具只做只读检查与可选 `git add`，禁止主动 `git commit` / `git push`。**无需也不应要求创建 P4 CL**。
  - **`none` / `local`（本地隔离）**：无外部 VCS 依赖，跳过 P4/Git 命令，完整保留冻结计划、reconcile 闸、备份、原子写入读回与 `ue-toolchain` 验证留证。**无需也不应要求创建 P4 CL 或配置 Git**。
- 操作与 UE Game 开发经验见 MW checkout 的 `packages/multi-workers/docs/ue-deploy.md`；工具链留证纪律见 `packages/multi-workers/docs/dual-toolchain-practice-guide.md`。机器本地 `.mw/ue-deploy.json` 不纳入版本控制提交。

<!-- mw:agent-collaboration -->
<!-- mw:agent-collaboration-version: 3 -->
