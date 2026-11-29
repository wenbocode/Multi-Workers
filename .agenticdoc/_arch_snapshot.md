# Arch Snapshot — 架构快照 + 可复用资产清单

> 项目级记忆文档之一（pm-mind Hook 1 维护，key done 后经用户确认刷新；Hook 2 spec 生成前必读，spec §「可复用资产」取源于本清单）。
> 最近全量刷新：2026-09-20（mw-provider-routing done 后）。来源：goal.md + _project_log.md 全部 done key + 各 key achieved.md。
> as-of: 2026-11-20 12:33（Asia/Shanghai）
> 已纳入至 key: mw-dual-build-artifacts（用户确认后增量更新；沿用上一版，仅叠加本key，未全量复核其他key）
> commit: 05ff423f1（当前HEAD锚点，不表示本key已提交；Dual UBT产物权限仅源码交付及本项目门禁同步见1.13；此前DP材料诊断见1.12，既有窗口compact模型见可复用资产，工作区门禁见1.11，构建安装及实际加载见1.10，历史部署见1.8/1.9）

## 架构总览

Python mw 负责已有代理与 worker 进程派发，TypeScript agent-team-loop 通过 Extension API 提供 PM/worker 能力，任务协调仍由文件与文件锁承载。可选独立Codex CLI本地服务将pi上下文经HTTP转交本机Codex，工具请求返回pi执行，不增加调度器；该入口此前已有真实账号往返验证。最新扩展bundle与pi dist安装、新CLI加载及UE历史只读重放见1.10；历史UE服务核验见1.9，不据此推断现有进程均已刷新。

请求层由MW统一provider协调器组合预算与并发限制，自动压缩完整复用pi原生compact。经用户本次单独授权，增加最小pi核心安全边界请求及续行生命周期接口；MW保留预算/开关/触发，pi负责生成与持久化，不修改Agent内核或模型能力目录。新业务不再生成MW六字段摘要/checkpoint。源码已通过离线生产链和独立验收，后续获授权同步构建安装核心与扩展，新CLI进程实际加载核验通过；已有窗口仍须退出重启。

## 模块细节

### 1.1 mw 后台服务（Python，`packages/multi-workers/`）
- `mw.py`：CLI 入口（serve / model / partition / doctor / build --install 等）。
- `mw_common.py`：共享层——providers.json + `_DEFAULT_CONFIG` 加载、凭证链（`resolve_credential` env→auth.json 双源、`describe_missing`、`route_precheck`）、queue/index 文件并发原语、watchdog、doctor、target.yml v2 partition 配置、模型选择链（`resolve_dispatch_model`：task.md `model:` > dispatch.yml role > window-model > per-cli 默认）。
- `workspace_dispatch.py`：派发专用配置门禁，复用`mw_common.load_target_config`，拒绝`source=default`；普通查询保持`single/default`。`autopilot/dispatch.py`在任务/队列写入前与取得workers.lock后校验配置，详见1.11。
- `launcher.py`：worker 进程派发——`_resolve_entry_model`/`_effective_entry`（prefix 重映射）、`_build_env`（凭证注入/剥离）、`_build_command`（CLI 命令构造）、`_spawn`（全路径解析 + 派发日志）、queue poll / 孤儿 reconcile。
- `providers.json`：`credentials`（多源凭证链）+ `providers`（路由表：带 `port` = 走 mw proxy；无 `port` = 直连）。
- on-demand proxy（mw-proxy-on-demand 交付）：仅带 port 路由有凭证时 spawn `proxy_multi.py`。
- `codex_local.py`：Codex CLI 转发服务，默认 `127.0.0.1:7010`；`codex_proxy.py` 提供项目级 start/stop/status/check/serve，通过 `/mw proxy` 管理。与 `proxy_multi.py` 分别启动和管理。
- `usage.py`：保留历史`mw-context-compaction-usage`事件读取，按attemptId去重及原attemptStartedAt分窗；未发送不计calls，未知usage不造0。当前新压缩使用原生compaction/tree usage单计，不新增MW重复记录。原生失败已知usage仅为安全诊断，失败/重试尝试尚非完整stats账本（mw-native-compaction）。

### 1.2 agent-team-loop 扩展（TS，`packages/coding-agent/src/extensions/agent-team-loop/`，dist bundle 随构建同步）
- PM 模式：task-dispatcher、watch widget（三区渲染 + ack 通道）、advance_phase 集成、`/worker` 派发命令。
- PM派发配置门禁：`shared/target-config.ts::resolveDispatchWorkspaceConfig`要求显式工作区选择；`task-dispatcher.ts`在workers.lock内校验，vision异步能力探测后复验配置，详见1.11（源码交付，未部署）。
- DP材料本地诊断：`shared/decide-policy.ts`按生成注册表校验，`pm/triage-client.ts`与`pm/decision-tool.ts`透传具体规则、计数和限额；缺失与已提供但非法分开，详见1.12（源码交付，未部署）。
- Worker 模式：worker-mode（PI_WORKER_TASK 切换）、read-scope（read_scope/deny_globs 防火墙 + parent union）、protected-config（auth.json 等硬拦截）、退出树杀。
- shared：dispatch-models（PROVIDER_ID_TO_PREFIX 与 py 侧 parity 锁）。
- `shared/codex-local.ts`：可选本地 provider adapter；`index.ts` 在 PM/worker 分支前注册。本地 provider 使用 `openai-codex-local` 身份隔离 OAuth，配置项目中原生 Codex 选择经事件切换到本地。`shared/codex-proxy.ts` 负责配置发现、状态缓存和管理命令；未配置项目不注册本地模型。

- `shared/provider-policies.ts`统一上下文与并发策略门面；`shared/context-extension.ts`在PM/worker入口接线、提供`/mw context show|set|clear`及原生摘要的typed终态桥。`worker-mode.ts`在MODEL_ERR前处理预算拒绝和取消；模块关系见1.8。

### 1.3 文件驱动去中心化协调（GC-1）
- `_workers.parallel`（队列，O_CREAT|O_EXCL 锁）+ `_index.parallel`（key/phase 表）+ `goal.md`（项目目标锚点，低频变更）+ 每 worker 目录 trace.log/output.md/task.md。
- 无中心调度器，Worker 间不直接通信；PM 主窗口不经 mw（天然保底路径）。

