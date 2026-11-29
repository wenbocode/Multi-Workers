# 交付记录

## 系统行为变化

用户级 `pi` / `mw` 入口已切换到新发布快照 `mw-zai-glm54-20261124`（`~/.local/share/multi-workers/releases/`）。
该快照由当前工作树构建，包含两项改动：

1. `zai-coding-cn` / `zai` 目录新增 `glm-5.4`（1M 上下文 / 131,072 输出 / text+image / reasoning，
   `thinkingFormat: zai`、`supportsReasoningEffort: true`、`zaiToolStream: true`，effort 仅映射 low/high/max）。
2. `opencode-go` 变体跳过 provider 未注册 `google-generative-ai` 的模型（models.dev 新下发的 `gemini-4-argon`），
   解除了 `packages/ai` 的构建阻塞——该阻塞与 glm-5.4 无关，但任何一次模型目录再生成都会触发。

联网断开后的可观察结果：`pi --list-models` 出现 `zai-coding-cn glm-5.4 1M 131.1K yes yes`；
`pi --model zai-coding-cn/glm-5.4:high -p "..."` 能完成带工具（read）的流式对话；
`mw` 入口运行新快照的 `mw.py`，`zai/glm-5.4` 在派发层可解析。

## 验收证据

| 标准 | 结果 | 证据 |
|---|---|---|
| AC-001 pi-ai dist 构建 | 通过：`npm --prefix packages/ai run build` exit 0，`dist/providers/data/zai-coding-cn.json` 含 glm-5.4 | `evidence/build-pi-ai-20261124.log` |
| AC-002 发布快照 | 通过：快照 2229 个源文件 + 40 个模型数据文件，pin 后漂移为 0；快照内完成 pi-ai / 全 workspace / MW bundle 构建；manifest `activation=INSTALLED_VERIFIED` | `evidence/prepare_release.py`、`evidence/release-build-*.log`、`<release>/release-manifest.json` |
| AC-003 用户级 pi 目录 | 通过：`pi --version` = 0.83.0；`pi --list-models` 含 `zai-coding-cn glm-5.4`；两个 launcher 均指向新快照 | `evidence/pi-list-models-installed-20261124.txt`、`evidence/pi-version-candidate-20261124.txt` |
| AC-004 用户级实跑 | 通过：`pi --model zai-coding-cn/glm-5.4:high -p "读 README 并回答首个标题"` exit 0，答案 `# Pi Agent Harness` | `evidence/pi-stream-installed-20261124.log` |
| AC-005 MW 入口与解析 | 通过：`mw --help` exit 0；`mw_common` 来自新快照；`resolve_dispatch_model` → `('zai/glm-5.4','task')`；serve 以新快照代码运行（`serve code: fresh`，PID 107988） | `evidence/mw-entry-20261124.log` |
| AC-006 备份 | 通过：切换前 7 个用户级文件（bundle、两个 sidecar、两个扩展、pi.cmd、mw.cmd）备份到 `<release>/deployment-backup/` 并记录 sha256 | `<release>/deployment-backup/files.json` |

范围内 Biome：`node node_modules/@biomejs/biome/bin/biome check --error-on-warnings packages/ai` exit 0（272 files）。

## 遗留

1. **已打开的 pi 窗口仍是旧运行时**：本窗口进程在切换前启动，`/model` 里还看不到 `glm-5.4`，派发层
   `validateModelValue` 也读旧注册表。重开窗口（或 `/reload`）即切到新快照。
2. 仓根 `npm run check` 的两类既有失败未处理：`packages/multi-workers/.tmp/qg-*` 残留快照导致嵌套 biome 配置报错；
   `tsgo` 对 `packages/ai/test/*` 陈旧模型字面量的 58 处报错（用提交版生成器可复现同样结果）。
3. 未提交：`packages/ai/scripts/generate-models.ts`、`packages/ai/CHANGELOG.md` 两处改动留在工作树，等用户决定提交。
   发布快照已包含它们（manifest 记录了 base_commit `fb3e9291` 与逐文件 sha256）。
4. 未做：framework 重装（项目级 `.claude`/`.agents` 未变）、版本号 bump、远端推送。
