# mw-dual-additional-write-roots — Spec

## §0 Goal Alignment

### spec_goal
Goal ID: mw-dual-additional-write-roots/GOAL-01
目标: 给 dual 模式的 `.agenticdoc/target.yml` 增加 `additional_write_roots` 声明，使 PM 只能在配置根内声明外部绝对路径、Worker 只能在这些根内按 `write_face` / `write_scope` 写入；对齐文件驱动协调、工具白名单与 Engine 只读约束，预期收益是 `D:/Dark/Saved/` 与 `D:/Dark/Agents/temp/` 一类仓库外路径可按任务授权写入而无需扩大 Game 根，判定依据是配置解析、宿主派发、Worker 运行时和回归测试全部按 AC 命令 exit 0。
范围边界: 本 key 只交付 dual 配置声明、TS/Python 解析一致性、宿主派发写面/指纹/profile、Worker 写面与防绕过、文档和回归测试；GC 继承项目目标锚点与既有 `target.yml` 规则表、dual Engine 策略和 `write_face` 规范化链路；与 UBT/UE 构建产物目录授权及 partition roots 扩展的冲突由相邻 key 处理，本 key 不实现 CLI 设置命令、环境变量覆盖、自动创建目录、Engine 写权限放宽、partition roots 扩展或决策协议改动。
停止条件: 无额外根时现有行为与现有测试输出不变；有额外根时合法外部绝对路径在派发与 Worker 两层均被接受，`..` 越界、未声明外部路径、junction 指向 Engine 或把额外根设成 Game/Engine/控制根的包含/被包含路径均被拒绝，且本 spec 的 AC-001..AC-005 全部按给定命令观察为 exit 0 后停止。

## 1. 背景与问题

当前 dual 模式的写面根固定为 `control_root`、`game_root`、`engine_root`。仓库外目录（用户给出的示例为 `D:/Dark/Saved/`，此前授权的临时目录为 `D:/Dark/Agents/temp/`）即使写进卡片的 `write_face`，也会被宿主派发判为 `write-face-outside-base`。用户希望通过项目配置声明一至多个额外可写根；配置必须同时进入宿主派发检查和 Worker 写入约束。当前版本尚不识别 `additional_write_roots`，不能复制建议格式后即生效。

本 key 的用户竖切是：配置声明 → 配置解析与防重叠验证 → 宿主派发接受/拒绝 → Worker 运行时接受/拒绝 → 文档与回归测试。配置只是授权边界，不是无条件放开写权限：任务仍须在 `write_face` 中声明目标，Engine 仍保持只读，Game 根不扩大。

Spec 阶段最小验证见 `evidence/research/spec-minimal-write-face-probe-20261124.md`：把 `Saved` 与 `Agents/temp` 加入现有 `parse_write_face` 的 `roots` 后，合法路径由 `write-face-outside-base` 变为 `WriteFace`；`..` 仍为 `write-face-escape`，junction 指向 Engine 仍为 `write-face-read-only`。该结果只证明方向可行，不代表配置解析、TS/Python parity、profile、fingerprint 和 Worker 运行时已经打通。

## 2. 范围与边界

### 2.1 纳入

- 支持用户给出的顶层 `additional_write_roots` 列表形式，至少覆盖 v1 flat dual 配置与 v2 `active: dual` 配置；design 可基于 RQ-1 增加 `dual:` 块内等价声明，但不得只支持一种而丢掉用户给出的形式。
- 列表每项必须是原生绝对路径字符串，经 `realpath` / 长短路径 / junction 两侧归一后比较；拒绝空值、非字符串、非列表、相对路径、重复根、彼此包含/嵌套、与 control/game/engine 根相等或互相包含。
- 仅在 dual 模式生效；v1 `mode: single`、v2 `active: single`、v2 `active: partition` 出现未 mode-scoped 的顶层声明时 fail-closed。parked mode block 内的声明不得改变当前 active 模式行为。
- `additional_write_roots` 未声明时，`WorkspaceConfig` / Python config dict 不新增字段，profile、doctor 探针缓存 fingerprint、summary 与现有 golden fixture 保持逐字节不变（P-018）。
- 已声明的根进入 TS `workspaceWriteFaceOptions().roots`、Python `write_face_roots()`、TS/Python profile 块、Python doctor 探针缓存 fingerprint，以及 Worker 每次启动自行重解析 target.yml 后的 `writeRoots` 判据；任务卡 `write_face` / `write_scope` 仍按现有声明收窄。
- 额外根不改变 Engine `readOnlyRoots` / `read_only_roots` / `read_only_allowed_roots` 与 `bashWriteDenyReason` 的 deny 优先顺序；额外根自身若经 junction 指向 Engine 或包含 Engine 必须拒绝，从额外根内经 junction 写 Engine 必须拒绝。
- 文档说明配置格式、两个示例目录、退出码/拒绝原因、无配置兼容性与 `mw target off` / `clear` / migration 的行为；CHANGELOG 按包记录 Added/Fixed。
- 新增跨 TS/Python 的配置、派发、Worker 运行时、路径越界和 junction 防绕过测试。

