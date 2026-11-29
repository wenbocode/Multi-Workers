# Design
## §0 设计前提锚定
spec_path: .agenticdoc/mw-deepseek-serve-start/spec.md
spec_locked_at: 2026-11-08
ac_count: 3
ac_ids: AC-001, AC-002, AC-003
## §1 架构选型
D-001 DeepSeek provider 增加 proxy_autostart=false，仍保留 port 和原 legacy 路由；serve 凭证筛选读取该标记，缺省 true 保留其它路由策略。--deepseek-port 是显式需求，应覆盖 false。显式代理取配置端口传给 proxy_multi，否则 legacy 配置虽开服务却未监听 DeepSeek 端口。pi 直连 env/argv 不变。
D-002 不吞 proxy 崩溃，不安装私有包；默认不启动无需求代理即可恢复。恢复前确认无活跃 serve/worker，在 .mw 内重命名故障 proxy.log 留底再启动，避免历史 traceback 混为当前故障。
## §5 Function Flow
config credentials→precheck→proxy_autostart/explicit port→proxy or disabled→launcher→serve watchdog。direct DeepSeek→disabled→no optional import；legacy→proxy→existing fatal semantics。
## §6 Coverage Matrix
default deepseek only / explicit true / explicit port / legacy proxy fatal / real local serve start+doctor。
## §7 Verification Contract
VC-001: hermetic serve default credentials starts only launcher; Source AC-001; L2。
VC-002: proxy opt-in and explicit port spawn with proper port; old proxy failure tests remain; Source AC-002; L2。
VC-003: actual start and liveness plus diagnostics; Source AC-003; L2。
## §8 AC → VC 映射表
| AC | VC |
|---|---|
| AC-001 | VC-001 |
| AC-002 | VC-002 |
| AC-003 | VC-003 |