### 1.4 Worker 生命周期（mw-worker-timeout-convergence / mw-worker-tree-kill）
- activity watchdog（无 token/工具/turn 活动 10 分钟判真挂死，`PI_WORKER_IDLE_MS` 可调）+ 墙钟兜底（默认 60m，task.md `timeout:` > `PI_WORKER_TIMEOUT_MS` > 默认）+ 30 分钟收敛检查点（[CHECKPOINT] 机器判据，mid/high risk 升级 PM）+ deadline steer。
- 退出树杀：worker-mode 4 退出位点 + exit 安全网 `killTrackedDetachedChildren`（taskkill /T / kill(-pgid)），防 bash 子树孤儿化。

### 1.5 工作区形态（mw-target-partition + mw-partition-parent-extended）
- dual：control workspace + game root 双根。
- partition（target.yml v2）：`active` 键 + 模式块；partition 模式 = parent root（**扩展可写工作区**，被切出的功能块所在地）+ partition root（worker cwd）+ 命名 roots；read_scope 默认并入 parent（空 scope/deny-only 保持 fail-closed，deny 优先）；profile v2 注入 + launcher 撕裂校验 fail-closed。
- 写面（mw-dual-write-face-fix）：配置根是可声明文件的范围，任务仍逐文件授权；相对 `write_face` / `write_scope` 固定锚定控制根，实际工具路径继续按 worker cwd 解释。跨根身份、记账例外和拒绝规则见1.9。
- 派发准入（mw-workspace-config-gate）：single/dual/partition须显式选择；缺失或空配置形成的`single/default`只供查询，不授予派发资格。配置文件与完整目标env是事实源，初始化不自动补single；实现与验证/部署边界见1.11。

### 1.6 Provider / 模型路由（2026-09-20 现，mw-provider-routing）
- prefix 命名空间：`timi/claude/codex/deepseek/zai`（pi provider 前缀）+ `codex_cli/claude_cli`（CLI 传输前缀，须匹配 entry cli）；裸模型 ID 不动路由；未知 prefix → RuntimeError。
- 直连 pi providers：`timi`（默认路由，默认模型 glm-5.3）、`anthropic`、`openai-codex`、`deepseek`、`zai-coding-cn`（glm-5.3 系列，直连 open.bigmodel.cn；**无默认模型，必须显式 `--model`**；zai 家族固定 zai-coding-cn，无裸 `zai`）。
- 凭证隔离：`_stripped_env` 剥离一切其他 provider 凭证；worker env 仅注入所选路由 key + PI_WORKER_TASK；直连无 localhost base_url。
- 默认不变量：不指定 provider/model → timi；zai 不进默认/回退链。
- 本地 Codex opt-in 例外（mw-codex-local-relay）：`codex/<model>` 仍解析成 pi `openai-codex`，但启用扩展后请求走独立本地服务；`codex_cli/<model>` 仍表示 worker 本身运行 Codex CLI，不经过该服务。没有新增 prefix，也没有自动切换其他 provider。

### 1.7 本机 Codex CLI 转发（2026-11-06，mw-codex-local-relay）
- 流程：pi `Context` → `POST /complete` → 独立临时目录中的 `codex exec --ephemeral --ignore-user-config --output-schema` → 结构化文本/工具请求 → pi 事件与工具执行 → 携带工具结果的下一轮请求。每请求完整历史回放，不共享 CLI 会话。
- 协议：`/complete` 返回 NDJSON `heartbeat` / `result` / `error`，`GET /health` 仅证明服务存活；不是 OpenAI Responses 或 Chat Completions 兼容接口。
- 启用：`/mw proxy start` 创建或复用 `.mw/codex-local.json`，包含 loopback URL 和本地口令；PM 和 worker 从控制目录读取，不依赖旧 launcher 的环境变更。环境模式仍可用，start 可鉴权接管已有环境服务。独立 provider 身份隔离原生 OAuth，不再要求独立 agent 目录；Codex 登录由 CLI 自行管理，`CODEX_HOME` 原样继承。
- 管理和观测：协议 v2 鉴权 `/status`、`/check`、`/stop`；stop 排空在途请求并拒绝新调用，保留配置，不静默恢复原生 provider。monitor 每 4 秒刷新服务/调用来源/耗时/最近结果，12 秒旧快照标 STALE。请求前检查 3 秒、心跳失联 10 秒、客户端总期限默认 240 秒；选择模型及 turn_end 刷新轻量状态，只有 check --deep 额外调用模型。
- 边界：只绑定 loopback，鉴权与 Origin 拒绝；请求上限 8 MiB，默认并发 2、CLI 时限 180 秒；断连/取消/超时清理所属子进程。CLI 的 shell/apps/plugins/multi-agent/web search 关闭，read-only sandbox、never approval；pi 既有工具白名单和写面检查继续执行。
- 能力：文本及工具请求转译；模型目录标记 text-only。非原生 token streaming，保活不代表模型 token 进展；温度、调用方 maxTokens 和原生缓存参数没有逐项映射。usage 来自 CLI，cost=0 表示不估算 API 美元费用，不代表不消耗 ChatGPT 配额。
- 验证：Python 13 项与 TS 12 项定向测试通过；真实 ChatGPT 登录文本请求、`ModelRuntime → HTTP → CLI → toolUse → 工具结果 → ready` 通过。证据：`mw-codex-local-relay/evidence/quality-gate-report-20261106.md`。
- 管理增强验证：Python 24 项、TS 20 项通过，覆盖真实管理子进程、PM/双根 worker 路由与 OAuth 文件不变、HTTP/假 CLI 工具往返、命令/monitor/检查期限。证据：`mw-codex-proxy-management/evidence/quality-gate-report-20261106.md`；本轮未调用真实模型或部署。

### 1.8 上下文预算与原生压缩续行（2026-11-10，mw-native-compaction）

