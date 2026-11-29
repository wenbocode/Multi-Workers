# mw-window-compact-model

## 系统行为变化

MW 的 `/mw context compact-model [provider/model|clear]` 支持当前窗口运行时内存配置；查询和 context show 显示来源。
手动、MW 自动及 overflow 压缩独立选择模型，重新解析目标认证、端点、输出和上下文限制；任务请求及 tree summary 保持原模型。
原生摘要 HTTP 400 现在区分 parameter、model、context、request_format 和 generic bad_request，安全投影不输出上游原文。

## 验证

6 个定向文件 91 用例通过，完整 npm run check 通过，差异自查 PASS，证据逐项见 quality-gate-report-20261114.md。
仅实现者自验、自查，没有独立执行者复核；全部模型请求使用 faux provider，本地 HTTP 回归只访问回环地址。

## 遗留

本次交付源码与文档，不构建安装、不提交。已运行的窗口仍需按现有流程更新扩展 bundle 并重载；此操作由后续部署步骤执行。
目标模型容量不足时仍会预算拒绝；400 未知格式只报 bad_request，接受该最小实现边界。2026-11-14 用户确认后已增量更新架构快照的可复用资产，保留源码交付及验证范围。
