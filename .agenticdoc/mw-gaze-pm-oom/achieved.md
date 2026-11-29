# mw-gaze-pm-oom 实际交付

## 系统行为变化

修复慢速/停读终端下无界积压重绘字符串的问题。原ProcessTerminal忽略stdout.write产生的背压，TuiBase仍生成每一帧，Writable持有旧帧及拼接字符串，GC无法回收。共享渲染调度器现等待drain，背压期间只保留一次重绘请求；恢复后生成最新状态。强制与即时入口同样受控，停止时移除drain监听器。

改动限于packages/tui/src/terminal.ts、src/tui.ts、test/output-backpressure.test.ts及CHANGELOG.md。未提高堆上限，未移除会话、输出或Agent功能。没有调用真实模型或执行回放中的工具命令。

## 验收

- AC-001/002：evidence/codex-pm/self/1794935973826113300-m7mtgwgg/result.json。2000次同一Gaze历史消息重绘请求、相同停读Writable；关闭新drain能力重现旧调度行为时堆增长约280MB，队列105270609B；启用修复后堆增长42376B，队列恒52609B。evidence/memory-comparison.json和两组heapprofile提供原始结果。采样最大保留分配来自fullRender/applyLineResets。没有历史PID75636堆快照，这不是其唯一根因的直接证明。
- AC-002/003：evidence/codex-pm/self/1794936020379694200-i8g85wvk/result.json，72项定点测试全部通过，包括3项新增背压回归与既有main/alt-screen渲染、输入、缩放和终端协议测试。
- AC-003：evidence/codex-pm/self/1794936035650682400-jvdj0g9g/result.json，TUI包无输出类型检查通过；本次TS文件定点Biome和git diff --check通过。最终Biome接口证据见本key的evidence/codex-pm/self/目录。
- 全部由PM自验；未声称独立执行者复核。

## 遗留

npm run check失败于其它key证据快照中的9处嵌套root biome.json；完整输出evidence/codex-pm/self/1794936002933733000-oyr6ymlt/command.log。其后全仓检查未运行，冲突交由对应证据维护任务处理，本key未修改它们。

本次交付为源码修复，未运行build、未更新dist或全局安装、未重启Gaze；当前安装仍需正常构建更新后才加载修复。未提交。

历史OOM唯一归因仍需真实进程heap快照；已修复的是在相同消息渲染路径中有明确正反实验支持的背压积压缺陷。若真实更新后再次出现，应采集stdout待写字节和heap持有链继续定位。
