# 本机模型并发限制

## 系统行为变化
新增 /mw concurrency set、show、clear，按 provider/model 或 provider/* 设置正整数上限。同 OS 用户下所有项目的 pi PM 与 workers 共享请求名额，Codex 原生/本地身份统一计数。平台聚合与模型上限同时生效，过载调用等待且可取消，最长等待 120 秒后明确失败。

配置修改由后续准入读取，降额不打断已有请求；终态释放名额，死亡进程占用可回收。show 展示限制、活跃数与等待数。通过公开 ModelRegistry provider 接口接线，不修改核心、认证或模型选择。

## 验证与遗留
30 项定向测试通过，包括 6 个独立进程争抢时峰值 2、PM/worker ModelRuntime、Codex 重注册与原有 HTTP/假 CLI 往返。全仓类型检查和其余检查子项通过；根 npm run check 仍受历史嵌套 Biome 配置阻断。

尚未构建安装、配置真实限额或提交。更新后需重开参与窗口；旧请求无法追溯计数。独立 CLI/Python API/其他机器不受此入口限制。锁或状态异常拒绝发送而不绕过限额，恢复流程已写入文档。
