# dual 模式 UE 部署与验证（mw ue-deploy）

## 适用范围

`mw ue-deploy` 用于 dual 工作区：控制区保存源码权威，游戏根保存部署镜像。PM 在控制区复核可读差异、生成计划，再经唯一部署入口 `mw ue-deploy execute` 写入镜像并验证；不得把游戏根镜像当作第二份源码权威。若需 UE 5.9 基底下的 Unreal MCP、Agent Skill 与 `E2EAcceptanceTests` 全链路开发指引，见 [dual-ue59-dev-guide.md](dual-ue59-dev-guide.md)。

本指南采用 **A 方案（规约层约束）**：任务卡 `write_face` 声明控制区源码，不再直接声明游戏根部署路径；所有游戏根部署只经 execute。这不表示宿主 write-face 已硬拦游戏根写入，也不新增 `target.yml` 解析规则、不改 UE 编译命令、不自动改写其他 dual 项目配置。

前置条件：已有显式 dual 配置、有效游戏根与 `.uproject`、已配置的 toolchain 命令。版本控制模式唯一跟随项目 `.agenticdoc/target.yml` 的 `vcs` 字段（未配置时默认 `p4`；在项目 pi 窗口用 `/mw target vcs p4|git|none` 或 CLI `mw target vcs` 一键切换，无需重填路径）：

- **`p4`（默认 / P4 CL）**：需要可用的 P4 工作区。CL 按功能/任务动态管理，不再把固定 CL 写死在静态配置中：传 `--cl <编号>` 时复用已有编号 pending CL；未传 `--cl` 且有实际变更时，`execute` 自动经 `p4 change -i` 创建新的编号 pending CL（可用 `--cl-desc` 指定描述）。**永远不要主动 `p4 submit`**。
- **`git`**：游戏根镜像须位于有效 Git 仓库内；可选配置预期分支（`branch` / `--branch`）和是否暂存（`stage` / `--stage`）。**永远不要主动 `git commit` / `git push`**，也无需创建 P4 CL。
- **`none` / `local`（本地隔离）**：无外部 VCS 依赖，跳过所有 P4/Git 命令，完整保留冻结计划、reconcile 闸、备份、原子写入读回、toolchain 验证与 history 留证；无需创建 CL 或配置 Git。

## 配置

控制区的机器本地文件 `<control>/.mw/ue-deploy.json`：

```json
{
  "source": "Plugins/AssetsGate",
  "mirror": "Plugins/AssetsGate",
  "toolchain": "build_editor",
  "include": ["Source", "AssetsGate.uplugin", "Config", "Docs"]
}
```

| 字段 | 含义 |
| --- | --- |
| `source` | 控制根下的相对源码树；例如 `E:/MWWS/AssetsGate/Plugins/AssetsGate`。 |
| `mirror` | 游戏根下的相对部署树；例如 `D:/Dark/DarkGame/Plugins/AssetsGate`。 |
| `toolchain` | 既有 `.agenticdoc/target.yml` 中的 toolchain 命令名，不是构建目标名；示例名不能代替真实配置。 |
| `cl` | 可选（仅 `p4` 模式，不建议写死固定值）：留空时 `execute` 自动新建 pending CL 或按次通过 `--cl <编号>` 复用。 |
| `branch` | 仅 `git` 模式有效：可选，要求镜像所在 Git 仓库当前处于该分支（拒绝 detached HEAD 或错误分支）。 |
| `stage` | 仅 `git` 模式有效：可选布尔值（默认 `false`）；为 `true` 时写入镜像后执行 `git add -- <files>` 并核对暂存态，绝不 commit/push。 |
| `include` | 相对于 source/mirror 的对比白名单；示例各项为文件或目录，不代表整个游戏仓均被纳入。 |

