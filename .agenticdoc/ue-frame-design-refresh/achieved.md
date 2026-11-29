# UE 设计刷新与事后校验

## 系统行为变化

- 模块可保存含源码文件摘要的改前基线。Agent 在实现后运行 `design_gate.py --refresh-plan --baseline`，从 JSON 获取新增、修改、删除的路径，核对实际实现和调用者，刷新设计。
- `package_gate.py --baseline` 检查当前目录、设计结构与源码引用，以及本轮工程记录对基线和当前输入的绑定。正式 G-DESIGN 仅接收改前基线参数。初装复核对就绪设计检查章节、流程图和源码引用。
- 更新了模块内的 Agent 入口、GUIDE 和 Worker 工作协议。按实现与原验证材料修正 `.agenticdoc/ue-frame-install-generate/design.md` 中首装和复核的门禁顺序。

## 验收

- 自验 AC-001/002：临时插件 CLI 9 项通过。验证源码增删改、过期目录、设计未更新、无工程记录、过期记录、空基线和有效验收。证据为 `evidence/codex-pm/self/1795587914137131500-pdtnr5a8/result.json`。
- 自验 AC-002：模板 10 项通过，正式 G-DESIGN 拒绝刷新计划、缩写和帮助参数。证据为 `evidence/codex-pm/self/1795587958814718400-i6px19q8/result.json`。
- 自验 AC-003：核对安装设计、Agent/Worker 指引和模板 README。证据为 `evidence/codex-pm/self/1795587987692058600-9givy8pc/result.json`。
- `npm run check` 通过。独立只读复核确认正式门禁的参数旁路已修复。

## 修改面

- `packages/multi-workers/templates/ue-continue-develop-frame/MW-TASK.md`
- `packages/multi-workers/templates/ue-continue-develop-frame/README.md`
- `packages/multi-workers/templates/ue-continue-develop-frame/package/AGENTS.md`
- `packages/multi-workers/templates/ue-continue-develop-frame/package/DESIGN.md`
- `packages/multi-workers/templates/ue-continue-develop-frame/package/agent/GUIDE.md`
- `packages/multi-workers/templates/ue-continue-develop-frame/package/agent/gates/design_gate.py`
- `packages/multi-workers/templates/ue-continue-develop-frame/package/agent/gates/package_gate.py`
- `packages/multi-workers/templates/ue-continue-develop-frame/package/agent/gates/run.py`
- `packages/multi-workers/templates/ue-continue-develop-frame/tests/test_template.py`
- `packages/multi-workers/test_ue_frame_install.py`

## 遗留

全局版本和已有实例的运行时同步留待部署。在真实 UE 工程上的业务回归由各模块按影响面执行。