### 2.2 不纳入

- `mw target set --additional-write-root` 之类新 CLI 参数（配置由项目所有者手写）。
- 新的环境变量覆盖家族；现有 `MW_TARGET_GAME` / `MW_TARGET_ENGINE` 优先级保持不变，额外根仍需与最终解析出的 game/engine root 做防重叠检查。
- 自动创建外部目录、自动把用户目录加入默认根、自动改写现有 `target.yml`。
- Engine 可写开关、UBT/UE 运行时输出目录授权、partition roots 扩展、决策服务或签收协议改动。
- 真实 `D:/Dark/Saved/` / `D:/Dark/Agents/temp/` 外部 UE 工程验收；测试使用临时目录与临时 junction 复现路径形态。

## 3. 验收标准

### AC-001 配置解析与防重叠（VC-001..VC-006）

- 给定 v1 flat dual、v2 `active: dual` 顶层声明以及 design 允许的 mode-scoped 等价形式，TS `resolveWorkspaceConfig` 与 Python `load_target_config` 均返回相同归一化根列表；合法 `D:/Dark/Saved`-形态（测试用临时绝对路径）被接受。
- 相对路径、空字符串、非字符串、非列表、重复根、与 control/game/engine 根相等/包含/被包含、额外根之间包含、single/partition 模式下的未 mode-scoped 顶层声明、同一文件两种声明并存，均在 TS/Python 以 `invalid-config` 拒绝，消息给出具体字段与原因。
- env 覆盖 game/engine 后，防重叠检查基于最终解析出的根，而不是仅基于文件中的根。
- 未声明 `additional_write_roots` 时配置对象不新增字段；现有 target-config / target-yml / dual-engine-policy golden 断言保持通过。
- 验收命令（预期均 exit 0）：
  - `cd packages/coding-agent && node ../../node_modules/vitest/dist/cli.js --run test/extensions/agent-team-loop-additional-write-roots.test.ts -t "config"`
  - `cd packages/multi-workers && python -X utf8 -m pytest test/test_additional_write_roots.py -k config -q`
  - `cd packages/multi-workers && python -X utf8 -m pytest test_common_target_config.py test/test_target_baseline.py -q`

### AC-002 宿主派发写面、profile 与探针缓存（VC-007..VC-012）

- `workspaceWriteFaceOptions().roots` 与 `write_face_roots()` 追加额外根；卡片的 `write_face` 指向额外根内绝对路径时宿主派发接受，指向未声明外部路径、`../` 越界、junction 指向 Engine 时拒绝，退出码/拒绝码与现有 `write-face-*` 契约一致。
- profile 块（TS `renderProfileBlock` / Python `render_dual_profile_md`）按条件列出每个额外根；Python `_probe_fingerprint` 的 doctor 探针缓存根集合仅在声明时包含额外根，TS PM profile 字节比较使同模式配置变化时旧 profile 不判 fresh，Worker 每次启动重解析 target.yml；无额外根时 profile、summary、projection、read-scope 与探针缓存 golden 逐字节不变。
- `mw target show` 打印额外根；`mw target set`、`off`、`clear` 与 v1→v2 migration 不丢失合法 dual 配置，也不会把 active 切成 single/partition 后留下顶层未 mode-scoped 声明导致配置拒绝。
- 验收命令（预期均 exit 0）：
  - `cd packages/multi-workers && python -X utf8 -m pytest test/test_additional_write_roots.py -k dispatch -q`
  - `cd packages/multi-workers && python -X utf8 -m pytest test_mw_target.py test/test_target_baseline.py test/test_write_face_dispatch.py test/test_write_face_workspaces.py test/test_dual_engine_policy.py -q`
  - `cd packages/coding-agent && node ../../node_modules/vitest/dist/cli.js --run test/extensions/agent-team-loop-additional-write-roots.test.ts -t "dispatch"`

### AC-003 Worker 运行时写入约束与防绕过（VC-013..VC-018）

