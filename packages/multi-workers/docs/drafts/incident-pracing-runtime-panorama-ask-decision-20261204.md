# 现场记录：`pracing-runtime-panorama` 的 `ask_decision` 9 轮纯格式空转（2026-12-04）

## 1. 现场概览

- **项目**：`E:\MWWS\PRBigWorld`
- **Key**：`pracing-runtime-panorama`（只读研究型 key，主交付 `evidence/pracing-runtime-panorama.md`，81778 B，SHA256 `030f9d97b30f347f3c67d235e8db8f19bb4c84d9013fef8ba0c9daa409b5facd`）
- **PM 窗口 Claim-Id**：`WENBOZHOU-PC5:62540`
- **MW 运行版本**：`0.83.0`（commit `cbe9afbaa143c02e739f60aee1ddfca7796a5632`，`serve.meta` 指向 `E:\gitlite\Multi-Workers\packages\multi-workers`）
- **发生时段**：2026-12-04 14:41–14:48（全量质量报告在 14:41 已完成 PASS）
- **项目 decision 开关状态**：
  - `E:\MWWS\PRBigWorld\.mw\decide.json`：**不存在**（transport = `unconfigured`）
  - `E:\MWWS\PRBigWorld\.mw\decide-points.json`：**不存在**（按 `mw-decide-default-off`，8/8 个 DP 全部默认关闭）
- **Decision Monitor 状态**：
  - `.mw/decide-monitor.json`：14:45 已启动（port `43175`，pid `20228`，project_id `5f90aa11eace5e28`）
  - `.agenticdoc/_autopilot/`：仅存在 `timeline.jsonl`；`decisions.jsonl`、`decisions-wire.jsonl`、`decision-lifecycle.jsonl` **全部不存在**
  - Monitor 看板显示该 key 决策记录：**0 条**

## 2. 9 轮空转时间线与两份草稿快照

全量研究质量核查（T-009 独立审查、T-010-readonly-config-review 发现 F-01/F-02/F-03、用户授权 REVISED、T-010-fix-closure 独立修后复审 PASS、PM 9/9 全量质量报告）已在 14:41 全部完成。随后 PM 试图通过 `ask_decision(dp="dp-QG", trigger="pracing-runtime-panorama-final-qg")` 走正式 QG，产生两份落盘草稿、累计 **9 个修订版本**，全部停在 `stage: "material-preparation"`、`transport: "not-sent"`：

### 草稿 1：`dc130844b55e82aaf5b6f5a12f7fbeb5.json`（14:44，6 个版本）

- **路径**：`E:\MWWS\PRBigWorld\.mw\decision-drafts\dc130844b55e82aaf5b6f5a12f7fbeb5.json`
- **绑定**：`["dp-QG", "pracing-runtime-panorama", "pracing-runtime-panorama-t010-fix-closure", "pm", "WENBOZHOU-PC5:62540", "pracing-runtime-panorama-final-qg"]`
- **修订次数**：`repair_loop.seen` = 6，`repair_loop.failures` = 1，`consecutive_no_progress` = 1
- **被迫进行的纯格式修补**：
  - 修复 `evidence_refs[0].field`、`evidence_refs[1].field`、`preparation.prepared_at`、`preparation.basis_catalog`、`preparation.basis_catalog[1].finding_ids`（触发 1 次 `evidence-preparation-failed`）
  - 手工补写 30 条 `preparation.model_context.terminology` 词条，其中包含大量机械拼接或常规缩写：`ACTOR`、`AL`、`CL`、`CLAUDE`、`CS`、`DE`、`DS`、`EXECUTE`、`FIX`、`FLOW`、`FOV`、`GC`、`GT`、`IO`、`JSON35443`（“文本配置格式名及35443物理行计数的相邻书写”）、`LRU`、`LS`、`MWWS`、`PM16`（“项目负责者与16条实读抽验数量的相邻书写”）、`PR`、`PVS`、`RC`、`REVISED`、`SC`、`SG`、`STAGES`、`STEPS`、`UE`、`UE4`
- **最终卡死诊断**：
  ```json
  {
    "status": "needs-repair",
    "issues": [{
      "field": "model_context.references.VC-001",
      "code": "criterion-reference-unresolved",
      "criterion": "VC-001",
      "source_field": "preparation.model_context.review.VC-001",
      "issue": "missing current criterion text in the bound spec or design"
    }],
    "checks": ["evidence", "authored-terminology"],
    "unchecked": ["complete model request"],
    "consecutive_no_progress": 1
  }
  ```
- **现场核对**：`E:\MWWS\PRBigWorld\.agenticdoc\pracing-runtime-panorama\design.md:94-102` 实际明确存在 `- VC-001:` 至 `- VC-009:` 全部九条 Verification Contract（`## §6 Verification Contract` 节下），但草稿校验器未能从 `design.md` 解析出 `VC-001` 文本。

### 草稿 2：`d5e0df3d1ecfbfb5346ccacf71b735f9.json`（14:47，3 个版本）

