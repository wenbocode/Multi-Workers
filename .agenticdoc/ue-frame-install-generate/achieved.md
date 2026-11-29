# Achieved: ue-frame-install-generate

## 系统行为变化

`mw ue-continue-develop-frame` 从“默认在 Game/Plugins 新建框架同名目录并报检查通过”改为
“在已存在的 UE 插件内安装框架，且只有模块规范真正生成后才报成功”：

- `install` 必须显式 `--module`，目标须是 dual `Game/Plugins` 下已存在、含 `*.uplugin` 的目录；
  缺参/不存在/非插件/非 dual 时退出 2 且零写入。目标已有 `agent/` 时只校验，不覆盖模块数据。
- 首装写入框架草稿后，`mw.py` 用 terms/testcase/gates/DESIGN/design_status 判定缺口，
  输出缺口清单并退出 3（不再打印“完整规范包检查通过”）。
- 新增 `verify` 子命令：缺口补齐且 `catalog.py --check`、`package_gate.py` 通过时退出 0，
  输出 terms/testcase/gates 数量与 `agent/REVIEW.md`。
- Pi `/mw ue-continue-develop-frame install|verify` 在退出码 3 时通过 `deliverPmAlert` 把
  “按 GUIDE 依据真实源码生成 catalog.json 与 DESIGN.md，再 write/check/package_gate/verify”
  的指令交给当前 PM Agent；条目保持 proposed 待人工审核。
- `install.py` 增加 `source_roots` 存在性校验，目录生成失败不再让安装阶段直接失败（改为草稿状态）。
- 两份 README 同步新语义；新增 `packages/multi-workers/test_ue_frame_install.py`。

影响面：`packages/multi-workers/mw.py`（安装命令契约）、模板 `install.py`/README、
`packages/coding-agent` 的 `/mw` 命令分支（仅委托与消息投递）、模板测试。模板 `agent/*`
的生成契约与门禁脚本语义未改。

## 验收

| AC | 结果 | 证据 |
|---|---|---|
| AC-001 | PASS | `evidence/verify-install-contract-20261124.md`、`evidence/cli-run-20261124.txt` |
| AC-002 | PASS | 同上（exit 3 + 5 条缺口 + 无旧成功文案） |
| AC-003 | PASS | 同上（verify exit 0、terms 2/testcase 1/gates 3） |
| AC-004 | PASS | unittest 字节不变断言 + `ui-bridge.ts` 的 `deliverPmAlert` 分支 |
| AC-005 | PASS | `evidence/test-ue-frame-install-20261124.txt`、`evidence/test-template-20261124.txt`、`evidence/quality-gate-report-20261124.md` |

## 遗留

1. 全局运行版本已更新到 `mw-ue-frame-install-agents-rule-20261124`（`bin/mw.cmd`/`bin/pi.cmd` + 全局扩展 bundle + serve 已重启）；
   已打开的 pi 窗口需 `/reload` 或重启后才加载新 bundle。详见 `evidence/release-20261124/SUMMARY.md`
   与 `evidence/release-20261124/AGENTS-RULE.md`。
2. 模板测试 `test_real_registration_generates_proposed_testcase` 为改前即存在的失败（发布副本同样失败），
   属既有基线；若需修复另立 key。
3. 有已注册 UE AutomationTest 的插件，install 阶段 `catalog.py --write` 会报“Uncatalogued UE AutomationTest”，
   本版按设计把它记为草稿的 `catalog: pending`，由 PM 生成阶段补齐；若要在安装阶段给出更细提示，
   可另立改进项。
4. 全仓 `npm run check` 被 `.mw/releases/**`、`.tmp/**` 下嵌套 `biome.json` 阻断（既有环境噪声）；
   本次以文件级 biome + `tsgo` 覆盖，仓库整体 check 修复另立 key。