`vcs` 不在 `ue-deploy.json` 中重复配置，统一在项目 `.agenticdoc/target.yml` 通过 `/mw target vcs p4|git|none` 设置。该 JSON 是机器本地文件，**不纳入版本控制提交、不计入产品修改面**；`.agenticdoc/` 也属于过程状态。在 `p4` 模式下源码与产品文件的全部修改仍须纳入 CL，不能借白名单漏掉本轮改动。配置由项目所有者按实际路径准备，不自动迁移任何项目的 `target.yml`。若 toolchain 未配置，先由项目所有者确认逐字命令并配置，不能以跳过验证代替。

路径按真实规范身份校验；source/mirror 必须为各自根内已存在的目录。越界 `..`、mirror 指向引擎、控制根与游戏根互相嵌套等不安全输入拒绝执行。`Binaries` / `Intermediate` / `Saved` / `DerivedDataCache` / `.git` 不纳入部署清单；include 不是 glob 表达式。

## 四个子命令

终端形式为 `mw ue-deploy <action> --project <control> [flags]`。pi PM 窗口形式为 `/mw ue-deploy <action> [flags]`，窗口附加当前控制根；路径含空格时加双引号。以下 `<control>`、`<plan-id>`、`<history-id>` 均为待替换占位符。

| 子命令 | flags 与输出 | 读写性质 | 退出码 |
| --- | --- | --- | --- |
| `diff` | `[--cl <CL>] [--branch <name>] [--stage] [--json]`；终端另支持 `--stat` 只看统计（pi 包装不透传该 flag，窗口看默认文本统计即可）；输出 added / removed / modified / identical 的 stat、文本 unified diff，或含 `roots` / `vcs` / `files` / `cl_missing` 的 JSON。二进制只出 stat；EOL 差异不算修改。`p4` 模式下指定 `--cl` 时只读核对 `p4 opened -c <CL>`。 | 零文件写入，不部署、不创建 CL。 | 0 = 查询成功（有差异也为 0）；1 = 配置、路径或查询失败。 |
| `plan` | `[--cl <CL>] [--branch <name>] [--stage] [--toolchain <name>] [--json]`；由当前 diff 冻结文件 before/after 哈希、`diff_sha256`、`vcs`（来自 `target.yml`）、`toolchain`、`cl`、`branch`、`stage`、`created_at`，返回 plan id 与路径。 | 只写控制区 `.mw/ue-deploy/<id>/plan.json`，不写游戏根。 | 0 = 计划生成；1 = 生成失败。 |
| `history` | `[--limit N] [--json]`；读取 `.mw/ue-deploy/history.jsonl` 的最近记录，默认 20 条，0 表示空结果；在有效 dual/部署配置下，台账不存在时返回空台账。 | 零文件写入，不因空台账创建文件。 | 0 = 查询成功（包括空台账）；1 = 读取失败。 |
| `execute` | `--plan <id> [--cl <CL>] [--cl-desc <text>] [--branch <name>] [--stage] [--toolchain <name>] [--reconcile-from <history-id>] [--json]`；`p4` 模式下未提供 `--cl` 时自动经 `p4 change -i` 创建新的编号 pending CL；若 `plan` 未冻结 `cl` 也可在 `execute` 传入 `--cl` 复用。 | 唯一镜像写者；控制区留备份、验证工件与 history，按项目 VCS 模式处理 P4 归属（含按需新建 pending CL）或可选 Git 暂存，绝不提交。 | 0 = 完整链通过；1 = 任一步失败，绝不报就绪。 |

参数语法错误按 CLI 用法诊断处理（通常 exit 2）；业务失败按上表 exit 1。`--json` 只是输出格式，不是确认或跳过验证的授权。

建议顺序：

