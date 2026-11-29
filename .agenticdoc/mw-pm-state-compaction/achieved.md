# PM 接续页压缩

## 系统行为变化

完整 SDD key 的 `pm-state.md` 用于当前交接，历史详情使用任务卡、证据和原字节归档。规则已加入 MW 项目协作指南模板，完整说明与用法见 `packages/multi-workers/docs/pm-state.md`。新增 `packages/multi-workers/pm_state.py compact`，预演输出字节数和源 SHA；实际应用检查空闲认领，保存可恢复全文的 gzip，保留机器字段与显式质量门禁，然后替换接续页。

## 验收

`evidence/codex-pm/self/1795059318648342900-hx_g_vd1/` 覆盖 AC-001～003。27 项定点测试通过，包括逐字节解压、保留显式门禁、拒绝活动认领、过期快照、异常摘要和损坏归档。Gaze 真实输入预演从 317,688 字节到 2,129 字节，源 SHA 前后相同。以上为 PM 自验。

## 遗留

Gaze key 仍为 active，保留原文件，由 Gaze PM 在停写并释放认领后审核摘要、重新预演和应用。新版指南已进入项目模板，已有项目的指南由该项目维护者按需同步。`npm run check` 的嵌套 Biome 配置阻断属于 `mw-pm-dp-continuity` 证据维护范围。
