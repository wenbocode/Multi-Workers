# Multi-Workers 本地 Codex 代理恢复

## 系统行为变化

本项目通过 127.0.0.1:7012 的独立代理使用原有项目口令。7010 由 SceneProfiler 监听。PM 自验使用原故障模型 gpt-6.1-sol，返回 ready、login=chatgpt、model_check=passed。结果见 evidence/codex-pm/self/1794898188018544800-b5d9eqgr/command.log。

## 遗留

代理已恢复。失败的原消息由用户在 pi 窗口重试。