- **路径**：`E:\MWWS\PRBigWorld\.mw\decision-drafts\d5e0df3d1ecfbfb5346ccacf71b735f9.json`
- **绑定**：`["dp-QG", "pracing-runtime-panorama", null, "pm", "WENBOZHOU-PC5:62540", "pracing-runtime-panorama-final-qg"]`
- **修订次数**：`repair_loop.seen` = 3，`repair_loop.failures` = 0，`consecutive_no_progress` = 0
- **PM 绕行尝试**：为避开 `VC-001` 解析报错，PM 去掉 `task_key` 并将 `preparation.model_context.review` 改按 5 条 AC（`AC-001`–`AC-005`）组织，同时保留 31 条 `terminology`（新增 `VERIFY`）。
- **最终卡死诊断**：
  ```json
  {
    "status": "needs-repair",
    "stage": "material-preparation",
    "transport": "not-sent",
    "issues": [{
      "field": "preparation.model_context.review",
      "code": "qg-independent-review-required",
      "issue": "pass requires current independently verified AC/VC evidence"
    }],
    "next": {
      "owner": "pm",
      "action": "collect-independent-review",
      "draft_ref": "d5e0df3d1ecfbfb5346ccacf71b735f9",
      "done_when": "Record an independent review bound to the current key and criteria, then resubmit this draft."
    }
  }
  ```
- **现场核对**：独立修后复审 worker `pracing-runtime-panorama-t010-fix-closure@2026-12-04T06:33:14.118Z` 已完成 PASS，报告原样存档于 `evidence/config-fix-review.md`（16421 B）且已 ack；但由于未满足 `dp-QG` 校验器要求的独立评审绑定结构，仍被判定缺少独立评审证据。

## 3. 四重根因分析

1. **根因 1（已确认，本 key 立即修复）：开关检查晚于草稿准备/修复循环**
   - `packages/coding-agent/src/extensions/agent-team-loop/pm/decision-tool.ts` 中，`execute()` 在 `preview: true`、`draft_ref` 续传、或 `.mw/decision-drafts/` 存在未就绪草稿时，先执行 `inspectDraft()`（spawn `mw decide draft`），之后才进入 `runAskDecision()` -> `runAskDecisionCore()` 检查 `.mw/decide.json` 和 `.mw/decide-points.json`。
   - **未核实推断（未读取 PM 会话 transcript）**：结合 `pm-state.md` “正式QG仅材料预演，遇VC当前标准绑定解析问题”的记录，推测 PM 首次以 `preview: true` 建出草稿 1，随后非 preview 提交被 `existingRepair` / `draft_ref` 截留进 `inspectDraft()`；确切首调参数序列尚未从 PM 会话日志直接核实。
2. **根因 2（已确认，待后续 key 修复）：Decision Monitor 对 `material-preparation` 阶段完全不可见**
   - `decision_history.py` 只折叠 `decisions.jsonl`、`decisions-wire.jsonl`、`decision-lifecycle.jsonl`、sign-off 与 gates，不读取 `.mw/decision-drafts/*.json`。
   - 任何卡在材料准备/修复循环中的 `ask_decision` 调用在 Monitor 中均为 0 记录，用户无法在看板观察空转轮次和卡点。
3. **根因 3（现象已确认，校验器源码原因待核实）：`dp-QG` 报 `criterion-reference-unresolved: VC-001`**
   - 现场观测：`design.md:93-102` 实际存在 `## §6 Verification Contract` 与 `- VC-001:` 至 `- VC-009:`，但草稿 1 仍报 `criterion-reference-unresolved: VC-001 (missing current criterion text in the bound spec or design)`，迫使 PM 放弃 9 条 VC 改填 5 条 AC。
   - **未核实推断**：尚未审查 `dp-QG` 校验器源码，具体是标题格式解析失败、绑定路径不匹配还是其它规则导致，留待后续 key 查证源码确认。
4. **根因 4（现象已确认，校验器源码原因待核实）：`dp-QG` 独立评审绑定拒止与术语表补写负担**
   - 现场观测：已独立完成并 ack 的 `review` worker（`t010-fix-closure`）未满足草稿 2 的 `qg-independent-review-required`；草稿 1/2 中 PM 共维护了 30–31 条 `terminology`（含 `JSON35443`、`PM16`、`MWWS` 等拼接词或目录名）。
   - **未核实推断**：尚未审查独立评审绑定校验器与 `authored-terminology` 扫描器源码，是否为误伤或绑定格式契约设计如此，留待后续 key 查证源码确认。

## 4. 收益评估

**纯负收益**：
- **产出**：0 次模型调用、0 个 `decision_id`、0 条新增实质发现、0 份正式签收。
- **损耗**：14:41–14:48 共 9 个草稿修订版本、30+ 术语补写、多轮 `mw decide draft` 子进程与上下文 token 消耗。
- **副作用**：项目本身未开启 decision，按 `mw-decide-default-off` 本可在本地完成 VERIFY/收口；PM 却因 `dp-QG` 材料校验报错停留在 `VERIFY`、不敢推进 `DONE`，并额外产出 `evidence/qg-handoff-status.md`。

## 5. 原始现场索引（只读，未修改 PRBigWorld）

- `E:\MWWS\PRBigWorld\.mw\decision-drafts\dc130844b55e82aaf5b6f5a12f7fbeb5.json`（草稿 1，6 版）
- `E:\MWWS\PRBigWorld\.mw\decision-drafts\d5e0df3d1ecfbfb5346ccacf71b735f9.json`（草稿 2，3 版）
- `E:\MWWS\PRBigWorld\.mw\decide-monitor.json`（Monitor 端口 `43175`）
- `E:\MWWS\PRBigWorld\.agenticdoc\pracing-runtime-panorama\evidence\qg-handoff-status.md`
- `E:\MWWS\PRBigWorld\.agenticdoc\pracing-runtime-panorama\evidence\quality-gate-report-20261204-1441.md`
- `E:\MWWS\PRBigWorld\.agenticdoc\pracing-runtime-panorama\pm-state.md`
- `E:\MWWS\PRBigWorld\.agenticdoc\pracing-runtime-panorama\achieved.md`
- `E:\MWWS\PRBigWorld\.agenticdoc\pracing-runtime-panorama\design.md`（L93–L102）
