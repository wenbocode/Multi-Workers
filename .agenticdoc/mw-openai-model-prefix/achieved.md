# 交付：OpenAI 派发模型前缀修复

## 系统行为变化

- MW 前缀表支持 openai/<model>，复用 /model 的 pi 注册表；错误模型 ID 仍被拒绝。
- Python CLI、角色默认值继承、Worker --provider openai、API key 隔离和备用模型路由支持 OpenAI。
- 按用户要求，仅对现有全局扩展追加 openai 映射，共 20 bytes；其他字节完全一致。没有全量构建，没有覆盖仓库 dist，没有重启窗口或服务，没有提交。

## 验收证据（Codex 自验，无独立复核）

- AC-001/002/003：Python 90 passed，`evidence/codex-pm/self/1794923965620796100-v2mckm9k/result.json`。
- AC-001/003：TypeScript 定向 9 passed，`evidence/codex-pm/self/1794923992218302400-e2z3_3hm/result.json`。
- AC-004：安装后哈希、单点增量、原报错复现/修复、未知模型拒绝、窗口模型记录/应用和扩展加载通过，`evidence/codex-pm/self/1794924011225472200-evykukvx/result.json`。
- `evidence/isolated-install/manifest.json` 保存前后哈希及安装位置；`before.js` 是安装前完整备份。源码与已安装表必须恰好只差 openai 项，移除新增项后整个文件与备份字节相等。
- tsgo --noEmit 和修改文件的 Biome 已通过。根 npm run check 被其他任务 9 份快照中的 nested root configuration 阻断；未改这些任务。完整 agent-team-loop.test.ts 的 7 项其它断言失败已在 codex_doc.md 记录，未将无关改动纳入本次交付。

## 遗留

- 用户重启 pi 窗口后可重新执行 `/mw model set <role> openai/gpt-6.1-sol`。当前进程的旧扩展对象不会被磁盘补丁热更新。
- 没有调用真实模型或消耗付费 tokens。原有 launcher 的 Python 模块仍保留进程启动时状态；后续 Worker 若要使用新增 OpenAI 路由，由用户在适当时机重启受影响项目服务（会读取共享检出届时的 Python 内容）。设置模型本身不需服务重启。
- 整仓检查配置和其它测试断言留给所属并发任务处理。本 key 无在途 Worker，无剩余实施项。
