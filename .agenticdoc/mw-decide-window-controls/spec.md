# Spec: mw-decide-window-controls

> 创建 2026-11-11；用户已确认新增五类命令与独立 key。技术调研不改变已确认范围。

## §0 Goal Alignment
来源 `.agenticdoc/goal.md`（legacy established）。对齐 pi Extension 上的 PM/worker 协作：用户可直接控制决策服务，不必手改文件或退出窗口。
- GC-1 不修改 pi 核心；使用 Extension API 与现有 Python CLI。
- GC-2 文件驱动权限、原子写入及审计仍由既有实现负责。
- GC-3 不放开 Agent 工具对授权表的写保护，不引入中央调度器。
- 冲突：无。旧分析 key 保持 VERIFY，不混入本次实现。
- 预期收益：五类命令在窗口可调用，错误与拒绝可观察，离线自动化验证无真实服务费用。

## §1 功能范围
用户直接在 pi 输入框调用：
- `/mw decide on` / `/mw decide off`：只改 decision 传输总开关。
- `/mw decide probe`：使用现有最小请求诊断模型，不改配置/授权/签收。
- `/mw decide dp on <id>` / `/mw decide dp off <id>`：改变指定点授权，保留既有 P0 明确确认要求。
保留既有 show/sign、dp list/show/export、monitor 行为，不透传任意 CLI，不新增自动启用或自动签收。未知 id、非法参数、无 UI/不可信入口、CLI/模型失败均诚实报告，不默认为成功。

## §2 约束
TypeScript + Python CLI；无新依赖；无业务模型调用测试；无提交/重启/构建授权。需 `npm run check`、修改的定向测试；产品 tracked dist 如已有要求由既有同步流程处理，不擅自运行 build。探测的 HTTP200 只代表诊断成功，不代表 QG verdict。

## §3 验收标准
> AC Locked at 2026-11-11T19:59:08+08:00；用户“加”确认命令范围。

| AC 编号 | 描述 |
| --- | --- |
| AC-001 | 在用户输入 on/off 时，窗口只调用现有传输 set enabled=true/false，参数、项目 cwd 与成功/失败输出均有确定测试。 |
| AC-002 | 在用户输入 probe 时，窗口调用既有 probe 并显示真实诊断结果，测试证明无配置、授权或签收写入。 |
| AC-003 | 在用户输入 dp on/off 与一个有效 id 时，窗口仅修改指定点；P0 开启缺确认被拒绝，有明确确认才允许；取消/无 UI 不执行写入。 |
| AC-004 | 在未知命令、额外参数、缺 id、恶意参数和 CLI 错误下，窗口拒绝或显示真实错误，非法输入零 spawn；不透传任意 shell。 |
| AC-005 | 在既有 show/sign、dp list/show/export、monitor 和 Agent 工具场景下，旧功能测试继续通过，Agent 授权写保护仍拒绝，且新命令帮助可发现。 |

## §4 风险
窗口的人类命令源与 Agent 可触发消息必须区分；不能为了支持窗口而绕过 human/operator 通道。P0 flag、UI确认和 CLI原子/审计行为须先调研。当前仅实现命令支持，不自动开启当前 dp-QG 或跑签收。

## §5 记忆前馈
### 可复用资产
既有 parseDecideArgs、handleDecideCommand、mw-runner 和 Python decide set/probe/dp on/off；现有命令/guard测试及 Extension 注册入口。
### 需规避坑点
旧分析 key 的 material_refs 参数错误不要复制；授权写保护与传输开关分属两文件；stdout成功/exit0不等服务可用；P0不可省二次确认；不把服务探测当业务验收。

## §6 并行性与证据
RQ-1 窗口入口、解析、API与定向测试；RQ-2 CLI授权/P0/guard边界。两路只读产品，各写唯一 spec 证据；PM串行写 spec/design。设计阶段复用同批证据，不重复等价调研；编码按文件划分，不让两个 worker 同写。新 key deps=mw-workflow-token-efficiency。
