# mw-dual-additional-write-roots — 交付记录

## 系统行为变化

dual 项目现在可以通过 `.agenticdoc/target.yml` 声明仓库外额外可写根：v1 flat dual 支持用户给出的顶层 `additional_write_roots`，v2 `active: dual` 以 `dual.additional_write_roots` 为 canonical 并兼容顶层读侧声明。TS 与 Python 配置解析器只在 dual 且声明非空时条件展开字段，按原生绝对路径、realpath/短名/junction/大小写、重复/嵌套/与 final control-game-engine 重叠进行校验；single、partition、两种声明并存与非法值 fail-closed。

宿主派发把额外根追加到 `workspaceWriteFaceOptions().roots` / `write_face_roots()`，PM profile、`mw target show` 与 doctor 探针缓存 fingerprint 仅在声明时变化；未声明或 `[]` 时配置对象、profile、summary、projection、read-scope、doctor config、fingerprint 和冻结 golden 逐字节不变。Worker 启动时自行重解析同一份 target.yml，声明根内合法写入被接受，未声明外部路径、`..` 上跳、junction 到 Engine、`.git/**` 与 Engine 只读继续沿用既有拒绝码；Game 根不扩大，读面不扩展，不新增 CLI 参数或环境变量，不自动创建目录。

`mw target off|clear` 与 `mw partition set|on|clear` 在切离 dual/迁移写盘前把顶层声明 promote 到 `dual:` 块，遇到不支持布局零写入 fail-closed；v1→v2 迁移保留声明。文档 `packages/multi-workers/docs/dual-engine-policy.md` 与两个包的 `[Unreleased]` CHANGELOG 已说明格式、拒绝条件、边界和兼容语义。

验收证据：`evidence/quality-gate-report-20261124.md`、`evidence/verify/quality-gate-commands.json`、三张实现卡 output.md 与独立 review 报告。新增 TS 19/19、Python 19/19 通过；定向 biome/tsgo、py_compile、控制字符、diff-check、5 个只读 npm check 子命令、plan_closure 与 scope_review 均 exit 0。

## 遗留

1. 共享脏工作树有 7 个既有基线失败：`007-uproject-zero` fixture 缺 `game/` 目录、`write-face-runtime.test.ts` 5 个 `interceptorCount` 断言、短名 `%TEMP%` 下 2 个 e2e 前置断言。改动前后失败集合一致，新增破坏 0；长名 TEMP 下 Python 仅剩 007。去向：本轮按项目 Windows 基线规则接受不处理；`007` fixture 与 `worker-mode.ts` 由各自 owner/另立 key 处理，短名 TEMP 按 P-027 用长名路径验收。
2. `_migrate_v1_text` 仍会丢弃 v1 顶层 `engine_writable`，这是本 key 之前已存在的丢失；未在本次顺带修复。去向：另立 key 或由 engine_writable owner 处理。
3. `mw target set` 在“两种声明并存”文件上沿用既有“先写 bootstrap 再 reload 告警”行为，不是零写入；配置解析器本身仍 fail-closed。去向：记录接受，若需 CLI 零写入一致性另立 key。
4. 未验证真实 `D:/Dark/Saved/`、`D:/Dark/Agents/temp/` UE 工程，未验证非 Windows junction 实机、真实安装重载 Worker、发布/提交；未运行根 `npm run check`、全量测试或 UE/UBT 构建。去向：接受本轮范围外，由目标环境/后续验收 key 覆盖。
