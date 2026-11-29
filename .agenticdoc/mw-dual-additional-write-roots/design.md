# mw-dual-additional-write-roots — Design

## 0. 调研依据与决定

本设计吸收四份 spec/design 阶段证据：

- `evidence/research/spec-minimal-write-face-probe-20261124.md`：把额外根加入现有 `parse_write_face` 的 `roots` 后，合法外部路径通过，`..` 与 junction 到 Engine 仍被拒绝。
- `evidence/research/spec-config-contract-20261124.md`：v1/v2 规则表、配置形状矩阵、防重叠/env/CLI/migration 与冻结 golden 清单。
- `evidence/research/spec-host-chain-20261124.md`：TS/Python 写面根唯一注入点、三处 profile 渲染、doctor 探针缓存 fingerprint、派发拒绝码与 CLI 风险。
- `evidence/research/spec-worker-guard-20261124.md`：宿主不注入写根，Worker 自行重解析 target.yml；deny 顺序、`canonicalize` 只归一候选路径；现有 TS 14 / Python 70 基线 exit 0。
- `evidence/research/design-config-shape-probe-20261124.md`：实测 v1 顶层声明被静默忽略，v2 顶层与 `dual:` 块内声明均被白名单拒绝。

设计决定：

- D-001：v2 canonical 位置是 `dual.additional_write_roots`；用户给出的顶层 `additional_write_roots` 在 v1 flat dual 与 v2 `active: dual` 读侧兼容。v2 `active: single|partition` 的顶层未 mode-scoped 声明 fail-closed，parked `dual:` 块内声明按现有 row 5 语义不解析。
- D-002：同一文件顶层与 `dual:` 块内同时声明 fail-closed；空列表 `[]` 是 no-op（不新增字段、不改 profile/fingerprint/summary）；声明但值为 null、空字符串或空值段落是 `invalid-config`。
- D-003：CLI 在把 active 切离 dual 或迁移到 v2 前，写盘前把顶层声明 promote 到 `dual:` 块；遇到两种声明并存、dual 块缺失、flow/inline 列表等不支持布局时 fail-closed，零写入并给出可操作错误。不新增 CLI 参数。
- D-004：额外根是独立可写根，不是 Game/Engine 根的扩展；不得与 control/game/engine 根相等/嵌套，不得彼此相等/嵌套，不得经 junction 指向 Engine/Game；Engine `readOnlyRoots` / `read_only_roots` / `read_only_allowed_roots` 与 deny 顺序保持冻结。
- D-005：无额外根时配置对象、profile、summary、projection、read-scope、doctor config 段和探针缓存 golden 逐字节不变；不在本 key 扩展读面、Engine 写权限、partition roots、环境变量覆盖或决策服务。

## 1. 接口、共享资源与集成验收复核

### 1.1 配置接口

- TS `WorkspaceConfig` 增加可选 `additionalWriteRoots?: readonly string[]`，Python config dict 增加可选 `additional_write_roots: list[str]`；仅在 dual 且声明非空时条件展开，未声明或 `[]` 时字段不存在。
- 两侧新增独立的 `parseAdditionalWriteRoots` / `_tc_parse_additional_write_roots`：不复用 `stringArray` / `_tc_string_array`，因为后者把 null 当 `[]`，无法区分“未声明”与“声明空值”。
- 支持矩阵：

| 文件形状 / active | 顶层 `additional_write_roots` | `dual.additional_write_roots` |
| --- | --- | --- |
| v1 flat dual 或有 game | 接受（用户形式） | 不适用 |
| v1 single 或无 game | `invalid-config` | 不适用 |
| v2 `active: dual` | 接受（读侧兼容） | 接受（canonical） |
| v2 `active: dual` 且两者并存 | `invalid-config` | `invalid-config` |
| v2 `active: single` | `invalid-config` | parked，不解析 |
| v2 `active: partition` | `invalid-config` | parked，不解析 |

- v2 的 `V2_TOP_KEYS` / `_V2_TOP_KEYS` 与 `DUAL_BLOCK_KEYS` / `_DUAL_BLOCK_KEYS` 同时加入该键；`V1_SHAPE_KEYS` 不变，避免把合法 v2 顶层声明判成 mixed format。
- v2 dual 分支把 block 字段重新打包成合成 dict 交给 legacy resolver，必须显式透传 `block.additional_write_roots ?? raw.additional_write_roots`，否则声明静默丢失。
- 校验在 `resolveLegacyConfig` / `_load_legacy_config` 中、env 覆盖与根归一之后执行，使用 final `controlRoot` / `gameRoot` / `engineRoot`：
  - 每项必须是非空字符串、原生绝对路径；先判 `path.isAbsolute` / `os.path.isabs`，再用 `normalizeRoot` / `_tc_normalize_root` 做两侧同源 realpath、8.3 与 junction 归一。
  - 复用 `relationNorm` / `_tc_check_root_relation` 的相等/嵌套谓词，抽成 `rootsOverlap` 风格的 dual 文案判据；额外根之间、额外根与 control/game/engine 之间的相等或互相包含均 `invalid-config`。
  - 额外根是 junction 指向 Engine/Game 时，realpath 后由同一关系检查捕获；不得套用 `engine_build_artifact_roots` 例外。
  - `MW_TARGET_GAME` / `MW_TARGET_ENGINE` 覆盖后仍基于 final roots 检查。
