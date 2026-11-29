# mw-gaze-pm-oom-install 实际交付

## 系统行为变化

已执行 npm.cmd run build --workspace @earendil-works/pi-tui，成功生成stdout背压修复的运行时产物。仅packages/tui/dist/terminal及tui对应的JS、声明文件和两类map，共8个文件变化。没有修改源码、依赖或全局配置。

本机pi启动器E:/gitlite/Multi-Workers/.mw/bin/pi.cmd指向packages/coding-agent/dist/cli.js；从该CLI解析@earendil-works/pi-tui得到当前仓库packages/tui/dist/index.js。因此本次构建已直接更新本机链接安装，Gaze下次使用此启动器启动即加载修复，无需额外复制或npm安装。

## 验收证据

AC-001/002/003均由PM自验：evidence/codex-pm/self/1794936324197341500-kzk_wfbk/result.json，完整命令日志与evidence/installation-verification.json。build.log记录构建成功。

编译后的ProcessTerminal/TuiMainScreen在2000次常规、强制、即时重绘请求中，停读队列恒27910B且仅一个drain监听；恢复后输出最新update1999，队列清零并释放监听。两个source map的内嵌源码与当前修复源码一致，实际解析路径及SHA256见installed-runtime.json。

从Gaze工作目录调用本机启动器--version通过；使用隔离agent配置的--help通过。未向真实模型发送请求。git diff --check通过，HEAD保持8687765481a021bd9171e517a7236fcb9e4e79c5，没有提交。

## 遗留

全仓npm run check仍受其它key证据快照中的9处嵌套Biome根配置阻断，后续检查未运行；原修复已完成72项测试，本轮安装行为验证通过。该已有工作区问题留给对应证据维护任务。

普通--help尝试在沙箱内创建用户settings/trust锁目录时遭EPERM，未修改真实配置；用隔离PI_CODING_AGENT_DIR完成CLI smoke。因此未宣称使用真实配置完成交互式Gaze会话测试。

未启动或重启Gaze会话、未改Gaze认领或运行服务。已经运行的进程继续使用其内存中旧模块；新启动加载本次产物。未提高堆上限，未提交。
