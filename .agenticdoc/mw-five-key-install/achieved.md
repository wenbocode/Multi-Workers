# Achieved: mw-five-key-install

## 系统行为变化

已把上一轮验收的五 key 候选包安装到本机运行位置：packages/coding-agent/dist 与 repo/global agent-team-loop.js。从 SHA256 为 2cffc30411308d99354e9f3374998e2d7297ef60b3fc3ee184fb9d8367a057a9 的原 ZIP 读取，未重新构建。只原子替换 27 个 dist 文件和两份 bundle；1167 项包内运行文件校验一致。新窗口可使用窗口压缩模型、材料诊断和 issue 竞态修复；旧窗口需在空闲点重载扩展。

## 验证与备份

Codex PM 执行安装和离线自验。部署前 1168 项原安装文件及 dist 集合与候选基线一致，原文件在首次替换前备份并逐项 CRC/SHA 校验。备份为 evidence/backup/pre-install.zip，SHA256 afc190e5453a0d2822655352cac6260f14207ae0c4f67e83d545c2aea12b5d0c，目标和原时间/权限记录在旁边 manifest.json。回滚入口 evidence/deploy.py rollback 只恢复白名单目标，并拒绝覆盖其它后续版本。

evidence/deployment.json、installed-audit.json、smoke-results.json、smoke-behavior.json 保存交付与验证。已安装 CLI 及 shim 的 help/version、两处真实扩展 loader/注册、compact-model 显示/选择/清除、QG 530 字节超出 512 上限诊断和 400 参数分类均通过，未请求真实模型。安装 bundle SHA256 d656dc979fe6d618573d89cb41452f9f3f01bdb8675e2fba7cbdc36d63716748。源码、配置、运行指针、continuity 行和 pm-state 哈希保持不变；未提交。

## 触达面与重载

仅原候选差异对应的 dist/bundle 与本 key 记录，未改 AgenticTask、MW Worker、shared src 或其它 key。没有重载、重启或终止现有窗口、Worker、服务。安装前已打开的 pi/MW 交互窗口空闲后手动 /reload；如需全量重新加载 dist，可退出后 pi -c 恢复。continuity 和执行中的 Worker 等工作自然结束再重开。新窗口直接使用新安装，Python MW serve 不需因此重启。窗口压缩模型选择不跨重载保存。

## 遗留

保留候选已披露的 installed-baseline host-submit.ts noImplicitAnyLet 静态检查问题，未增加源码补丁；本次不声称完整 npm run check 绿色。真实 provider 及长期在线工作流未调用验证；已有窗口何时重载由用户在安全点执行。后续修改/安装前核对本 key 的候选哈希和备份，避免混用脏源码构建。
