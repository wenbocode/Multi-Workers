# mw-context-retry-history

## 系统行为变化

MW历史分组与pi Agent失败执行语义对齐：error/aborted响应中仅提出但从未执行的toolCall不再建立待匹配工具批次。失败记录原样保留；成功及length批次仍严格要求每个result，孤立/重复/错名结果仍拒绝。修复了UEPerformanceFlow失败retry后自动压缩长期被抑制、最终触发INPUT_BUDGET的具体路径。

## 关键决策与触达面

只改context-checkpoint.ts的pending条件；永久真实AgentSession/faux回归及一条CHANGELOG。预算512000/input373760/trigger299008不变，不改核心摘要算法、共享配置或UE文件，不重放工具。最终31有效回归与完整check通过，非作者复核通过，质量报告逐条留证。

按本会话既有授权构建安装，更新全局bundle和pi dist；实际新CLI唯一MW加载通过，compiled helper和实际UE历史只读重放通过，560sourcemaps与源码一致。版本0.83.0不变，内容hash已记录。没有自动提交。

## 遗留

现有进程仍使用启动时旧模块，交由用户退出并恢复原pi会话后继续；本次不强制终止在途任务。未发送真实付费摘要或执行UE业务，不能把离线验收解释成真实任务已继续完成。用户回复Y后已增量更新架构快照1.10及可复用资产，保留历史证据口径。
