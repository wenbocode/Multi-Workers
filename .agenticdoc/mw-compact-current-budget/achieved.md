# 文件历史上下文上限交付

已实现默认 4096 UTF-8 字节的自动文件清单上限，支持 set-file-history-max-bytes / clear-file-history-max-bytes 命令及全局、项目、任务类型覆盖。0 表示只留本地。

超限后从本地 read/write/edit 历史还原访问顺序，优先保留最近路径并淘汰旧路径；重复访问更新顺序。旧记录缺少调用顺序时先淘汰无法还原顺序的路径，单条路径放不下时只留本地。完整原生 summary/details 均保存在会话中。

再次生成摘要时移除旧自动清单，预算估算和实际续跑上下文使用相同投影。原生 pi 核心、摘要生成、文件记录持久化、无进展及预算守卫均保持原行为。未改写任何现有用户会话文件。

实现者自验：5 个相关测试文件共 114 项通过，证据为 evidence/codex-pm/self/1794922725813643900-e0zn4bqc/result.json。未进行独立复核。

遗留：完整 npm run check 未通过，受其它 key 的嵌套 Biome 快照及其它在途文件的 1 错误/2 警告阻挡；具体文件和有效失败证据见 codex_doc.md。AC-003 保持未验收，本 key 不结案。类型检查及其它检查子项已单独验证通过。

部署：用户随后明确授权先构建安装，build --install --allow-dirty 已成功，全局 bundle 哈希与仓库产物一致，实际安装路径的 activate 加载自检通过，coding-agent dist 已重建。日志为 evidence/build-install.log；未提交或自动重启窗口，已有窗口需重载/重启后生效。gzip/字典/增量存储及其它来源的上下文超额不在本次范围。
