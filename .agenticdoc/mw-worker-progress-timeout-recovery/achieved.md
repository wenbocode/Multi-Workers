# Worker progress and deadline recovery

## 系统行为变化

- coding 和只读 Worker 可用 `report_worker_progress` 为当前 run 保存里程碑、已完成验收项及证据、剩余工作和阻塞。PM 可用 `read_worker_progress` 读取精确 run。宿主观测的在途工具与最近活动独立保存，Worker 墙钟超时后仍可读取。
- `replan_tasks inspect` 认定精确 run 的 `worker-deadline`，回读最后进度和产物路径。PM 用该快照发布重规划，派发时必须有当前认领的决策回执及经认证 PM 阶段的新预算。后继以独立 run 启动，并记录超时源的 run ID。
- 派发、conductor、孤儿恢复及启动前核对持久化分配、冻结卡片、写入范围、授权撤销、父链取消和剩余期限。同一个后继卡片使用稳定的预算预留标识。派发中断后复用已预留的额度。

## 验收证据

- AC-001、AC-002、AC-003 使用 faux provider 和可控时钟验证两类 Worker 上报、越界证据拒绝、旧 run 与陈旧进度识别、长工具活动与业务进度分离，以及墙钟超时后的保留。PM 工具与重规划读取面均有覆盖。
- AC-004、AC-005、AC-006 使用本地阶段授权、决策账本及临时队列验证 PM 预留、新 run 启动、过期及撤销拒绝、预算不足和写入范围变化、启动前取消、并发去重与孤儿恢复。跨语言集成在预算预留之后模拟入队中断，恢复仍只保留一次预留和一个新队列项。
- [AC-001 至 AC-006 自验日志](evidence/codex-pm/self/1795329021156132100-2t38hem2/command.log) · [证据记录](evidence/codex-pm/self/1795329021156132100-2t38hem2/result.json)。这是实现者自验。TypeScript 类型检查和触达文件的 Biome 检查通过。

## 遗留

- 运行中延期单独跟踪。实际项目安装和 UEPerformanceFlow 现场冒烟留待部署环节。
- 全仓 `npm run check` 被已有发布目录与验收快照的嵌套 Biome 配置阻断。扩展回归中，七个旧 PM 通道用例遇到 Windows 硬链接 `EPERM`，一个旧 launcher 用例缺少历史 BOM 任务卡。最终定向验收记录了本次范围内可执行的测试。