- 配置期拒绝与写入期 realpath 再判两层并存；写面层不引入第二套根归一。

### 1.2 宿主派发、profile 与探针缓存接口

- TS `workspaceWriteFaceOptions()` dual roots 数组尾部追加 `config.additionalWriteRoots ?? []`；Python `write_face_roots()` dual roots 数组尾部追加 `config.get("additional_write_roots") or []`。single 仍返回无 roots / `None`，partition 分支不变。
- `parseWriteFace` / `parse_write_face` 的 `..`、`canonicalize`、`external_root`、`read_only_roots`、`read_only_allowed_roots`、`writeFaceVerdict` 判据不改。已有拒绝码继续复用：未声明外部路径 `write-face-outside-base`、上跳 `write-face-escape`、junction 到 Engine `write-face-read-only`。
- TS `renderProfileBlock` 与 Python `render_dual_profile_md` 在声明非空时追加同一段逐字节一致的额外根行；无声明时一行不增。推荐文本为 `Additional write roots:` 后每个根一行 `- <normalized-root>`，两侧同位置、同文案，并由现有 profile parity 测试锁定。
- Python `_probe_fingerprint` 仅在声明非空时向 roots 集合加入 `additional:<index>` 字符串键；无声明时 JSON 不变。`_doctor_target` 的 `config` 段键集不新增字段。
- `_print_target_summary` 仅在 dual 且声明非空时逐行打印 `[mw target] additional write root: <root>`；无声明时 dual 6 行 / single 5 行 golden 不变。
- CLI promote 契约：`_target_off`、`_target_clear`、`_partition_set`（v2 active 切换和 v1→v2 迁移）、`_partition_on`、`_partition_clear` 在任何写盘前做 exact-text precheck；顶层块按 `_find_block_header` / `_block_end` 的块级原语移除、缩进后插入 dual 块，并保留行尾与注释。两种声明并存、dual 块缺失或 flow/inline 列表 → exit 1、零写入、消息点名修复方式。`mw target set`/`on` 不切离 dual，保留现有行级写入并沿用写后 reload；`mw target show` 只条件打印。

### 1.3 Worker 运行时接口

- 宿主 `launcher.py` 只设置 cwd，不注入写根；Worker 启动时通过 `worker-mode.ts` / Python `parse_workspace_write_face` 重解析同一份 target.yml。
- `worker-mode.ts` 的 `writeRoots`、`readOnlyWriteRoots`、`readOnlyArtifactRoots` 从一次 `workspaceWriteFaceOptions()` 派生；额外根进入 roots 后，默认允许面、`matchesWriteFaceTarget` 与 `.git/**` deny 循环自动覆盖新根。
- 不修改 `bashWriteDenyReason` 的 deny → 默认面 → 声明面顺序，不放宽 Engine 只读、`.git/**`、PM 状态文件或其他 key 的隔离红线。
- `worker_file` 通道仍只允许 worker 目录产物和 `<key>/evidence/**`，额外根不扩展该通道。
- 读面 `_expand_read_scope` 不随额外根扩展；任务若需要读取额外根，属于相邻 key，本设计的写面授权不隐含读权限。

### 1.4 共享资源与冲突面

- TS 与 Python 各有一份配置规则表和 profile 文案，必须同步；共享 parity fixture runner、active-mode 112 例表、dual/single baseline golden、profile golden、partition profile golden 均不得重写。
- `mw_common.py`、`mw.py`、`launcher.py`、`worker-mode.ts`、两个 CHANGELOG 与 dual-engine-policy 文档已有其他会话未提交改动；实现使用精确 `edit`，不整文件重写，不运行全仓 `npm run check`（P-017），文档用 `write` / `edit` 并做控制字符扫描（P-001/P-040）。
- 三份 spec 调研证据、一份 design 配置形状探针是本设计的引用基线；旧能力 `parse_write_face` 加根方向、`normalizeRoot` 同源归一、Engine 只读判据均已做最小验证或已有冻结测试。
- 集成验收按“配置 → 宿主派发 → Worker 重解析 → 允许/拒绝 → golden 不变 → CLI 模式切换”一条链闭合；TS/Python 不各自宣称完成，必须有同一场景的拒绝码和字段断言。

