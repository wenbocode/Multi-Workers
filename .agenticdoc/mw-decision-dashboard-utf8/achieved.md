# mw-decision-dashboard-utf8 交付记录

## 系统行为变化

仪表盘用浏览器 TextDecoder 解码 latin-1 字节视图。异常序列按标准显示替换字符，截断的有效字节前缀显示一个替换字符。开头的 BOM 仍作为捕获内容保留。复制使用原储存字符串。

## 验收与复核

四条新 DOM 回归和两条正常中文用例核对了显示和逐字符复制结果。定向测试 102 项通过、4 项因符号链接支持跳过，node --check 与 npm run check 通过。独立复核通过。未构建、提交或部署，暂存区原始清单哈希仍为 `b2e3e02ce0eb4aa69d345e7b325e869ac792cf42`。

## 遗留

验收使用离线 DOM 和捕获存储测试。

## 修改面

- `packages/multi-workers/decision_dashboard.js`
- `packages/multi-workers/test_decision_context_readable_ui.py`
