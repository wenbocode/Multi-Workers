# Spec: mw-worker-thinking-command

## §0 Goal Alignment
来源：`.agenticdoc/goal.md`。本需求让 PM 在既有 MW Extension 和 Python CLI 中按 worker 类型配置 thinking，减少人工 YAML 编辑及错误，服务多 Worker 并行协作。
- GC-1：复用文件配置和现有调度，不引入中心调度器。
- GC-2：不修改 pi 核心，仅扩展与 MW Python 接线。
- GC-3：不改凭证、模型、PM thinking 或既有 worker 进程。
- 冲突：无。
- 预期收益：通过同义终端及窗口指令完成配置、删除继承、查看来源；命令写出的配置由现有 launcher resolver 直接消费。

## §1 功能与范围
用户于 2026-11-10 确认上一轮提出的接口并授权新 key。前置 key `mw-worker-thinking` 已 DONE，本 key 增补命令入口，不重写其验收历史。
命令为 `mw thinking show`、`mw thinking set <default|role> <level>`、`mw thinking clear <default|role|all>`，窗口为相同参数的 `/mw thinking ...`；裸 `thinking` 默认 show。
worker role 仅 coding、review、research、vision、decide_prepare。level 为 off、minimal、low、medium、high、xhigh、max。配置根固定控制项目 `.mw/dispatch.yml`。role > default > pi native；clear all 移除整个 thinking block。
不增加全局层、模型能力映射、新 dispatch_worker 参数、PM 开关；不进行付费推理、commit、发布或构建安装，部署另行授权。已有重启请求作为操作项独立留证。

## §2 约束
输入校验必须明确报错且零改动。配置读写保留所有其他顶层字段，原子替换避免半写；坏 YAML、坏 thinking 结构、读写失败不允许静默覆盖。show 不创建或修改配置。缺配置与清除未配置项为无副作用幂等行为。窗口复用 Python 作为语义唯一来源，不拼 shell 命令。

## §3 验收标准
AC Locked at 2026-11-10，用户本轮确认接口，编号不重用。
- AC-001: 在缺配置、仅默认或含角色覆盖时，show 输出路径、默认配置及五类有效值和来源；缺配置显示原生默认且零文件写入。
- AC-002: 在合法 target 与 level 下，set 仅更新指定 thinking 字段，包含字符串 off；现有 resolver 返回新值与正确来源，其他配置数据精确相等。
- AC-003: 在存在或不存在对应字段时，clear default、role 或 all 只删除对应配置；role 删除恢复继承，all 恢复原生；不存在时零写入。
- AC-004: 在未知角色（含 main）、非法 level、错误参数、坏配置及文件系统错误下，命令非零返回且目标文件字节不变；不输出凭证或堆栈作为常规错误。
- AC-005: 在窗口执行有效 show/set/clear 时，实际注册的 /mw handler 以 argv 和控制根调用 Python 同义入口并显示成功或错误；非法参数不启动子进程；命令帮助列出 thinking。
- AC-006: 在所有写操作及新 worker 配置消费场景下，既有 models/fallback/rag 等字段与 PM 模型不变；定向 Python、TS 离线回归通过，文档说明继承、角色、级别、next-spawn 和部署边界。

## §4 风险与待决
共享 dirty worktree：基线备份后只改授权文件，同一文件单写者。根 npm check 含全仓 formatter 写操作，须在保护副本执行并记录非本 key 既有错误，不回填他人格式变更。全仓绿与定向验收分别报告。

## §5 记忆前馈
### 可复用资产
`_arch_snapshot.md` 的 mw.py CLI、mw-runner、ui-bridge 及文件协调机制；前置 key 的 worker_thinking.py resolver、launcher 与 154 项测试；现有 model 命令的 read-modify-write 保留方式。
### 需规避坑点
P-001/P-010：明确 UTF-8 及 LF；P-002：不碰全局凭证；P-003/B-001：先序列化再原子替换；P-005/P-023：用真实命令产物喂 resolver，不只手造夹具；P-017：副本根 check 不越面格式化；P-026/P-041：卡片 type 专属标题与一行一个授权路径；P-047：不手改 phase/claim；P-015：重启明确环境及 graceful stop。

## 调研计划与并行性
spec/design RQ-1：Python CLI 的保留式原子配置写入与测试边界。
spec/design RQ-2：/mw handler、帮助和真实注册入口的离线测试边界。
两项 research 只读代码，各写唯一 evidence/research 文件，互无共享写面；PM 串行写相位文档。plan/tasks 阶段同样按 Python、TS、docs 文件组隔离，统一验收串行汇总。
