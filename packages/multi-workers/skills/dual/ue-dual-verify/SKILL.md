---
name: ue-dual-verify
description: Atomic CLI workflow for dual-mode Unreal Engine (UE 5.9 baseline) development: build queue (mw ue-build), headless Automation/E2EAcceptanceTests and headed Editor verification (mw ue-verify), deployment mirror sync (mw ue-deploy), UEVerifyBridge self-verification, Unreal MCP / AgentSkill boundaries, and mw-lite AC evidence binding. Use whenever building, deploying, or verifying a dual-mode UE project without Computer Use.
---

# Dual 模式 UE 原子构建与验证指南

本 skill 为外部 Agent（Codex / Cursor / WorkBuddy / Antigravity）与 MW Worker 提供 **dual 模式 UE 项目的原子 CLI 入口与 UE 5.9 验证边界**。

> `<MW_PY>` 解析：若当前仓库有 `packages/multi-workers/mw.py` 则用之；否则读 `~/.pi/agent/extensions/.mw-py-path`（或 `$PI_CODING_AGENT_DIR/extensions/.mw-py-path`）取得全局 `mw.py` 路径。

---

## 1. 先查运行态势（只读）

启动构建或测试前，先核对物理目标锁与 UE 进程状态：

```powershell
python <MW_PY> ue-verify status --project <control_root> --json
```

关键字段：`phys_id`、`editor_exe_exists`、`editor_cmd_exe_exists`、`editor_running`、`verify_holder`、`active_build`。

---

## 2. 合批构建（`mw ue-build`）

多个 key / 外部 Agent 共享同一物理目标 `(game_root, engine_root)` 的构建队列，自动合并并发请求并避让存活的 `UnrealEditor.exe` / `UnrealEditor-Cmd.exe` / `verify.json`：

```powershell
# 提交构建（立即启动 active 或合并进 next 槽；传 --watch 自动透传防漂移）
python <MW_PY> ue-build submit --project <control_root> --key <key> --toolchain build_editor [--watch <source_file>] --json

# 查看队列与近期收据
python <MW_PY> ue-build status --project <control_root> --toolchain build_editor --key <key> --json

# 等待本 key 对应的构建收据（done/<batch_id>.json）
python <MW_PY> ue-build wait --project <control_root> --toolchain build_editor --key <key> --json
```

底层目标发现与单次工具链运行：`mw ue-toolchain targets --project <control_root>`、`mw ue-toolchain run <name> --project <control_root> --out <run_dir> [--watch <file>]`。

### 两阶段插件构建验证策略（防多任务互相 dirty）

- **开发期隔离编验（不污染共享 Game 根）**：若插件源码仍在控制区、暂不部署到共享 `<Game>/Plugins/`，应使用 UE 原生 `RunUAT BuildPlugin -Plugin="<控制区>.uplugin" -Package="<控制区缓存>" -TargetPlatforms=Win64` 在临时宿主中独立验证编译；**不要**直接把控制区路径通过 `--args="-Plugin=..."` 传给 `Build.bat <ProjectEditor>`（UBT foreign-plugin 分支不做目录预扫描，会报 `RulesError`）。
- **收口联调与 Automation / Editor 验证**：需要跑真实项目 Automation / `E2EAcceptanceTests` 或有头 Editor 验证时，先经 `mw ue-deploy` 镜像到 `<Game>/Plugins/`，再走 `mw ue-build submit --watch ...` → `mw ue-verify automation|editor`。

---

## 3. 无头自动化测试与 `E2EAcceptanceTests`（`mw ue-verify automation`）

封装 `UnrealEditor-Cmd.exe` 跑 UE 原生 `Automation RunTests`（默认 `-NullRHI`，并默认注入 `-ini:Engine:[/Script/PythonScriptPlugin.PythonScriptPluginSettings]:bRunPipInstallOnStartup=False` 避免 UE 5.9 启动期联网下载大型 wheel）：

```powershell
python <MW_PY> ue-verify automation `
  --project <control_root> `
  --filter "<AutomationOrE2EAcceptanceTestsFilter>" `
  --out <evidence_run_dir> `
  --key <key> `
  [--wait-build build_editor] `
  [--no-null-rhi] `
  [--watch <source_file>] `
  [--timeout 600] [--idle-timeout 240] --json
```

- **严格 fail-closed**：零测试命中（`no-tests-matched`）、任一用例失败、日志出现 UE 致命错误签名、`--watch` 源码漂移、超时（`timeout:idle` 日志静默卡死 / `timeout:wall` 墙钟耗尽，自动强杀进程树）或活跃构建冲突均返回退出码 `1`。
- **标准五件套**：`<out>/cmd.txt`、`run.log`、`exit.txt`、`errors.txt`、`verdict.json`（及 `report/index.json`）。
- **`E2EAcceptanceTests` 现场核对**：禁止猜 `--filter`，先从项目 `Source/` 或 `Plugins/` 查精确注册名与插件依赖；若涉及视口/渲染/Slate 截图加 `--no-null-rhi` 或改走有头 `editor` / `UEVerifyBridge`。

---

## 4. 有头真机编辑器驱动（`mw ue-verify editor`）

