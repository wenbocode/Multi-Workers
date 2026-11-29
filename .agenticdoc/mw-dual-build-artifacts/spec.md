# Spec: Dual UBT build artifacts

## §0 Goal Alignment
来源 `.agenticdoc/goal.md`。对齐通过扩展实现可并行执行的 PM/Worker 框架，消除把编译缓存误判为引擎源码改动的阻塞。
- GC-1: 仅扩展与 MW 层实现，不修改 pi 核心或 UE 源码。
- GC-2: 文件驱动协调、任务角色与写面限制继续有效；不新增中心调度器。
- 冲突：无。engine_writable=false 的源码保护保留，区分构建必要副作用。
- 预期收益：在源码只读配置下，PM/Worker 能规划、派发并调用 UBT 编译 Game；Engine 缓存不再被当成源码编辑，显式源码编辑仍被拒绝。以离线真实框架入口正反例验证。

## §1 功能概述
用户授权“先允许 UBT 相关”，现场 `E:/MWWS/AssetsGate/.agenticdoc/plugin-release-cx/evidence/readonly-execution-round-3.md` 指出源码版 UBT 写 Engine/Intermediate/Build/SourceFileCache.bin，即便 UsePrecompiled/SkipRulesCompile 也不能完全重定向。文档明确未启动 UBT；不是已观测到 UBT 运行报错。

本 key 独立交付：定义并贯通 UBT 编译允许范围、提示与守卫及回归。下游 AssetsGate 原 PM 消费新的策略文档及运行时；实际插件编译、UHT、加载及功能验收仍归原 key，不在本 key 伪造通过。

范围：TS Extension 的 Engine policy、写面与运行时守卫，以及 Python 镜像、测试和文档。engine_writable 保持 false；不为编译改权限开关。不修改外部项目状态、源码、InstalledBuild.txt；不启动真实 UE 编译或 Editor，不构建安装本框架、不提交（除非后续授权）。UE 本地树仅只读取证。

## §2 约束与并行性
- SPEC/DESIGN 调研：RQ-1 本地 UBT 生成文件/入口；RQ-2 框架拒绝链与最小接线。只读并行，唯一证据文件各不相同，PM 串行维护相位文档。
- 编码按 TS/Python 文件面并行；相同文件仅一名写者，跨语言契约先统一，再集成验证。共享源码已有大量其他 key 改动，精确 edit，不回退、提交或重建他人代码。
- UBT 相关不是命令字符串包含 UBT 就放行。显式源码写入、复制源码和与构建无关的命令不获豁免；路径真实身份、junction、任务 write_face/write_scope、只读角色及并发冲突检查不可静默绕过。
- 不声称静态命令扫描是 OS 沙箱；任意脚本内部副作用仍需要审查。

## §3 验收标准
- AC-001: 在 dual 且 engine_writable=false 下，PM/Worker 提示和 TS/Python 派发 profile 明确允许 UBT 编译及其必要生成物/缓存/日志，不要求为此开启引擎源码写权限；两语言策略文本一致。
- AC-002: 在声明精确且合法的 UBT 构建产物写面时，两条派发路径与 Worker 运行时接受已确认产物路径；Engine 源码与覆盖源码的宽泛 Engine 写面仍被拒绝，冲突检测继续适用。
- AC-003: 在 engine_writable=false 下，合法 UBT 编译入口不因 Engine 路径或其必要缓存被笼统拒绝；普通 write/edit、显式 shell 源码修改或复制、UBT 名称伪装、产物路径经 junction 逃至源码的情况仍拒绝。
- AC-004: 在 single/partition、engine_writable=true 和 task 写面收窄等边界下，既有非 UBT 权限语义不扩大；定点回归覆盖 PM/Worker、TS/Python、shell/detached 入口，验证日志真实留存。
- AC-005: 源码完成后定向测试和静态检查留证，完整 npm run check 如实运行并区分已有阻断；文档列明允许与禁止、保证边界、部署未执行和外部业务验收归属。

## §4 风险与未决项
具体 UBT 产物路径和入口识别由 RQ-1/2 只读核对后在设计中冻结。不把 Editor、任意 Engine/Binaries 输出或源码构建自身全部写入默认放开。实际 UE 编译不在本 key 验收范围。

## §5 记忆前馈
### 可复用资产
复用 `_arch_snapshot.md` 的 workspaceWriteFaceOptions、真实路径归一、task write_face、worker judgeWriteTarget、dispatch 配置快照与锁内冲突检查；已有 engine policy parity 测试直接扩展，不新建另一套授权配置。
### 需规避坑点
P-004/P-027 Windows 路径与短名/junction 两侧归一；P-005/P-023 测试走生产派发与 handler 而非只手搭字段；P-017 完整 check 在受控快照执行，避免 --write 改他人文件；P-026/P-033 研究卡信封完整；P-021 双语言同时验证。记忆及现场来源已读取，bootstrap 事实见 evidence/research/spec-bootstrap-20261120.md。
