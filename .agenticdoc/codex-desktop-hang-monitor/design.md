# Design
## §0 设计前提锚定
spec_path: .agenticdoc/codex-desktop-hang-monitor/spec.md
spec_locked_at: 2026-11-10
ac_count: 3
ac_ids: AC-001, AC-002, AC-003
## §1 方案
独立PowerShell脚本，Get-Process采样CPU累计差值，原生GetSystemTimes和GlobalMemoryStatusEx采整机资源；父PID仅低频CIM查metadata。Windows事件1001/1002只提取ChatGPT.exe的类型/时间/id/version，不存完整Message。后台Start-Process Hidden启动，目录PID/heartbeat/status/stop文件控制。
滚动记录最多100MB，事件前10分钟内存环，触发后收集60s后原子落盘；支持capture.request烟测、24h自动退出。自动复查在当前线程heartbeat中分析新事件；不会承诺持续在线人工盯守。
## §5 Function Flow
5s sample→ring + bounded log；30s WER poll/manual request→pending incident→60s after→incident file；stop/deadline→flush pending→final status。
## §6 Coverage Matrix
启动/样本字段、人工事件前后、停止/恢复、保留上限；真实现场烟测，不触发系统真实hang。
## §7 Verification Contract
VC-001 actual PID+status+samples, Source AC-001, L2。
VC-002 manual trigger保存before/after且metadata安全，Source AC-002, L2。
VC-003 后台独立运行与automation回执，Source AC-003, L2。
## §8 AC → VC
| AC | VC |
|---|---|
| AC-001 | VC-001 |
| AC-002 | VC-002 |
| AC-003 | VC-003 |
