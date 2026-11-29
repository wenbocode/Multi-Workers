# Spec: Worker thinking level

> Key: mw-worker-thinking
> 创建时间: 2026-11-10
> 状态: confirmed user scope (option 1); implementation details under research

## §0 Goal Alignment
来源：`.agenticdoc/goal.md`（legacy established）。
- 对齐：为 PM 管理的隔离 Worker 提供可重复、文件驱动的思考强度设置。
- GC-1: 不修改 pi 核心，仅在 MW 配置和 launcher 边界集成已有 CLI 能力。
- GC-2: 保留进程、凭证隔离与文件协调；不改变角色、claim、写面和业务审批硬门。
- 冲突：无。
- 预期收益：后续 pi Worker 启动参数可观察到配置的 thinking level，当前项目默认 high。

## §1 功能概述
用户选择“给后续 Worker 增加可配置的 thinking level，并默认设为 high”。保持当前 coding/research/vision 的 toa/hy4 模型不变。配置通过 MW 启动链路传递给新建 Worker，不能只写一个未消费的 YAML 字段。

### 范围
Python MW 配置解析、Worker 启动参数、针对性离线测试、必要文档和当前项目 `.mw/dispatch.yml`。
不调整在跑 Worker，不重启、部署、安装或提交，不改 decision 通道，不改 mw-dp-consolidation 冻结合同。CLI 特有不支持的 reasoning 行为不强行套用 pi 参数。

## §2 约束
- 同一文件单 writer；保留工作树既有未提交改动，不回移隔离实现。
- 不触碰全局 settings/auth；模型能力适配沿用 pi 原生支持，不改 provider。
- 无网络/付费调用的离线测试；代码变更后执行 npm run check，不运行 build/npm test。
- 无性能指标变化；配置每次新 spawn 读取，不增加外部依赖。

## §3 验收标准
| AC 编号 | 描述 |
| --- | --- |
| AC-001 | 在项目配置 thinking level 为 high 且新建 pi Worker 时，launcher 生成的 argv 包含恰好一组 --thinking high。 |
| AC-002 | 在配置显式为 off 或其他合法档位时，launcher 将该值原样传给 pi，不用 truthiness 丢弃 off；非法配置被明确诊断且不向 argv 注入非法值。 |
| AC-003 | 在角色覆盖和通用默认同时存在时，覆盖按文档定义优先级生效；配置缺失时有明确且被测试的默认行为。 |
| AC-004 | 在运行非 pi CLI Worker 时，launcher 不注入不支持的 pi --thinking 参数，现有模型/provider 路由不变。 |
| AC-005 | 在完成本次设置后，当前 .mw/dispatch.yml 的现有 models 值逐项不变，新 Worker 默认 high；在跑 Worker、共享服务、全局设置未被修改。 |
| AC-006 | 在离线回归和仓库 check 执行后，证据记录实际命令和结果；如有基线失败明确区分，不能伪报通过。 |

## §4 风险
运行中的共享服务可能持有旧 launcher 代码；本次不重启，因此运行时生效依赖后续加载新版代码。hy4 支持 off/high，其他等级的能力处理沿用 pi。

## §5 记忆前馈
### 可复用资产
复用 mw_common 的 dispatch role 映射、launcher 的 _build_command、现有 model 配置 read-modify-write，以及 pi 原生 --thinking。
### 需规避坑点
配置写入不得丢 models/fallback 等顶层字段；不把主树旧 DP 与隔离八入口混用；离线 argv 验证不等于共享服务已经加载新版。

## 并行性分析（spec/design）
RQ-1 配置与写入入口；RQ-2 launcher 参数及测试。两者只读产品，各写唯一 research 文件，无共享写面。PM 串行维护 spec/design。实现阶段按模块分区，配置/launcher 不同文件可并行，存在依赖时先固定接口。
调研文件：evidence/research/spec-config-20261110.md；evidence/research/spec-launcher-20261110.md。
