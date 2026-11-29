# Bearing Bearer 说明误报修复

## 系统行为变化

修复 MW 决策材料对 `Bearer header` 紧接中文及历史占位符的误报。真实形态的 Bearer 值、显式 Authorization 赋值和精确匹配的已知凭据仍在发送前被拦截。

## 验收证据

- AC-001、AC-002 通过本地 `dp-pm-steer` 测试传输验证，见 `evidence/codex-pm/self/1795167031054908900-hrad_gcz/result.json`。
- 扩大回归的 32 个失败与同工作区使用旧规则时的失败 ID 一致。隔离副本的 `npm run check` 通过。以上为自验。
## 遗留

Bearing 的运行中 PM 会话及实际提交由 Bearing key 持有人接续。本次验证使用合成凭据与测试传输。
