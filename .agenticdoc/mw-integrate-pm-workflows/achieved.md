# MW PM 功能集成

## 系统行为变化

`dev/AgentTeam` 包含六个独立提交，依次修复 PowerShell here-string 扫描前进、收紧 PM replan 触发、隔离窗口认领并投影全部 active key、提供独立 `/mw pm-state compact`、连接 Codex PM 与其 MW 窗口，并支持已验收的班次委派与只读观测。

最终提交 `9c2e6b18d` 的干净导出通过静态检查、MW 构建、扩展加载自检及 PM 状态压缩 CLI 冒烟。提交范围及执行证据见 `codex_doc.md` 和 `evidence/codex-pm/self/`。本机 Gaze 决策路由及其他会话的工作区内容已保留。

## 遗留

`mw-issue-feedback` 的隔离候选通过 180 项离线测试。原生审计拒绝 TASKS 闭环，缺必要 FLOW 行、计划裁剪、保留任务和 AC-001 到 AC-006 覆盖，旧 DONE 门禁仍缺质量门禁报告。真实已安装窗口的跨项目验收仍待补。Issue 源码留在原工作区，原 key 继续 `EXECUTE / idle`。

DP Stage grant、受限跟进及持续值守仍由各自任务推进。实际镜像目录拓扑未纳入干净导出的运行验证。本次为本地分支集成和隔离构建，安装、重载及推送未执行。
