# Achieved: mw-codex-local-relay

## 系统行为变化
新增 loopback Codex CLI 转发服务；opt-in 后 agent-team-loop 的 PM 与 pi workers 可通过 codex 路由复用本机 ChatGPT 登录。完整上下文逐请求传递，工具请求返回 pi 执行，服务处理鉴权、容量、超时和断连清理。默认关闭。

## 关键决策
使用独立 Python HTTP 服务与 Extension API 接入，保留原有派发命名空间；采用 CLI output-schema 转译文本/工具请求，不把 CLI 会话混入当前聊天。启用流程使用独立 pi agent 目录，隔离 pi 自身的 OAuth 凭据优先级。

## 触达面
packages/multi-workers/codex_local.py、test_codex_local.py、docs/codex-local.md；coding-agent 的 agent-team-loop/index.ts、shared/codex-local.ts 与对应扩展测试。

## 遗留
- 原有嵌套 worktree 的 Biome 配置阻断根 npm run check；归原有工作区维护处理，本次未改该目录。定向 Biome、全仓类型与其余 check 子命令通过。
- 源码实现及真实账号冒烟已完成，dist/运行进程的构建安装激活待用户执行或另行要求；本次遵守不运行 npm build 的仓库规则。
- 首版文本、缓冲返回、逐次历史回放；图像与原生 streaming 不在首版范围。

## 沉淀
经用户明确确认，已于 2026-11-06 16:41（Asia/Shanghai）增量更新 `_arch_snapshot.md`，纳入本地转发模块、可复用资产、验证与部署边界；未改既有用户配置。测试合计 25 项通过，真实文本和工具闭环通过，详情见 evidence/quality-gate-report-20261106.md。
