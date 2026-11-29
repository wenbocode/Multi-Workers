# 模板安装设计

从已确认草案提升正式模板。init 同时部署根 AGENTS.md 与 .agenticdoc/templates/codex_doc.md。只有 Codex PM 将后者复制到自己的 key，写入本 key 的执行记录。PM mode 在正常生成的 pm-state Snapshot 由认领 PM 填写，阶段仍由 AgenticTask 脚本推进。

以版本标记区分旧章节和本次已评审章节，原文按原编码追加。新模板用独立版本标记。Codex 模板以排他创建写入，保留项目定制。安装在已有项目锁内，文件写入异常时保持原文且允许安全重试。

## 验证对应
VC-001 / AC-001 临时项目从 CLI init，比较两个模板并核对正常流程、仅 Codex 的读者和 PM mode。
VC-002 / AC-002 原文字节前缀、旧版标记、修改过的模板、重复与并发初始化。
VC-003 / AC-003 扩展已有 counter 场景，在正常阶段推进中加入 Codex 的先行准备与剩余工作派发，离线 worker 经真实队列和 launcher 执行，由 PM 独立验收并 audit。
