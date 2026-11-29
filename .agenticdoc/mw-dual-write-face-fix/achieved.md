# Achieved: mw-dual-write-face-fix

## 系统行为变化
dual 和 partition 的派发与运行时使用同一配置根集合、控制端相对声明和固定绝对文件身份。跨盘目标不再因仅认控制根被拒；Game/partition cwd 不再把控制端同名文件授权转移到目标根。parent 和显式 named-root 条目可用，research/coding 均能写本任务报告和本 key evidence。
同文件 junction 别名仍冲突，外跳拒绝；控制根 junction 不再绕过硬拒绝。allow_foreign_write 保留无声明外部写逃生，但不突破已声明白名单。

## 关键决策
复用已有 glob 交集算子，以 literal root prefix 区分真实文件身份；配置根允许声明，不等于整根授权。实际工具路径仍按 cwd 解释，声明不随 cwd 改变。

## 触达面
coding-agent shared/write-face.ts、workspace-write-face.ts、pm/task-dispatcher.ts、worker/worker-mode.ts；multi-workers autopilot/write_face.py、dispatch.py、conductor.py；两个包 changelog、针对性回归及经用户授权重建的 dist/bundle。

## 验证与部署
定向 TS259、Python249 通过；独立复核无开放阻断缺陷；tsgo、本次文件 Biome、检查分项通过。用户明确授权脏树构建安装，global/repo bundle 同哈希；dist 只读验证原 T-19 六文件通过、面外拒绝。UEPerformanceFlow 最新 MW PID70724，状态 fresh；用户已重进 pi。

## 遗留
- 全仓 npm check 的五个既有嵌套 Biome root 及旧 target 空目录夹具失败交回原任务维护，本 key 未更改它们；HEAD 隔离复现和日志留存。
- 原有动态 bash/未识别写法与文件系统 TOCTOU 边界保持，详见独立报告；不声称 OS 级隔离。
- UEPerformanceFlow 的 T-19 由其原 PM 接续重新派发；本 key 未接管业务 key 或写 UE 源码。

## 沉淀
复用与坑点已记入本 key 设计/审查；用户在结案后授权增量更新架构快照，已将模块1.9、工作区语义、可复用资产及验证/部署边界写入 `.agenticdoc/_arch_snapshot.md`，保留其他key记录。
