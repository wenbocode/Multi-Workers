# mw-agents-guide-rollout · 交付与遗留

## 系统行为变化

- 之前：`mw init` 只在 AGENTS.md 缺少 `version: 3` 标记时追加模板。模板文字改了但标记没变时（`9ac9847a5`），已初始化的项目永远拿不到新内容。
- 现在：`mw init` 和 `mw serve` 启动都会检查协作段。只要它仍是逐字节的已发布模板（指纹标记或 5 个历史 v3 指纹之一），就原地替换成当前模板并写入指纹标记；段内有项目改动时保持不动并输出提示。段外字节、编码、BOM 和换行保留，写入走临时文件加 `os.replace`。启动钩子失败只告警，不阻断后端。
- 影响面：MW 自己的安装面（Python CLI 与后端启动）。不改模板文字、不改 TS 扩展、不改项目手工内容。
- 真实结果：6 个项目（DarkGame、AssetsGate、Gaze、RenderPerformance、UEPerformanceFlow、Bearing）经 `mw init` 刷新；SceneProfiler、Multi-Workers 的编辑段保留。全局默认版已装成 `mw-agents-guide-rollout-4c1165a04`。

## 修改面

- `packages/multi-workers/mw.py` — 指纹判定、原地替换、serve 启动钩子、init 状态输出
- `packages/multi-workers/test_init_agents_guide.py` — 编码/BOM/换行/项目改动/重复 init 的正负例
- `packages/multi-workers/test_active_projection.py` — 3 处测试替身适配新返回值中的 2 处
- `packages/multi-workers/test_window_claim_final_acceptance.py` — 1 处测试替身适配新返回值
- `packages/multi-workers/test/fixtures/AGENTS_guide_v3_legacy.md` — 旧 v3 模板夹具
- `packages/multi-workers/CHANGELOG.md` — `[Unreleased] / Fixed` 一条

提交 `4c1165a04`（6 个文件，+258/−14），未 push。本 key 其余写入都在 `.agenticdoc/mw-agents-guide-rollout/`（过程状态、证据、发布脚本），不计入代码修改面。

## 验收证据

| AC | 证据 | 结果 |
|---|---|---|
| AC-001 / AC-002 / AC-003 | `evidence/codex-pm/self/` 定向 pytest（`test_init_agents_guide.py`） | passed / exit 0 |
| AC-004 | `evidence/rollout-record*.json`（6 项目真实 `mw init`）、`evidence/serve-probe.txt`（真实 `serve` 入口） | passed / exit 0 |
| AC-005 | `evidence/release/verify_release.py` 十项、发布清单、入口备份 | passed / exit 0 |
| 全局质量 | `evidence/npm-check.txt`（`npm run check`）、定向 pytest 125 passed | rc 0 |
| 独立复核 | `workers/cx-8a9d33202f1b601094bf/report.md` | approve |

五条 AC 以同一份 basis（`contract f1bfeadf…` / `source c3cb6b39…`）重新验证通过。`verify_release.py` 另确认重建的 bundle 与 pi dist 共 1274 个文件与父发布版逐字节一致，8 个入口文件备份在发布目录 `deployment-backup`。

## 遗留

- review worker `cx-8a9d33202f1b601094bf`：报告 approve，PM 已通读。卡内冻结的验收命令把运行目录写成卡名，实际运行目录是生成的 `cx-…`，所以 `verify --card` 无法通过。处置依据为 `evidence/review-acceptance.txt`（`evidence/release/check_review_report.py`，rc=0）与 PM 通读；派发走 `codex_pm.py dispatch`，本窗口也无法 ack 该结果行，它会留在 widget 未处理列表。
- AC-004 原文要求"真实项目重启后端后 mw.log 出现 updated 行"：6 个项目已由 init 刷新，重启时钩子无事可做，不会输出该行；serve 侧改用同一发布版在 scratch 项目上的真实 `serve` 入口留证，修订理由写在 `codex_doc.md` 的 AC-004 下。
- SceneProfiler、Multi-Workers 的协作段有项目改动，按设计保留，未获得新文字；需要时手工合并。
- 已启动的后端沿用启动时的发布版。Gaze（14:11）、UEPerformanceFlow（14:06）的后端仍是 `b27869971`，各需再跑一次 `/mw restart`；其余项目后端同理。
- 提交 `4c1165a04` 未 push。
- 第一层发布仍无产品化命令：本次按用户指令用 `mw build --install` 加一次性入口脚本完成，脚本在 `evidence/release/`；后续发版需以 `mw-agents-guide-rollout-4c1165a04` 为底叠加，本修复才会保留。
