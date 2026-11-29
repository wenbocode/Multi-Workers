# mw-lean-execution · 交付记录

## 系统行为变化

- launcher 队列与用量账本共用当前 Worker 的交付状态，重派前结算旧轮次。统计区分状态来源和缺少 Worker run ID 的记录。
- Worker 写入账本保留警告。只读角色的当轮证据报告可满足交付判定，调研和评审的卡片超时下限为 30 分钟。
- PM 可直接发布常规 replan，升级仍要求 DP 裁决。PM 调度闭环、QG、签收和写面守卫沿用原有入口。
- PM 协议与项目约定以竖切和按需调研为默认路径。AgenticTask 规范源将两道调研证据门禁改为提示，并对过大的 key 提示拆分。七个工作区更新了调研模型与备用模型链。

## 验收证据

- 基线恢复后，根目录 `npm run check`、548 项定向测试及七个工作区的配置回读全部通过。 [复验命令和输出](evidence/codex-pm/self/1795514902906224300-st7rno3d/command.log)
- 初验回放了 33 条写入账本历史误判，95 个路径仍在警告中。另有 5 条历史只读交付通过回放。独立评审发现的报告优先级和重派身份关联问题已修复。 [验收记录](evidence/verification.md)

## 遗留

- 全局 MW 安装和 AgenticTask 镜像发布待用户确认。RenderPerformance 试点在发布后确定功能竖切并单独跟踪。
- Windows 沙箱限制了 junction 测试。本机验证范围及基线交接记录见验收证据。
