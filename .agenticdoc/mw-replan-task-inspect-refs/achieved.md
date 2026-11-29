# 单任务 inspect 证据引用

## 系统行为变化

单任务 inspect 默认返回任务 ID、运行状态及分类、复盘状态、验收项、issue/snapshot 和已存在的项目相对证据引用。原卡、实际派发任务和报告通过 read 按需读取。key 级清单继续按页查询。后端继续用完整证据计算快照，preview/apply 重新校验，检查全部在途 worker。

隔离复制 mw-pm-dp-continuity 的 T07 R4、R5a、R6，使用同一份文件和队列字段对照旧版及新版公开响应。模型可见 JSON 的 UTF-8 合计从 52,250 降至 3,003 字节，减少 94.3%。三例 issue、snapshot、验收项相同，引用可读取。未修改源 key。自验证据见 evidence/codex-pm/self/1795056198415628800-m6y241n7/result.json 和 command.log；31 项 Python、38 项 TS、本次文件 Biome 及全仓类型检查通过。

## 遗留

历史证据快照的嵌套 Biome 配置仍阻断根检查。计量单位为输出字节，未发请求测 token，未重建扩展或改写历史会话。
