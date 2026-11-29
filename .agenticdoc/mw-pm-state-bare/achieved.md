# 裸命令自动压缩 PM 状态

## 系统行为变化

拥有完整 SDD key 的空闲 pi 窗口直接执行 `/mw pm-state compact`，由当前 PM 模型整理接续正文，并调用归档器保存原字节和替换状态。压缩器在锁内确认当前进程认领和原文件指纹，保留索引、PM 认领镜像与已有门禁条目。手动预演和应用接口照常可用。

全局 `agent-team-loop.js` 已原子替换。仅应用了本次编译差异，反向可逐字节恢复原 bundle。备份 `.tmp/mw-pm-state-bare/installed-before.js`，安装 SHA `2cdbf24c6b6d9684747881885fdbd84ae1ed5067d25920765e77629d130c2286`。

## 验收

PM 自验覆盖 AC-001～003，见 `evidence/codex-pm/self/1795061724796955900-oozdaaoe/`。安装后使用真实 Python 和固定摘要模拟模型提交，在隔离项目实作压缩并核对原文件 gzip、权威索引和保留认领。49 项窗口测试、12 项 Python 测试及 TypeScript 检查的 rc0 运行见前一批 `evidence/codex-pm/self/1795061686774968300-wmi44e2u/command.log`，该批次源码绑定因并行改动过期。

## 遗留

已打开 pi 窗口需在空闲时 `/reload`。验证未调用真实模型或改写 Gaze，由其当前窗口直接运行。全仓 `npm run check` 的嵌套 Biome 配置阻断属于 `mw-pm-dp-continuity` 证据维护范围。
