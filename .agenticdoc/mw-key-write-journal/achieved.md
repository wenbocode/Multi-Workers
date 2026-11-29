# mw-key-write-journal · 交付记录

## 系统行为变化

结案前，mw（`advance_phase ... done`）与 codex-lite（`codex_pm.py done`）都只留下 `_project_log.md` 的一行 `rev-parse HEAD` 和整仓 `source_sha256`，复核者无法从 key 记录里看到这个 key 到底写了哪些代码。现在两种 done 入口都会把宿主观察到的写事件汇总成 `.agenticdoc/<key>/change-set.json` 与 `change-set.md`：去重路径、每条路径的 `sources`、`first_write`/`last_write`、工具、卡、结案时 `sha256` 和 `coverage`。

- pi PM 窗口：`pmActivate` 注册 `tool_result` 观察器，成功的 `write`/`edit`/可静态解析的 `bash` 写入追加一条 `.agenticdoc/<key>/write-journal.jsonl`；失败写、`.agenticdoc/**`、Worker 窗口均不写。动态重定向或写动词目标记为 `unresolved`，不猜路径。
- MW Worker：不改格式，聚合器读取 `workers/*/trace.log` 既有 `[WRITE_FILE]` / `[WRITE_UNRESOLVED]`。
- Codex CLI/桌面 PM：`apply_patch` 不经过 pi 工具层，用 `achieved.md` 的 `## 修改面` 一次显式声明；`done` 缺段或无有效路径时 exit 2 拒绝结案，逐路径校验存在并钉住哈希。仅自报时 `coverage.complete=false` 并写明未列出的写入无法被发现；机器记录里有而声明里没有的路径进 `coverage.machine_paths_missing_from_declared`。
- mw 侧挂点放在 `advance_phase` 工具 done 成功之后，通过 `findMwPy()` 的兄弟路径定位 `change_set.py`；缺文件、退出码非 0 都在工具结果里打出 `CHANGE-SET UNAVAILABLE/FAILED`，不静默略过。
- `completion.json` 增加 `change_set` 指针；`done` 不改写 `achieved.md`，独立评审按字节绑定它仍然成立。
- 整个 `.agenticdoc/` 排除在修改面之外；不做 git/基线/全仓对比，不生成补丁，不新增模型每写或每 turn 调用的记录工具。

## 修改面

- `AGENTS.md`
- `packages/coding-agent/CHANGELOG.md`
- `packages/coding-agent/src/extensions/agent-team-loop/pm/pm-orchestrator.ts`
- `packages/coding-agent/src/extensions/agent-team-loop/pm/ui-bridge.ts`
- `packages/coding-agent/src/extensions/agent-team-loop/shared/agentic-scripts.ts`
- `packages/coding-agent/src/extensions/agent-team-loop/shared/write-journal.ts`
- `packages/coding-agent/test/suite/mw-key-write-journal.test.ts`
- `packages/multi-workers/CHANGELOG.md`
- `packages/multi-workers/change_set.py`
- `packages/multi-workers/codex_pm.py`
- `packages/multi-workers/docs/codex-pm.md`
- `packages/multi-workers/templates/AGENTS.md`
- `packages/multi-workers/test_change_set.py`
- `packages/multi-workers/test_codex_pm_lite.py`

## 验收证据

| AC | 命令（cwd = 控制工作区根） | 结果 |
| --- | --- | --- |
| AC-001 | `node node_modules/vitest/dist/cli.js --run --root packages/coding-agent test/suite/mw-key-write-journal.test.ts` | exit 0，9 passed |
| AC-002 | `python -B -m pytest -q -p no:cacheprovider packages/multi-workers/test_change_set.py` | exit 0，9 passed |
| AC-003 | `python -B -m pytest -q -p no:cacheprovider packages/multi-workers/test_codex_pm_lite.py` | exit 0，28 passed |
| AC-004 | `cmd /c npm run check` | exit 0，零错误零警告（首次以 `npm run check` 直接调用在 shell-free 子进程里 exit 127，已记录失败证据并用 `cmd /c` 重跑通过；最终 AC-004 记录为 passed） |
| AC-005 | `python -B .agenticdoc/mw-key-write-journal/evidence/AC-005-e2e.py` | exit 0，真机 `init → advance EXECUTE → check → advance VERIFY → done` 全流程 |

