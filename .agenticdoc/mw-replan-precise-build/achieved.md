# Replan 精确候选构建

## 系统行为变化

没有新增业务源码修改。已基于提交 8687765481a021bd9171e517a7236fcb9e4e79c5，叠加 mw-replan-context-budget 的三个源码文件改动，生成 evidence/candidate/agent-team-loop.js 及 sources/packages/multi-workers/replan_tasks.py。

pm-orchestrator.ts 只提取本次提示与终态分支，不混入同一文件的其它 runtime 变更。esbuild 的 179 个仓库模块由固定 Git 提交和两个 TS 覆盖提供；忽略的 src 模型 JSON 取同一提交的 dist 数据。本机 node_modules 为构建依赖，package.json 与基线一致。manifest.json 保存全部仓库输入、来源与哈希，repair.patch 只包含本次三个源码文件，metafile.json 保存编译图。

bundle SHA-256：cadf9d0b93cd580a8f2b56383b9bca0345abc8e182523168e14bad16ae7ff3d8，两次构建相同。生产 jiti 默认函数加载、编译后修复标记及 Python 语法检查通过；源文件与现有 repo/global 产物哈希未变。最终 AC-001 至 AC-003 自验证据：evidence/codex-pm/self/1795005905126026200-pfg_3jfl/result.json 与 command.log。无独立复核，未作真实 provider 请求或运行中任务重放。

## 遗留

候选未安装、未重启运行窗口。Git 基线不代表当前实际安装版本，后续部署前需核对运行基线，避免覆盖其它已部署功能；Python 对应文件随候选提供。本次未提交。用户关于本地上下文缓存的问题已说明可用 key/task ID 与摘要、版本引用按需定位，本次只有已有摘要/分页修复，不宣称已实现独立持久化上下文缓存。
