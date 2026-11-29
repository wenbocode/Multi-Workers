# dual-ue-editor-ui-scope 交付记录

## 系统行为变化

dual 项目的 `.agenticdoc/dual-skills.json` 可以显式选择 ue-editor-ui 部署范围。控制根模式通过已有收据及归属校验清理旧的游戏根托管副本。普通项目默认双根。

全局 MW 已更新为 `mw-ue-editor-ui-scope-b27869971`，以 write-journal 发布为基底。仅 AssetsGate 写入控制根配置。首次同步删除 DarkGame 技能，这个项目第二次同步无变更，pi 在控制根能发现该技能。

## 修改面

- `packages/multi-workers/dual_skills.py`
- `packages/multi-workers/test_dual_skills.py`
- `packages/multi-workers/README.md`
- `packages/multi-workers/CHANGELOG.md`

AssetsGate 项目配置在 `E:/MWWS/AssetsGate/.agenticdoc/dual-skills.json`。

## 验收

- CLI 回归自验 `evidence/codex-pm/self/1795579610317082100-hzqm3c49/result.json`。包括默认、迁移、同一配置重复同步、已改副本保护及旧路径落在引擎根时拒绝清理。
- AssetsGate 两次真实同步与 pi 发现自验 `evidence/codex-pm/self/1795579947768729100-88dolw1z/result.json`。
- 全仓 npm run check 通过。独立复核提出的引擎根边界已覆盖。

## 遗留

部署已完成。发布清单记录工作区叠加文件，仓库源码改动可在后续授权时提交。
