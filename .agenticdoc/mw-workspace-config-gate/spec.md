# Spec: mw-workspace-config-gate

## §0 Goal Alignment
来源：.agenticdoc/goal.md（legacy established）。对齐：让 PM/worker 在明确的工作区配置下协作，防止控制区漏配后错误判断写面。
GC-1：复用文件驱动协调与现有派发层，不改 pi 核心、不增加调度器。GC-2：保留 workers.lock、写面授权与现有拒绝通道。冲突：无。
预期收益：dual/partition 首次漏配或配置丢失后，两个派发入口均拒绝，不写任务或队列。

## §1 功能概述
用户已授权修复漏配门禁，覆盖 dual/partition 并补回归。当前没有独立预期模式事实源，不能从缺文件推断项目是 single；因此派发必须有显式工作区选择。普通查询可继续显示 single/default，但 default 不再授予派发资格。有效 target.yml 或完整目标环境变量可建立模式；真正 single 用 active: single 或 mode: single 明确选择。调研见 evidence/research/spec-workspace.md。

## §2 约束与范围
实现 TS PM 与 Python conductor 的派发门禁、错误定位信息和配置指导。缺失、空、仅注释或空映射不得默认为 single 并入队。保留已配置 dual/partition、显式 single 和完整环境变量激活；不解析自由文本猜模式。验证只用离线临时项目，无真实 worker/provider 调用。不构建、不提交，不触碰其它会话改动。

## §3 验收标准
AC Locked: 2026-11-13（用户明确授权本修复）。
| AC | 描述 |
| --- | --- |
| AC-001 | 在 dual 或 partition 项目首次漏配或配置被删除时，TS 与 Python 派发均拒绝，队列字节及既有任务文件不变，Python 不创建 worker 目录。 |
| AC-002 | 在配置为空、仅注释、空映射或仅无关字段时，两个入口拒绝；source=default 的错误包含控制根、target.yml 路径、mode=single、source=default 和明确的三模式修复指导；仅注释/null 等已有结构错误保持原错误类型。[REVISED @ 2026-11-13：代码核验确认仅注释已在通用解析阶段拒绝，保留既有分类，不放宽拒绝判据。] |
| AC-003 | 在显式 single、有效 dual/partition 配置或完整目标环境变量激活时，派发继续成功；错误/不完整配置仍拒绝。 |
| AC-004 | 在普通无配置查询时，通用 resolver 保持 single/default；文档与初始化提示说明 default 不可派发且不能自动补 single 掩盖 dual/partition 漏配。 |
| AC-005 | 在本改动完成后，新增/修改测试文件全部运行，定向现有派发回归与 npm run check 运行并记录结果；独立执行者复核拒绝副作用及配置正例。 |

## §4 风险与未决项
默认 single 派发改为显式选择是预期行为变更；必须更新既有测试夹具，不得给生产派发自动补 single。旧进程与 bundle 需要后续构建加载，本次源码验证不冒充上线。

## §5 记忆前馈
### 可复用资产
复用 target-config.ts / mw_common.load_target_config 的 source、现有 TargetConfigError、dispatch.py 的拒绝事件、PM workers.lock 和 mw-dual-write-face-fix 跨根身份用例。
### 需规避坑点
P-005 契约须有真实生产入口；P-004 必须同时测漏拦与误拦；P-006 证据输出不能被静默；P-010 / B-001 用小补丁和先算后写，保留换行与其他会话工作。_project_log.md 的既有结案只证明配置存在时的写面修复，不证明漏配阻断。