- Worker 启动时自行重解析同一份 target.yml，`workspaceWriteFaceOptions().roots` 与 Python `parse_workspace_write_face` 同源包含额外根；Worker 对已声明的额外根内绝对或根部相对路径允许写，对未声明外部路径、上跳越界、根部 junction 指向 Engine 的路径拒绝，且不改变 Engine `readOnlyRoots` / `read_only_allowed_roots` 与 deny 优先顺序。
- TS 与 Python 路径身份比较均两侧 `realpath + normcase + normpath`；短名/长名拼写差异不误判为外部或内部（P-027）。
- junction 测试至少覆盖：额外根内 junction 指向 Engine 被拒绝；额外根自身为指向 Engine/Game 的 junction 在配置解析阶段被拒绝；非 Windows 平台按测试框架的显式 skip 记录，不算失败。
- 验收命令（预期均 exit 0）：
  - `cd packages/coding-agent && node ../../node_modules/vitest/dist/cli.js --run test/extensions/agent-team-loop-additional-write-roots.test.ts -t "worker runtime"`
  - `cd packages/multi-workers && python -X utf8 -m pytest test/test_additional_write_roots.py -k junction -q`
  - `cd packages/multi-workers && python -X utf8 -m pytest test/test_write_face_e2e.py test/test_write_face_workspaces.py -q`

### AC-004 文档与 CHANGELOG（VC-019..VC-020）

- `packages/multi-workers/docs/dual-engine-policy.md` 增补 `additional_write_roots` 配置示例、适用模式、拒绝条件、Engine 只读与 Game 根不扩大说明、无配置兼容说明；`packages/multi-workers/CHANGELOG.md` 与 `packages/coding-agent/CHANGELOG.md` 的 `[Unreleased]` 下按现有子节追加条目，不改已发布版本段。
- 验收命令（预期 exit 0）：`rg -n "additional_write_roots|Engine 只读|Game 根" packages/multi-workers/docs/dual-engine-policy.md packages/multi-workers/CHANGELOG.md packages/coding-agent/CHANGELOG.md`；人工核对文档未声称 Engine 可写、未声称自动创建目录。

### AC-005 回归、质量门禁与签收（VC-021..VC-024）

- 定向测试全部 exit 0；按 P-017 不在共享脏工作树跑根 `npm run check`，只对本次 TS 改动文件跑 `npx biome check --write <files>`，并跑只读的 `npx tsgo --noEmit`、`npm run check:pinned-deps`、`npm run check:ts-imports`、`npm run check:shrinkwrap`、`npm run check:install-lock:coding-agent`、`npm run check:browser-smoke`，全部 exit 0。
- 验收命令（预期均 exit 0）：
  - `cd packages/coding-agent && node ../../node_modules/vitest/dist/cli.js --run test/extensions/agent-team-loop-additional-write-roots.test.ts test/extensions/agent-team-loop-target-config.test.ts test/extensions/agent-team-loop-engine-policy.test.ts test/extensions/agent-team-loop-write-face-workspaces.test.ts test/extensions/agent-team-loop-baseline.test.ts test/extensions/agent-team-loop-profile-injection.test.ts test/suite/write-face-runtime.test.ts`
  - `cd packages/multi-workers && python -X utf8 -m pytest test_common_target_config.py test_mw_target.py test_write_face.py test/test_additional_write_roots.py test/test_dual_engine_policy.py test/test_target_baseline.py test/test_write_face_dispatch.py test/test_write_face_workspaces.py test/test_write_face_e2e.py -q`
  - `npx biome check --write packages/coding-agent/src/extensions/agent-team-loop/shared/target-config.ts packages/coding-agent/src/extensions/agent-team-loop/shared/workspace-write-face.ts packages/coding-agent/src/extensions/agent-team-loop/pm/task-dispatcher.ts packages/coding-agent/src/extensions/agent-team-loop/worker/worker-mode.ts packages/coding-agent/test/extensions/agent-team-loop-additional-write-roots.test.ts && npx tsgo --noEmit`
- 签收步骤：PM 不调用 `ask_decision`、不产生 `kind=decide` 行；先核对上述命令输出与新增 `[VERIFY]` 证据，生成 `evidence/quality-gate-report-*.md` 并逐条勾销 AC/VC，在 `pm-state.md` 记录 PASS 与证据路径，写 `achieved.md` 后调用 `advance_phase done`。若出现任何 `kind=decide` 行，按当前签收契约补齐，不得绕过。

## 4. 约束与假设

