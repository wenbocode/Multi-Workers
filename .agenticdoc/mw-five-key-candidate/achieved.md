# Achieved: mw-five-key-candidate

## 系统行为变化

在独立目录 .tmp/c5-1116 制作五 key 候选包，现有安装未改变。基线从当前已安装 bundle 和 coding-agent dist 源映射恢复，只补入七文件：issue-store 的 ENOENT 竞态修复、窗口压缩模型及错误分类、QG 材料诊断。已安装的 issue 主功能、窗口认领隔离及 material refs 诊断随原基线保留。新 continuity runtime 与 Codex-lite 专属生产模块均未进入候选。

## 验收证据

实现者：Codex PM。独立复核：/root/docs_install，报告 evidence/independent-review.md。源码回归 27 文件 358 用例、编译产物回归 6 文件 108 用例通过；dist/bundle 构建、loader、CLI help/version、候选源码与目标测试类型检查、七文件 lint、依赖/锁/import/browser 检查均通过。evidence/delivery-manifest.json 给出 ZIP 与全部 1167 个发布输入文件的 SHA256；evidence/source-manifest.json 追踪 645 个源输入和最终依赖 realpath。evidence/acceptance-audit.py 复核包、来源、回归、独立复核和现有安装不变。

## 触达面

仅本 key 记录、证据和 .tmp/c5-1116。没有修改 live 生产源码、原 dist、全局扩展、AgenticTask 脚本、其它 key 或 MW Worker。候选五个敏感源文件保留安装基线，1062 个 bundle 输入无在途 runtime-*；1168 个受保护安装文件哈希不变。没有安装、提交或真实模型调用。

## 遗留

完整 npm run check 并未通过：已安装 host-submit.ts 的 let result 触发 noImplicitAnyLet；保持安装基线和七文件范围，留给后续独立修复/安装风险审查。本 installed-runtime 快照不包含未安装 evals 源，且 HEAD 的旧测试引用退休 API，全仓类型检查不适合作为快照检查；候选运行时源码与本次回归类型检查已通过。首次沙箱无法创建测试 symlink，后续同机允许链接环境已补验 4 文件 56 用例并重跑全部 358 源码用例，通过且实际覆盖该边界。候选安装、运行中窗口重载和线上 provider 可用性不在本次授权内，由用户后续决定。
