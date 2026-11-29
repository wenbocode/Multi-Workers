# mw-codex-pm-lite 完成记录

## 系统行为变化

Codex PM 新增 init、claim、release、advance、check、done，并保留既有 SDD 任务的 dispatch/status/verify 行为。轻量任务的主记录为 codex_doc.md，阶段为 SPEC/EXECUTE/VERIFY/DONE；索引使用真实阶段，活动 ClaimId 为 codex，结案后 idle 且清除认领。共享索引锁内更新本 key，并生成完整 active_keys，保留其它任务行。

共享派发入口只增加受信任的 Codex 适配接线；专属适配器复核主记录与权威索引，正常 MW 仍使用原门禁。Worker 无改动，完整任务卡沿原 launcher 执行。模板 v3 支持可重复安装和旧默认模板升级，并保留项目定制。

验证绑定目标工作区、源码快照及目标/范围/验收标准；结案检查当前通过证据、在途任务及遗留。索引与镜像的部分写入可由持久记录恢复，已完成任务可依据闭包快照修复回溯日志，不因后续源码变动无法重试。

## 验收证据

Python 45 项通过；TypeScript 22 项新回归和 42 项原门禁回归通过；npm run check 通过。独立执行者复核及关键场景复验通过。23 个受保护文件与开工时哈希一致。证据见 evidence/validation.json、evidence/protected-files-result.json 和轻量 check 生成的 result.json。

## 遗留

无未完成验收项。当前所有改动未提交，按用户要求保留。

共享 codex 是 PM 类型标记，不能区分同 key 的多个 Codex 窗口；依约显式指定 key，同 key 保持一个 PM。原 AgenticTask 回溯日志写入器未参与 Codex 的日志锁，不承诺两种流程间的回溯日志原子性。Windows 极长测试目录仍受系统路径长度约束，回归在短临时目录验证；未修改 Worker 规避该环境限制。
