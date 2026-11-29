# mw-dp-continuity-integration-lint · 交付

## 系统行为变化

- 将重启测试辅助函数中既有未使用参数标为 `_append`，保留调用与回放逻辑。
- 记录事件前单独递增序号，保留原有编号顺序。

## 验收证据

- AC-001 单文件 Biome lint 通过。相同源码快照修复前后各运行 30 个测试，22 通过、8 个原有失败，逐项同结果。证据见 `evidence/codex-pm/self/1795147391583462100-z0pdyx0l/`。
- AC-002 隔离副本完整 `npm run check` 退出码 0。全量日志和 9661 个文件的源码哈希见 `evidence/runs/check-after-lint-fix-copied-deps/`。Biome 在副本内格式化 5 个文件，未回写。
- 本次为 Codex 自验。

## 遗留

- 8 个基线集成测试失败由 `mw-pm-dp-continuity` 继续跟踪。
- `mw-dual-build-artifacts` 的 dp-QG 复验与签收由原 PM 处理。
