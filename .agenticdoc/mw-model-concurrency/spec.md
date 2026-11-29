# Spec: mw-model-concurrency

## §0 Goal Alignment
来源 .agenticdoc/goal.md（legacy established）。对齐 PM 与多 worker 可靠并行调用。GC-1：通过 Extension API，不修改 pi 核心；GC-2：文件与互斥锁协调，无新增中心服务；GC-3：不修改共享认证。冲突无。预期收益：多个 pi 进程在同 provider/model 下同时发送的请求不超过用户配置。

## §1 功能概述
新增 /mw concurrency set <provider/model> <N>、show、clear <provider/model>，N 为正整数。支持 provider/* 平台聚合上限，聚合与模型限制同时生效；未配置默认不限。按本机同一 OS 用户共享（用户已明确确认所有项目共享），与项目、角色无关。codex/openai-codex/openai-codex-local 统一计数。适用加载本扩展的 pi PM 和 pi workers；独立 codex_cli/claude_cli、其他程序、远端机器和 Python 决策专用 API 不在此调用入口范围。用户要求加指令，直接实施源代码，不构建安装或提交。

## §2 业务约束
过载请求排队而非发送后 429。排队可取消，最长 120 秒后明确报错，短于已有 worker idle watchdog。配置修改不终止在途调用，下一次准入读取最新限额。成功/错误均释放，死亡进程占用回收；不能证明占用已结束时不超卖。只存 provider/model、PID、状态与时间，不存 prompt/token。调研见 evidence/research/spec-local.md。

## §3 验收标准
AC-001: 在合法/非法命令下，set/show/clear 持久化合法正整数限额，非法参数零配置变更。
AC-002: 在多个进程共享 N=2 的同一模型限制下，实际同时进入假 provider 的调用数最大为 2，排队完成后占用为 0。
AC-003: 在模型限制和 provider/* 同时配置下，两者都不超限；不同 provider 不互相阻塞；Codex 两身份与别名共享限额。
AC-004: 在取消、超时、provider 错误与进程死亡条件下，等待可终止、占用可释放或回收；锁/配置故障不能绕过限制发送请求。
AC-005: 在 PM 和 worker 的真实 ModelRuntime 入口下，限流包含 stream 与 streamSimple、保持工具/文本事件及认证不变，重复注册/刷新不产生重复占位。
AC-006: 在运行时降低/提高/清除限制下，新准入读取新值；show 返回活跃与等待数，窗口等待状态明确，默认未配置不阻止调用。

## §4 风险
本机同用户粒度不是多机器账号级限额。旧进程未更新扩展无法计数；首次启用需已有请求结束。配置锁崩溃遗留可明确报错，禁止按年龄强删未知锁。Codex 代理另有并发 2 的容量上限，本命令不提升代理容量。

## §5 记忆前馈
### 可复用资产
_arch_snapshot.md：Extension API、ModelRegistry provider 注册、共享模型前缀、文件互斥锁、已有本地 Codex adapter。
### 需规避坑点
P-001 使用 apply_patch；P-002 不修改 auth.json；P-005 真实入口验证而不只测试配置解析；P-042 不构建共享 tracked 产物。