补充自验（同一轮、最后一批源码编辑之后）：

- `python -B -m pytest -q -p no:cacheprovider packages/multi-workers/test_change_set.py packages/multi-workers/test_codex_pm_lite.py packages/multi-workers/test_codex_pm.py packages/multi-workers/test_init_agents_guide.py` → `60 passed`（短 `TEMP` 下运行；默认 Windows 长 TEMP 路径会让 `test_lite_dispatch_uses_existing_launcher_without_sdd_docs[k*64]` 触发 `WinError 206`，属既有环境基线，与本 key 改动无关）。
- `test/extensions/agent-team-loop.test.ts` → `205 passed / 3 failed`。3 项失败是 HEAD 中既有的陈旧断言：VC-001 期待 `type: codex` 与 `coding, review, research` 旧类型表、corpus 夹具 `review-mw-worker-tree-kill` 的 `task.md` 不存在、`.agenticdoc/mw-guard-form-hardening/design.md` 的 `worker-mode.ts:747` 锚点漂移；该夹具走 `registerWorkerTools`，不经过本 key 修改的 `pmActivate`/`advance_phase` done 分支。
- `python -B -m py_compile packages/multi-workers/change_set.py packages/multi-workers/codex_pm.py`、控制字符扫描通过；`npm run check` 已包含 biome、pinned-deps、ts-imports、shrinkwrap、install-lock、tsgo、browser-smoke。
- AC-005 明细：`evidence/AC-005-e2e.log`（10 个真实 CLI 步骤与输出）、`evidence/AC-005-e2e.json`。落盘 `files` 为 `check.py`、`counter.py`、`helper.py`、`worker_out.py`，`.agenticdoc/**` 两条写事件被排除，`machine_sources` 为 `pm-tool-result` + `worker-trace`，漏声明路径、未解析写、`coverage.complete=false` 都有确定值。

自验与独立复核区分：以上全部是本 PM 自验；本 key 未派 Worker，未做另一执行者独立复核。复核者可直接打开本 key 的 `change-set.md` 与 `completion.json`。

## coverage 说明

本 key 由 pi 窗口执行，但运行中的全局扩展仍是旧 bundle（未授权 `mw build --install`），所以本 key 的 `write-journal.jsonl` 没有机器记录，`## 修改面` 是唯一来源。预期 `coverage.complete=false`，`machine_sources=[]`，`note` 写明仅 PM 结案声明；这是设计上如实标注的覆盖缺口，不是漏记。机器记录路径由 AC-001 的定向测试与 AC-005 的真机 CLI 流程分别验证。

## 遗留

- 全局运行包部署：需要用户明确授权后 `mw build --install`（并按发布流程生成新 release，release 会整目录携带新增 `change_set.py`）；在此之前运行中的 pi 窗口不会写 PM journal，`finalizeChangeSet` 在旧全局包上会打 `CHANGE-SET UNAVAILABLE`。源码改动本身不生效于已加载窗口，需 `/reload`。
- 绕过 `advance_phase` 工具、直接调用 AgenticTask `advance_phase.py` 到 done 的路径不生成 change set；未改框架 clone，按既有约定留待后续单独处理。
- `AGENTS.md` 模板仍用 `version: 3` 标记：新初始化项目会拿到新章节，已安装 v3 的旧项目不会自动升级；需要后续单独决定是否升 v4 并同步迁移测试。`done` 的门禁错误信息会提示 PM 补 `## 修改面`，不依赖该章节升级即可工作。
- Codex CLI/桌面 PM 的写仍是结案时一次自报，`coverage.complete=false` 是刻意保留的诚实缺口；若要机器级完整覆盖，需在 Codex 侧引入宿主级写观察，属另一个 key。
- git 提交与推送按项目规则待用户明确授权；本 key 未提交、未推送。

## 系统行为变化对目标的作用

`.agenticdoc/goal.md` 要求文件驱动协调与可复核协作。现在复核者打开单个 `change-set.md` 就能看到当前 key 实际写了哪些代码、每条记录的来源和覆盖范围，不再依赖共享脏工作树的 `rev-parse HEAD` 或整仓摘要。相邻但不属于本 key 的写面越界硬拦截、历史已结案 key 补记、全局包安装与提交均未擅自扩展。