- 配置：`shared/context-policy.ts`读取`~/.mw/context.json`和`<控制工作区>/.mw/context.json`，每字段优先级为项目类型 > 项目默认 > 全局类型 > 全局默认。初始全局512000 tokens、coding/research各256000、review512000，类型删除后继承且不重新补默认；PM用pm，worker用实际task头部type及控制根，dual/partition目标cwd不决定配置。
- 预算：`shared/context-budget.ts`计算E=min(模型窗口,配置上限)，扣输出预留max(16384,明确输出上限或模型maxTokens)及max(4096,ceil(E×2%))安全余量得到B；默认80%B触发。MW有效参数为maxTokens、enabled、triggerRatio；旧target/近期保留/摘要输出/超时等生成参数明确显示由pi接管，设置时拒绝，清除允许。UTF8/图像/工具及本地包装继续估算与usage校准，不承诺tokenizer精确硬界。
- 请求组合：`provider-policies.ts`为每ModelRegistry安装单一门面，native摘要与业务各占独立物理槽。取槽及解析认证后重验当前策略/模型/预算，自动关闭可阻止排队摘要；每个真实请求独立认证，单请求认证轮换歧义仍以AUTH_CHANGED停止。原生signal身份防止递归占槽，MW拥有threshold触发，manual和启用时overflow保留。
- 压缩恢复：`context-extension.ts`在首请求前及完整工具批次后调用公开`requestCompaction`；`AgentSession`安全边界消费并复用原生compact执行体、pi生成参数/thinking/retry、原生条目持久化和活动上下文重建，经既有next-turn snapshot在同run续行。原生尾部超大toolResult切点保留所属assistant及整批工具，未知归属保守保留历史。恢复实际使用SessionManager重新open的原生状态。
- 生命周期：原prompt等待压缩、异步post-check及最终业务，print/RPC不提前返回；settled中自然启动的phase子续行归属父frame，动态join全部已启动子任务后再传播首错，嵌套frame不等待自身。压缩本身不增加run或隐藏user，不重放已完成工具。此为用户本key核心例外，不构成长期修改核心授权；goal.md未改。
- 失败与终态：MW按raw base estimate判断进展并按当前策略复核预算；失败、父取消、无进展或仍超预算有限停止。保留安全白名单诊断、throw/result reject投影及pi瞬时重试分类；不额外重试业务。worker预算/摘要拒绝needs-clarification/exit2，父取消failed/exit1及aborted:true，普通模型错误exit3不变。
- 计量与观察：成功原生usage单计；历史MW checkpoint/usage继续可读但新业务不生成。已知失败原生usage仅安全数值诊断，未知不造0，失败/重试尝试未完整自动汇总。`/mw context show --json`显示参数来源/预算、generationOwner及delegatedLegacy.active=false；不可用预算保留budgetError。
- 验证与交付：独立9文件164项去重通过，覆盖真实PM/worker/print/RPC、两周期、多工具各1、取消失败、本地HTTP及磁盘native reopen。H1尾工具切点/H2phaseprint/H3首子拒绝提前退出均独立红绿复验关闭；最终core16+lifecycle6再22PASS。保护副本完整check仅既有3warnings/2infos，六后续检查通过，live零漂移且不copyback。证据：`mw-native-compaction/evidence/independent-review.md`与`quality-gate-report-20261110.md`。未真实付费推理、构建、安装、重启或提交；运行旧bundle不因源码改变而更新。
- 部署更新：初次未安装记录已由用户后续授权覆盖。2026-11-10 20:12执行mw build --install --allow-dirty成功，pi dist重建、全局/仓内bundle SHA256同为BAEF1E4DD11E90E4D909982D2F9D847C46C595434E86EEE0AEE72D8230137FC4；554map源码内容一致。实际全局pi CLI新进程PID34832上下文requestCompaction=function、唯一mw命令来源全局bundle，版本号仍0.83.0。未发模型请求、未强制重启已有窗口/项目服务；已有窗口必须退出重启。证据：mw-native-compaction/evidence/build-install/report.md。
- 曾经：mw-context-limit使用MW六字段JSON、target预算和自定义checkpoint投影；这条生成/恢复生产路径已被本key替代，历史配置/计量兼容读取和原交付证据保留。

### 1.9 分离工作区写面一致性（2026-11-10，mw-dual-write-face-fix）

- 配置适配：`shared/workspace-write-face.ts::workspaceWriteFaceOptions`复用target resolver；dual的control/game/engine、partition的control/partition/parent及named roots组成可声明根集合。无需新增target.yml字段；根配置本身不授予整根写入。
- 文件身份：TS `shared/write-face.ts`与Python `autopilot/write_face.py`支持显式roots与真实路径归一回调；根前缀按字面segment编译，后缀复用既有glob交集。控制相对条目变为稳定绝对身份，junction别名归为同文件、外跳拒绝；嵌套根不改变交集结果，根名中的glob字符不扩张权限。
- 派发与执行：TS `pm/task-dispatcher.ts`、Python `autopilot/dispatch.py`与`conductor.py`对新卡和在途卡使用同一身份；仍在workers.lock中判冲突与入队。worker保留已解析WriteFace，不再按Game/partition cwd二次解释声明；`writeScopeBase`使coding/research的旧载体也保持控制基准。
- 运行时写面：本任务目录与本key evidence保留记账例外；其他key、索引、pm-state、workers/_workers*及各配置根.git保持硬拒绝，deny锚点同样realpath归一。`allow_foreign_write`只保留无声明时的外部scope逃生，不覆盖已声明文件面或write_scope收窄。
- 验证：TS259/Python249定向回归通过，独立TS169/Python162为其中子集，不重复计数；覆盖真实tool_call、dual/partition分离根、两根已有同名文件、六文件面、真实Windows junction和跨语言一致性。tsgo、本次文件Biome及其他检查分项通过；完整根check仍被5个既有嵌套Biome root阻断，额外target配置旧夹具失败在HEAD隔离复现，未报告全仓green。证据：`mw-dual-write-face-fix/evidence/quality-gate-report-20261110.md`与`evidence/review/independent-review.md`。
- 部署事实：用户授权`mw build --install --allow-dirty`，global/repo bundle SHA256同为`FA0F7C5C008561EFC7A9DC665188BB67DCC786F3CD2D598BFA8F64FCA6377833`，pi dist已重建；用户确认重进pi，UEPerformanceFlow最后核对服务PID70724/fresh（交付时证据，不是当前进程探测）。新dist只读判定原T-19六文件通过、第七文件拒绝；未派发业务任务或写UE源码。

