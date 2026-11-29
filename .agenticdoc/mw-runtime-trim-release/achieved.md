# MW trim 提交与发布

## 系统行为变化

- 八个相关文件提交到 dev/AgentTeam 的 4a8fc9ef4。混合文件按本轮补丁暂存，其它会话的修改保留在工作区。
- 项目 MW serve 以 PID 6464 加载新代码，用户级扩展同时保留已部署的 PM 状态压缩接口。
- 真实 pi PM 和 Worker 运行在独立的 trim-live-smoke key，模型用本地确定性实现。单任务 trim 通过实际检查发布，原 run 消费指令并进入 done。key trim 在 Worker 仍运行时压缩 PM 状态至 535 字节，原文按 SHA 归档，并成功生成原生会话压缩记录。
- [运行结果](evidence/live-trim.json) 和 [AC-001/AC-002 自验证据](evidence/codex-pm/self/1795072731588154600-simhhly2/result.json)。无独立复核。

## 遗留

- 运行验证使用隔离 key。其他活动 PM 窗口保有原认领，可在各自安全节点加载已安装的新扩展。