## 2. Function Flow

```mermaid
flowchart TD
    A["项目配置 target.yml"] --> B{"dual 模式?"}
    B -->|否| C["invalid-config 或 parked"]
    B -->|是| D["解析额外根并归一"]
    D --> E{"声明合法?"}
    E -->|否| C
    E -->|是| F["条件字段 additionalWriteRoots"]
    F --> G["TS roots 与 PM profile"]
    F --> H["Python roots 与 profile/show"]
    F --> I["doctor probe fingerprint"]
    G --> J["宿主派发 parseWriteFace"]
    H --> J
    J --> K["Worker 启动重解析配置"]
    K --> L{"声明面且非 deny 或越界?"}
    L -->|是| M["允许写入"]
    L -->|否| N["现有拒绝码"]
    M --> O["回归与质量门禁"]
    N --> O
```

### 必要功能路径

| 路径 | 入口 | 可观察结果 | VC |
| --- | --- | --- | --- |
| FLOW-001 | v1 flat dual 或 v2 `active: dual` 写入合法顶层/块内额外根 | TS/Python 配置对象含同一组归一化额外根，测试 exit 0 | VC-001,VC-002,VC-003,VC-006 |
| FLOW-002 | 相对路径、空值、非列表、重复根、根嵌套、与 control/game/engine 重叠、junction 根指向 Engine/Game、single/partition 顶层声明、两种声明并存 | 两侧均抛 `invalid-config`，消息含字段与原因，测试 exit 0 | VC-004,VC-005,VC-006 |
| FLOW-003 | 无额外根或 `additional_write_roots: []` | 配置对象不新增字段，profile/summary/projection/read-scope/doctor config/fingerprint golden 逐字节不变，现有 baseline 测试 exit 0 | VC-006,VC-022 |
| FLOW-004 | dual 项目派发卡片，其 `write_face` 指向已声明额外根内路径 | TS/Python hosts 接受派发；profile 与 `mw target show` 条件打印根；probe fingerprint 仅声明时变化 | VC-007,VC-008,VC-009,VC-010,VC-011,VC-012 |
| FLOW-005 | 卡片 `write_face` 指向未声明外部路径、`..` 上跳、或额外根内 junction 指向 Engine | 派发零入队并返回现有 `write-face-outside-base` / `write-face-escape` / `write-face-read-only` | VC-009,VC-016,VC-017 |
| FLOW-006 | Worker 启动后重解析 target.yml，工具写已声明额外根内路径 / 根外路径 / Engine junction / `.git/**` | 已声明路径允许；根外、Engine 只读、`.git` 与 deny 顺序按现有规则拒绝，Engine 策略不变 | VC-013,VC-014,VC-015,VC-016,VC-017,VC-018 |
| FLOW-007 | `mw target off/clear`、`mw partition set/on/clear` 遇到顶层声明 | 写盘前 promote 到 `dual:` 块或零写入 fail-closed；迁移后声明保留在 dual 块，配置可重新读取 | VC-012 |
| FLOW-008 | 实现完成后按 AC-005 执行定向测试、只读检查、独立 review 与质量门禁 | `[VERIFY]` 证据、quality-gate-report、pm-state PASS、achieved.md 与 DONE 相位齐备 | VC-019,VC-020,VC-021,VC-023,VC-024 |

## 3. 验收判据 VC

