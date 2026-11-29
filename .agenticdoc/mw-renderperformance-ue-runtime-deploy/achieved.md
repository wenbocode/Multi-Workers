# RenderPerformance 的 MW 候选部署

## 系统行为变化

RenderPerformance 的 MW 服务切换到 `E:/gitlite/Multi-Workers/.mw/releases/renderperformance-ue-runtime-20261122`，以项目当前正在运行的发布版为基线，仅移植 UE 生成写面改动。旧 PID 43672 正常退出，新 MW PID 53316 与 Launcher PID 63072 正常运行。该服务启动的 Worker 使用候选目录优先的 PATH。全局启动器和 MW 主仓服务保持既有部署。

## 验收证据

AC-001～003 见 `evidence/codex-pm/self/1795317226402340400-vrpvtdxs/result.json` 以及同目录命令日志。候选构建、模块自检、服务身份和 T019 两处写面预检通过。候选 Worker 对未声明路径及 marker 的直接写入保持拒绝。结果为 Codex 自验。

## 遗留

既有 PM 进程尚待通过 `bin/renderperformance-pm.cmd` 打开候选版并恢复项目会话。实际 T019 派发和 Editor 启动由 RenderPerformance 的业务 PM 接续。回滚基线为 `.mw/releases/mw-current-20261122`，原发布路径保留。