### 1.10 失败重试历史与压缩触发（2026-11-11，mw-context-retry-history）

- 根因：pi不执行stopReason=error/aborted响应中的toolCall；自动retry从活动内存移除失败响应，但保留原始session条目。MW从历史重建时曾将这些调用误当作缺少result的执行批次，阻断后续native规划。UEPerformanceFlow实际故障为INPUT_BUDGET：374158 > 373760；配置512000、触发299008，并非窗口配置失效。
- 修复：`shared/context-checkpoint.ts::completeContextGroups`仅为非error/aborted的assistant建立待匹配调用。失败条目原样保留，不执行或伪造工具结果；成功、toolUse及length仍严格配对，孤立、重复、错名结果继续拒绝。不改pi核心、预算/触发、共享配置或UE业务文件。
- 验证：新增真实AgentSession/faux自动retry→native compact→同prompt续行回归9项，原生生命周期/核心22项，非作者独立验收通过。失败edit执行0次、成功read1次、原错误entry身份/字节保留、当前用户prompt仅1次。实际UE固定leaf只读重建200消息/55组，历史单独估算367347已超过299008，新规划及安装后分组通过；未还原未存盘的system/tools为完整请求，也未发送真实付费摘要。
- 检查：保护副本完整`npm run check`退出0，Biome1260文件无修改，源文件零漂移。首轮新增测试非法unknown状态被类型检查检出并删除，旧32项日志不是最终有效覆盖，最终去重31项。证据：`mw-context-retry-history/evidence/W2-review.md`及`quality-gate-report-20261111.md`。
- 安装与加载：构建全局MW及pi dist成功，版本仍0.83.0。global/repo bundle字节一致，SHA256=`0bf803b6c3f7412ddc7b1b423a58d529e18dafc263c49386966d922f7b8bff78`；560份sourcemap与源码匹配。实际全局CLI新进程PID50952加载唯一MW全局扩展，requestCompaction=function、扩展错误0；编译helper回归通过。证据：该key的`evidence/build-install.log`、`installed-load.log`、`installed-cli.log`、`actual-history-installed.log`及`sourcemap.json`。既有窗口未强制重启，用户需退出恢复原会话；不声称UE任务已实际续行完成。

### 1.11 显式工作区配置派发门禁（2026-11-13，mw-workspace-config-gate）

- 模式契约：TS `resolveDispatchWorkspaceConfig`与Python `workspace_dispatch.load_dispatch_target_config`复用原resolver，拒绝`source=default`。dual/partition首次漏配、配置删除、空文件/空映射及无关字段配置不能回落single后入队；原有非法YAML/不完整字段继续拒绝。single须明确`active: single`或`mode: single`；有效dual/partition文件及完整环境激活仍可派发，普通查询保留`single/default`。不读散文猜模式、不新增第二份模式marker。
- 事务与快照：TS `pm/task-dispatcher.ts`在workers.lock内先验配置，再用同一快照判写面与注入profile；task与queue控制根不同则分别解析，vision能力检查await后重新解析并比较两份配置。Python `autopilot/dispatch.py`在任务生成前检查，并在取得workers.lock后复验快照；等待期间配置丢失或改变即拒绝。`workspaceWriteFaceOptions`可接受已解析配置，worker普通解析默认语义保留。
- 诊断与操作：缺配错误含`target-config-required`、控制根、target.yml路径、mode/source及三模式修复指导；配置等待中改变使用`target-config-changed`。Python保留`reason=target-config-unusable`分类，新增`DispatchResult.detail`供无timeline调用取得定位信息。`mw init`、target/partition clear/off提示显式配置要求，不自动写`active: single`掩盖漏配；README与Codex PM手册同步。
- 验证：新增TS31/Python31门禁回归均经非作者独立复验；覆盖真实低层派发入口的首次缺配/删除/空配置、显式三模式与env正例、异步/锁等待期间删改配置、查询默认保留及既有任务/队列字节不变。Python13文件225通过；指导75及既有分离根TS13/Python2由PM复验通过，junction沙箱限制经受控升权复跑消除。相关计数有重叠，不作去重总数。证据：`mw-workspace-config-gate/evidence/quality-gate-report-final.md`、`evidence/review/independent-review.md`与`evidence/runs/pm-additional-verification.md`。
- 检查与基线：隔离源码完整`npm run check`退出0，Biome1282文件无修改；原工作区仍被`.mw/wci-check/pristine`与`tree`的两份嵌套Biome配置阻断。扩围TS回归剩4项历史夹具/注册表/锚点问题已核对HEAD；未修改的旧Python决策套件10项注册表失败用HEAD派发实现复现。可选跨盘夹具未配置保持skip。未改其它key产物，不声称全仓测试全绿。
- 部署与保证范围：本key未构建、安装、重启或提交；上一版部署记录不能证明本门禁已生效。TS/Python门禁拒绝时不注入profile或写队列，Python不创建新worker目录；PM前端可在调用低层门禁前准备任务书，因此不承诺整条前端流程零文件创建。同步文件系统TOCTOU与成功入队后的配置变化不在原子隔离保证内。

### 1.12 DP材料校验与本地诊断（2026-11-15，mw-qg-material-diagnostics）

