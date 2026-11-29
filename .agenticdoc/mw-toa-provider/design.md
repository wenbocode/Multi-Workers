# TokenLink HY 设计
## §0 设计前提锚定
spec_path: .agenticdoc/mw-toa-provider/spec.md
ac_ids: AC-001, AC-002, AC-003, AC-004

## Function Flow
扩展启动时注册 toa；静态目录可离线发现两个模型。使用 pi 的 openai-completions 流适配器，按上游模型声明可用的输入类型、思考档位和输出限制。TokenLink 层传递 session/QA 亲和信息，在每个 HTTP attempt 分配 UUID，保留调用方 hooks。价格未知时遵守 pi 必填元数据约定，在使用说明标注成本未配置。
Python 和 TS 映射镜像、fallback 预检、无端口凭证链统一落在 toa。launcher 将外部模型前缀解为 --provider toa --model 原始 ID；公用去密钥环境构建流程。多项目使用相同扩展目录定义。

## Coverage Matrix
- VC-001 对应 AC-001，离线注册两种模型和能力。
- VC-002 对应 AC-002，模拟 HTTP 核对授权、流、工具与历史消息。
- VC-003 对应 AC-003，检查后续提问、工具回合、会话与 cacheRetention 的区别。
- VC-004 对应 AC-004，从路由、环境和存储到真实 argv，覆盖缺凭证和隔离的路径。
