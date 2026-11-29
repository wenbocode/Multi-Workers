# Design: mw-window-claim-isolation

## §0 设计前提锚定
- spec_path: `.agenticdoc/mw-window-claim-isolation/spec.md`
- spec_locked_at: 2026-11-12T11:39:00+08:00
- ac_count: 8
- ac_ids: AC-001, AC-002, AC-003, AC-004, AC-005, AC-006, AC-007, AC-008
- 继承 goal.md 的文件协调、共享 O_EXCL 锁和 Extension 边界；不增持久化身份字段、不绕 QG、不放宽 ask_decision。

## §1 决策与共同契约

### D-001 窗口局部认领
TS 默认仅降级 `status === active && claimId === self && normalizedKey !== target` 的旧行。Python 采用同一谓词。空、旧格式或其他窗口 ClaimId 不推断为自己。保留 key 名闸、活窗口冲突拒绝、用户确认 force、共享 index.lock、原子替换和写后校验。拒绝全局降级。
出处：`evidence/research/spec-ts-claims-20261112.md`、`spec-python-claims-20261112.md`。

### D-002 完整清单的唯一表示
`_index.md` 统一由程序生成，UTF-8/LF，精确形式：
```text
# AgenticTask Index

active_keys: ["key-a", "key-b"]
```
- active_keys 值是标准 JSON 字符串数组；空集合 `[]`，单值也数组。无需 schema/version/timestamp/source 等额外字段或哨兵。
- 顺序采用 `_index.parallel` 行顺序，按现有 normalizeKey/normalize_key 去重，保留第一次 active 行的原始 key 拼写。
- 写入前验证 active key 名合法；非法权威数据应失败并明确报错，不能输出越界 key。
- 不保留 `active:` 标量或旧标量兼容返回；所有实际读者改读数组，非法/重复/坏 JSON fail-closed，不当作身份授权。
- TS 导出 `readIndexMdActiveKeys(root): string[]`；可以保留旧单值函数仅用于无歧义单元素适配已有 API，但生产 owner 不使用单值猜测，不把旧 scalar 继续视作权威。优先迁移旧函数调用和测试，避免新增冗余 API。
- 否决 RQ-3 的长 JSON metadata+sentinel：增加无必要元数据，三写者实现复杂且无额外身份安全收益。也否决 repeated active 行和 active:[...]，旧正则会误取第一个或 `[a,`。
出处：`evidence/research/spec-active-projection-20261112.md` 的表示方案与调用者清单。

### D-003 权威与 owner 选择
- `_index.parallel` 是身份/active 唯一权威。watch 只有其权威行 `active && claimId === currentWindow` 才是有效归属（scratch 例外保持）。
- 无有效 watch 时先选当前窗口自己持有的 active；仅一条则使用，多条歧义要求显式选择/退 scratch，不以最近更新时间猜测。
- 不因全项目最新 active 是他人就漏掉自己的 active。没有自己 active 时，保留既有合理的未持活 claim fallback 的明确边界，但不得从 idle/不存在权威行、旧 scalar 或仅 markdown 数组授予 owner；foreign-live 保持拒绝/警告。
- `activeEntry` 若仍保留全局只读展示接口需文档明确，不用于权限归属；可增加 optional self filter 或 activeEntries(self?)，确保主调用者显式按 self。
- `inspectPmClaim/claimedPmKey` 与 decision-tool 不改；独立回归证明多 active 下自己通过，他人/idle/伪造 identity/重复 key 拒绝。

### D-004 Python caller 身份，不扩大权限
- Python 默认 `now_claim_id()` 保留脚本自身身份，用于独立 CLI/嵌入，不冒充长命 pi 窗口。
- 新增可选 `claim --claim-id <existing-host:pid>` 仅作为现有 ClaimId 的桥接输入，不增加索引列/pm-state 字段。必须验证本机 host、正整数 PID、存活，且 PID 为当前进程或其直接 OS 父进程；拒绝任意输入字符串、他窗 PID、跨主机、远祖、不存活 PID，拒绝前零写。
- cmd_claim 同步提供 keyword-only claim_id 可选值，使用同一验证；无参数时默认 now_claim_id。直接父 bridge 验证与现有决策层 `_decide_pm_binding` 边界一致，不改该门禁。
- pi 内所有用户窗口认领仍使用 switch_key/TS 的真实 windowClaimId；从 shell 多层调用的 Python 不自动发现/猜测祖先窗口，不能让不同 pi 窗口因共用终端祖先被认作一个窗口。工作流明确该边界。
- 默认独立短命 CLI claim 退出后可按既有 stale 规则回收；本 key 不把该独立命令的退出谎称活窗口持有。

