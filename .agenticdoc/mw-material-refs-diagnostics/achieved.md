# Achieved: mw-material-refs-diagnostics

## 系统行为变化

决策工具与八入口决策本模板现在明确要求 material_refs 引用本次 material 的字段路径，区分依据正文与仓库文件位置。引用无效时继续按原规则拒绝，同时给出具体失败位置、引用规则和当前可用字段，帮助调用方修正输入。公共 JSON payload 和 missing_fields 原路径保持，重复请求重检也保留诊断。新增回归覆盖合法与非法路径、证据值保留、零子进程、重检和模板一致性。

## 关键决策

在原判定分支收集诊断，不另建引用校验器、不转换文件路径、不自动填材料。以文本附加诊断保持现有 payload 字段集；模板从原生成源同步。

## 触达面

coding-agent 的 shared/decide-policy.ts、pm/triage-client.ts、pm/decision-tool.ts 与新 material-refs-diagnostics 测试；multi-workers 的 decision_book.py、decide_book_template.json 与新 test_material_refs_contract.py。

## 遗留

完整 npm check 被其他会话的 issue viewport 测试 IssuePreparation.id 类型错误阻断；旧 dispatch producer 测试夹具缺少显式工作区配置。基线复现证据已保存，留给原所属任务处理。本次源码不构建安装，未提交。其余本次验收无未验证项；最终独立复核报告关联到质量门报告。

## 沉淀

复用原校验事实生成诊断，避免“值无效”统一投影到 missing_fields 后丢失修正方向。项目日志由正常 done 流程登记。
