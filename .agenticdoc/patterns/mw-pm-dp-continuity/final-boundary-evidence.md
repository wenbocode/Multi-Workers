# Pattern: final-boundary-evidence

## 问题模式
同一S1原语连续两轮出现“作者tests/check全绿、PM可信性反例失败”。R1添加最终重核仍不充分：重核之前的await让路径/目标改变；可变嵌套context使新旧比较同时读到新值；deadline字符串不变但实际时间已到；hash相同并不证明路径仍安全；观察时间变化不等于语义身份漂移。

## 推荐做法
- 验收原始反例保持不改，同时针对新引入的重核边界增加小型隔离反例及合法正控。
- 将生命周期、预算合规、字节来源、L0/L1、生产L2分别记账；done/ack/check不是质量授权。
- 设计上在回调前冻结语义投影，在最后一次回调后复核当前预算/时钟/路径链/记录种类/锁/字节；verified duplicate不能成为过期来源旁路。观察时间单独作为时效依据，不能混入语义身份比较。
- 上一条是修复指导：R2的原7反例已复验关闭，但TS新邻界仍有两类缺口，不能声称现有S1已全修复，不承诺跨机器全TOCTOU-free。
- 语义身份与时效分离必须同时覆盖同一调用的final context和跨调用的record duplicate比较；只从context fingerprint删除observed_at而未处理record语义比较，会使真实host刷新时间后合法重放误冲突。
- 不可变证据要求不仅限于trusted context：verifier返回proof也可能由宿主持有可变引用。在后续await之前捕获已验证且与原request相关联的不可变facts，最后写入不得使用回调后已换action/result/executor或unknown升known的共享对象。拒绝或保留原可信facts均需正例验证，不能一律失败。

## 组合边界补充（2026-11-12 20:32）
- 缓存失效与停止必须组合验收：单独证明config恢复和host stop均正确，不代表同轮config变化+stop仍安全。任何进入新请求的分支都需遵守当前可信停止事实；先删cache再只在命中分支重核stop会留下旁路。
- 原始反馈用于诊断，归一化值用于兼容，两者不能混作授权证据。对未知raw reason及known reason做成对正反例，并回测精确entry字节，区分新回归与既存缺口；不以未知reason禁止所有合法PM诊断，也不凭折叠后的服务故障新增业务权限。
- 来源：`.agenticdoc/mw-pm-dp-continuity/evidence/acceptance/S2/pm-review-t04a-r1.md` / `t04a-r1-composed-probe.test.ts.txt` / `vitest-t04a-r1-composed-pm.log`：198tests、原7probe、完整check绿后，组合4例2红；`vitest-t04a-r1-rawreason-entry-pm.log`精确entry源回测确认reason缺口既存。仅L1接点，不当生产停止/派发证据。

## 适用场景
await或外部host/verifier回调后进行受控写/认证读的文件协议，尤其TS/Python跨语言共享锁与路径时。

## 来源证据
- `.agenticdoc/mw-pm-dp-continuity/evidence/acceptance/S1/pm-review-initial.md`（E040）
- `.agenticdoc/mw-pm-dp-continuity/evidence/acceptance/S1/pm-review-r1.md`（E044/E046）
- 两组`*-probe-r1-boundaries-red.log`，7个失败与1个合法正控。
- `.agenticdoc/mw-pm-dp-continuity/evidence/acceptance/S1/pm-review-r2.md`（E052），`store-probe-r2-neighbors.mjs`/`store-probe-r2-neighbors-red.log`：5例/4红，干净执行与固定观察时间重复正控绿；原7反例绿不抵新增proof与跨调用语义重放缺口。

## 创建时间
2026-11-12T16:23:00+08:00
