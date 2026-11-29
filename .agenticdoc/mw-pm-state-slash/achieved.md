# pi 的 PM 状态压缩命令

## 系统行为变化

pi PM 窗口注册 `/mw pm-state compact`，使用当前控制工作区调用 `mw.py pm-state compact`。预演、应用参数和退出结果沿用 Python 的实际行为。全局 pi 扩展仅安装本命令编译差异，启动、服务和框架无需重装，原 bundle 在 `.tmp/mw-pm-state-slash/installed-before.js`。

## 验收

PM 自验见 `evidence/codex-pm/self/1795060937878658800-rz362j94/`。46 项定点测试与 TypeScript 检查通过；安装后的默认导出可加载，从安装文件取出的注册处理器真实调用了 Python help 及 Gaze 只读预演。安装 SHA 与候选相同，四个编译差异逆向应用可恢复原字节。

## 遗留

已有 pi 窗口在空闲后执行 `/reload` 或重开以加载扩展。Gaze 实际替换仍等待其 PM 释放认领，由 `mw-pm-state-cli` 跟进。全仓 Biome 嵌套配置阻断由对应证据维护任务处理；`ui-bridge.ts` 既有并行导入顺序待该改动维护者处理。
