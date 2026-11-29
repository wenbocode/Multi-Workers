# DP 证据字段提示交付

## 系统行为变化

`evidence_refs[].field` 校验失败时，CLI、阻塞记录和 Pi 工具返回 `allowed_fields`。列表来自当前请求实际可绑定的文本字段，数组项带索引。相同逻辑 ID 重放保留提示。新版发布 `dual-independent-20261121-dp-evidence-field-hints` 已安装。

## 验收证据

- AC-001/002 自验通过。原请求离线复现三个字段绑定错误，并返回所需的三个替代路径。仅改这三处后同一原始材料的三份证据均完成本地准备。44 项 TypeScript、197 项 Python 与 `npm run check` 通过。见 [候选验收](evidence/codex-pm/self/1795196458276624100-xekaqyvm/result.json)。
- AC-003 自验通过。新进程加载全局扩展，核对 SHA-256 和 CLI 入口，验证真实本地拒绝、窗口提示和阻塞记录一致。见 [安装验收](evidence/codex-pm/self/1795196521417084700-ka962i3d/result.json)。

## 遗留

旧窗口未重载，历史请求未重发。实现位于独立发布目录。主工作树仍需前置源码合入，保留本次 [源码补丁](evidence/implementation.patch) 供后续集成。本次无 Git 提交。
