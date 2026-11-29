# 结案修改面覆盖率与认领修复

## 系统行为变化

- `change-set.json` 的 `coverage.declared_paths_missing_from_machine` 和 Markdown 列出缺少机器记录的声明路径。只声明的文件即使存在也会使 `coverage.complete=false`。声明与机器记录均齐全时仍可判定完整。
- 声明支持反引号内的空格、Unicode、无扩展名文件和文件名标点，并规范 Windows 路径分隔符。
- pi PM 在共享索引锁内读取权威认领并追加。窗口关注的 key 用于限定匹配，只有仍由本窗口持有的唯一有效 key 可写入。转交、完成、无认领或有歧义时跳过追加。

## 修改面

- `packages/multi-workers/change_set.py`
- `packages/multi-workers/test_change_set.py`
- `packages/multi-workers/test_codex_pm_lite.py`
- `packages/multi-workers/docs/codex-pm.md`
- `packages/coding-agent/src/extensions/agent-team-loop/shared/write-journal.ts`
- `packages/coding-agent/test/suite/mw-key-write-journal.test.ts`

## 验收证据

- AC-001、AC-002 的负例在修复前触发假完整、未认领窗口错记 Codex key 和已转交 key 继续记账。修复后 pytest 45 项、Vitest 15 项全部通过，覆盖真实结案 CLI、faux provider 的真实工具结果入口和索引并发更新。
- AC-003 的 `npm run check` 通过。完整日志与退出码见 `evidence/codex-pm/self/1795579097121371600-rdglhstv/command.log` 和 `result.json`。
- 独立复核确认共享锁和归属判断，指出声明文件名解析遗漏。补充回归后再次验证含空格、中文、尾部标点和无扩展名的路径，复核通过。

## 遗留

- 修复保留在源码工作区，待用户安排提交或运行包部署。已有结案文件按原生成时的记录保留。
