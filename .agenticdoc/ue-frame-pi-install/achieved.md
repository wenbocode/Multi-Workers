# 交付结果

## 系统行为变化

Pi PM 的原生 /mw ue-continue-develop-frame install 通过 Pi 的 exec 调用 MW CLI。只接受 dual，安装到 Game/Plugins/ue-continue-develop-frame 或由 --module 指定的已有插件。安装之后自动执行完整 package_gate。成功一行摘要；错误展示日志末尾及完整日志路径；非 dual 或越界在安装前拒绝。

## 验收证据

使用构建后的扩展启动独立真实 Pi RPC 进程，查询已注册 /mw 然后发送原生 slash prompt。默认目录与已有插件两次实际安装成功，均通过 catalog 复现、Ask 完整性和三项 Python 测试。复现重复安装的日志披露，以及 single 与越界拒绝。见 evidence/codex-pm/self/1795197057500807500-cd4boq_a/command.log。变更文件 Biome 与 Git diff 检查通过。

## 遗留

验收扩展构建于隔离目录，不覆盖当前机器独立发布版的全局扩展与指针。正式的业务 UE 回归仍按模块人工确认执行。本次不做全仓自动改写检查。
