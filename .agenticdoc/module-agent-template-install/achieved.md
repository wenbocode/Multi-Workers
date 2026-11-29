# 交付结果

## 系统行为变化

MW checkout 在 packages/multi-workers/templates/module-agent-template/ 内分发完整可进化模块模板。正常 CLI 入口为 python packages/multi-workers/mw.py module-agent install --target DIR --name NAME --source-root Source。安装器同时支持复制出去后直接执行。安装后目标模块自带 MW 任务卡，保留已有项目说明及业务文档，拒绝覆盖已有 agent/。

## 验收证据

AC-001 至 AC-003 均通过。验收以公开 CLI 从独立示例项目安装到带空格的路径，运行四级 Ask、C++ AST、目录复现、最小选集预览及 Python 包门禁，确认重复安装拒绝并保留现有说明。见 evidence/codex-pm/self/1795178831753496700-mja7ard0/result.json 和同目录 command.log。

## 遗留

示例验证是草稿模板部署验证，业务设计与门禁由目标模块确认，未启动 Unreal Editor。全仓 npm run check 因含 biome --write 被自动审批拒绝，避免改写其它工作；只读全仓预检因已有多处嵌套 Biome 配置终止。CLI 与模板聚焦安装验证通过。