### D-005 锁内冲突与写入顺序
- Python 目标冲突检查必须放共享 index.lock 内，每次重读后验证；自身 exact claim 允许重复认领，foreign active live 拒绝（force 仍显式）。拒绝不写目标 pm-state、索引或投影。
- pm-state 接口漂移保护保留：锁内先只读预检/准备目标新文本，再进行写入；不可把镜像写放在锁外冲突检查前。实现可以在锁内 conflict 通过后写 pm-state 再索引，保证既有 template-drift 测试零索引写；不得声称跨文件事务原子。
- 各 writer 同一次 index.lock 内，由写入的 rows 生成投影并原子替换 `_index.md`，成功才报告完成。使用各自唯一 tmp，遇权限/序列化/replace 错误必须可见；下次成功 mutation 或显式 sync 可重建投影。
- 无跨文件原子保证：若索引已写、投影失败则错误应说明权威已变化，不伪报完整成功。无需为投影失败回滚已完成权威 claim（防止更大并发/镜像分叉）。
- 三 writer：TS IndexStore.writeRows、Python _write_index_atomic、conductor index_parallel._mutate；后者必须保持无关行逐字节不变，新增投影不得整表改写权威文件。

### D-006 入口与镜像
- TS switch/new/doc auto-claim/restore 经 IndexStore 共用规则；upsert 也同步清单。restore 既有 quiet flags 保留。
- Python claim/release/set-phase/set-meta 均在共用写点同步。conductor status/claim writer 同步。mw init 仅创建缺失文件，已有 parallel 时不得写空清单抹 active，应从现有表投影并持锁。
- `/pm-key switch` 移除从全项目 active 任取旧 key 及额外 release；程序认领已完成本调用者旧 key 降级。所有 requirements/pm-key 工作流移除手写单值指针。
- QG Evidence 路径必须用已绑定/明确选定当前 key，不以 grep active 标量或数组首项生成路径。保留所有 QG 实质检查，不删门禁。
- canonical 源 `packages/multi-workers/.tmp/agentic-task/scripts` 与 core/claude mirrors、安装 .claude；skill junction 是同物理源别名。历史 .tmp/dpc 和 .agenticdoc 冻结快照只读不改。
- 更新代码和可达工作流文本，不构建安装 JS bundle、不改全局配置、不重启、不提交。

## §2 并行实现写面
- T-01 TS：index-store.ts、ui-bridge.ts owner resolution 最小 hunk、相关 TS 测试；decision-tool/decide-policy 与他窗诊断测试不写。
- T-02 Python framework：canonical update_index.py 与测试，core/claude 脚本 mirrors、安装 .claude scripts；不改 workflow md。
- T-03 conductor/init：autopilot/index_parallel.py、mw.py init 小 hunk、新 projection helper 与专属 Python 测试；不改 T-02 脚本。
- T-04 workflows：skill/canonical 与 .claude 文档清单及文档静态回归；不改脚本或主 repo README 热文件。
- 四组无共享源码写面；格式契约以上由 PM 冻结，跨语言交错/独立验收在合并后串行。

## §3 Function Flow
```mermaid
graph TD
    A["claim input and real caller"] -->|valid key and identity| B["acquire shared index lock"]
    A -->|invalid| X["reject zero write"]
    B --> C{"foreign target held live"}
    C -->|yes without confirmed force| X
    C -->|no or confirmed force| D["prepare mirror and demote own other active"]
    D -->|valid| E["atomic authority write"]
    D -->|invalid template| X
    E --> F["atomic complete active projection under same lock"]
    F -->|success| G["verify and report"]
    F -->|failure| H["report partial write clearly"]
```

