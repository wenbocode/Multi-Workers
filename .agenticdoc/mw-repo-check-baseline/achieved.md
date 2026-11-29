# mw-repo-check-baseline · 交付记录

## 系统行为变化

- 根 `biome.json` 新增 `!!.agenticdoc`、`!!.mw`、`!!**/.tmp` 强制忽略。历史归档、本地发布副本和包内临时快照中的 47 个嵌套 `biome.json` 不再触发 "Found a nested root configuration"；根检查仍扫描 1361 个源码/测试文件。归档与发布副本本身未改动。
- `packages/ai/src/providers/data` 从 2026-11-24 的本地水合快照固定到 HEAD 中受版本控制的 `packages/ai/dist/providers/data` 快照（commit `90ace0f6f942ff8b6f2cc51cf6f0cb5456b45fba`，`generatedAt=2026-11-18T11:33:22.509Z`，`structureHash=490e3ed92500af1baa176e12d2e54503d764c31b118ed905b0e04c51cb36cd14`）。`tsgo --noEmit` 从退出码 2、数十条 ModelId 类型错误变为退出码 0。未改动 `packages/ai/src/models.generated.ts` 或任何测试文件语义。
- 新增 `packages/ai/scripts/restore-model-data-snapshot.mjs` 与 `restore:model-data-snapshot` npm 脚本，`packages/ai/README.md` 的 "Model Catalog and Test Hygiene" 段记录了数据来源、漂移原因和重建命令。`src/providers/data` 仍为 gitignored，不提交。
- 根目录 `npm run check` 现在返回 0；完整输出已保存并交接给 `mw-lean-execution`。

## 验收证据

- AC-001/002/003 正式全检：`evidence/codex-pm/self/1795514180408809400-97b20ksq/command.log`（`npm run check`，exit 0）与同目录 `result.json`。
- AC-002 定向测试：`evidence/codex-pm/self/1795514367644003600-l76rrci9/command.log`（`packages/ai` 四个测试文件，52 passed / 43 skipped）与 `result.json`。
- AC-001 源码+测试覆盖：`evidence/codex-pm/self/1795514379158603800-zk1vew2_/command.log`（Biome 显式检查 `packages/ai/src/types.ts` 与 `packages/ai/test/abort.test.ts`，exit 0）与 `result.json`。
- 三次 `check` 的 `contract_sha256` 与 `source_sha256` 一致，均为 `passed`。
- 诊断对比：`evidence/biome-repro.log`（47 个嵌套根错误）、`evidence/biome-after-excludes.log`（0 个嵌套错误，Checked 1361 files）、`evidence/tsgo-repro.log`（原始类型错误）、`evidence/tsgo-pinned.log`（0 错误）。`npm run check:model-data` 通过。
- 模型数据来源：`evidence/model-data-source.json`；原本地水合快照备份：`evidence/model-data-live/`。

## 交接

- `evidence/handoff-to-mw-lean-execution.md` 记录证据路径、基线约束和已知并发回归。
- 已在 `mw-lean-execution` 下写入 `evidence/repo-check-baseline-handoff.md`，供其 VERIFY 阶段复验。

## 遗留

- `packages/coding-agent/test/extensions/agent-team-loop-pm-state.test.ts` 与 `packages/coding-agent/test/suite/dp-continuity-runtime-integration.test.ts` 单跑仍有失败。失败来自其它会话未提交的源码改动（例如 `spawnSync` 新增 `env` 选项、`registerMwCommands` 参数变化、PM dispatch 条件变化），不是本 key 的 Biome 排除、模型数据固定或格式化引入。`npm run check` 的 `--write` 仅对并发会话文件做了语义中性的格式化；为避免覆盖其它会话在途工作，本 key 未修复这些失败，交由各自 key 处理。
- `packages/ai/dist/providers/data` 在工作区中仍有其它会话产生的未提交改动，本 key 未回退；本地类型检查使用 `src/providers/data`，与 `dist` 无关。若后续提交或发布需要一致，应在相应 key 中统一。
- 模型数据来源仍是受版本控制的发布快照，而非可复现的 models.dev 提交号；若上游测试与快照一起演进，需同步更新 `dist/providers/data` 并重跑 `restore:model-data-snapshot`。
