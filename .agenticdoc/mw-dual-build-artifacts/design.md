# Design: Dual UBT build artifacts

## §0 设计前提锚定
- spec_path: `.agenticdoc/mw-dual-build-artifacts/spec.md`
- spec_locked_at: 2026-11-20T10:43:32+08:00
- ac_count: 5
- ac_ids: AC-001, AC-002, AC-003, AC-004, AC-005
- 状态：2026-11-20 用户确认三类产物目录、不含 UBT 自身重建；设计已冻结，按完整阶段推进实施。

## §1 架构选型
### D-001 路径例外而非 UBT 字符串特权
| 方案 | Pros | Cons |
| --- | --- | --- |
| 构建生成目录白名单，与角色/任务写面取交集（选择） | 可机械检查真实路径；保留现有冲突检测；不引入配置开关 | 不是任意脚本的 OS 沙箱；其它生成路径需明确确认 |
| 看到 UBT/Build.bat 字样就豁免 Engine 全树（否决） | 改动少 | 拼接源码修改、伪装名称和脚本副作用均可能越权 |
| 仅改提示，保持所有 Engine 写面拒绝（否决） | 完全不改硬边界 | 声明真实构建副作用的任务仍不能派发，造成提示与执行矛盾 |
调研：`evidence/research/spec-ubt-writes-20261120.md`、`evidence/research/spec-framework-chain-20261120.md`、`evidence/research/design-policy-boundary-20261120.md`。PM 最小 handler 实验已证实 UBT argv 本身现在就能通过，问题不是必须新增可执行入口识别器。

### D-002 最小路径范围
源码版 UBT 的已确认产物目录为 Engine 根下：
- `Engine/Intermediate/Build/**`
- `Engine/Saved/UnrealBuildTool/**`
- `Engine/Saved/Logs/**`
这里 Engine 根指 target.yml 的 engine_root（UE 仓库根），例如 D:/Dark/UnrealEngine；因此后缀包含一层 Engine。源码与现场的 SourceFileCache.bin 路径已交叉核实。
不放开 `Engine/Source`、`Engine/Build`、`Engine/Config`、任意 `Engine/Binaries`、其它 Intermediate/Saved 路径；不能修改 InstalledBuild.txt 或复制源码绕过。UBT 自身重建写入 Binaries/DotNET 不在最小范围。
允许调用现有 UBT DLL/可执行入口和标准 Build/RunUBT 包装器；不以引擎中可执行文件的位置本身判为写入。调用入口不产生独立特权，显式附带源码写入照常拒绝。包装器如果需要重建 UBT 或引擎二进制，应报告未授权路径而非静默扩大。
不启动 Editor 进程。UBT 的项目 Editor target 属于编译，不应与启动 Editor 混淆；研究报告对 Editor target 的排除建议不作为本设计限制。实际 UE 构建验证归外部业务 key。

### D-003 真实身份与任务收窄
例外目录从真实 Engine 根拼接为字面路径，不把例外目录的 junction 目标重新解释成新的可写白名单。目标/声明沿用现有 canonicalize；当 Intermediate/Build 自身或其子路径跳到 Source/外部时不能获得豁免。大小写/分隔符匹配遵循原平台模式。
例外不是任务授权。read-only role、write_face、legacy write_scope、二者交集、外部路径授权与冲突检测继续生效。不新增任务头或 target.yml 开关。

## §2 核心结构
TS/Python 各自维护镜像的三条固定构建产物后缀和一致策略提示。共享 write-face 解析器支持受控只读根的窄例外；只允许完全位于例外内的 glob，不把与例外有交集误当成被例外包含。通用 glob overlap 算法不重写；保守不支持模式继续拒绝。Engine 例外由 workspace 调用点传入，不侵入通用解析器成为 UE 特例。

## §3 模块划分与并行分析
- TS 单写者：engine-policy、workspace-engine-guard、workspace-write-face、write-face、worker-mode 及定点 TS 测试。负责 PM/Worker 提示、解析器 admission、运行时 write/edit/shell 和 detached guards。
- Python 单写者：mw_common、autopilot/write_face、autopilot/dispatch、engine_policy_probe 与 test_dual_engine_policy。负责镜像策略、真实派发 admission、冲突与 parity 输出。
- PM 串行：本 key 文档、策略用户文档、跨语言集成复核及完整 check。两代码单元共享只读契约，不同时写相同文件；Python+TS 完成后才能运行 parity 集成。已有工作树脏改动不覆盖。
SPEC/DESIGN 的 RQ-1/2 本身覆盖源事实和接线设计，复用当前并行调研，不另起重复研究。TS/Python 是同一端到端权限契约的内部实现，不拆成互相可独立上线的 key。

