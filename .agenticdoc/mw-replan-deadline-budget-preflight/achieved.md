# 已交付

## 系统行为变化

正式重规划预览会检查超时父链后继是否声明固定子预算，覆盖现行父链和原记录没有结构化超时字段的历史父链。已发布的旧卡缺少 `parent_matter_ref` 时，Python 与 pi 的派发拒绝同时显示原因和父 run ID。

## 验收

- AC-001、AC-002 经 Codex 自验，83 项重规划回归通过。见 `evidence/codex-pm/self/1795508356110126700-fkvpz067/result.json`。
- UEPerformanceFlow 实际 T123 的派发前置与重规划预览均指出缺少固定子预算声明，原发布记录、卡和队列字节一致。见 `evidence/codex-pm/self/1795508399678430100-zz07zf5p/result.json`。
- pi 阶段授权及派发集成套件 18 项通过，改动文件的 Biome 检查通过。

## 遗留

全量 `npm run check` 被既有快照和发布副本的嵌套 Biome 配置阻断。项目现场仍在 EXECUTE，原 MW PM 在有效的宿主额度下发布并派发后继。
