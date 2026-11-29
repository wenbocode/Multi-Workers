# achieved.md · mw-dispatch-read-list-coverage

## 系统行为变化

`dispatch_worker` 在派发只读角色（`review` / `research`）任务卡前的读取清单判断，从上一版「只认同行内联清单 + 扫描封顶即全部放行」改成下面的行为；判定时机、拒绝码 `dispatch-card-paths`、`card-path:<章节>:<路径>` 项格式、按解析后角色分流、零副作用（mkdir / 队列写入之前）都不变。

1. **任何规模的工作区都不空转**：解析分三层——显式基准 stat；相对路径首段是某个基准下的现存目录时按「锚定」直接判定（不依赖扫描）；其余带前缀路径按扫描文件相对路径后缀、裸文件名按 basename 解析，且仅当每个扫描根都完整索引时才可证伪。`readPathOptions` 增加 `keyDir`（owner key 目录）作为独立扫描根，裸文件名能在 key 目录树内解析；`.tmp` 加入扫描排除。封顶只放弃缩写路径的否定证明，不再把锚定缺口一并放行。
2. **行尾冒号 + 列表**：读取清单写成锚点行以冒号结束、后续项目符号/编号列表项时同样被判断；允许锚点与列表间空行，按首个列表项缩进界定层级，首个列表项之后的空行、非列表行或缩进更浅的同级条目终止列表；紧邻的、以反引号开头的续行按同一句处理。`takeListBlock` 返回最后消费行（PM 自查发现并修复的缺陷），后续列表项不再被重复计数，无列表时紧跟的一行不再被跳过。
3. **精度**：输出声明行取该行全部反引号路径；`$` 占位符不检查；内联清单必须以反引号开头（前括号可选）；相对路径先按书写大小写 stat 再按小写比对索引，绝对路径按原文保留大小写；`READ_SCAN_SKIP_DIRS` 排除 `.tmp`。
4. **文案与注释**：`pm/ui-bridge.ts` 的拒绝说明补上 key 目录扫描；纠正两处「只读角色不能搜索」的不准确表述（review/research 有 find/grep/ls，硬拒绝依据是 T-008 整轮空跑与读预算）；`CHANGELOG.md` 合并更新同一条 Unreleased 条目。

**实际效果（生产形态选项）**：RenderPerformance 真实 T-008 卡被拒并点名 `artifacts/readme.md`、`evidence/contract-validation.md`（此前 0 拒）；第三处裸名 `sources.local.json` 因文件在 `<key>/artifacts/` 而解析；T-009 与一张把 5 个日志写成裸名的真实 review 卡放行。1401 张历史卡中 326 张 review/research 恰好只拒 T-008 一张（旧实现 0 拒）。冷启动判断约 232–259 ms，30 秒索引缓存内 1–2 ms。

**验收证据**：AC-001..AC-005 全部 `passed`，同一契约 `156574cd9696f660…`、源码 `e9ece333b78f82f8…`（`evidence/codex-pm/self/`、`evidence/codex-pm/cx-*/`）。`dispatch-card-read-paths.test.ts` 27/27、`dispatch-card-injection.test.ts` 32/32、`tsgo --noEmit` rc 0、`npm run check` rc 0 且 `No fixes applied`（连跑两次）、`git diff --check` rc 0。真实卡 `evidence/real-cards.ts`、语料 `evidence/corpus-before.jsonl` → `evidence/corpus-after.jsonl`、回种 `evidence/red-old-cap.txt`、红绿 `evidence/red-then-green.txt`、突变 `evidence/mutants.txt`（M1..M8 全部检出并按 sha256 恢复）。

**独立评审**：三份 `approve`，最后一份 `workers/cx-1684e7edf8c1c46e0716/report.md` 通过 `evidence/check_review_report.py` 并作为 AC-005 签收依据；前两份报告的行号/函数名问题与 PM 的逐条复核见 `evidence/pm-verification.md`。

**边界**：repo-only。未提交、未发布、未重启后端；运行中的全局 bundle 与 `dist/` 仍是旧构建，源码在 bundle 重建并 `/reload` 前不生效。未写 RenderPerformance 工作区，未改已结案 key 的记录。

## 遗留

- 发布 / 全局安装 / 后端重启冻结（试点）；repo 源码生效需要 `mw build --install` + `/reload` + 后端重启，用户未指示。
- 复合词锚点后紧跟反引号路径仍会被判断（语料全量 5 例、326 张只读卡 0 例，未加启发式排除）；由散文引入的内联清单不再判断（校准代价：严格类型 11:1）；`~` 8.3 短路径按 glob 跳过；整棵 `.agenticdoc/` 不扫，大 key 目录扫描封顶时裸文件名按「不能证伪即放行」处理。
- 三份评审中前两份的引用纪律问题（第一份漏掉真实缺陷、第二份复述错误行号并写错函数名）已由第三份评审与 PM 复核纠正；第三份行号仍有 ±1–2 行偏差，`evidence/pm-verification.md` §7 给出精确位置。前两份 report.md 只保留为历史。
- 三份评审卡都以同一 `check_review_report.py`（取最新报告）记录 `verify --card --ac AC-005`，避免把历史报告当作最终签收依据。
- 既有 24 个 dispatch fixture 失败（fixture 缺 `target.yml`，与本改动无关）；`packages/coding-agent/dist/**` 是 2026-11-18 旧构建。
- 未提交：本 key 4 个路径与上一 key 的 4 个未提交路径仍在工作树；索引里其它窗口的 1519 个暂存删除与未跟踪文件未触碰。提交、push、release 均需用户明确指示。
- 相邻工作仍不在此 key：review 卡默认 `worker_file report.md`、`amend` 输入收敛、发布与后端重启。

## 修改面

- `packages/coding-agent/src/extensions/agent-team-loop/shared/dispatch-card.ts`
- `packages/coding-agent/src/extensions/agent-team-loop/pm/ui-bridge.ts`
- `packages/coding-agent/test/extensions/dispatch-card-read-paths.test.ts`
- `packages/coding-agent/CHANGELOG.md`
