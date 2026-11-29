# Achieved
## 系统行为变化
DeepSeek 默认官方 key 不再自动启动旧 timi 代理，避免缺少 timi_proxy_cli 导致 serve fatal。新增 proxy_autostart=false，默认配置/fallback一致；旧port路由保留，显式 true 或 --deepseek-port 仍启用，代理异常仍fatal。doctor显示与启动策略一致。
## 验证
113 Python回归通过；类型、5个检查子命令、diff-check通过。实际serve恢复 PID48088、launcher70548，doctor healthy且代码fresh，故障log已留底。未调用真实模型。
## 遗留
根npm check嵌套配置债归mw-dp-consolidation维护；全局已安装bundle为旧版本，用户后续构建安装及重开pi加载此前DeepSeek新目录/全局配置。未构建、未提交，不改认证。
