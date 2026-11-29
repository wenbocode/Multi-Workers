# 恢复全局 MW 的 OpenAI 模型前缀

## 系统行为变化

全局 MW 扩展中的 `PROVIDER_ID_TO_PREFIX` 恢复 `openai: "openai"`。安装文件 SHA-256 为 `61290873D5D516D9058741855E20E93815582B9659E7E26E49983DF2A7FEFC20`。修复前文件保存在当前 Codex 工作区的 `mw-openai-prefix-before.mjs`。

## 验收证据

AC-001 由 Codex 自验。实际安装文件接受 OpenAI 前缀、拒绝未知的模型 ID，删除新增映射后与安装前的文件逐字节一致。详见 `evidence/codex-pm/self/1795086814623778000-a4fto1fz/result.json`。工作区源码的 6 项 OpenAI 测试通过。

## 遗留

运行中的 Pi 窗口要重新加载扩展才会使用该映射。OpenAI 前缀支持源码仍在 `dev/AgentTeam` 工作区的未提交改动中。
