# dual 模式 UE 5.9 增量开发与验收指引（Unreal MCP / Agent Skill / UEVerifyBridge / E2EAcceptanceTests）

> **定位**：本文是 **UE 5.9 增量参考页**，仅供人工或深度排查时查阅（不要求 Agent 每轮常驻读取；Agent 日常按需加载托管 skill `ue-dual-verify` 与 `ue-editor-ui` 即可，避免上下文税）。
> 三根拓扑、部署与 VCS 规范见 [ue-deploy.md](ue-deploy.md)；引擎只读边界见 [dual-engine-policy.md](dual-engine-policy.md)；底层构建/BuildMode 安全边界见 [dual-toolchain-practice-guide.md](dual-toolchain-practice-guide.md)。

---

## 1. UE 5.9 Unreal MCP 接入与边界

UE 5.9 在 Editor 进程内原生提供 Streamable HTTP MCP Server（默认本机回环 `http://127.0.0.1:8000/mcp`，默认自启并开启 All Toolsets；启动后从当次日志核对 `Starting MCP server`、监听地址/端口及进程命令行 `uproject`，避免多实例串台）。

### 1.1 按需披露协议（省上下文的核心）

搜索模式下禁止把全量工具表塞进提示词，严格按需四步调用：

| 步骤 | UE 5.9 元工具调用 | 说明 |
| --- | --- | --- |
| 1. 查工具集 | `list_toolsets {}` | 获取当前实例实际注册的工具集名 |
| 2. 查工具列表 | `describe_toolsets {"toolset_names":["..."]}` | 默认省略 schema，按需加 `"include_schemas":true` |
| 3. 查精确 schema | `describe_tools {"tool_names":["Toolset.Tool"]}` | 仅对要调的工具取入参 schema |
| 4. 执行 | `call_tool {"toolset_name":"...","tool_name":"...","arguments":{...}}` | 外层路由，内层才是业务参数 |

- 会话失效或 Editor 重启收到 `404` 时重新握手并重新发现，勿盲目重放结果不明的写操作。

### 1.2 双源权威与物理锁互斥

- **双源权威**：Unreal MCP 运行在 **Game 根 Editor 进程**。适合场景/Actor/蓝图/材质/UMG 探测、视口截图取证与活体测试；**禁止**绕过控制区源码权威去直接维护插件 C++ / `.uplugin`。经 MCP 改动的 `.uasset` / `.umap` / `.ini` 必须纳入项目 VCS（P4 pending CL 或 Git 工作区，绝不主动 submit/commit），属于源码权威的配置须同步回控制区。
- **物理锁协同**：`mw ue-build` 与 `mw ue-verify` 共享物理目标锁并检测存活 `UnrealEditor.exe` / `UnrealEditor-Cmd.exe`。调用前先跑 `mw ue-verify status --project <control_root> --json`；需要重新部署编译或执行 `mw ue-verify` 前，先保存并优雅退出当前 MCP Editor 实例。

---

## 2. Agent Skill 双层分工（控制上下文税）

保持 **2 个正交的 MW 托管 dual skills**（`ue-editor-ui`、`ue-dual-verify`，由 `mw target skills-sync` 同步，可通过 `.agenticdoc/dual-skills.json` 收敛为 `"control"`），不额外拆碎托管 skill 增加常驻元数据税：

| 层级 | 载体与发现 | 职责边界 |
| --- | --- | --- |
| **MW 托管层**（`.agents/skills/`） | `ue-dual-verify`、`ue-editor-ui` | 跨仓库工程纪律：`mw ue-deploy` / `ue-build` / `ue-verify`、物理锁、VCS、UI 验收与 `mw_lite.py check` 挂接。 |
| **UE 5.9 引擎层**（Toolset Registry / Asset Registry） | 通过 `ToolsetRegistry.AgentSkillToolset` 的 `ListSkills` / `GetSkills` 按需读取（如 `/Skills/Engine/unreal-log-triage`、`/Skills/UEVerifyAgent/verify-change`、`/Script/UEVerifyToolset.UEVerifyUISkill`）；自定义可用 `UAgentSkill`（C++）、`@agent_skill` + `unreal.AgentSkill`（Python）或 `SKILL.md` | Editor 内领域操作规则与自定义 `UToolsetDefinition`（`UFUNCTION` `AICallable`）编排。 |

- **开发自定义 Toolset / AgentSkill 插件**：控制区编码 → 开发期 `RunUAT BuildPlugin` 隔离编验 → `mw ue-deploy` → `mw ue-build` → 启动 Editor 用 `list_toolsets` / `ListSkills` 实测。

---

## 3. `UEVerifyBridge` 接入与 UI/状态自验

`UEVerifyBridge`（独立仓库 `E:/MWWS/UEVerifyBridge`）面向 dual 模式提供不依赖 Computer Use 的原生自验工具包与可选 Editor 插件（零引擎源码修改，天然兼容 `engine_writable: false`）。

### 3.1 消费方控制区接入（无需改游戏根或 MW 安装）

在消费者 **MW 控制区**（路径不含空格）执行：

```powershell
$kit = 'E:/MWWS/UEVerifyBridge/ueverify.py'
python -X utf8 $kit doctor                 # 检查 MW、dual 配置、busy、可选 Bridge DLL 与 build-mismatch
python -X utf8 $kit install --project .    # 一次性在控制区 AGENTS.md 顶部写入引用段落（停用用 uninstall）
python -X utf8 $kit probe                  # 独立隔离进程探针（验证工程身份、AgentSkillToolset、技能与资产查询）
python -X utf8 $kit probe --bridge         # 若项目已部署编译 UEVerifyBridge 插件，额外校验 UEVerifyToolset
```