- 契约权威：继续复用Python `decision_points.py`导出的`DECIDE_REGISTRY`字段类型、枚举和字节/条数上限，不维护第二份限额表。UEPerformanceFlow原始`basis_issue`已提供且为530个UTF-8字节，超过既有512字节上限；Python纯校验返回`530 B > 512 B`。该次拒绝发生在TS工具本地，未调用DP服务，不是服务审查后的质量裁决。
- 诊断链路：`validateDecisionMaterial`返回具体`MaterialIssue`，`prepareDecisionEnvelope`保留为`material_issues`，经同步triage、`runAskDecision`、注册工具同事项重查及反馈传递给PM。字段缺失使用`code=missing`；已提供的超长、空白或类型错误分别报告具体规则，超长包含`actual`和`limit`，不再列为缺失材料。`missing_fields`仍承载缺失材料字段及既有preparation/metadata问题。
- 内容边界：诊断只包含安全字段路径、规则和数值，不回显材料值或任意未知字段名；既有claim与material_refs诊断继续有效。校验上限、角色/认领门禁、QG枚举及失败阻塞行为不变，不自动重试或解锁返修。
- QG字段语义：实现缺陷写入`review_findings`，供`fix`判断；`basis_issue`描述需求、设计或验收依据本身的实质问题。它是可选材料，选择`reopen`时必需，`pass`不可与未解决的依据问题并存；提供时仍须满足注册表的UTF-8字节限制。
- 验证：实现者先RED复现错误诊断，再通过新增21例及相关回归；PM独立复核268项相关测试通过，完整`npm run check`退出0。未修改的旧`triage-client-state`套件有28项退休协议断言失败，用改前3份源码副本重放得到完全相同失败集合，新增失败0，未归为Windows环境噪声。证据：`mw-qg-material-diagnostics/evidence/quality-gate-report-20261115.md`、`mw-qg-material-diagnostics/evidence/review/pm-independent-acceptance.md`及`mw-qg-material-diagnostics/evidence/pm-baseline-comparison.json`。
- 部署与外部流程：本key未构建、安装、提交或发布；运行中PM须加载更新后的扩展才会获得新诊断。未重发真实QG请求，未生成裁决或修改UEPerformanceFlow的blocked状态；reviewer的`REWORK_REQUIRED`与尚未成功产出的DP裁决继续分别记录。

### 1.13 Dual源码只读下的UBT产物窄路径权限（2026-11-20，mw-dual-build-artifacts）

- 策略：dual且`engine_writable=false`保持引擎源码只读，只允许相对配置UE仓库根的`Engine/Intermediate/Build/**`、`Engine/Saved/UnrealBuildTool/**`、`Engine/Saved/Logs/**`。提示标签为`Engine source writes:`，TS/Python逐字镜像；不新增target.yml字段或UBT入口识别器。
- 接口：TS `shared/engine-policy.ts::engineBuildArtifactRoots(engineRoot)`与Python `mw_common.engine_build_artifact_roots(engine_root)`从canonical Engine仓库根拼三个固定字面锚点，不将例外目录自身realpath成新授权根。通用解析器通过`WriteFaceParseOptions.readOnlyAllowedRoots` / `parse_write_face(..., read_only_allowed_roots=...)`接入，要求完整字面前缀包含，不能以glob有交集代替被包含；由workspace适配与Python派发传入，不在通用层硬编码UE特例。
- 贯通边界：TS/Python声明准入、冲突检测、PM守卫和Worker write/edit/bash/detached共用窄例外；角色、`write_face`、legacy `write_scope`及二者交集继续收窄。宽glob、例外根/子junction逃逸、源码复制、伪装UBT附带源码重定向均拒绝。标准UBT argv不因可执行文件位于Engine被误判，但命令名没有额外权限。
- 排除：Source/Build/Config/Binaries、InstalledBuild.txt及其它Intermediate/Saved均未开放，不授权UBT自身重建；编译项目Editor target不等于启动Editor。静态命令守卫不是OS沙箱，不保证观察脚本或子进程全部副作用，也不解决链接拓扑运行期TOCTOU。
- 验证：最终TS四文件69项、Python五文件97项通过；完整隔离源码快照`npm run check`原链rc0，14业务文件SHA匹配，快照格式化的5个卡外文件未回写共享树。独立审计权限边界PASS、交付NEED_FIX的两项finding由PM复现修正并验收，保留原报告，不声称二次独立PASS；后续QG pass与标准CLI finalize签收完成。证据：`mw-dual-build-artifacts/evidence/quality-gate-report-20261120-1212.md`、`evidence/review/artifacts-independent.md`、`findings-pm-disposition.md`、`verify-recovery-20261120-1213.md`及`sign-final.md`。
- 本地门禁维护：用户另行授权后，仅将当前`.agents/skills/agentic-task/scripts/advance_phase.py`同步到本项目`.claude/scripts/advance_phase.py`；备份旧件，安装位置46项门禁回归全通过、无skip。保留logical_id/finalize typed validator与契约硬检查，不修改签收或绕过门禁；原advance_phase成功DONE并释放认领。证据：`evidence/review/gate-sync-authorization-20261120.md`、`evidence/runs/gate-sync-result-1225.json`及`installed-gate-tests-1225.log`。这不是其它项目框架的安装更新。
- 部署与真实验收：本key未执行MW构建、安装、重启、UE/UBT/UHT/Editor或提交。三目录能力须构建安装新扩展、重启相关pi窗口及各受影响项目serve后才用于业务；旧Worker须按新写面重派。获授权部署后的真实编译、加载与插件功能验收归AssetsGate原业务key，离线handler测试不替代实际UE验收。

## 可复用资产清单

本节既有条目的部署状态保留各key交付时口径；历史统一构建安装见1.8/1.9，retry历史修复安装及新CLI加载见1.10。显式工作区门禁（1.11）、窗口compact模型、DP材料诊断（1.12）与UBT产物权限（1.13）均仅源码交付，不推断已有窗口或服务已加载。

MW 当前窗口 compact 模型（2026-11-14，mw-window-compact-model）：`shared/context-extension.ts` 以 ModelRegistry WeakMap 保存运行时选择，`/mw context compact-model [provider/model|clear]` 配置；`shared/provider-policies.ts` 仅对原生 compact signal 路由到目标 wrapper，独立解析认证、端点、并发和预算。手动、自动及 overflow 压缩均支持，普通请求与 tree summary 保持原模型；不写 key、项目或全局配置，不传给 worker。`shared/context-summary-diagnostics.ts` 安全分类 HTTP 400 为 parameter、model、context、request_format 或 generic bad_request，不输出上游原文。6 文件 91 个本地回归与完整 `npm run check` 通过，仅实现者自验和自查，无另一执行者独立复核；未构建安装或调用真实模型。证据：`mw-window-compact-model/evidence/quality-gate-report-20261114.md`；用法：`packages/multi-workers/docs/window-compact-model.md`。

