# Bearer 修复发布

## 系统行为变化

全局 `.mw-py-path` 已原子切换到 `.mw/releases/dual-independent-20261120-befba7743ee1-bearer-fix/packages/multi-workers/mw.py`。新发布以旧冻结版为基线，只修改 `packages/multi-workers/decision.py` 的 Bearer 规则。旧冻结版与全局 JS 扩展保留，未重启服务。

## 验收证据

- AC-001 自验 `evidence/codex-pm/self/1795168153020782600-7j7mdvha/result.json`。6,450 个运行文件、237 个依赖链接、6 项 Bearer 回归、CLI 启动检查通过。
- AC-002 自验 `evidence/codex-pm/self/1795168204413553200-a42k6ig9/result.json`。从 Bearing 工作目录调用入口解析器也得到新版本。新入口 SHA-256 为 `632d5c70f5fade25f6e75da991417677a72b13f322cb10aee893ca0ed5c90dea`，旧入口字节备份在 `evidence/previous-mw-py-path`。回滚前核对新入口哈希，使用原子替换恢复备份。

## 遗留

按用户安排，Bearing 的生产 dp-pm-steer 由用户重试。发布验证使用本地测试传输。
