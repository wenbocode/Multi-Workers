# Design: ue-frame-install-generate

2026-11-25 按最终实现校正了首装和复核的门禁顺序。开发变更的设计事后校验由 `ue-frame-design-refresh` 补充。

## 1. 结构与职责

```mermaid
flowchart LR
    Pi["Pi /mw 命令"] --> Bridge["ui-bridge 委托"]
    Bridge --> Cli["mw.py ue-continue-develop-frame"]
    Cli --> Guard["dual + 插件 + *.uplugin + source_roots 校验"]
    Guard -->|"首装"| Installer["install.py 写草稿并尝试生成目录"]
    Guard -->|"verify 或重复安装"| Gate["package_gate 规范包校验"]
    Installer --> Judge["模块规范判定 terms/testcase/gates/DESIGN"]
    Gate --> Judge
    Judge --> Draft["退出码 3 草稿 + 缺口"]
    Judge --> Done["退出码 0 摘要 + REVIEW.md"]
    Draft --> Pm["PM Agent 依据源码生成"]
    Pm --> Gate
```

- `mw.py`：首装校验目标、复制框架、判定缺口。重复安装与 `verify` 先执行规范包门禁，再判定缺口。
- `install.py`：校验 `source_roots`，保护已有 `agent/`。目录生成失败时记录 `catalog: pending` 并保留已安装的草稿。
- `ui-bridge.ts`：薄委托；退出码 3 时用 `deliverPmAlert` 把生成指令交给当前 PM Agent，0 时提示成功，其余提示错误。
- 模板 `agent/*`：不改 schema，不自动批准条目；LLM 生成的 catalog/DESIGN 以 `proposed` 状态待人审。

## 2. 判定（`mw.py`）

`_ue_frame_gaps(target)` 返回缺口列表，空列表表示模块规范完成：

1. `agent/module.json` 可解析且 `source_roots` 非空。
2. `agent/terms.csv` 至少一条 `path` 落在某个 `source_roots` 之下（框架自检术语不算）。
3. `agent/testcase.csv`、`agent/gates.csv` 至少各一条。
4. `module.json.design_status == "ready"`。
5. `DESIGN.md` 首行不含 `（草稿）`。

首装时目录生成失败可保留草稿，例如插件已有尚未登记的 UE AutomationTest。重复安装与 `verify` 运行 `package_gate.py`，检查目录复现、引用和 Python 协议。失败返回 1 并打印日志尾部。就绪设计还检查章节、图和源码节点引用。

## 3. 退出码

| 码 | 含义 | 输出 |
|---|---|---|
| 0 | 规范完成 | terms/testcase/gates 数量 + `agent/REVIEW.md` + 人工审核提示 |
| 3 | 框架已装、规范未生成 | 草稿声明 + 缺口 + 下一步生成指令 |
| 2 | 用法/环境非法 | 具体原因（缺 --module、非 dual、目录不存在、无 uplugin、源码目录缺失） |
| 1 | 执行失败 | 阶段名 + 目标 + 日志路径 + 日志尾部 |

## 必要功能路径

| FLOW | 入口或触发 | 可观察结果 | VC |
|---|---|---|---|
| FLOW-001 | `install` 缺 `--module` / 非 dual / 插件目录不存在 / 无 `*.uplugin` | 退出码 2，目标目录零新增文件 | VC-001 |
| FLOW-002 | `install --module Plugins/Existing` 首装 | 框架文件写入，输出草稿与缺口，退出码 3 | VC-002 |
| FLOW-003 | 生成 catalog/DESIGN 后 `verify --module ...` | 退出码 0，输出 three-catalog 数量与 REVIEW.md | VC-003 |
| FLOW-004 | 重复安装；Pi 命令返回缺口 3 | 重复安装只校验；退出 3 时 Pi 把生成指令交给 PM | VC-004 |
| FLOW-005 | `catalog.py --check` 漂移或 `package_gate` 失败 | 非 0 退出，打印日志尾部与完整路径 | VC-005 |

## 5. 验收用例（VC）

| VC | 判据 |
|---|---|
| VC-001 | 临时 dual 工程：四种非法输入均退出 2，且 `Game/Plugins/<name>` 下无 agent/、GOAL.md、DESIGN.md、AGENTS.md 新增。 |
| VC-002 | 同一临时工程的真实插件首装：退出 3；stdout 含“草稿/未生成”，不含“完整规范包检查通过”。 |
| VC-003 | 补齐 catalog.json（目标插件术语 + testcase + gate）与 DESIGN.md（design_status=ready）后 `verify`：退出 0，stdout 含 terms/testcase/gates 数量与 `agent/REVIEW.md`。 |
| VC-004 | 记录既有 `agent/terms.csv` 与 `DESIGN.md` 摘要后再次 install：字节不变；Pi 入口分支投递含模块路径与 write/check/package_gate/verify 的指令。 |
| VC-005 | 人为制造 catalog 漂移后 `verify`：非 0，stdout 含阶段名、日志路径与尾部内容。 |

## 6. 兼容与边界

- 终端用户可用 `--project` 指定控制目录；`verify` 与 `install` 使用同一 `--module` 解析。
- 纯 Python 模块仍可单独运行 `install.py`（不受 dual/`.uplugin` 约束），模板测试保持可用。
- 生成内容不自动批准；`REVIEW.md` 为唯一人审入口，`records.csv` 记录决定。
- 不做：后台 LLM 调用、UE 引擎执行、自动签署。

## 7. 实现后的设计校验

原 CLI 验收覆盖首装草稿、已安装复核和规范补齐后的成功路径。首装跳过门禁的决定见 [D-3](pm-state.md#5-decisions)，实现后的命令结果见 [改后验收](evidence/verify-install-contract-20261124.md)。

插件后续开发按模板 GUIDE 执行。改前保存快照，改后用 `design_gate.py --refresh-plan --baseline` 获取变更路径并按实际实现修订设计，登记工程记录后用 `package_gate.py --baseline` 检查目录、设计及记录绑定。普通 `mw ... verify` 仍是安装复核入口。
