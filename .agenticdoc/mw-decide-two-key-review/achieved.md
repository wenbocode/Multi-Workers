# mw-decide-two-key-review · 交付与遗留

## 系统行为变化

无。本 key 只读：交付两份跨 key 评审报告、PM 逐条复核记录和验收命令重跑证据。没有改源码、测试、CHANGELOG，也没有改两个已结案 key 的记录；没有提交、发布或重启后端。

## 结论

| key | 两份评审的结论 | PM 复核 | 要先处理的事 |
|---|---|---|---|
| key 1 `mw-decide-receipt-capture-display`（已提交 `893d7d200`） | 代码 `rework`，记录 `rework` | 代码可发布，无阻断项。一处显示边界（本身不是 UTF-8 的捕获被无条件按 UTF-8 还原显示）应在发布前修；记录里的「未提交」已过期，需追记 | 发布前另立 key 修显示回退；追记需用户同意 |
| key 2 `mw-decide-qg-ballot-semantics`（9 个文件未提交） | 代码 `rework`，记录 `rework` | 实现符合它写下的 AC。但 D4 是 PM 自行决定的，改变了一条真实路径：零 findings、无当前独立评审绑定、已准备 fix 依据时，改前是发送前拒绝，现在发出只有 `fixA` 的票面并花一次模型调用 | 提交前由用户裁决 D4 是否收窄为「`pass` 也在票面上时才生效」 |

两份报告共 15 条编号发现：11 条成立、4 条部分成立、0 条不成立。PM 对其中 5 条的定级从 major 降为 minor，另有 9 条自查发现（含 1 条未验证）。逐条依据见 `evidence/pm-verification.md`。

广义回归对照（评审未要求，PM 补做）：决策测试集 83 个文件，基线 `718ce1f11` 664 失败 / 2873 通过，当前树（`893d7d200` 加 key 2 的 9 个文件）662 失败 / 2907 通过；只在当前树失败的 0 条，只在基线失败的 2 条（原地跑通过）。662 条共同失败在两棵树里 id 和报错相同，多数引用已退役的决策入口 id，是既有债务。

## 修改面

无改动。

本 key 的全部写入都在本 key 的 .agenticdoc 目录（主记录、任务卡、证据脚本与结果），属过程状态。重跑 key 2 的 AC-005 脚本时覆盖了 key 2 自己的证据文件 real-record.json（内容一致，无时间戳字段）。

## 验收证据

| AC | 证据 | 结果 |
|---|---|---|
| AC-001 | `workers/cx-7c6f96a8807e621a9b91/report.md`、`evidence/codex-pm/cx-7c6f96a8807e621a9b91/`（`verify --card cross-review-code --ac AC-001`） | passed，4 条发现，代码与记录两个 key 均判 `rework` |
| AC-002 | `workers/cx-22b58cb0dddc2cdc33ba/report.md`、`evidence/codex-pm/cx-22b58cb0dddc2cdc33ba/`（`verify --card cross-review-records --ac AC-002`） | passed，7 条发现，两个 key 均判 `rework` |
| AC-003 | `evidence/combined-tree/summary.json` 与各条 `.log`、`evidence/codex-pm/self/` | passed，10 条命令全部退出码 0（25 / 124 / 30 / 129 passed，真实记录 PASS，49 / 42 passed，vitest 通过，试点复核通过，`npm run check` 通过） |
| AC-004 | `evidence/pm-verification.md`、`evidence/codex-pm/self/`（`check_pm_verification.py`） | passed，11 条发现全部覆盖 |

四条 AC 与两张评审卡的验收共用同一份 basis（`contract 4a992b93…` / `source 172cb8c0…`）。

验收过程中有两次失败的记录保留在证据目录，未删：

- AC-004 第一次 check 失败：复核记录的小节标题只写了 worker id，没有写报告名，脚本找不到对应小节。改标题后重跑通过。
- AC-001 第一次 `verify` 通过，但结果无效：验收脚本用子串匹配卡片名，记录卡正文提到了代码卡的路径，脚本把记录卡的报告当成代码卡的报告。改为匹配 `task.md` 的 `card_path:` 行后，两张卡的 `verify` 都重跑通过，以重跑记录为准。

补充证据（不是 AC）：`evidence/broad-set/README.md` 与 `comparison.json`（广义回归对照）；`evidence/decoder-check.txt`（解码器对真 Latin-1、GBK、不完整尾序列和过长编码的表现）；`evidence/pilot-archive-scan.txt`（试点 wire 账本与归档的调用数，只读）。

## 遗留

- key 2 提交前：用户裁决 D4。建议收窄为「D4 只在 `pass` 也在票面上时生效；零 findings 且无绑定时保持发送前拒绝」。收窄、`ballot_notice` 在三条发送后失败路径上的透传、notice 原因区分（review 未全 met 还是没有绑定）、无绑定加 `basis_issue` 与畸形 catalog 的用例，可以放在同一个后续 key。
- key 1 发布前：另立 key 修显示回退（含 U+FFFD 时回退显示存储串并标注），同时补切点尾部为不完整序列的用例、解码器的过长编码拒绝。
- 流程缺陷，另立 key：`done` 接受 `## 修改面` 里不存在的声明路径（两个 key 冻结的 `completion.json` 里有非路径项）；结案后 `change_set.py finalize` 可以改写结案产物而不回写 `completion.json`；已结案 key 的证据文件会被它自己的验收命令覆盖；pi 窗口执行 codex-lite key 时源码写入不进写日志（窗口没有用 `switch_key` 持有 key）。
- 两个已结案 key 的记录追记（key 1 的提交状态、key 2 的基线对照数字与 D4 的依据、key 2 的 `spec_goal` 过度承诺）没有做，需用户同意。
- 广义决策测试集 662 条既有失败（38 个文件）不在本 key 范围；两个 key 的验收都只跑了点名的文件。
- 未验证：`Type.Boolean` 之后模型发字符串 `"true"` 时工具层的实际表现，需要一次真实调用的记录。
- 广义对照在导出树里跑，18 条 `FileNotFoundError` 可能是导出环境特有，没有逐条确认；只在基线失败的 2 条用例原因未查。
- 两张评审卡的 worker 行（`cx-7c6f96a8807e621a9b91`、`cx-22b58cb0dddc2cdc33ba`）本窗口无法 `ack_worker_result`（窗口未持有该 key 的 PM claim）。
