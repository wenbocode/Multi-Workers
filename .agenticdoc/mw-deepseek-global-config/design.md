# Design
## §0 设计前提锚定
spec_path: .agenticdoc/mw-deepseek-global-config/spec.md
spec_locked_at: 2026-11-08
ac_count: 3
ac_ids: AC-001, AC-002, AC-003
## §1 架构选型
D-001 configureDeepSeek 按控制项目 .mw/deepseek.json、os.homedir()/.mw/deepseek.json 顺序读取；只捕获 ENOENT 才继续。选中文件后沿用原校验/注册，错误附来源绝对路径。整个文件覆盖，无字段合并。D-002 实际全局文件复制样例，不覆盖已有文件且不包含认证。既有账号共享不变。
## §5 Function Flow
PM cwd / worker task → control project → project file exists? → project else global → validate → native provider register；两层 missing→no-op；malformed/read error→explicit failure。
## §6 Coverage Matrix
跨项目全局、PM/双根 worker、项目覆盖、损坏不回退、两层缺失、错误来源，均用临时 home 文件；原生两轮工具请求沿用已有集成测试。
## §7 Verification Contract
VC-001: 两个项目及 worker 解析同一全局配置；Source AC-001; L2。
VC-002: 项目优先且错误不回退、缺失 no-op；Source AC-002; L1/L2。
VC-003: 全局实际文件就绪、文档及旧测试 PASS；Source AC-003; L1/L2。
## §8 AC → VC 映射表
| AC | VC |
|---|---|
| AC-001 | VC-001 |
| AC-002 | VC-002 |
| AC-003 | VC-003 |
