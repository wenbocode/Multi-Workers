# Achieved: mw-context-summary-diagnostics

## 系统行为变化
受管摘要失败会显示安全分类/已知HTTP状态，并携带与usage一致的请求身份。截断与独立取消使用明确终态；父取消、超时、单次摘要和原checkpoint/业务安全边界保持。上游原文、认证与任务秘密不会进入新诊断。

## 关键决策
采用有界固定字段投影，未知保持unknown；不透传原始错误字符串。用真实provider formatter生成fixture，确保生产前缀与测试一致。全零unknown用量不能冒充已知0。

## 触达面
coding-agent shared/context-controller.ts、context-summary-diagnostics.ts；controller/helper/integration/worker四测试文件；multi-workers/docs/context.md。

## 遗留
源码修复不改变运行中的旧bundle；安装不在本key授权范围，后续显式安装流程处理。历史失败原文已丢失，无法重建。完整根check保留他人三个旧测试文件3warnings+2infos，另行任务处理，不能声称全仓通过。未提交。

## 沉淀
本轮不改_arch_snapshot.md；待用户决定是否增量更新。独立审查及质量证据见evidence，原MW只读研究终态以pm-state记录为准。