### 3.2 开发后自验与证据收口

```powershell
# 1. 变更观察点提示（仅关键词启发，始终返回 unverified，需结合源码确认）
python -X utf8 $kit plan "新增 SDockTab，点击按钮保存设置"

# 2. 内置探针验收（底层直接调用 mw_lite.py check + mw ue-verify editor，隔离 -UserDir + 回环 MCP 端口）
python -X utf8 $kit check --key <key> --ac AC-001 --tab <TabName> --widget <WidgetType> [--bridge] [--watch <file>]
python -X utf8 $kit check --key <key> --ac AC-002 --asset /Game/Path/Asset.Asset [--watch <file>]

# 3. 本地收口记录（写入 .agenticdoc/<key>/evidence/ueverify/，不改变 MW 判定）
python -X utf8 $kit report --key <key> --use auto --effect tab --actual verified --cleanup restored --gap none
```

- **边界与禁区**：
  - `--tab` 仅适用于内容类型唯一的全局无副作用面板（校验 `0 -> 1 -> 0`）；`--asset` 仅校验干净测试资产独占开关与脏态恢复。
  - **禁止在用户常驻 Editor 会话直接执行 `change_driver.py`**（它会退出编辑器）。
  - 点击回调结果、保存重载、PIE、复杂业务流与视觉回归仍走 `E2EAcceptanceTests` 或专用驱动脚本，并经 `mw_lite.py check` 绑定证据。

### 3.3 可选插件 `UEVerifyToolset`（Slate 自省、窗口截图与语义交互）

当项目将 `Plugins/UEVerifyBridge` 合入控制区并经 `mw ue-deploy` + `mw ue-build` 部署编译后：
- 默认关闭注册；启动传 `-UEVerifyToolset` 或在控制台执行 `UEVerify.Toolset.Enable 1` 开启，暴露 6 个工具：`Ping`、`DumpSlate`、`CaptureWindow`、`DriverAction`、`CaptureStatus`、`CancelCapture`（以及原生技能 `/Script/UEVerifyToolset.UEVerifyUISkill`）。
- 控件语义交互需额外传 `-UEVerifyDriver`，仅按唯一非空 `driver_id`（`FDriverMetaData::Id`）操作，**严禁操作系统级模拟键鼠或坐标点击**。
- 截图与元数据默认落盘 `Saved/UEVerify/<实例 GUID>`，需长期留证的产物须及时归档至 `.agenticdoc/<key>/evidence/`。

---

## 4. `E2EAcceptanceTests` 端到端验收闭环

### 4.1 验收分层

| 层级 | 载体与入口 | 适用时机 |
| --- | --- | --- |
| **L1 单元 / Spec** | `mw ue-verify automation`（默认 `-NullRHI` + `bRunPipInstallOnStartup=False`） | 中间 `coding` 卡快速正反例回归 |
| **L2 `E2EAcceptanceTests`** | 项目内 `E2EAcceptanceTests` 套件（Automation / FunctionalTest / MCP 工具链 E2E），经 `mw ue-verify automation --filter "<Filter>"`（涉及渲染/视口加 `--no-null-rhi`） | 竖切收口主验收、跨子系统契约闭环 |
| **L3 有头交互 / UI / 视觉** | `mw ue-verify editor`（`-ExecCmds="PY <driver>"`，禁用 `-ExecutePythonScript`）或 `UEVerifyBridge`（`check` / `DumpSlate` / `CaptureWindow`）或活体 Unreal MCP + 视口截图 | Slate 面板交互、窄窗布局、模态窗（`WM_CLOSE`）、`0xC0000142` 加载期排雷 |
| **L4 独立打包** | UE Gauntlet | 仅当需求明确要求 Cooked/Packaged/多端联调时 |

### 4.2 本机 `E2EAcceptanceTests` 现场定位与证据绑定

1. **现场现查，禁猜 Filter**：在控制区或 Game 根 `Source/`、`Plugins/` 定向检索 `E2EAcceptanceTests`，确认精确 Automation Filter 前缀、依赖插件（`FunctionalTestingEditor` / `PythonScriptPlugin` / `UnrealMCP` / `UEVerifyBridge`）及是否需 `--no-null-rhi`。
2. **挂接 `mw_lite.py check`**：
   ```powershell
   python <MW_DIR>/mw_lite.py check --project <control_root> --key <key> --ac AC-001 -- `
     python <MW_PY> ue-verify automation `
       --project <control_root> `
       --filter "<ExactE2EAcceptanceTestsFilter>" `
       --out <control_root>\.agenticdoc\<key>\evidence\e2e-acceptance `
       --key <key> `
       --wait-build build_editor `
       [--no-null-rhi] `
       [--watch <critical_source_file>] `
       --timeout 600 --json
   ```
3. **Fail-Closed 红线**：`no-tests-matched`（0 命中）、任一用例失败、UE 致命错误签名、`--watch` 漂移、`0xC0000142`、`Cmd: PY != 1`、或超时后进程树退出未确认（`cleanup_confirmed=false`）均判失败，严禁报就绪。
4. **中间卡与收口卡分离**：中间卡用 `RunUAT BuildPlugin` 或最小 `E2EAcceptanceTests` 子集验证；竖切收口先完成源码 diff 复核，再统一部署构建并执行一次全量 `E2EAcceptanceTests` + 必要 `UEVerifyBridge`/有头视觉留证（标准五件套：`cmd.txt` / `run.log` / `exit.txt` / `errors.txt` / `verdict.json` + `report/index.json`）。