## §4 Coverage Matrix
| AC | 需求 | 正常 | 边界/异常 | 层级 |
|---|---|---|---|---|
| AC-001 | 两窗口共存 | A/B 均 active | 他人行逐字段不变 | L1/L2 |
| AC-002 | 同窗口单 active | 自己旧 key idle | 自己多个残留、foreign/legacy 不变 | L1/L2 |
| AC-003 | 活窗保护 | 自己 reclaim | foreign 拒绝、force 明示、零镜像污染 | L1/L2 |
| AC-004 | 同锁竞争 | TS/Py 不同 key | 同 key 一胜、锁等待后重验 | L2 |
| AC-005 | 决策身份 | 多 active 自己通过 | 他人/idle/伪造/重复拒绝、零 spawn | L1 |
| AC-006 | 完整清单 | 所有入口集合相等 | 空、partial write、init 现有表 | L1/L2 |
| AC-007 | 集合读取 | 单/多数组 | 旧 scalar/坏 JSON/非法名/重复/idle 拒绝 | L1 |
| AC-008 | 全入口 | mirrors hash / workflow 检查 | 历史只读 / 热文件无覆盖 | L0/L1 |

## §5 Verification Contract
VC-001: 两窗口依次 claim 不同 key 时 active 数量为 2，原他窗行字段不变。Layer: L1/L2. Source: AC-001. Output: [VERIFY] VC-001: coexist=true
VC-002: 自己切换时仅 self 其他 active 变 idle，foreign/legacy 行不变。Layer: L1. Source: AC-002. Output: [VERIFY] VC-002: demote_scope=self
VC-003: foreign live target 未 force 拒绝且索引/投影/pm-state 不写；同 self reclaim 成功。Layer: L1/L2. Source: AC-003. Output: [VERIFY] VC-003: conflict_zero_write=true
VC-004: 临时 root 两个真实 writer 在共享锁上交错，同 key 一胜，不同 key 均保留。Layer: L2. Source: AC-004. Output: [VERIFY] VC-004: locked_recheck=true
VC-005: ask/receipt 多 active 自己通过，foreign/idle/伪造/重复拒绝并零 spawn。Layer: L1. Source: AC-005. Output: [VERIFY] VC-005: identity_strict=true
VC-006: claim/upsert/restore/release/set-phase/set-meta/conductor/init 后投影集合精确等于 active，含空集合。Layer: L1/L2. Source: AC-006. Output: [VERIFY] VC-006: projection_exact=true
VC-007: TS/Python active_keys 序列化内容一致；读者返回集合并对坏/旧/重复 fail-closed，owner 仅权威 active 所有权有效。Layer: L1/L2. Source: AC-007. Output: [VERIFY] VC-007: collection_safe=true
VC-008: 可达 script mirrors 哈希一致，流程无全局 release 或手写 active 标量，QG 仍按绑定 key 检查。Layer: L0/L1. Source: AC-008. Output: [VERIFY] VC-008: entrances_aligned=true
VC-009: Python bridge 验证当前/直接父活进程允许，他人/远祖/跨主机/死 PID 拒绝零写。Layer: L1/L2. Source: AC-003, AC-008. Output: [VERIFY] VC-009: caller_bound=true

## §6 AC → VC 映射
| AC | VC |
|---|---|
| AC-001 | VC-001 |
| AC-002 | VC-002 |
| AC-003 | VC-003, VC-009 |
| AC-004 | VC-004 |
| AC-005 | VC-005 |
| AC-006 | VC-006 |
| AC-007 | VC-007 |
| AC-008 | VC-008, VC-009 |

## §7 验证与风险
测试使用临时项目、faux/offline runner，无真实模型/付费调用。修改测试必须实际运行。根 check 自带全仓写入，按 P-017 用保护副本运行完整 check 或经记录的定向检查，不覆盖其他窗口在途文件。独立验收复核实际 diff，不只信回执；正式 QG/签收按既有门禁，不以文档替代实现证据。源修复不代表当前旧 bundle 已生效，部署明确未执行。