封装 `UnrealEditor.exe -EnablePlugins=PythonScriptPlugin -skipcompile -ExecCmds="PY <driver>" -abslog=... -NoSplash`：

```powershell
python <MW_PY> ue-verify editor `
  --project <control_root> `
  --driver <driver.py> `
  --out <evidence_run_dir> `
  --key <key> `
  [--wait-build build_editor] `
  [--modal-title "<ExactModalTitle>"] `
  [--expect-verify "[VERIFY] TOKEN"] `
  [--timeout 900] [--idle-timeout 240] --json
```

- **硬规则**：
  - 禁止传入 `-ExecutePythonScript`（会置 `GIsRunningUnattendedScript=true` 绕过交互分支，命令会直接拒绝）。
  - 驱动脚本结束前应调用 `unreal.SystemLibrary.quit_editor()` 正常退出。
  - 自动自证 `Cmd: PY == 1`、识别 `0xC0000142` 加载期崩溃，并在传入 `--modal-title` 时启动按子进程 PID 归属的 Win32 `WM_CLOSE` 看门狗（落盘 `modal_watcher.log`）。
  - **双超时模型（防冷启动误杀）**：默认墙钟总超时 `900s`（覆盖冷启动与着色器编译），默认日志活性超时 `--idle-timeout 240`（监控 `-abslog` 与 stdout 增长；日志持续推进时不杀进程，仅静默挂死才按 `timeout:idle` 强杀，`0` 关闭活性检测）。`verdict.json` 以 `timeout_kind`（`idle` / `wall`）区分卡死与总预算不足。

---

## 5. 镜像部署（`mw ue-deploy`）

控制区保存源码权威、游戏根保存部署镜像时，统一经 `mw ue-deploy` 同步（支持 `p4` / `git` / `none` 三种 VCS，绝不主动 submit/commit）：

```powershell
python <MW_PY> ue-deploy diff --project <control_root> --json
python <MW_PY> ue-deploy plan --project <control_root> --toolchain build_editor --json
python <MW_PY> ue-deploy execute --project <control_root> --plan <plan_id> --json
```

---

## 6. 与 `mw-lite` 验收证据挂接 & 专用 Worker

- **外部 Agent 绑定 AC 证据**：直接把任意原子命令挂到通用 `mw_lite.py check`：
  ```powershell
  python <MW_DIR>/mw_lite.py check --project <control_root> --key <key> --ac AC-001 -- `
    python <MW_PY> ue-verify automation --project <control_root> --filter <Filter> --out <run_dir> --json
  ```
- **MW 内部派发**：若由 MW PM 派发后台验证，任务卡声明 `type: ue-verify`（仅 `dual` 模式放行，工具白名单收敛为 `read/find/grep/ls/bash`，禁止写源码）。

---

## 7. UE 5.9：Unreal MCP、Agent Skill 与 `UEVerifyBridge`

- **Unreal MCP 按需披露与边界**：
  - 连接前核对 Editor 日志 `Starting MCP server`（5.9 默认本机 `http://127.0.0.1:8000/mcp`）与当前 `uproject`，防止多窗口串台。
  - 按需披露顺序：`list_toolsets {}` → `describe_toolsets {"toolset_names":[...]}` / `describe_tools {"tool_names":[...]}` → `call_tool`；引擎内技能用 `ToolsetRegistry.AgentSkillToolset` 的 `ListSkills` / `GetSkills` 按需读取（如 `/Skills/Engine/unreal-log-triage`、`/Script/UEVerifyToolset.UEVerifyUISkill`），不要把全量工具 schema 或长文档塞进常驻上下文。
  - **双源权威 & 物理锁**：MCP 仅作用于 Game 根活体 Editor，禁止绕过控制区源码权威改插件 C++/.uplugin；MCP 修改的资产/配置须纳入项目 VCS；需跑 `mw ue-build` / `mw ue-verify` 前先保存并优雅退出活体 Editor。
- **`UEVerifyBridge`（Slate 自省、窗口截图与语义交互）**：
  - 消费方控制区接入（共享只读工具包 `E:/MWWS/UEVerifyBridge/ueverify.py`，无需改动游戏根或 MW）：`doctor` → `install --project .` → `probe [--bridge]`。
  - 开发后自验：`plan "<变更描述>"`（仅作关键词提示）→ `check --key <key> --ac AC-001 --tab <Tab> --widget <Widget>`（或 `--asset <Path>`，底层走 `mw_lite.py check` + 独立 `-UserDir` 进程，禁止在用户会话直接运行 `change_driver.py`）→ `report --key <key> ...`。
  - 可选 C++ Editor 插件 `UEVerifyBridge`（零引擎修改，兼容 `engine_writable: false`）：传 `-UEVerifyToolset` 或控制台 `UEVerify.Toolset.Enable 1` 开启 `UEVerifyToolset`（`Ping` / `DumpSlate` / `CaptureWindow` / `DriverAction` / `CaptureStatus` / `CancelCapture`）；按 `FDriverMetaData::Id` 做语义交互额外传 `-UEVerifyDriver`，严禁 OS 级模拟键鼠。
- 深度参考见 Multi-Workers 仓库 `packages/multi-workers/docs/dual-ue59-dev-guide.md`。
