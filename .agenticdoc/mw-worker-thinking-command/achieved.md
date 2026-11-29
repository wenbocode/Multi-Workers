# Achieved: mw-worker-thinking-command

## 系统行为变化
- 新增终端`mw thinking [show]`、`set <default|role> <level>`、`clear <default|role|all>`与同义窗口`/mw thinking ...`；裸命令为show。终端支持控制根--project。
- 五角色coding/review/research/vision/decide_prepare与七级off/minimal/low/medium/high/xhigh/max；拒绝main。role优先于default，clear恢复继承或pi native。
- Python是配置唯一权威，复用既有validator/resolver；窗口闭集校验后以argv转发控制项目，不直接读写YAML、不拼shell。只影响下次worker spawn，PM及运行中worker不变。
- show/幂等clear不写；set/clear严格拒绝坏配置，保留其他数据，先序列化后同目录原子替换；错误固定脱敏、保留原文件。跨顶层YAML alias通过copy-on-write隔离，显式null根拒绝而真正空文档仍可写。

## 关键决策
按Python模块/TS模块并行实施，PM持有mw.py/ui-bridge大文件薄接线及文档；避免重复巨文件上下文。窗口研究因上下文策略中止后，依据用户明确“直接补完”授权由PM补完，不增加上下文预算。独立审查发现两项真实缺陷后，先新增回归复现16失败4通过，再修复并独立复核至0阻断，不以实现者绿报告代验收。

## 触达面
- Python：mw.py、worker_thinking.py、新thinking_config.py、新test_thinking_cli.py与test_thinking_cli_preservation.py。
- TS：pm/ui-bridge.ts、shared/mw-runner.ts、新pm/thinking-command.ts、新test/extensions/agent-team-loop-thinking.test.ts。
- docs/worker-thinking.md、multi-workers与coding-agent两份CHANGELOG Unreleased。
- 未改launcher、pi核心、模型、PM配置、实际.mw/dispatch.yml、凭证、预算或其他key。工作区已有dirty变动保留，前后基线/差异/哈希见evidence。

## 验证摘要
- PM独立Python相关五文件476 passed（含219新增CLI+20修复回归；JUnit逐用例和退出码0留证）。
- PM独立TS三个指定文件63 passed，其中43新增thinking用例驱动真实注册handler，子进程mock；不是已安装TUI。
- 17条真实CLI独立冒烟通过，产物交existing resolver，验证其他配置保留及实际控制项目未改。
- 完整npm run check在保护副本rc=0：格式、依赖/锁文件检查、tsgo与browser-smoke通过；仅历史测试在副本格式化，不回填共享树。
- 扩大TS回归212通过/3失败，失败名称与开工前完全相同，非新增回归；全仓测试未声称全绿。
- 独立TS审查和Python修复复核均0阻断；六项AC/VC及19个质量问题证据充分，详见evidence/quality-gate-report-20261110-2126.md。

## 遗留
- 接受本次不处理构建安装/reload：新窗口入口未部署。用户另行授权正常build/install并reload/restart pi后才能在已安装窗口使用；重启mw serve不等于安装TS。此为spec明确范围外，不伪称运行期生效。
- 三项既有TS失败交原角色映射测试、缺fixture和mw-guard-form-hardening锚点维护范围；本key不删除/放宽测试。
- 跨mw model/thinking并发读改写仍last-write-wins，已文档明示避免同时编辑；若需共享锁另立key，不在此改其他命令协议。
- 更强双工作区fixture、mutate输入对象快照和超时细项为非阻断测试增强，接受此范围不追加；独立review列有具体未覆盖，不把静态结论冒称运行证据。
- 原请求服务重启已在开发前优雅完成74236→74700，证据restart.json；之后没有额外重启。无commit、发布或真实付费推理。

## 沉淀
Pattern无新增。最小结论：整份deepcopy保留YAML alias拓扑，不能代替按mutation路径copy-on-write；safe_load的None也不能区分空文档与显式null。未改共享_arch_snapshot/_pitfalls，跨key总结由官方done门禁写入_project_log。保护副本dependency junction留存，禁止递归删除以免误删真实node_modules。
