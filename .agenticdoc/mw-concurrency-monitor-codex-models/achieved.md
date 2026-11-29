# Achieved
## 系统行为变化
monitor 与 /mw concurrency show 显示本机同用户的 provider/model 与 provider/* 上限、请求数、排队数、等待归属；真实排队 writer 记录 taskPath，PM list_tasks 能读取 LLM queued 标记。每 200ms 检查、最长 120s 的原有排队机制不变，不自动唤醒 PM。

本地 Codex provider 读取 CODEX_HOME/models_cache.json 可见元数据，补齐 GPT-6 家族；/mw proxy models 刷新并显示来源；派发校验接受缓存新 id，协议仍传原始 id。隐藏/非法条目过滤，缺失或损坏可诊断回退。没有修改 models.generated.ts、认证、服务进程或共享 dist。

## 验证
7 文件 61 项测试 PASS，全仓 TypeScript 和定向 Biome PASS，检查子命令 5 项 PASS。root npm run check 的既有嵌套 Biome 根问题保持可见，详见 evidence/quality-gate-report-20261106.md。

## 遗留
全仓嵌套 Biome 配置问题归原 mw-dp-consolidation 工作区维护处理，本 key 不迁移其它会话配置；未声称根 check 通过。源码阶段交付完成，合入/发布前仍需消除该检查债。
交付为源码，用户安装更新后重开所有 pi 窗口；本次 TS 改动不要求 mw restart。CLI 缓存不证明推理权限。
