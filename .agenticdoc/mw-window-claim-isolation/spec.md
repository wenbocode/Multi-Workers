# Spec: Window claim isolation and complete active-key projection

> Key: mw-window-claim-isolation
> Created: 2026-11-12T11:23:00+08:00
> Status: requirements baseline; design pending remaining research

## §0 Goal Alignment

来源：`.agenticdoc/goal.md`（legacy established）。
- 对齐：支持多个 PM 窗口各自管理 worker，并保留文件驱动的去中心化协调。
- GC-1: 保留 `_index.parallel` 权威索引与 O_CREAT|O_EXCL 文件锁，不引入中心调度器。
- GC-2: 不修改 pi 核心；修复 Extension 与 AgenticTask 脚本。
- GC-3: 保留按窗口身份、活跃状态和 key 判定权限；不得补字段或绕过 QG。
- 冲突：无。用户另行授权启动时先用旧 switch_key 认领，再由用户手工恢复其他 active 行；该临时启动不是交付方案。
- 预期收益：两个活窗口认领不同 key 后两行都保持 active；同窗口切换只释放自己的旧 active；`_index.md` 完整列出所有 active key，不再是最后一次写入者的单值指针。

## §1 功能概述

### 1.1 目标
修正当前认领 K 会把项目其他所有 active key 降为 idle 的缺陷；TypeScript 的 IndexStore.claim 与 Python update_index.py 必须采用同一窗口局部规则。新增用户要求：`_index.md` 记录所有 active key。

### 1.2 技术栈
TypeScript Extension、Python AgenticTask 工具、Markdown 索引与本地离线测试。

### 1.3 核心用户场景
1. 窗口 A 持有 key A，窗口 B 认领 key B，两窗口独立工作。
2. 窗口 A 从 key A 切换到 key C，只让 A 自己的旧 key idle。
3. 同一 key 已被另一活窗口持有，普通接管拒绝，强制接管须用户明确确认。
4. TS、Python 与其他索引入口交错写入，索引与完整 active 清单一致。
5. ask_decision 即使收到显式 key 字符串，也必须核查当前窗口身份和 active 权威行。

### 1.4 不包含
不新增认领身份字段，不放宽 QG、角色或签收门禁，不修复独立诊断 key 的 UI，不构建安装或重启运行中窗口，不提交。

## §2 业务约束
- `_index.parallel` 是身份与 active 状态的权威；`_index.md` 是完整 active-key 记录，不构成额外授权。
- 默认同一窗口一个 active key；其他窗口的状态、ClaimId、phase、元数据不得因本窗口切换而变化。
- 修改读者时必须消除多 key 被误读为一个字符串或误选其他窗口的风险。
- 保留既有文件锁、原子替换、key 名校验、活窗口冲突拒绝及 force 人工授权边界。
- 检查认领、释放、恢复、文档自动认领及安装副本，避免只有一端被修复。
- 定向测试不得调用真实模型、改变共享凭据或操作生产索引夹具之外的窗口。

## §3 验收标准（AC）

> AC Locked at 2026-11-12T11:39:00+08:00；依据用户明确给出的要求及追加项，编号永不回收。

AC-001: 在 A 窗口持有 active A、B 窗口认领不同 B 时，TS 与 Python 写入结果中 A、B 均为 active，A 的行字段全部保持不变。
AC-002: 在 A 窗口已有一个或多个自己持有的 active key、另有其他窗口 active key 时，A 认领 C 后仅自己的其他 active key 为 idle，C 为 active，其他窗口行全部保持不变。
AC-003: 在目标 key 被其他活窗口持有时，普通认领返回冲突且不写目标、其他行或目标 pm-state；强制接管仅沿用已有用户确认路径，不自动开启 force。
AC-004: 在 TS 与 Python 认领写入交错或竞争同一 key 时，锁内重验防止覆盖另一活窗口，保留不同 key 的并存状态，拒绝路径无降级副作用。
AC-005: 在多个 active key 共存、调用 ask_decision 时，自己 active key 可通过身份前置校验；传入他人 key、idle key、伪造当前窗口身份均仍被拒绝，不能只相信输入字符串。
AC-006: 在 claim、switch、doc auto-claim、restore、release 及其他索引修改入口完成后，`_index.md` 中记录的 key 集合与 `_index.parallel` 中全部 active key 集合相等且无重复；零 active 时为空集合，不保留陈旧 key。
AC-007: 在多 key `_index.md` 被消费时，读者获得完整集合或按当前窗口的权威索引选择自己的 key；不得把多 key 拼为单 key，也不得靠降级记录授予跨窗口权限；单 key 与空清单可正确读取。
AC-008: 在检查项目实际使用的 update_index.py 及源与安装镜像时，所有可达认领入口使用窗口局部降级规则，相关定向回归与独立复核有可定位证据；不通过新增身份字段或绕过 QG 达成。

## §4 风险与未决项
- Python 当前 now_claim_id 使用短命脚本 PID；必须调研真实调用身份，不凭字符串猜父窗口，不增字段补洞。
- `_index.md` 新格式与全部读写者在设计阶段依据证据确定；不保留造成歧义的最后写入单指针。
- 当前其他窗口正在修改 ui-bridge.ts、decision-tool.ts 等热文件；需要协调写面，不覆盖其改动。
- 运行中 bundle 仍旧，源修复不自动让当前工具热更新；验证与部署状态分别记录。

## §5 记忆前馈

### 可复用资产
复用 `_arch_snapshot.md` 中 advance_phase/audit_phase、IndexStore 与现有 index.lock、pm-state-claim 同步以及离线测试设施。共享 goal.md 不变。

### 需规避坑点
P-011: 权威索引与 pm-state 镜像同一身份，不能用短命镜像 PID 推断活窗口已死。P-017: 根 check 有全仓写副作用，使用保护副本或本 key 定向检查，不改其他窗口文件。P-021: TS/Python 两侧必须验证。P-023/P-025: 回归使用真实生产入口并核对机器证据。P-026/P-033: 派发卡具备 goal.md、path:line、完整信封及类型专属标题。P-001/P-003: UTF-8 与原子写，不用 PowerShell 文本往返。

## §6 并行性分析与调研留底
- RQ-1: TS 认领入口、active 读取与窗口局部语义；唯一 spec-ts-claims 证据。
- RQ-2: Python 认领、身份来源、脚本镜像及锁内竞态；唯一 spec-python-claims 证据。
- RQ-3: `_index.md` 全部读写者、完整 active 清单及 ask_decision 身份前置校验；唯一 spec-active-projection 证据。
- 三组只读调研同时派发，彼此无源码写面冲突；spec/design 相位文档由 PM 串行写。
- TS 调研已回收：`evidence/research/spec-ts-claims-20261112.md`。其他调研结论尚待回收；不将计划当作已验证事实。
- 初始事实与范围留底：`evidence/research/spec-user-facts-20261112.md`；RQ-1..3 已并行派发，后续结论将补充引用。