DeepSeek serve启动策略（mw-deepseek-serve-start）：providers.deepseek 默认 proxy_autostart=false，官方key不触发私有legacy代理；显式true或--deepseek-port仍启用并传正确端口，代理死亡继续fatal。doctor端口metadata/格式同步标记disabled native route。113 Python回归通过；2026-11-08已恢复本项目serve，doctor healthy。全局pi bundle仍需用户后续升级。

DeepSeek 全局默认（mw-deepseek-global-config）：configureDeepSeek 先读控制项目 .mw/deepseek.json，缺失才读 os.homedir()/.mw/deepseek.json；整份覆盖，配置损坏/权限错误明确带路径报错。本机全局文件已创建且无 key。跨项目/双根与原生流、并发共 15 TS 测试通过，仍需安装新 bundle。

DeepSeek 项目配置（mw-deepseek-provider）：`shared/deepseek-provider.ts` 读取控制项目 `.mw/deepseek.json`，在 PM/worker 分支与并发包装前通过 Extension API 补 deepseek-flash 与 pro 元数据，保留原生认证/工具流；双根按 PI_WORKER_TASK 寻址。`providers.json` / mw_common fallback 为 DeepSeek 增加 env→pi deepseek.key 链。样例 `packages/multi-workers/config/deepseek.json`，手册 docs/deepseek.md。Python 159 / TS 13 通过，真实 key/推理及部署待完成；费用仍为内置估算。

并发观察与本地模型目录（mw-concurrency-monitor-codex-models）：`shared/concurrency-view.ts` 为 monitor、list_tasks、concurrency show 共用只读快照，显示精确/汇总上限及 active/waiting；acquire writer 从 PI_WORKER_TASK 记录控制项目和完整 taskPath，避免跨项目同名误归属。PM 经 list_tasks 看见 LLM queued，UI 不自动唤醒模型。`shared/codex-models.ts` 白名单读取 CODEX_HOME/models_cache.json 可见元数据、过滤隐藏模型、内置回退；`/mw proxy models` 显式刷新并诊断来源，dispatch-models 优先本地校验。7 文件 61 测试 PASS，本机缓存 GPT-6 五个 ID 已读取；未做付费推理或构建安装。