- VC-001：v1 flat dual 顶层声明被接受，归一化根列表与 Python/TS 一致。
- VC-002：v2 `dual.additional_write_roots` canonical 声明被接受。
- VC-003：v2 `active: dual` 顶层读侧兼容；顶层与块内并存被拒绝。
- VC-004：v1 single、v2 active single/partition 的顶层声明被拒绝；parked dual 块内声明被忽略。
- VC-005：相对路径、空值、非列表、非字符串、重复、彼此嵌套、与 control/game/engine 相等或包含/被包含、junction 根指向 Engine/Game 均被拒绝。
- VC-006：env 覆盖后按 final roots 校验；未声明或 `[]` 时配置对象不新增字段。
- VC-007：TS `workspaceWriteFaceOptions().roots` 含额外根，single 仍无 roots 属性。
- VC-008：Python `write_face_roots()` 含额外根，single 仍返回 `None`，partition 不变。
- VC-009：宿主派发接受合法额外根声明；未声明外部、`..`、junction 到 Engine 使用既有拒绝码且零入队。
- VC-010：TS/Python profile 条件行逐字节一致；无声明时冻结 golden 不变。
- VC-011：Python `_probe_fingerprint` 仅声明非空时变化；doctor config 段键集不变。
- VC-012：`mw target show` 条件打印；CLI 切离 dual/迁移写盘前 promote 或零写入 fail-closed。
- VC-013：Worker `writeRoots` 从重解析的配置继承额外根。
- VC-014：Worker 允许已声明额外根内写入。
- VC-015：Worker 拒绝未声明外部路径与上跳。
- VC-016：Worker 拒绝 junction 到 Engine；`readOnlyRoots` / `read_only_allowed_roots` 与 Engine 策略文本不变。
- VC-017：短名/长名、大小写、junction 两侧 realpath+normcase 归一后身份一致。
- VC-018：`.git/**` deny 与 deny → 默认面 → 声明面顺序不变；`worker_file` 面不变。
- VC-019：文档/CHANGELOG 说明配置格式、拒绝条件、Engine 只读、Game 根不扩大、无配置兼容。
- VC-020：文档未声称 Engine 可写、自动创建目录、CLI 参数或环境变量覆盖。
- VC-021：新增 TS/Python 定向测试与现有写面、target baseline、CLI 回归测试 exit 0。
- VC-022：现有 dual/single golden、active-mode 112 例、partition profile golden 不重写且通过。
- VC-023：定向 biome / `tsgo --noEmit` / 只读 check 子命令 exit 0；不跑根 `npm run check`。
- VC-024：quality-gate-report 含 `[VERIFY]` 并逐条勾销 AC/FLOW/VC；pm-state 含 PASS；achieved.md 与 DONE 相位齐备。

## 4. 实现边界与并行拆分

按文件/模块边界并行，同一文件同一时刻只允许一个 worker：

- T-001 TS 配置与派发：`shared/target-config.ts`、`shared/workspace-write-face.ts`、`pm/task-dispatcher.ts`、新建 `test/extensions/agent-team-loop-additional-write-roots.test.ts`。不改 `worker-mode.ts` 行为，除非现有测试入口确需最小导出；不改 active-mode 表或 golden。
- T-002 Python 配置、派发与 CLI：`mw_common.py`、`autopilot/dispatch.py`、`mw.py`、新建 `test/test_additional_write_roots.py`。不改 `launcher.py` 的 worker cwd/环境注入，不改 doctor config 键集，不改现有冻结 golden。
- T-003 文档与 CHANGELOG：`packages/multi-workers/docs/dual-engine-policy.md`、`packages/multi-workers/CHANGELOG.md`、`packages/coding-agent/CHANGELOG.md`。只追加 `[Unreleased]` 子节和 dual policy 新章节，不改已发布版本段或其他会话条目。
- T-004 独立 review：只读审计 T-001/T-002/T-003 的实际 diff、测试输出与越界/junction 证据，写唯一 review 证据文件；不修改源码。
- PM 收口：运行 AC-005 定向命令，按 P-017 只跑定向 biome/tsgo 与只读 check 子命令，生成 quality-gate-report、pm-state PASS、achieved.md，调用 `advance_phase done`。不调用 `ask_decision`，不产生 `kind=decide` 行。

拒绝的扩展：新 CLI 参数、新环境变量、自动创建外部目录、读面扩展、Engine 可写、Game 根扩大、partition roots、决策协议改动、重写冻结 golden、全仓格式化。相邻但另有归属的 UBT/UE 运行时输出授权和 partition roots 不在本 key。

## 5. 风险与规避

- 其他会话已修改 `mw_common.py` / `mw.py` / `launcher.py` / `worker-mode.ts` / docs / CHANGELOG；精确 edit 前后用 `git diff` 核对本 key 改动，不覆盖他人 diff。
- PowerShell 无 BOM UTF-8 往返会损坏中文（P-001）；文档与 key 文件用 `write` / `edit` 或 Python 显式 UTF-8，写入后扫控制字符。
- 根 `npm run check` 带全仓 `--write`（P-017）；只定向格式化本次 TS 文件并跑只读类型/脚本检查。
- 派发卡类型专属项与种子最小要求（P-026/P-033）；写卡后跑 launcher 自检与 `goal.md` / `name.ext:NNN` 检查，再派发。
- Windows 8.3 短名、junction、大小写差异（P-027）；配置期 realpath 两侧归一，写入期 `canonicalize` 再归一候选路径；junction 夹具在系统临时目录并用 `rmdir` 清理。
- 配置解析器返回形状是跨 key 冻结契约（P-018）；条件展开字段，禁止给无声明配置补默认值。
