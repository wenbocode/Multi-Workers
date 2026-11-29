# Achieved: mw-worker-thinking

## 系统行为变化
- 新增项目级Worker thinking策略：控制根`.mw/dispatch.yml`的thinking.default与thinking.roles决定后续pi Worker的`--thinking LEVEL`，不改变模型或provider。
- 角色覆盖优先于default；缺配置不注入，保持pi原生默认。显式quoted off保留，非法结构/值整块警告后不消费，不影响授权内普通spawn。
- 三个pi启动路由、model fallback重派和dry-run均消费配置；nonpi CLI忽略pi参数；每次spawn重读，不缓存。
- 当前项目默认high，coding/research/vision仍逐项toa/hy4。运行中的Worker与PM不改。

## 关键决策
只增加独立Python只读helper和launcher接线，不修改pi核心、TS、task.md合同、全局settings或provider。保留共享dispatch models返回合同。配置与程序版本生效分开：源码改好不等于旧serve已加载。

## 触达面
- packages/multi-workers/worker_thinking.py（只读resolver与7档校验）
- packages/multi-workers/launcher.py（局部argv/spawn/dry-run接线，原未提交改动保留）
- test_worker_thinking.py、test_launcher_thinking.py（新增离线回归）
- docs/worker-thinking.md、CHANGELOG.md的Unreleased Added短条
- 当前控制项目.mw/dispatch.yml（gitignored，本地默认high）

## 验证摘要
PM新增154例全通过，原生pi args/TOA mock测试78通过；扩大相关回归423通过、1同基线历史fixture缺失。两名独立静态review均PASS。全仓check在保护副本执行，被其他任务TS测试3warnings/2infos阻断，不声称全仓绿色。详见evidence/quality-gate-report-20261110-1729.md与原日志。

## 遗留
- 接受本次不处理部署/服务重启/真实付费pi启动（明确范围外）：用户后续授权后，另行重启旧serve并验证新Worker实际参数；当前不声称运行期生效。
- 历史BOM fixture缺失交原测试维护任务处理；不伪造或删用例。
- 其他key的TS lint告警及未运行的后续链式检查交原维护者与后续合入流程；本次不越界修改、不commit、不发布。
- 全局context摘要失败不在此key修复；本轮一个research终态SUMMARY_INVALID已取证，PM接续研究。用户若需修复，另立明确范围的key，不顺带改全局context。

## 沉淀
Pattern：无。_arch_snapshot.md未改，等待用户确认；_project_log.md由官方done门禁自动追加。副本依赖使用junction，不递归删除，防误删原node_modules。
