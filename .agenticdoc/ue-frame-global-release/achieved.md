# 交付结果

## 系统行为变化

在当前 Pi 全局独立发布版增量部署 /mw ue-continue-develop-frame install。保留原 .mw-py-path 指针和发布版其它源码，更新扩展、Python 入口及模板并保存原件备份。MW 主工作树当前集成分支 dev/AgentTeam 已提交 6db7f202ec05726911c7aa5753588a10c0832048，只包含该功能、模板、文档和基于干净主树构建的 bundle。

## 验收证据

实际启动新 Pi 进程，通过默认全局扩展发现加载，没有指定临时扩展或 MW_PY。在独立 dual 项目从原生斜杠入口安装默认目录和指定插件，两次均完成目录复现、Ask 与三项 Python 测试。重复安装失败日志和 single/越界拒绝均验证。最终部署哈希、原始全局备份和提交范围的核验见 evidence/codex-pm/self/1795197529812260000-m3w4weci/result.json。

## 遗留

提交为本地提交，未推送。真实安装在独立示例项目完成。干净主树 bundle 构建、聚焦 Biome 与 diff 检查通过，未执行会改写共享工作区的全仓检查。
