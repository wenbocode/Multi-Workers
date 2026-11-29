# TokenLink 混元 provider

## §0 Goal Alignment
对齐 goal.md 的 PM 与 worker 多模型协作目标，继承扩展注册和 worker 凭证隔离约束，无冲突。预期收益是 PM 和派发的 pi worker 均能使用现有 TokenLink 账户运行混元模型。

## 范围和验收
采用用户给定 HY 模型调用说明里的 Chat Completions 路径，注册名为 toa。账户权限不作为离线实现验收依据。

- AC-001: 在 MW 扩展启用时，模型目录提供 toa/hy4 和 toa/hy3，上下文依次为 1024K、256K。
- AC-002: 给定测试凭证，pi 的请求发送到指定 HTTPS 端点，使用 Bearer 鉴权，并完成流式工具调用往返。
- AC-003: 同一 session 的一次提问及其工具续轮使用同一 QA ID，每次模型调用的请求 ID 各异，下次提问更换 QA ID。允许缓存时使用 session ID 作为 prompt_cache_key。
- AC-004: 两端都识别 toa 前缀，launcher 构造直连模型参数，解析环境变量或 pi 存储凭证，缺失时报告错误，其他 worker 环境隔离该 key。

### 可复用资产
已有 pi OpenAI Completions transport、registerProvider 接口和 MW 的两端模型映射及凭证链。
### 需规避坑点
项目其他任务拥有未提交改动。使用按 key 加锁的并行 claim，增量更新路由表，避免改动已有凭证和角色默认值。
