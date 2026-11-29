# Spec: mw-deepseek-serve-start
## §0 Goal Alignment
对齐 goal.md 的可靠 PM/worker 服务，继承文件协调、凭证隔离及扩展边界。预期收益：配置 DeepSeek 官方 key 后 mw serve 正常启动，不被不需要的旧代理依赖拖垮。无约束冲突。
## §1 故障与范围
用户 /mw restart 失败。doctor 和 mw.log 证明 deepseek key 被读取→旧 port 7004 配置触发 proxy_multi.py→缺 timi_proxy_cli→serve fatal。pi DeepSeek 已走 direct branch，因此官方 key 不应默认开启旧协议代理。
修正默认路由启动策略，保留显式启用 legacy proxy 能力；回归后恢复当前无在途任务的 serve。无 API 推理、无构建安装、不改认证。
## §3 验收标准
AC-001: 默认 DeepSeek 凭证可用时 serve 不启动旧代理且 launcher 保持工作，配置与 fallback 一致。
AC-002: 显式代理配置或 --deepseek-port 仍能启动旧代理，其异常继续明确失败；其它代理行为不变。
AC-003: 定向测试通过，当前项目 serve 启动并实际存活，保留故障日志，doctor 能说明状态。
## §5 记忆前馈
### 可复用资产
_arch_snapshot.md 的 native provider/direct launcher、serve precheck、可选代理条件；复用 test_serve_doctor fakes。
### 需规避坑点
_pitfalls.md 的隐式路由变更及共享认证写入风险；保留显式 legacy 入口，记录启动路由元数据，不打印 key。