本机请求限流：`shared/model-concurrency.ts` 在同 OS 用户 `~/.mw/concurrency/state.json` 中通过短 O_EXCL 事务协调provider/model与provider/*；`model-concurrency-extension.ts`将limiter交给统一`provider-policies.ts`，与上下文策略共同包装stream/streamSimple，避免嵌套槽（mw-context-limit）。PM/worker共用，支持/mw concurrency set|show|clear；Codex原生/本地统一计数，120秒排队，死亡PID保守回收。独立CLI/Python专用API不覆盖，首次启用不追溯旧请求。原限流交付30测试，本次相关155测试通过，bundle已安装、窗口待重启；详见两key的achieved及质检报告。

| 能力/方法/数据 | 位置 | 来源key | 怎么用 |
|------|------|------|------|
| 凭证链 + 路由表机制 | providers.json / mw_common | 存量快照 | 加新 provider 零代码：credentials 多源链 + providers 条目（直连则无 port） |
| 直连 provider 接入五步式 | achieved(mw-provider-routing) 沉淀 | mw-provider-routing | providers.json → prefix 双侧 map → `_build_env` 照 timi 模式分支 → `_build_command` 直连元组 → e2e_real 冒烟；第 6 个分支时触发 pi_providers 泛化 key |
| prefix 双侧 parity 锁 | test_dispatch_models.py `_TS_MIRROR` + agent-team-loop.test.ts | 存量快照 | 命名空间变更双侧强制同步，改一侧必红另一侧 |
| `_stripped_env` 凭证隔离 | launcher.py | 存量快照 | 已覆盖任意声明的凭证链，新路由自动隔离 |
| 直连分支模板 | launcher.py timi/zai 分支 | 存量快照 | resolve_credential → 注入 api_key_env + PI_WORKER_TASK，缺凭证 RuntimeError（含 describe_missing） |
| hermetic serve 测试模式 | test_serve_doctor.py TestServeSupervision | 存量快照 | fake Popen + TEST_* 凭证，不依赖真机 env/auth.json |
| e2e_real 标记模式 | test_e2e_real.py | 存量快照 | 默认 deselect，显式 `-m e2e_real` 真实派发冒烟；thinking 模型预算 ≥1024 |
| watchdog / 树杀 / 孤儿 reconcile | mw_common / worker-mode.ts | 存量快照 | 超时三段式 + 子树清理 + 队列孤儿收敛 |
| partition profile v2 + golden parity | mw_common / fixtures | 存量快照 | 注入块 golden 逐字节基线，dual/single 语义回归锁 |
| advance_phase / audit_phase 门禁脚本 | .agents/skills/agentic-task/scripts | 存量快照 | phase 门禁 + evidence 校验，pm-state 接口行脚本专管 |
| 本地 CLI 推理服务 | packages/multi-workers/codex_local.py | mw-codex-local-relay | `CodexBackend` / `RelayServer`：独立请求、结构化输出、鉴权/容量限制与进程取消 |
| pi 本地 provider adapter | packages/coding-agent/src/extensions/agent-team-loop/shared/codex-local.ts | mw-codex-local-relay | `registerLocalCodex` / `streamLocalCodex`：通过 Extension API 注册，转换 NDJSON 为文本和 toolUse 事件 |
| HTTP + CLI 替身集成测试 | packages/multi-workers/test_codex_local.py | mw-codex-local-relay | 真实 loopback/子进程验证历史隔离、工具往返、错误拒绝及超时取消；不调用付费 API |
| provider 激活与流测试 | packages/coding-agent/test/extensions/agent-team-loop-codex-local.test.ts | mw-codex-local-relay | 验证 PM/worker 入口、ModelRuntime 路由、UTF-8 分片、回调与错误终态 |
| 本地登录转发操作手册 | packages/multi-workers/docs/codex-local.md | mw-codex-proxy-management | /mw proxy 启停检查、PM/worker 角色模型、monitor、手动环境模式和撤销配置 |
| 代理生命周期与项目配置 | packages/multi-workers/codex_proxy.py | mw-codex-proxy-management | start 锁与原子配置、鉴权复用、drain 停止、轻量/深度检查 |
| 代理命令和监控缓存 | packages/coding-agent/src/extensions/agent-team-loop/shared/codex-proxy.ts | mw-codex-proxy-management | PM/worker 控制目录发现，/mw proxy 接线、monitor 状态及请求心跳/期限 |
| 本机 provider/model 并发限制 | packages/coding-agent/src/extensions/agent-team-loop/shared/model-concurrency.ts | mw-model-concurrency | 跨项目文件事务、聚合与精确限制、可取消排队、活跃占用回收；命令与 provider 包装见 model-concurrency-extension.ts |
| 并发快照与 worker 等待归属 | packages/coding-agent/src/extensions/agent-team-loop/shared/concurrency-view.ts | mw-concurrency-monitor-codex-models | readConcurrencySnapshot / taskQueueStatus / renderConcurrencyLines，只读且错误不伪装成零计数 |
| Codex CLI 缓存目录 | packages/coding-agent/src/extensions/agent-team-loop/shared/codex-models.ts | mw-concurrency-monitor-codex-models | readLocalCodexModels，CODEX_HOME 路径、可见元数据白名单、诊断回退；/mw proxy models 零推理刷新 |
| 上下文配置解析与原子更新 | packages/coding-agent/src/extensions/agent-team-loop/shared/context-policy.ts | mw-context-limit | resolveContextPolicy / updateContextPolicy；全局/控制项目/精确类型逐字段覆盖、来源与可移除默认 |
| 请求预算、输入估算及校准 | packages/coding-agent/src/extensions/agent-team-loop/shared/context-budget.ts | mw-context-limit | computeContextBudget / estimateContext / ContextCalibration；模型窗口与配置分开，输出/安全/图片/包装均计入 |
| 原生压缩规划与进展复核 | shared/context-controller.ts / shared/context-extension.ts（agent-team-loop） | mw-native-compaction | ContextController规划、完整工具批次检查、raw估算进展及当前预算复核；原生持久化恢复，不生成MW JSON/checkpoint |
| 当前窗口compact模型与安全400分类 | shared/context-extension.ts / shared/provider-policies.ts / shared/context-summary-diagnostics.ts（agent-team-loop） | mw-window-compact-model | compact-model窗口内存选择与清除；仅compact路由，目标认证和预算独立，原生提交保留；未知400使用bad_request，不推断根因；仅源码交付 |
| 失败历史与真实工具批次区分 | packages/coding-agent/src/extensions/agent-team-loop/shared/context-checkpoint.ts | mw-context-retry-history | completeContextGroups保留error/aborted条目但不等待其未执行调用；成功/length、重复与孤立结果继续严格校验 |
| retry后原生压缩续行回归 | packages/coding-agent/test/extensions/agent-team-loop-context-retry-history.test.ts | mw-context-retry-history | 真实AgentSession/faux证明错误工具0次、成功工具1次、原历史保留、原prompt等待压缩后完成；离线验证无需付费API |
| 原生压缩安全边界接口 | packages/coding-agent/src/core/agent-session.ts / core/extensions/types.ts | mw-native-compaction | requestCompaction / CompactionRequestOptions，首请求与工具batch后合并消费、异步回调和取消、同run刷新；无需分离send续行 |
| phase子续行生命周期 | packages/coding-agent/src/core/agent-session.ts | mw-native-compaction | settlement frame动态join全部已启动children，等待兄弟终态后传播首错，print原调用覆盖整个任务 |
| 原生压缩生产链回归 | packages/coding-agent/test/extensions/agent-team-loop-native-compaction-lifecycle.test.ts / test/suite/agent-session-request-compaction.test.ts | mw-native-compaction | 真实print/RPC/worker两周期、多工具副作用各1、阶段/失败/取消与父调用等待；离线faux无需付费API |
| 统一provider策略及native终态桥 | shared/provider-policies.ts / shared/context-extension.ts（agent-team-loop） | mw-context-limit | installProviderPolicies / registerContextPolicy / consumeContextPolicyFailure / consumeNativeContextAbort；取槽后重验、signal隔离与worker结案 |
| 摘要usage跨语言计量 | packages/multi-workers/usage.py / test_context_usage.py | mw-context-limit | scan_pi_session读取真实custom事件；attempt去重、稳定时间窗、started事实、unknown与native用量 |
| 上下文生产路径测试与手册 | packages/coding-agent/test/extensions/agent-team-loop-context-*.test.ts / packages/multi-workers/docs/context.md | mw-context-limit | 真实Agent/native核心/worker终态/假HTTP与TS→Python夹具；/mw context操作及适用边界 |
| 分离工作区写面配置与文件身份 | shared/workspace-write-face.ts / shared/write-face.ts（agent-team-loop）；autopilot/write_face.py / dispatch.py（multi-workers） | mw-dual-write-face-fix | 复用配置根和真实路径归一；控制相对声明编译为固定文件身份，字面根前缀与既有glob交集用于派发冲突 |
| worker控制端产物与声明面守卫 | packages/coding-agent/src/extensions/agent-team-loop/worker/worker-mode.ts | mw-dual-write-face-fix | 保留WriteFace及writeScopeBase，工具目标按cwd解释；自身报告/evidence例外、realpath硬拒绝、escape不突破声明 |
| dual/partition真实写面回归 | packages/coding-agent/test/extensions/agent-team-loop-write-face-workspaces.test.ts；packages/multi-workers/test/test_write_face_workspaces.py / rooted_face_probe.py | mw-dual-write-face-fix | 隔离目录中验证双语言派发、真实handler、同名异根、六文件面与junction；不调用模型或网络 |
| 显式工作区派发解析 | shared/target-config.ts::resolveDispatchWorkspaceConfig（agent-team-loop）；packages/multi-workers/workspace_dispatch.py | mw-workspace-config-gate | 查询默认与执行授权分开；派发拒绝source=default，复用原resolver及错误类型，无第二份模式marker |
| 配置快照复验与拒绝诊断 | pm/task-dispatcher.ts；autopilot/dispatch.py（multi-workers） | mw-workspace-config-gate | 写面与profile共用配置快照，异步/锁等待后复验；target-config-required/changed定位错误，Python拒绝detail可独立读取 |
| 缺配与异步变更回归矩阵 | packages/coding-agent/test/extensions/workspace-dispatch-config-gate.test.ts；packages/multi-workers/test_workspace_dispatch.py | mw-workspace-config-gate | 两语言各31例真实低层派发正反例；队列/任务字节快照、三模式与env、vision/锁等待删改配置，无模型请求 |
| DP材料约束诊断与透传 | shared/decide-policy.ts；pm/triage-client.ts；pm/decision-tool.ts（agent-team-loop） | mw-qg-material-diagnostics | 复用生成注册表校验；material_issues保留field/code/rule及actual/limit，区分缺失与已提供但非法，注册工具重查与反馈保留诊断，不回显材料内容 |
| 原始输入与字节边界回归 | packages/coding-agent/test/suite/material-validation-diagnostics.test.ts | mw-qg-material-diagnostics | suite harness与faux覆盖530字节原文、512字节ASCII/UTF-8边界、零child拒绝、QG分支和注册工具重查；无需生产请求 |
| UBT产物窄路径与双语策略 | shared/engine-policy.ts（agent-team-loop）；packages/multi-workers/mw_common.py | mw-dual-build-artifacts | engineBuildArtifactRoots / engine_build_artifact_roots从真实UE仓库根拼三个字面锚点；源码权限false不变，命令名不授予特权，提示双语侧一致 |
| 只读根受控例外解析与守卫 | shared/write-face.ts / workspace-write-face.ts / workspace-engine-guard.ts / worker/worker-mode.ts；autopilot/write_face.py / dispatch.py | mw-dual-build-artifacts | readOnlyAllowedRoots / read_only_allowed_roots要求完整字面前缀包含，拒绝宽glob与junction逃逸；继续角色和任务交集及并发冲突检查 |
| Dual产物真实handler与跨语言回归 | test/extensions/agent-team-loop-engine-policy.test.ts（coding-agent）；test/test_dual_engine_policy.py / test/engine_policy_probe.py（multi-workers） | mw-dual-build-artifacts | 三目录派发和runtime正例、标准UBT argv与源码重定向反例、legacy scope和junction边界；临时目录离线运行，不启动UE |

## 3. 已知边界 / 后续指针

- mw-dual-build-artifacts的窄路径能力与证据见1.13，仅源码交付；build/install应核对共享脏树会一并纳入的其它改动，更新后重启相关pi与每项目serve，再由AssetsGate原key完成真实UE编译和加载。三目录例外不授权UBT自身重建或任意引擎二进制写入；本项目门禁同步不能当作外部项目已更新。

- mw-qg-material-diagnostics的诊断源码、QG字段语义与验收见1.12；尚未安装到运行中PM。诊断修复不等于已取得QG裁决，也不解除外部项目返修门禁；旧协议28项测试失败已证明与修改前一致，仍由原协议迁移维护。

- mw-workspace-config-gate源码门禁与验证见1.11；该key未部署，后续须构建安装扩展并让相关窗口/服务加载新代码。default查询不代表可派发，也不能以显式single覆盖实际dual/partition约定来消除门禁。原工作区嵌套Biome配置及历史断言/语料问题由原任务维护。

- mw-context-retry-history已修复历史分组抑制native触发的具体故障，硬预算仍有效，不保证任意未来远程摘要成功。该key的完整check与安装核验见1.10，本次工作区门禁检查见1.11；以下旧key的check阻断/未部署描述仅代表各自交付时事实。用户尚未提供本次重启后的真实业务续行证据。

- 原生压缩（mw-native-compaction）核心与扩展已同步构建安装并在新全局CLI核验；已有窗口须退出重启，不能用/reload替代核心更新。成功原生用量单计，失败/重试attempt的完整stats账本需独立需求；真实远程tokenizer/摘要质量和费用未实测。用户本次核心例外不更改项目goal的长期约束。

- pi_providers 数据驱动泛化（消灭 launcher 硬编码直连分支）：README Backlog，独立 key，届时带 timi 专属回归矩阵。
- proxy 内化（timi-proxy-cli 进 mw 包）：README Backlog。
- `mw serve` 重启生效语义：Py 侧改动需重启常驻进程；JS bundle 对新 spawn worker 即时生效。
- `docs/zai_guider.md` 脱敏（untracked，含明文 key）：后续清理。
- 坑点台账见 `_pitfalls.md`（P-001 PowerShell UTF-8 管道损坏、P-002 会话内改共享配置）。
- 本地Codex管理源码的既有验证保留；最新bundle/pi dist已统一安装，用户确认重进pi，UEPerformanceFlow服务fresh，见1.9；未据此复验本地代理业务或其他项目服务。仍可用`/mw proxy start`项目配置方式；操作入口见`packages/multi-workers/docs/codex-local.md`。
- 此前本地转发key的根`npm run check`曾被既有`.agenticdoc/mw-dp-consolidation/implementation-worktree/biome.json`嵌套root配置阻断；此历史结论保留，不视为本次上下文交付的检查结果。
- mw-context-limit仅覆盖加载当前MW扩展的pi PM/worker（含本地Codex provider）；原生codex_cli/claude_cli不覆盖。本地CLI不受调用方maxTokens硬控制，属于外层估算预算；不解决raw历史内存增长，也不声称已测得真实费用下降。
- mw-context-limit已于2026-11-09 16:17经用户授权构建安装；全局bundle与仓内产物哈希一致，550份dist sourcemap匹配，pi --version=0.83.0。现有窗口由用户重启加载新版本；证据见本keyevidence/build-install/。完整根check既有3warning/2info仍未修复，任务范围QG通过不代表全仓green。
- 写面边界（mw-dual-write-face-fix）：bash仍沿用静态可判定目标守卫与allow-unknown/未识别命令策略，不是OS进程沙箱；运行中改变链接拓扑的TOCTOU不在保证内。UEPerformanceFlow的T-19交由原PM重派，六文件只读判定通过不等于业务任务已完成。