- 本仓当前为多会话共享工作树，已有其他会话未提交改动；使用精确 `edit`，不使用全仓格式化写回。
- dual Engine 策略是冻结契约：`engine_writable: false` 默认只读；额外根不得成为绕过 `readOnlyRoots` / `read_only_roots` / `read_only_allowed_roots` 与 deny 判据的通道。
- `target.yml` 的 v1/v2 规则表、env 优先级、mixed-format 拒绝和 partition 语义是既有契约；新字段不得让 `active: single` / `active: partition` 静默变成 dual。
- Windows 路径可能同时存在 8.3 短名、长名、大小写差异和 junction；身份比较必须两侧归一（P-027）。
- 额外根必须由项目所有者显式配置；测试夹具使用 `%TEMP%` 或 `tmp_path` 下的真实目录与 junction，不依赖 `D:/Dark/` 存在。

## 5. 记忆前馈

## 可复用资产

- `packages/coding-agent/src/extensions/agent-team-loop/shared/target-config.ts`：`normalizeRoot`、`detectShape`、`resolveLegacyConfig`、`checkV2TopWhitelist`、`checkRootRelation` 已提供路径归一、v1/v2 规则表与防嵌套判据。
- `packages/multi-workers/mw_common.py::load_target_config`：与 TS 1:1 镜像的配置解析和 `_normalize_root` / `_tc_*` 规则表，可复用其 fail-closed 错误种类。
- `packages/coding-agent/src/extensions/agent-team-loop/shared/workspace-write-face.ts` 与 `packages/multi-workers/autopilot/dispatch.py::write_face_roots()`：宿主写面根的唯一来源。
- `packages/multi-workers/autopilot/write_face.py`：`parse_write_face` 的 `roots`、`canonicalize`、`read_only_roots`、`external_root` 判据；最小验证已证明加根方向可行。
- `packages/coding-agent/src/extensions/agent-team-loop/worker/worker-mode.ts`：Worker 运行时 `writeRoots` / `insideDefaultFace` / `bashWriteDenyReason`。
- `packages/multi-workers/docs/dual-engine-policy.md`：现有 Engine 只读、Game 根边界与 profile 说明。
- `packages/multi-workers/scope_review.py` / `docs/plan-closure.md`：PLAN→TASKS 的范围复核与闭环覆盖工具链。

## 需规避坑点

- P-001：`.agenticdoc/` 与 UTF-8 文本只用 `read` / `write` / `edit` 或 Python 显式 `encoding="utf-8"`；禁止 PowerShell 无 BOM 读写往返。
- P-017：根 `npm run check` 会全仓 `--write`，多会话共享树中禁止；TS 改动只定向跑 biome，并跑只读类型/脚本检查。
- P-018：配置解析返回形状是跨 key 冻结契约；无 `additional_write_roots` 时不补默认字段、不改现有 profile/fingerprint 字节。
- P-026 / P-033：派发卡的类型专属项必须各自成为非空 `## ` 标题，种子必须含字面 `goal.md` 与 `name.ext:NNN`；派发前同时做 TS 与 launcher 自检，拒绝时换新 task_key。
- P-027：路径身份两侧都做 `realpath + normcase + normpath`，junction 自身只对父目录 realpath，短名/长名夹具至少一个走真实 CLI 或 `%TEMP%`。
- P-040：多行文档统一用 `write` 工具，写入后做控制字符扫描和 `git diff` 核对；不使用 bash heredoc 写文档。

## 6. Spec 阶段并行调研

并行性分析：可并行单元是三份互不重叠的只读研究问题，分别写唯一证据文件；共享资源冲突面仅限 PM 自己写的 `spec.md` / `pm-state.md`，worker 不写这些文件；必须串行的理由是 design/plan 需先吸收三份证据并做接口、共享资源与集成验收复核。

- RQ-1 配置契约：v1/v2 规则表、env 覆盖、whitelist、mode block、golden fixtures、CLI 编辑/迁移路径，证据 `evidence/research/spec-config-contract-20261124.md`。
- RQ-2 宿主链路：TS/Python 写面根、profile、doctor 探针缓存 fingerprint、dispatch 检查、mw target CLI 输出与测试落点，证据 `evidence/research/spec-host-chain-20261124.md`。
- RQ-3 Worker 约束：Worker 自行重解析配置、`writeRoots`、`write_scope`、`bashWriteDenyReason`、junction/.. 防绕过、临时夹具与冻结策略，证据 `evidence/research/spec-worker-guard-20261124.md`。

设计阶段将按接口、共享资源和集成验收复核范围边界；实现阶段按文件/模块边界并行，同一文件同一时刻只允许一个 worker 写入。
