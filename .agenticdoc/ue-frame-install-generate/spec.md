# Spec: ue-frame-install-generate

> 2026-11-24 用户指出 `/mw ue-continue-develop-frame install` 的行为不符合预期：
> 它在 `Game/Plugins` 下新建一个以框架命名的目录并报“已安装/检查通过”，但 terms/testcase/gates/DESIGN
> 都不是正在开发的那个插件的规范。要求：只能在 dual 下安装、必须装进正在开发的既有插件目录、
> 真正按该插件源码生成规范（terms/testcase/gates/DESIGN）才算成功，DESIGN 由 LLM 生成后人工审核。

## §0 Goal Alignment

### spec_goal

本 key 交付“安装即绑定目标插件”的 UE 持续开发框架安装契约：dual 模式下只向已存在的 UE 插件目录安装，
安装结果区分“框架草稿”与“规范完成”，并把模块规范的生成交给当前 PM Agent 依据真实源码完成。
它服务于项目 goal 中“PM 管理 Worker 并行开发、文件驱动协调”的可用性：插件规范必须描述真实插件，
否则后续 Worker 的 Ask/回归都建立在框架自身术语上。预期收益的判定方式：同一插件安装后
`terms/testcase/gates/DESIGN` 全部指向该插件源码，人审入口 `agent/REVIEW.md` 可见，未生成时命令不再报告成功。

- 对齐：`.agenticdoc/goal.md` 的“Agent Team 协作框架 + 文件驱动协调 + 不以模板冒充业务设计”；
  与 `ue-frame-pi-install`（Pi 入口）、`ue-continue-develop-frame-name`（命令/模板命名）为后继关系。
- GC 继承：GC-1 不修改 pi 核心（扩展层调用 Python CLI）；GC-3 工具白名单与写入面不变。
- 冲突：无。`ue-frame-pi-install` 已 DONE，其“默认安装到 Game/Plugins”的默认值被本 key 收紧为必须显式 `--module`。
- 预期收益：安装命令的成功语义与插件真实规范一致，避免用户在未生成任何模块术语/设计时误以为已就绪。

## §1 功能范围

用户可见行为（终端 `mw ue-continue-develop-frame ...` 与 Pi `/mw ue-continue-develop-frame ...`）：

- `install`：未传 `--module`、目录不存在、目录内无 `*.uplugin`、非 dual、`source_roots` 无效时拒绝，零写入。
- `install`：目标已有 `agent/` 时不覆盖，只进入校验路径。
- `install`：框架安装成功但模块规范未生成时，输出草稿状态、具体缺口和下一步，退出码 3（不打印成功）。
- `install`/`verify`：terms 含落在 `source_roots` 的条目、testcase/gates 非空、DESIGN 非模板草稿且
  `design_status=ready`、`catalog.py --check` 与 `package_gate.py` 通过时，输出数量摘要与 `agent/REVIEW.md`，退出码 0。
- `verify`：新增子命令，重复使用同一判定，不写文件（除日志）。
- Pi 入口：`install` 退出码 3 时把“依据该插件源码生成 catalog.json 与 DESIGN.md，再 write/check/
  package_gate/verify”的指令交给当前 PM Agent 执行；生成条目保持 proposed，等待人审。

不在范围：模板 `agent/*` 的生成契约（catalog.json 仍是设计元数据源）、UE 引擎自动化执行、pi 核心修改。

## §2 约束

- Python 3.9+ 标准库；TypeScript 侧只做 CLI 委托与 PM 消息投递，不重复实现校验。
- 退出码语义固定：0=规范完成，3=框架已装/规范未生成，2=用法或环境非法，1=执行失败。
- 不改模板既有 schema 与门禁脚本语义；术语/用例/门禁不得由 AST 凭空推断，必须落到真实声明与已注册 UE 测试。
- 模板自带 T-ASK/G-ASK/G-DESIGN 作为框架自检条目；模块术语需额外落在 `source_roots`。
- 改动遵循仓库约定：`npm run check`、Python 子集测试；不新增依赖。

## §3 验收标准

| AC 编号 | 验收标准 |
|---|---|
| AC-001 | `install` 在缺 `--module`、目录不存在、无 `*.uplugin`、非 dual 时退出码 2，且目标目录下不产生任何文件（含 agent/、GOAL.md、DESIGN.md、AGENTS.md）。 |
| AC-002 | 对已存在的 UE 插件执行 `install`：框架文件写入成功；若 terms 无 `source_roots` 内条目或 testcase/gates 为空或 DESIGN 仍为模板草稿或 `design_status!=ready`，输出草稿 + 缺口清单，退出码 3，且不出现“完整规范包检查通过/已安装并通过”。 |
| AC-003 | `verify --module` 在 AC-002 的缺口全部补齐（含 `catalog.py --check`、`package_gate.py` 通过）时退出 0，输出 terms/testcase/gates 数量与 `agent/REVIEW.md` 路径。 |
| AC-004 | 目标已有 `agent/` 时 `install` 不覆盖模块数据（catalog.json/terms.csv/DESIGN.md 保持不变）并只做校验；Pi 入口在退出码 3 时向当前 PM 投递生成指令（含模块路径、生成项、write/check/package_gate/verify 步骤）。 |
| AC-005 | 模板 `tests/test_template.py` 与新增 `packages/multi-workers/test_ue_frame_install.py` 覆盖 AC-001/002/003；`npm run check` 与两个 Python 测试文件通过。 |

## §4 开放问题

- 终端（非 Pi）场景无 LLM：`install` 退出码 3 时打印可在模块内执行的 `agent/GUIDE.md` 流程与
  `catalog.py --discover/--write` 命令，由用户自带的 Agent 执行；本次不引入后台 LLM 调用。
- 模块术语与框架自检条目共存：本 key 保留 T-ASK，verify 只要求存在模块源码术语；若后续要纯净目录，
  需另立 key 处理 G-ASK/G-DESIGN 的迁移。

## §5 可复用资产

- `mw_common.resolve_control_root/load_target_config/workspace_root`：控制工作区与 dual Game 根解析。
- `packages/multi-workers/templates/ue-continue-develop-frame/package/agent/module.json` 的 `source_roots`：
  判定术语是否属于该插件的唯一依据。
- `deliverPmAlert(pi, text)`：已存在的“唤醒 PM 一轮”通道，可直接承载生成指令。
- `catalog.py`、`package_gate.py`、`design_gate.py`：现成的目录一致性与设计结构校验。

## §6 需规避坑点

- 不要把“package_gate 通过”当成模块规范完成：空目录/仅框架自检术语同样通过（已实测）。
- 不要在 `install.py` 里再引入第二套判定；判定集中在 `mw.py`，避免 Pi 与终端行为分叉。
- 不要覆盖已有 `agent/`：模板 install.py 对已存在目录直接报错，CLI 必须先分流到 verify。
- 不要用 `--module` 的默认值创建新插件目录；`Game/Plugins/<框架名>` 不是业务插件。
- 既有轻量 key（`ue-frame-pi-install`）证据仍有效，但默认目标路径语义已被本 key 取代，README 必须同步。
