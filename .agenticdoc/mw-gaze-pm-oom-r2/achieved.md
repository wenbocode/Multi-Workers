# Gaze OOM 第二轮修复

## 系统行为变化

修复 `worker-mode.ts:2465` 的 PowerShell here-string 结束标记查找。原正则没有 `g`，设置 `lastIndex` 不生效：命令含两个同引号 here-string 时，第二段再次匹配第一段结束标记，扫描位置回退；`out` 在同一循环持续拼接，GC不能回收活动字符串，最终耗尽4GB堆。Engine只读守卫在PM每次bash工具调用前使用该过滤器，因此只读命令也会触发，命令本身尚未执行。

两次崩溃会话的最后一条bash均没有工具结果，分别3580B与614B。直接执行旧安装bundle中的原函数，100ms内分别增长约99MB与122MB并超时；修复后均约1ms返回，实际Engine守卫允许。19小时是后一次触发该命令的时间，并非证明发生了19小时缓慢泄漏。上次终端背压修复处理了另一项缺陷，未解决本次根因。

源码修复一行，新增6项回归，增加changelog。保留扫描的数据屏蔽与真实重定向检测；未提高堆上限、移除功能或修改Gaze业务。

## 验证

- AC-001/002：`evidence/root-cause-verification.json` 及 `evidence/codex-pm/self/1795006090296661100-fufdwk34/result.json`。两次末命令旧安装复现；699条历史bash离线回放完成；重复10000次扫描，GC后堆无增长。未执行回放中的工具命令或调用模型。
- AC-003：`evidence/codex-pm/self/1795006105685729200-2f5m30r6/result.json`。新增回归和Engine策略共38项通过，全仓TypeScript、定点Biome与diff检查通过。完整日志分别为 `evidence/regressions.log`、`typescript.log`、`biome.log`。
- `npm run check` 仍失败于其它任务证据快照中的9处嵌套root biome.json，完整输出 `evidence/repository-check.log`。未声称全仓检查通过。
- 扩大回归的旧套件还有6项未通过：mwds-t03的5项守卫数量预期已落后于当前工作树，mwoc-w3的1项本地语料/Windows解析预期不符。未修改它们。本次Engine测试曾有1项沙箱junction权限失败，脱离该限制后32项全部通过。
- 全部为PM自验；没有独立执行者复核或19小时真实模型运行证明。

## 本机安装

隔离目录tsgo编译成功，只安装worker-mode.js及对应source map。新esbuild构建中的修复函数与原bundle严格只差正则参数；为保留共享工作树中其它在途改动的安装状态，最终bundle保持原安装其余字节不变。

已更新repo bundle及 `C:/Users/wenbozhou/.pi/agent/extensions/agent-team-loop.js`，SHA256：`8b309edd9e5a925394d2b3347919cbff58d791e3728b20eeb9bacc01761fe582`。备份 `evidence/installed-bundle-before.js`，安装验证 `evidence/installed-fix-verification.json`：default导出加载正确、两条历史原命令通过安装产物的真实守卫、dist行为一致。Gaze下次启动生效；未重启当前服务或接管Gaze认领。

## 遗留

未提交，HEAD仍 `8687765481a021bd9171e517a7236fcb9e4e79c5`。其余检查问题保留给原任务维护，不属于本次一行内存修复。没有19小时真实模型长跑或独立复核；下次启动加载已验证修复。
