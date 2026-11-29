# 本机 MW 部署与验收

## 系统行为变化

本机新开的 pi PM 接收按独立可验收结果拆 key、按下游依赖定义边界以及任务卡列明首个可验证结果与验证操作的指令。交互式派发保留原卡的 12 分钟，worker 正常交付。autopilot 生成卡保留原卡的 0.1 分钟，worker 在 6 秒触发 wall timeout；该卡正文为 99 分钟，项目默认是 45 分钟。

## 验收证据

AC-001 在 evidence/manifest.json 和 evidence/pre-install.zip；AC-002、AC-003 在 evidence/smoke-result.json 与 evidence/smoke-runs.zip。Codex 自验。早先一次模型路由配置使用占位凭据收到 401，最终改用仅回环地址的临时模型服务，实际 pi、派发工具、队列、launcher 和 watchdog 均参与验证。

## 遗留

本次覆盖新启动进程。三个业务项目的 key 和任务卡保持原样。真实模型对业务需求的拆分质量尚无本次验收数据。