## §4 接口与集成
冻结接口与双侧契约：
- `engineBuildArtifactRoots(engineRoot: string): string[]` / `mw_common.engine_build_artifact_roots(engine_root: str) -> list[str]`：参数必须是已解析真实身份的 Engine 仓库根，从该根拼接三条字面例外锚点；helper 不把例外路径 realpath 成另一个授权根。
- TS/Python 固定后缀按顺序为 `Engine/Intermediate/Build`、`Engine/Saved/UnrealBuildTool`、`Engine/Saved/Logs`。
- 两侧策略原 `Engine writes:` 行改为 `Engine source writes:`（其余插值不变）。false 分支在 `Engine extension policy (mandatory):` 之前插入以下完全一致的三行：
  1. `UBT builds: allowed without enabling Engine source writes. Build-generated files, caches and logs are writable only under Engine/Intermediate/Build/**, Engine/Saved/UnrealBuildTool/** and Engine/Saved/Logs/** (relative to the configured Engine root; subject to task write_face/write_scope).`
  2. `UBT build permission does not allow rebuilding UBT itself or writing other Engine/Binaries paths, changing Engine source/build/config files or InstalledBuild.txt. A command name is not a write exemption.`
  3. `Static command guards are not an OS sandbox. Keep detached run_dir outside Engine unless it is an explicitly permitted build-artifact path; report any other required Engine write.`
