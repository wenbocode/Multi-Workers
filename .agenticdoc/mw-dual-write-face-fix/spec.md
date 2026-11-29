# Spec: mw-dual-write-face-fix

## §0 Goal Alignment
来源：.agenticdoc/goal.md（legacy established）。服务于 PM/worker 文件驱动并行协作；修复控制根与 worker cwd 分离后的写面一致性。
- GC-1：只在扩展/现有 Python 派发层修改，不修改 pi 核心，不新增调度器。
- GC-2：保留 workers.lock 临界区、逐文件白名单和同文件并发拒绝。
- 冲突：无。预期收益：dual/partition 外部目标可派发，控制端证据可写，同名文件不串根。

## §1 功能概述
用户在 2026-11-10 授权修复，并明确要求同时覆盖 partition。UEPerformanceFlow 的控制根为 E:/MWWS/UEPerformanceFlow，Game 为 D:/Dark/DarkGame，T-19 的六个文件位于 Plugins/PerfPlatform。此前排查已通过实际解析器和运行时判定函数复现拒绝与错位。调研：evidence/research/spec-path-basis.md。

## §2 约束与范围
保持单文件授权；不通过移除白名单或手工入队绕过。dual 的配置根（control/game/engine）、partition 的 control/partition/parent 与显式声明的 named roots 可作为绝对写面根；相对 write_face 始终锚定控制根。配置只定义可声明的根，任务仍须逐项声明文件。控制端本任务目录及本 key evidence 是既有记账例外。硬拒绝（其他 key、索引、pm-state、各根 .git）不受逃生开关覆盖。
实现和验证在 Multi-Workers。保留既有脏改动，尤其 worker-mode.ts 的 context-policy 分支；不提交、不运行 npm run build/npm test，不自动开发 T-19 的 UE 内容。源码验证后核对运行产物，部署缺口如实记录。

## §3 验收标准
AC Locked: 2026-11-10；用户「修复」「同时也看看partition」授权本范围。

| AC 编号 | 描述 |
| --- | --- |
| AC-001 | 在控制根与 Game/Engine 分离的 dual 配置下，两种派发通道接受配置根内的指定绝对文件，根外或含 .. 的声明拒绝且无队列/任务文件副作用。 |
| AC-002 | 在 control、partition、parent 分离的 partition 配置下，两种派发通道接受显式声明的配置根文件，未声明文件运行时拒绝。 |
| AC-003 | 在两个根都存在 src/a.cpp 的条件下，控制根声明只放行控制根该文件，目标根同名文件拒绝；TS/Python 归一结果和冲突判断一致。 |
| AC-004 | 在 dual/partition worker cwd 位于目标根时，本任务 output/report 和本 key evidence 可写；其他 key、索引、pm-state、各根 .git 仍拒绝。 |
| AC-005 | 在两张卡以不同路径形式声明同一文件时，第二张派发因 overlap 拒绝；不同根同名文件允许并行。 |
| AC-006 | 在声明 write_face 且 allow_foreign_write=true 时，运行时仍拒绝声明外文件；只有无声明时的既有外部写入逃生能力保留。 |
| AC-007 | 在 single 模式与现有写面语料下，规定的针对性回归及 npm run check 通过；环境基线失败逐项留证，不改他人代码掩盖。 |

## §4 风险与未决项
TS/Python 必须共享稳定的文件身份；真实路径和 junction 要保持 fail-closed。常驻服务/已有 pi 窗口有加载缓存，源码完成不等于已上线。

## §5 记忆前馈
### 可复用资产
复用 _arch_snapshot.md 的 target config resolver、write-face 交集算子、worker runtime guard、read-scope realpath normalizer 和 WorkerStore 锁；复用现有双语言 corpus。
### 需规避坑点
_pitfalls.md 与内置 B-001：先算后写，避免截断；不移除已有脏改动；不以源码验证冒充 bundle 激活；不把 partition 的 parent 误当只读（mw-partition-parent-extended 已修改语义）。
