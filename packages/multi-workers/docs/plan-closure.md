# MW 计划裁剪与闭环检查

MW PM 在推进任务时，如果已经找到可行方向、正准备建议下一步，就把建议转成足以判断方向的最小验证，当轮执行并根据结果继续推进。比如准备建议复用一个已有入口，就先验证该入口能否覆盖当前用例，据结果落实复用或调整方案。最终验收按 `spec.md` 的 AC 和 `design.md` 的 VC 执行。

## 在设计中列出必要路径

在 `design.md` 的 Function Flow 下加 `### 必要功能路径`，列出从真实入口到可观察结果的必要正常和失败路径。每行引用该路径在设计中已定义的 VC。涉及就绪状态（`ready`）、异步或外部依赖的模块，必须成对包含失败路径 `FLOW` 与负例 `VC`（如中途取消、目标失效、底层不可用时输出非 `ready`）。

```markdown
### 必要功能路径

| 路径 | 入口 | 可观察结果 | VC |
| --- | --- | --- | --- |
| FLOW-001 | CLI 收到有效请求 | 输出已保存的记录 | VC-001 |
| FLOW-002 | CLI 收到无效请求 | 退出码为 2，显示诊断 | VC-002 |
```

## 在拆卡前修订计划

对照 `goal.md`、AC、设计和任务依赖，删去次要项并合并重复项。保留实现目标、打通必要依赖或提供验收证据的工作；非 `spec_goal` 交付产品的自定义“证据一致性/哈希对账脚本”一律裁剪，构建与防篡改留证交由宿主工具链承担。每张实现卡至少经真实入口调用一次，脚本或测试能触达就不拉真机；重型真机留证只在竖切收口做一次，之前由 PM 复核实际 diff，涉及异步、取消、绑定或失败态路径的改动另派独立评审。用 `## 计划裁剪` 记录改动及理由。全部保留时说明各项的必要性。用 `## 保留任务` 表列出本期实际要拆卡的任务和产出。

```markdown
## 保留任务

| 任务 | 产出 |
| --- | --- |
| T-001-save | CLI 保存记录和对应验收 |

## 闭环覆盖

| 验收项或路径 | 保留任务或已有能力 | VC |
| --- | --- | --- |
| AC-001 | T-001-save | VC-001 |
| AC-002 | existing: evidence/invalid-request.md | VC-002 |
| FLOW-001 | T-001-save | VC-001 |
| FLOW-002 | existing: evidence/invalid-request.md | VC-002 |
```

每条 AC 和每条 FLOW 各写一行。多个任务或 VC 用英文逗号分隔。已有能力先做最小验证，把命令和观察结果写到 key 的 `evidence/` 下，再引用该文件。PM 核对任务能否实际完成链路，以及设计是否列全了必要路径。程序核对覆盖和引用。

交互式 PM、autopilot 和命令行 `python <AgenticTask 脚本目录>/advance_phase.py <key> tasks` 共用 AgenticTask 原生门禁。Autopilot 收到原生闭环缺口后进入 L2 修复。通过后进入 `TASKS`，按保留任务拆卡。升级 MW 时同步更新 AgenticTask 脚本及项目安装副本。

已经处于 `PLAN` 的旧计划可在推进前补齐这三节，并在已有功能流中补列必要路径。需要改变已经锁定的 AC 或 VC 时，沿用现有重开流程。

## 复核主线目标与剪枝

`spec_goal` 按 key 粒度控制，**默认关闭**（配置保存在 `.agenticdoc/<key>/spec-goal.json`）。在认领该 key 的 pi 窗口内操作：

- `/mw-spec-goal on`：为当前 key 开启 `spec_goal`（启用 system prompt 注入、拐点回锚与 `scope_review` 校验）
- `/mw-spec-goal off`：关闭当前 key 的 `spec_goal`（不修改 `spec.md` 与 `scope-review.json`）
- `/mw-spec-goal show`：查看当前 key 的开关状态与已保存目标
- `/mw-spec-goal`：为当前 SDD key 拟定并确认写入 `spec.md` 的 `### spec_goal`（两行，总长 ≤400 字）

```text
Goal ID: ueperf-t43/GOAL-01
目标: 让 T25 通过版本化 JSON 合同只读复验固定帧 CSV 完成证据，错哈希明确失败。
```

不在 `spec_goal` 预写“不碰清单”或静态停止条件（已知不纳入项放 `spec.md` 的范围章节）。PM 在规划、拆卡、worker 回流、replan、切 key 和压缩接续时，对照主线执行剪枝自检：**砍掉这项改动、验证或论证，目标主线是不是就不能正确跑通（含目标本身要求的关键失败态）？能跑通就砍掉**，禁止过程发散（如顺手重构无关代码、把内部修复扩成通用公共 API/新 CLI、自造非目标对账脚本、追加边缘论证）。

PM 逐项判断省略工作会让哪个现有 AC 或必要 FLOW 在真实入口失败，以及恢复该结果的最小工作。针对错哈希被接受，复核应指向 `verify`、`AC-305` 和具名非零退出。针对公共 C++ API 提案，现有 JSON 复验路径仍成立，复核结论应拒绝。必要性无法确认也应退回。范围调整走规格确认，replan 只承接原任务的验收范围。

在 key 目录用 `scope-review.json` 记录复核。计划、卡片和 replan 修改后，以更新后的内容重新复核。程序校验引用、复核结论和摘要。PM 负责核实理由与实际内容一致。

卡片内容改了但复核结论不变时（mw-card-freeze-repair-chain），用 `mw scope-review --project <项目> --key <key> --approve-card tasks/<卡>.md` 只刷新这张卡的 `sha256`：该卡必须已有 `verdict=approve` 的结论，目标与计划哈希仍为当前值；命令不创建审批、不改锚点。哈希不符的派发拒绝会直接给出带当前哈希的这条命令；卡不在 `tasks/`、卡不存在、审批缺失或复核已过期时命令拒绝且零写入。

同一 key 的并发刷新会依次读取最新复核并原子替换文件。派发读到的是一次完整写入的结果。

```json
{
  "goal_sha256": "<门禁报告的目标摘要>",
  "plan_sha256": "<门禁报告的计划摘要>",
  "plan": {
    "T-043-fix-hash": {
      "verdict": "approve",
      "anchor": "AC-305",
      "entry": "tools/t43_qualification.py verify",
      "failure": "错误的预期哈希被接受",
      "minimum": "让现有 verify 返回具名非零，加入错哈希回归"
    }
  },
  "cards": {},
  "replans": {}
}
```

- `plan` 按保留任务 ID 记录，`anchor` 要和闭环覆盖表中的任务归属一致。
- `cards` 按 `tasks/<卡名>.md` 记录。使用同样的复核字段，另加门禁报告的 `sha256`。派发检查整卡摘要及保留计划或已应用 replan 的归属。
- `replans` 按 preview 返回的版本摘要记录。preview 遇到缺少复核时会在错误中给出候选摘要。approve 后重试同一提案，apply 会用同一版本再次检查。生成的后继卡在派发前仍需整卡复核。

交互式 PM 和 autopilot 会在 `PLAN → TASKS` 阻断范围问题。命令行使用 `python <MW 安装目录>/scope_review.py <项目根目录> <key> --advance` 经过同样的检查推进阶段。省略 `--advance` 只检查。直接运行外部 AgenticTask 原生脚本只执行原生闭环检查。

已有 §0 的 key 要补齐简短两行目标和复核。没有 §0 和范围复核记录的旧 key、Codex-lite 与框架内部无卡调度沿用各自入口。
