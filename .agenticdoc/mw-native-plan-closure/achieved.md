# AgenticTask 原生计划裁剪与闭环门禁

## 系统行为变化

- AgenticTask 原生 `advance_phase.py` 在进入 `TASKS` 前检查计划裁剪、保留任务、AC、必要功能路径、VC 和已有能力证据。直接 CLI、交互式 MW PM 与 autopilot 通过同一规则。
- MW 删除旧校验器和包装。Autopilot 以原生门禁的缺口触发现有 L2 修复，独立审计和任务清单读取使用原生只读接口。
- 已同步 AgenticTask 本地源码、Core 和 Claude 镜像及当前项目 `.claude` 安装副本。

## 验收证据

两项 AC 自验通过。24 项 Python 定点测试、9 项扩展测试通过。直接 CLI 测试验证四份脚本的拒绝、状态保留和补齐后的阶段及索引更新。脚本指纹与日志见 [验收记录](evidence/codex-pm/self/1795061039031061600-4nj49um4/result.json)。更广的 MW Python 回归 69 项、autopilot 本地全链路和四份原生阶段审计各 8 项通过。原生阶段回归 45 项通过，1 项跳过，1 项需要在盘符根目录创建临时文件的测试未纳入该轮。TypeScript 类型检查及定点格式和 lint 检查通过。

## 遗留

根目录 `npm run check` 被其他任务快照里的嵌套 Biome 配置阻断。AgenticTask 修改在本地独立 checkout 与当前项目安装副本，尚未提交发布。运行中的 MW 未重载。