```text
# 切换项目级 VCS（在项目 pi 窗口内一键设置，无需重填路径）
/mw target vcs p4|git|none

# P4 CL 模式（默认；不传 --cl 自动建 pending CL，传 --cl 复用已有 CL）
/mw ue-deploy diff --json
/mw ue-deploy plan --toolchain <已配置命令名>
/mw ue-deploy execute --plan <plan-id> --cl-desc "功能描述" --json

# Git 模式（先 /mw target vcs git；可选 --branch 与 --stage）
/mw ue-deploy plan --branch <分支名> --stage --toolchain <已配置命令名>
/mw ue-deploy execute --plan <plan-id> --branch <分支名> --stage --toolchain <已配置命令名> --json

# 本地隔离模式（先 /mw target vcs none，无需 CL 或 Git）
/mw ue-deploy plan --toolchain <已配置命令名>
/mw ue-deploy execute --plan <plan-id> --toolchain <已配置命令名> --json
```

先看文本 diff 再核准计划；哈希不是人工代码评审的替代品。计划有效期为 24 小时，已建立执行 run 的计划只能尝试一次，失败后也须重新 plan；执行时有效 roots/toolchain/vcs/CL/branch/stage/include 必须与冻结计划一致，不能在冻结后切换 VCS 模式、CL、分支、暂存策略或构建命令。PM 复核 diff 并经 `plan` 冻结后，可直接通过终端 `mw ue-deploy execute` 或 pi `/mw ue-deploy execute` 自行执行部署（无论有无交互 UI，无需人工弹窗确认）；窗口只是固定 argv 薄包装，Python 侧仍严格校验冻结计划、漂移、reconcile 闸与工具链验证，且绝不主动 `p4 submit` / `git commit` / `git push`。

## execute 验证链

1. **plan 校验**：加载冻结计划，核对哈希、文件清单与时间戳/有效期；手改、过期或损坏立即失败。
2. **重算 diff**：重新读取 source 与 mirror，按 EOL 归一化哈希检查是否与冻结计划一致；漂移即停止，不能在旧计划上继续部署。
3. **reconcile 闸**：游戏根值不符合计划 before 哈希、或存在无可信基线的镜像改动时拒绝。`--reconcile-from` 只接受本工具 history 的成功记录；不是任意文件、手写哈希或强制覆盖开关。查清镜像修改来源后重新 diff/plan，不能将镜像改动悄悄反向覆盖源码。
4. **备份 / temp / 读回**：在控制区 `.mw/ue-deploy/<plan-id>/before/` 备份镜像，临时文件写入后原子替换，逐文件读回并核对计划 after 哈希；备份或读回失败即停止后续步骤。
5. **VCS 处理（按模式分支）**：
   - **`p4`**：按文件状态执行 edit/add/reopen，并用 `p4 opened -c <CL>` 核对全部改动均在目标编号 CL 中；缺项立即失败。
   - **`git`**：写入前先校验镜像处于有效 Git 工作树且满足预期分支（若配置 `branch`）；写入后若配置 `stage=true` 则执行 `git add -- <files>`，并用 `git status --porcelain=v1 -z` / `git ls-files` 核对全部改动未被 `.gitignore` 吞掉且符合暂存要求；绝不 `commit` 或 `push`。
   - **`none` / `local`（本地隔离）**：跳过所有 P4/Git 命令，直接进入 toolchain 验证。
6. **真实 toolchain 入口**：调用 `mw ue-toolchain targets --project <control>` 现查 UE 目标，再调用 `mw ue-toolchain run <name> --project <control> --out <本轮 run 目录>`，使用既有模板逐字渲染命令，并以 `--watch <file>` 监测验证期间源码漂移，不复制另一套编译判断逻辑。
7. **合并 verdict 与 history**：只有目标发现、命令执行、错误签名扫描及 watch 检查全部通过才记录成功。`configured: none`、非零退出码、`error C` / `LNK####` / `error :` 错误签名、`--watch` 漂移任一出现均为失败，**不报就绪、不写成功行**；已建立 run 目录的失败保留失败 history。

