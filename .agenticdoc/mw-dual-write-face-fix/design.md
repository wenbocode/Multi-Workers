# Design: mw-dual-write-face-fix

## §0 Spec snapshot
来源 spec.md AC-001..007，2026-11-10 锁定。方案证据：evidence/research/design-rooted-faces.md。

## Function Flow
1. 派发从控制根解析现有 target.yml，得到配置根集合。
2. single 保持现有算子；dual/partition 使用带 roots 的算子选项，把声明编译为绝对文件身份。相对声明锚定控制根。
3. workers.lock 中用相同选项重读在途卡，按同一身份做交集，拒绝越界/冲突后不入队。
4. worker 从 task.md 的规范位置恢复控制根，用同一 target resolver 与算子构建 face，保留 face 而不按 cwd 重建。
5. 工具实际目标仍按 cwd 解释，真实路径归一后先硬拒绝，再判默认根/记账目录，再逐文件白名单。多根只在明确声明下扩展业务写面。allow_foreign_write 不覆盖已声明白名单。

## 决策
- D1：选定根路径作为 literal segment 前缀，后缀沿用既有 glob 编译器；避免根名中的 [] 等字符变成通配语义。不同根同名文件具有不同身份，嵌套根同文件身份一致。
- D2：配置根包括 control、dual game/engine、partition partition/parent/named roots；named roots 仍须逐文件声明。无需新 target 配置字段。
- D3：worker 保留解析得到的 WriteFace 与根选项，不再在 cwd 下二次解释归一化条目。write_scope 使用控制根基准作额外收窄。
- D4：默认范围判断包含 own sandbox，硬拒绝覆盖配置根的 .git。逃生能力仅在无声明且 scope 拒绝时生效，防止突破六文件白名单。
- D5：不改他人 context-policy 分支；只在相关函数应用局部补丁。增加隔离回归，禁用真实模型与网络。

## Coverage Matrix
| 路径 | AC | 验证 |
| --- | --- | --- |
| dual 外部指定文件、跨盘词法 | AC-001 | VC-001 |
| partition parent/partition/named roots | AC-002 | VC-002 |
| 根身份、大小写、嵌套根、根名魔法字符 | AC-003 | VC-003 |
| output/evidence 与硬拒绝 | AC-004 | VC-004 |
| 同文件别名与异根同名并发 | AC-005 | VC-005 |
| escape 与声明外文件 | AC-006 | VC-006 |
| single 与旧语料 | AC-007 | VC-007 |

## Verification Contract
- VC-001 [L2]：临时分离根上的 TS/Python 派发实际通过；根外/.. 拒绝，队列与任务路径不变。Source: AC-001。
- VC-002 [L2]：partition 三根与 named root 指定文件派发/工具守卫通过，面外拒绝。Source: AC-002。
- VC-003 [L1/L2]：双语言同一输入身份一致；控制 src/a.cpp 不授权目标 src/a.cpp，root literal 前缀和嵌套根一致。Source: AC-003。
- VC-004 [L2]：调用真实 workerModeActivate 注册的工具守卫，own output/evidence 放行，硬拒绝不被 escape 放行。Source: AC-004。
- VC-005 [L2]：两种实际派发路径同文件冲突零副作用，不同根同名无冲突。Source: AC-005。
- VC-006 [L2]：真实工具守卫在 allow_foreign_write=true 时仍拒绝 declared face 外的 write/edit/bash，未声明的逃生能力保留。Source: AC-006。
- VC-007 [L0/L1]：现有写面语料及相关针对性测试通过；npm run check 完整记录并区分原有阻塞。Source: AC-007。

## 证据与部署
所有命令保存在 evidence/runs；审查报告区分自验和独立复核。不运行禁止的 build 命令；现有 bundler 入口与安装过程先检查，若无法安全激活则记录明确缺口，不冒充运行窗口已加载。
