# dual-ue-editor-ui-skill 交付记录

## 系统行为变化

- 通用技能包提供任务布局、成功和失败状态、真实 UE Editor 双状态截图验收，包含原图和跨面板类型示例。参考图与附件的 SHA-256 一致。
- dual 开启时向控制根和游戏根发布项目技能，更新、换游戏根和离开 dual 时按归属及内容一致性处理托管副本。工程自管副本保留。加载沿用 pi 的项目可信设置。
- 源码发布按 Git 树打包，技能源、参考文档和图像都位于发布树。已安装 dual 项目可显式运行 `mw target skills-sync`。

## 修改面

- `packages/multi-workers/dual_skills.py`
- `packages/multi-workers/mw.py`
- `packages/multi-workers/test_dual_skills.py`
- `packages/multi-workers/test_mw_target.py`
- `packages/multi-workers/skills/dual/ue-editor-ui/SKILL.md`
- `packages/multi-workers/skills/dual/ue-editor-ui/references/layout-example.md`
- `packages/multi-workers/skills/dual/ue-editor-ui/references/sceneprofiler-layout.png`
- `packages/multi-workers/README.md`
- `packages/multi-workers/CHANGELOG.md`

## 验收

- 技能结构自验 `evidence/codex-pm/self/1795577180030638600-qm372b_k/result.json`。
- 通过已安装 pi SDK 覆盖启用前、启用后及清除后，验证信任的控制根和游戏根均可发现。自验 `evidence/codex-pm/self/1795577186235689900-gft0btxv/result.json`。
- CLI 与目标配置自验 85 项通过，证据 `evidence/codex-pm/self/1795577194560600400-h9nf97e8/result.json`。npm run check 通过。
- 独立复核确认源码归档收录路径并发现三项部署边界问题，已在实现中处理。
- 最新全项自验 `evidence/codex-pm/self/1795577288599676200-gtnj8lcz/result.json`。

## 遗留

改动在工作区，实际发布和业务项目升级留给后续发布。两项现有 junction 测试因 Windows 沙箱不允许建立链接被排除；报错发生于夹具的 mklink。真实 UE Editor 的界面行为截图由采用本技能的后续界面任务提供。