toolchain 工件沿用既有契约：`cmd.txt`（逐字命令）、`run.log`（UTF-8 合并日志）、`exit.txt`、`errors.txt`、`meta.json`。从 execute 返回的留证目录读取实际工件；不要用终端摘要替代日志，也不要自写证据一致性/哈希对账脚本冒充宿主验证。

非 dual、缺配置、非法路径或计划漂移应在部署前 fail-closed。部署中途或 toolchain 失败可能发生在镜像已经写入之后；**失败不等于自动回滚、镜像未变或 CL 已清空**。保留备份、失败日志和 pending CL，由 PM 复核现状后按授权修复并重新生成计划，不盲目重跑或手工绕过唯一部署入口。

## 版本控制模式（P4 CL / Git / 本地隔离）

### P4 CL（`vcs: p4`，默认）

- **一定要有编号 pending CL，包含所有修改，永远不要主动提交**。CL 按功能/任务管理，不固定写死在配置中：已有同功能 pending CL 时传 `--cl <编号>` 复用；未指定 `--cl` 且本轮有实际变更时，`execute` 自动经 `p4 change -i` 创建新的编号 pending CL（可用 `--cl-desc` 指定描述），绝不自动提交。
- 开工先检查是否已有同功能 pending CL；不复用 shelved CL，不留在 default CL。随工作更新描述，并将错放的文件 reopen 到正确编号 CL。
- 机器部署写操作仅限 `p4 change -i`（仅新建 pending CL）、`p4 edit` / `p4 add` / `p4 reopen -c <CL>`；`p4 opened -c <CL>` 是只读归属核对。**禁止主动运行 `p4 submit`**；无自动 submit、shelve、sync、delete 或 revert 步骤。
- 对 `removed` 项，execute 不调用 P4 delete：只有已按项目授权在目标 CL 中打开为 delete / move-delete 的文件才允许清理镜像，否则拒绝；不能将 removed 分类理解成自动取得删除授权。
- CL 必须覆盖本轮所有产品修改，不只是工具刚复制的几个文件。游戏根与控制区的具体 P4 映射由项目管理，不因部署镜像而产生第二份源码权威。
- 引擎修改与项目修改按项目规则拆 CL；Dark 现行规约要求引擎描述英文、项目描述中文。这是项目级约定，不是框架自动分 CL 或生成描述的功能。

### Git（`vcs: git`）

- 镜像目录必须位于有效 Git 工作树内；可选在 `ue-deploy.json` 或 CLI 指定 `branch` / `--branch` 核对当前分支（detached HEAD 或分支不匹配均在写入前 fail-closed）。
- 默认写入镜像后保留在工作区未暂存状态，并用 `git status --porcelain=v1 -z` / `git ls-files` 核对全部改动未被 `.gitignore` 忽略；指定 `stage: true` 或 `--stage` 时额外执行 `git add -- <files>` 并核对暂存态。
- 封闭 Git 命令表仅允许 `rev-parse` / `status` / `ls-files` / `add`。**禁止主动 `git commit`、`git push`、`git reset`、`git checkout` 或 `git clean`**。无需创建 P4 CL。

### 本地隔离（`vcs: none` 或 `vcs: local`）

- 适用于无外部 VCS 或本地离线隔离验证的 dual 项目；`local` 规范化为 `none`。
- 跳过全部 P4 与 Git 命令，但仍强制执行冻结计划、`diff_sha256`、24 小时有效期、reconcile 闸、`before/` 备份、原子写入读回、`mw ue-toolchain` 验证与 `history.jsonl` 留证。无需创建 P4 CL 或配置 Git。

## 与 dual-toolchain-practice-guide.md 的对应关系

来源：[dual-toolchain-practice-guide.md](dual-toolchain-practice-guide.md)。该文保留历史实测参数与出处，不能直接把示例路径照搬到另一项目。

