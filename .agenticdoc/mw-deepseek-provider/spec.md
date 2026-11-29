# Spec: mw-deepseek-provider
## §0 Goal Alignment
对齐 goal.md 的 PM 管理 pi workers；继承不改 pi 核心、文件协调、凭证隔离约束。无冲突。预期收益：项目配置启用官方 DeepSeek，PM 和 workers 同目录选模型、使用相同凭证来源，等待用户提供 key 后即可实测。
## §1 范围
复用现有 deepseek 原生 provider 和 launcher direct route。补齐项目配置、新模型名 deepseek-flash、当前 deepseek-v4-pro、凭证文件回退及使用手册。保持其它角色默认模型；不改 Codex 登录或共享 auth 文件。无 key 阶段用模拟请求验证。
## §2 约束
URL https://api.deepseek.com，OpenAI chat completions 协议；apiKey 通过环境或 pi 登录引用，不在 tracked 文件写明文。PM/双根 worker 从控制项目读取配置；缺失无操作，非法配置明确报错。价格沿用 pi 内置估算，手册注明非实时账单。无构建安装或真实付费请求。
## §3 验收标准
AC-001: 项目配置启用时，PM/worker 通过扩展注册官方 deepseek-flash 和 deepseek-v4-pro，原生工具协议与思考内容回传可用；缺失不干预。
AC-002: env 优先且缺失时 launcher 能读取 pi deepseek.key，构造直连 worker 参数并只注入所属凭证；缺 key 明确失败。
AC-003: 配置字段有效性验证，双根 worker 读取控制项目，未知/非法模型不得静默注册。
AC-004: 准备实际配置及可复制样例，文档说明填 key、选 PM/角色模型、并发设置和部署步骤；无 key 测试通过。
## §4 风险
未获 key 前不能证明账户权限或真实推理。与现有 provider 注册相同；共享配置不写 auth，不改生成模型文件。
## §5 记忆前馈
### 可复用资产
_arch_snapshot.md 的 prefix parity、launcher direct branch、公开 pi.registerProvider、controlRootFromTaskPath、并发入口。
### 需规避坑点
_pitfalls.md 的共享认证破坏、Windows 编码往返、共享 dist 构建风险；仅 apply_patch 修改源码/配置。
