# mw-runtime-scan-pruning · 实际交付

## 系统行为变化

运行时代码枚举改为 os.scandir 栈式遍历，在进入 .tmp/test/dist/__pycache__ 前剪枝；这些目录无论位于根目录还是普通模块目录内部都不会被扫描。保留原有运行时文件后缀、文件名前缀过滤、目录符号链接处理及 mtime/digest 语义。

改动面：packages/multi-workers/mw.py 的 _runtime_code_files；新增 packages/multi-workers/test_runtime_scan_pruning.py；packages/multi-workers/CHANGELOG.md 的 Unreleased Fixed 条目。

## 验收证据

- Worker 自验：workers/cx-9a3febc75814d60cb5ba/output.md。原实现新增回归 1 failed / 2 passed；修复后新增回归 3 passed，全部相关回归 55 passed。Worker 已完整阅读 mw.py，PM 检查实际函数差异和全部新增测试。
- PM 独立复验：按 T-01 原命令 verify，55 passed in 38.17s；AC-001/AC-002 通过。证据为 evidence/codex-pm/cx-9a3febc75814d60cb5ba/1794916265116590000-98jkonhq/result.json 和 command.log。
- AC-003 性能及语义：evidence/codex-pm/self/1794915939422025700-4kxdvbn8/result.json 和 command.log。109 个运行时文件，文件集合、mtime、digest 与旧算法一致。旧扫描 4.323s，新扫描 0.003s，mtime 0.003s，digest 0.024s，完整身份采集 0.323s；修复前完整身份采集 11.818s，见 evidence/perf-before.json。
- npm run check：修复前后均已执行且失败。完整输出见 evidence/codex-pm/self/1794915873129395200-oyyhqyy8/command.log；失败原因为其它 key 的 .agenticdoc 快照内存在多个 root biome.json，检查在 Biome 配置加载阶段停止。

## 遗留

仓库级 npm run check 未通过，后续检查未执行；已有嵌套 Biome 配置问题归 mw-pm-dp-continuity 的证据快照维护范围，本 key 不修改或删除它们。此限制不影响本次 Python 扫描函数的定点回归及性能实测，不声明仓库全部检查通过。

未进行真实 serve 重启或完整服务启动耗时验证；本次记录的是只读运行时代码扫描和身份采集耗时。Python 修复在下一次各项目 /mw restart 时加载，无需构建扩展。未提交代码。