- `WriteFaceParseOptions.readOnlyAllowedRoots` / `parse_write_face(..., read_only_allowed_roots=...)`：无此参数时维持原行为。仅当每条与只读根相交的展开 glob 都以某个允许目录的完整字面段序列为前缀才通过；通配父段、宽 Engine/**、无法判定模式不通过。
- workspaceWriteFaceOptions 与 Python dispatch 从 dual/engine_writable=false 的真实配置派生例外；其他模式为空。
- Worker runtime 从同一 workspace 结果携带只读根和例外；先只读根检查（例外不命中仍拒绝），再角色/任务写面。PM engineWriteBlockReason 同一归一与路径判据。detached 继续走现有守卫而非额外特权。

## §5 Function Flow
```mermaid
graph TD
    A["PM write edit shell detached"] -->|target found| C["Canonical workspace judgement"]
    B["Worker dispatch card"] -->|declared face| D["Canonical face admission"]
    D -->|wide source or unknown| X["Reject read only"]
    D -->|narrow artifact or Game| E["Conflict check"]
    E -->|overlap| Y["Reject conflict"]
    E -->|clear| F["Worker write edit shell"]
    F -->|target found| C
    C -->|source or alias escape| X
    C -->|artifact or other authorized path| G["Role and task intersection"]
    G -->|outside declared authority| Z["Reject scope"]
    G -->|inside authority| H["Allow existing UBT invocation or target"]
```
### 必要功能路径
| ID | 真实入口或触发 | 可观察结果 | VC |
| --- | --- | --- | --- |
| FLOW-001 | PM/Worker dual profile 渲染 | 构建允许且源码仍只读，TS/Python 相同 | VC-001 |
| FLOW-002 | 两语言真实派发，声明精确产物目录 | admission 通过，task 保留写面 | VC-002 |
| FLOW-003 | 派发宽 Engine/Game 父目录 glob | read-only 拒绝，未入队 | VC-003 |
| FLOW-004 | PM/Worker 直接及 shell 产物路径 | 仅配置+角色+任务授权交集内允许 | VC-004, VC-006 |
| FLOW-005 | PM/Worker 源码修改、复制、伪装 UBT、junction | 拒绝，guard reason 明确 | VC-005 |
| FLOW-006 | PM bash/detached 合法 UBT 调用及附带源码重定向 | 调用不因 executable 位于 Engine 被拒；附带写仍拒 | VC-005, VC-007 |
| FLOW-007 | 重复并行声明同一产物、只读角色、收窄 scope 或非 dual | 冲突或越权拒绝，其它原行为不变 | VC-003, VC-006 |
| FLOW-008 | 最后一批源码编辑后的检查与交付 | 定点测试和 check 真日志，明确未部署/未编译 UE | VC-008 |

## §6 Coverage Matrix
| 功能点 | 正常 | 边界 | 失败 | 层级 |
| --- | --- | --- | --- | --- |
| 策略镜像 | dual false | true/single/partition | 不允许源码 | L1 |
| 派发 | 精确三个产物目录 | Game+产物组合 | 宽 glob、冲突、junction | L2 离线真实派发 |
| 运行时 | write/edit/shell 产物 | Windows case、根别名、缺失后缀 | Source/Build/Config/Binaries、逃逸、scope | L1 + handler integration |
| 命令 | dotnet UBT、Build 包装 | 引号/空格路径、项目 Editor target | 附带源码写、复制、伪装 | L1 + handler integration |
| 验证交付 | 定点测试、npm run check | 共享树快照 | 真实记录失败，不冒充通过 | L0/L1/L2 |

## §7 Verification Contract
VC-001: dual false 的 TS/Python 提示完全一致且包含 UBT 允许、三条目录与源码禁止；true/single 保持相应权限。
Layer: L1; Output: [VERIFY] VC-001: policy_parity=PASS; Source: AC-001
VC-002: TS admission 与 Python 真实 dispatch 对三条例外的精确文件及 glob 均通过并保留写面。
Layer: L2; Output: [VERIFY] VC-002: artifact_dispatch=PASS; Source: AC-002
VC-003: 宽 Engine/**、包含 Engine 的 Game/**、不支持的宽模式拒绝；同产物写面并发仍为 conflict。
Layer: L2; Output: [VERIFY] VC-003: broad_and_conflict=PASS; Source: AC-002, AC-004
VC-004: PM/Worker 的 write/edit/shell 对合法例外目标通过，但例外并不越过 task 权限。
Layer: L1; Output: [VERIFY] VC-004: artifact_runtime=PASS; Source: AC-002, AC-003
VC-005: Source/Build/Config/Binaries、InstalledBuild.txt、显式复制或 UBT 名称伪装源码写、例外根/子路径 junction 逃逸全部拒绝。
Layer: L1; Output: [VERIFY] VC-005: source_and_alias_denied=PASS; Source: AC-003
VC-006: 单/partition、engine_writable=true、只读角色和 write_scope 交集行为不扩大。
Layer: L1; Output: [VERIFY] VC-006: boundary_preserved=PASS; Source: AC-004
VC-007: PM bash/detached 和 Worker shell 的标准 UBT 调用不被 Engine 路径误判，显式附带源码写仍阻断。
Layer: L1; Output: [VERIFY] VC-007: command_guards=PASS; Source: AC-003, AC-004
VC-008: 最后编辑后定点测试通过；完整 npm run check 在受控快照真实执行，失败如实归属。文档明确非 OS 沙箱、未部署、未验证真实 UE 构建。
Layer: L0/L1/L2; Output: [VERIFY] VC-008: checks_and_delivery=PASS（仅所有必要检查真通过时）; Source: AC-005

## §8 AC → VC 映射表
| AC ID | 对应 VC |
| --- | --- |
| AC-001 | VC-001 |
| AC-002 | VC-002, VC-003, VC-004 |
| AC-003 | VC-004, VC-005, VC-007 |
| AC-004 | VC-003, VC-006, VC-007 |
| AC-005 | VC-008 |

## §9 非功能实现方案
不新增依赖或配置项。例外数量固定为三，解析器只做确定性字面前缀包含检查，保留原 overlap 状态机及锁。static shell guard 不负责观察 UBT 内部全部写；不把 allow 表述为 OS 级强制隔离。测试使用临时工作树和假工具，不启动真实 provider/UE。

## §10 决策记录
D-001 路径窄例外，否决字符串特权与提示单改；D-002 仅三条构建目录，UBT 编译与启动 Editor 分离；D-003 真实 Engine 根派生字面例外，并保留角色/任务交集。两份研究已回读，其建议并非自动获批：不采用新增 target.yml/build_entry 配置，不把真实 UBT 进程副作用说成受工具扫描强制隔离，不把项目 Editor target 当成启动 Editor。用户已确认范围；冻结上述接口，进入 PLAN。