| 指南位置 | 本部署链的对应要求 |
| --- | --- |
| §2.1 targets | 通过 `mw ue-toolchain targets` 从游戏根 `Source/*.Target.cs` 现查目标名，勿猜；命令配置名与 UE target 名不是一回事。 |
| §2.2 逐字命令 | toolchain 使用项目已确认的 wrapper/构建模板；不重排参数、不另造直接编译捷径。 |
| §2.3 错误签名双判 | 退出码必要但不充分；exit 0、错误签名 0、watch 无漂移共同成立才成功。历史差分基线不能豁免 execute 的失败判定。 |
| §4.2 证据目录 | 一次运行一个目录，保留逐字命令、完整 `.log`、退出码、机器判定；部署 run 关联 toolchain 五件工件，若另有 Editor 会话仍按原指南留证，不由 execute 自动完成。 |
| §5.5 EOL 归一化哈希 | 使用 EOL 归一化 SHA-256 判内容同异，避免 CRLF/LF 造成假漂移；可独立用 `mw ue-toolchain hash <file>...`，无需为恢复行尾改源码。 |
| §9.B 通用固化 | 部署入口统一为 `mw ue-deploy execute`，验证复用 `mw ue-toolchain`；§9.A 的项目参数、模态窗和夹具约定仍逐项目确认，不自动迁移。 |

## UE Game 开发经验摘要

### 通用

- 编译/构建先经 `mw ue-toolchain targets` 确认目标，再经 `mw ue-toolchain run <name> --out <run dir> --watch <file>` 执行已确认命令并留证；不将复制成功等同于构建或运行成功。
- 退出码与错误签名双判，源码 watch 漂移也判失败；`configured: none` 必须补齐配置后再验证，不能跳过。
- 源码哈希先 EOL 归一化；人工复核看 unified diff，二进制只给 stat，不强行解码。
- 每次独立留证目录保留命令、完整日志、退出码、错误与 meta；失败尝试也留档。编译/链接通过不等于 UHT、编辑器加载、交互与游戏功能均已验证，报告须列未覆盖项。
- 部署前 reconcile，部署中备份、temp 原子替换、读回核对；失败时保留真实状态，不报就绪。通用机制由 ue-deploy 承担，不能继续把项目自写脚本作为绕过入口。

### 项目级（只读引用与待同步事项）

以下是现状来源，不是本 key 修改过的外部文件，也不是框架自动行为：

- `D:/Dark/AGENTS.md`：铁律为「任何被变更的文件必须出现在 P4 changelist」。
- `D:/Dark/DarkGame/Docs/always-rules/vcs.md`：开工先查同功能 pending CL、必要时创建编号 CL、不得使用 default CL；随阶段纳入所有改动、更新描述；引擎与项目拆 CL、排除构建/缓存目录等按该项目规则执行。
- `E:/MWWS/AssetsGate/AGENTS.md`：插件开发与 CL 约定。插件源码权威在控制区 `E:/MWWS/<项目>/Plugins/...`，`D:/Dark/DarkGame/Plugins/...` 只是部署镜像，任务卡写控制区源码面，不直接写游戏根部署面。
- `E:/MWWS/AssetsGate/tools/build_direct.py`：只读参考其 reconcile / 备份 / 读回实践。它的直接 compile/link 是需显式授权的诊断路径，不等同 UBT/UHT 或 Editor 加载验证；不得将旧脚本的部署用法视为本规约之外的第二条入口。

**项目级待同步事项**：`vcs.md` 现有「提交」节允许 `p4 submit -c <CL>`，与「永远不要主动提交」硬规则冲突。本指南仅标记冲突，不把该命令作为可执行建议；由项目所有者决定如何同步外部规约，本 key 不自动改写。各项目仍需由所有者确认 toolchain 模板、部署白名单、CL 归属和旧脚本使用边界；本 key 不修改 `D:/Dark/**` 或 `E:/MWWS/**` 的现有文件，也不自动改写它们的 `target.yml`。
