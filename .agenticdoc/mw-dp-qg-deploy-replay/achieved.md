# mw-dp-qg-deploy-replay 交付

## 系统行为变化

按用户授权完成 mw build --install --allow-dirty，扩展自检、全局安装及pi dist重建成功。UE旧服务53140经正式stop/start更新为51260，安装时fresh；repo/global bundle SHA256一致。未提交或发布。

用户选择保留原PM认领并在原窗口触发。真实请求为dp-QG:1e8e61fc-9ad7-4ca3-ba38-4da043ea2dd3，call_id=e13ebc31a595487384157011c370db0d，2026-11-16 21:39:53.656+08:00一次POST，HTTP200/1437ms。模型选中fixA，解码为fix+p2-sensitivity-and-provenance；API confidence0.41，probabilities.fixA0.56。available=true/business_decisions=1/replayed=false/acted=false。只有request/consumed，无修复、派工、签收或阶段推进。

交付 evidence/replay/dp-QG_实际回放.html：6页、完整上下文9页签。包含业务材料、准备依据、6份实际引用正文、四项实际标签、原始API响应、真实CLI/PM返回、时间线和本地核验；正文直接取自本次book-snapshot，未用离线预览替代。原始快照/响应及提取的state/options均另存JSON。

## 验收证据

- AC-001：evidence/build-install.txt、deployment-manifest.json、service-after-install.txt、serve-after-install.json。最终检查把安装哈希及服务身份与实际发送材料/服务元数据关联。
- AC-002：evidence/actual-decisions-wire.jsonl、actual-decision-lifecycle.jsonl和replay/actual-pm-result.md。原绑定WENBOZHOU-PC5:55892；仅一次真实POST，Codex回放0次新模型请求；原三份历史账本前缀哈希未变。
- AC-003：replay/actual-book-snapshot.json完整53002B、actual-state.json、actual-options.json、actual-response.json完整343B、actual-normalized-result.json和local-replay-checks.json。16项回放核验全部通过。
- 正式自验 evidence/codex-pm/self/1794837025057737300-ddkczyng/result.json 覆盖AC-001/002/003，exit0。源码快照121a2f1ad51abb25fa30878a3b6838cfc13951d72cc0ce0801a4573d400513b3。
- HTML manifest正文覆盖通过；qa.json验证6页/9页签、深链接/连续阅读和窄屏，无重复ID/失效锚点/脚本错误。已目视首页、总览、选项、长正文底部及design引用页。均为Codex自验，无新增独立复核者。
- 导出自验发现design摘录的CRLF受到Windows换行转换影响；改用原字节写出后6份正文逐字核验通过。原始快照/响应未改变。

## 遗留

HTTP请求日志副本仅保留24576/51372B，整体capture_status=partial；完整state及实际四项候选标签从同一调用完整快照取回。无法提供逐字节完整HTTP原件；问题instructions位于未留存尾部，另附同版本本地模板并明确标作离线复核。没有为补日志再发请求或扩大捕获上限。

fixA是PM预制的两项P2依据组；API没有逐项自然语言理由，不能断言两项各自都必须修复。confidence0.41与probabilities.fixA0.56不互相替换。本次只交付回放，后续整改/细化原因或补强未来完整HTTP捕获需另定范围；UE原运行/集成/binder/ACVC边界不因回放完成而解除。
