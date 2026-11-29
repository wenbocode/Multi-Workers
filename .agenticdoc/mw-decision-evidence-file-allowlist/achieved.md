# 单文件决策证据授权 · 实际交付

## 系统行为变化

提供独立宿主配置 `.mw/decision-evidence.yml` 的 `read_files` 精确文件授权；不扩展工作区根、父目录或写权限。新增 `decision_evidence_policy.py` 的有界稳定快照读取和严格配置校验，接入 `decision_material_sources.py`；沿用目标 deny-glob、Worker scope/预算、内容/大小与新鲜度检查，并在读取内容前核对打开的描述符身份。

新增策略文件的存在/内容/别名依赖，Python 与 TypeScript 缓存依赖上限同步为 67（64 引用 + target.yml + Worker card + 策略文件）。对应测试和 prepared-decisions.md 已更新。

已在 UEPerformanceFlow 创建仅授权 D:/Dark/AGENTS.md 的配置，真实本地准备验证通过，Game/Engine 根和 Engine 只读状态未改变。

## 验收证据

实现者自验，无独立复核：Python 111 passed；TypeScript 12 passed；真实 AGENTS.md 材料准备成功、同目录 Readme.md 读取拒绝且未打开。详见 `evidence/validation-summary.md` 及其引用的 Codex check 原始结果和日志。

## 遗留

- 本 key 保留 VERIFY，未结案、未提交代码。AC-003 仓库级 npm run check 被其他 live key `mw-pm-dp-continuity` 的证据快照中 10 个嵌套 biome.json 根配置阻断。未删除或更改这些跨 key 证据。需该范围拥有者解决后重跑本 key 的 check，再执行 codex_pm.py done。
- 原 ueperf-platform 业务流程尚未重试；由原 live PM `/reload` 后使用原规则/材料重试。不得把本次本地读取成功当作决策服务已回答或业务完成。
- 本轮未重建/部署 TypeScript bundle；运行时 Python 已直接使用当前 checkout。原 PM `/reload` 用于清除旧拒绝缓存，若需发送达到 67 依赖上限的极大请求，应在正常发布时同步更新 TS bundle。普通本次请求仅 3 个依赖，兼容当前运行时数量上限。
