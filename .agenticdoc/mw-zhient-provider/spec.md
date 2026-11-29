# Zhient 网关模型
## §0 Goal Alignment
支持 PM 和 pi worker 共用用户级认证访问 Zhient 模型，继承 goal.md 的扩展注册与 worker 凭证隔离约束。预期收益是同一前缀在交互、角色和任务卡入口下均可选择该网关，无冲突。
## 验收标准
- AC-001: 在 MW 扩展加载后，模型目录提供本次账户查询列出的七个 zhient 模型，标记网关声明的输入能力，别名采用保守配置。
- AC-002: 发起模型请求时，按网关公布的 per-model 端点，以 Bearer 认证完成流式响应。使用真实账户验证两类端点。
- AC-003: 指定 zhient 前缀时，MW launcher 传递 zhient 和原始模型 ID，解析环境或 pi 认证，其他 worker 不继承该 key。
- AC-004: 安装后仓库外的 pi 能发现此 provider，凭证进入当前用户的 pi 认证存储，仓库产物不含实际密钥。
### 可复用资产
使用 MW 的双端路由映射、pi 的两种 OpenAI transport 及加锁的 AuthStorage。
### 需规避坑点
仓库中存在其他任务的未提交改动，维护单个 key 和可复现 bundle，不接管其他任务。真实凭证只经隐藏输入传递。
