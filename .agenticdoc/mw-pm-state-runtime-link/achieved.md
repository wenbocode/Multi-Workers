# Bearing 的 PM 压缩运行时兼容

## 系统行为变化

pi 的 PM 压缩走专用 `.mw-pm-state-path`，或从当前 MW 安装定位同目录的 `pm_state.py`。现有 `.mw-py-path` 继续指向发布环境。以现有全局扩展的精确发布基线生成并安装压缩命令，保留原发布文件备份 `.tmp/mw-pm-state-runtime-link/installed-before.js`。安装 SHA `0a68707cb52b84fbc133623333c7233308b968416a19a42b064aba9e8492103d`。

## 验收

PM 自验覆盖 AC-001～003。实际旧版 CLI 拒绝 `pm-state`，通过安装后的扩展沿专用路径归档成功，原始内容逐字节可恢复，活动认领保留。定点测试 50 项，TypeScript 检查通过。命令证据见 `evidence/codex-pm/self/1795062295360157700-8swg4qds/`。

## 遗留

Bearing `work-memory` 仍归当前 pi 窗口，验证未调用真实模型或修改 Bearing。窗口空闲后 `/reload` 再运行裸命令。`npm run check` 的嵌套 Biome 配置阻断归相应证据维护任务。
