# Achieved: mw-dual-build-artifacts

## 系统行为变化
- Dual且engine_writable=false时，PM/Worker与Python派发提示明确允许UBT编译所需生成物、缓存和日志，不要求开启引擎源码写权限。
- 三个固定允许根相对UE仓库根：Engine/Intermediate/Build/**、Engine/Saved/UnrealBuildTool/**、Engine/Saved/Logs/**。精确声明可通过TS/Python admission及运行时守卫，仍与角色、write_face、legacy write_scope取交集并参与并发冲突检查。
- 引擎Source/Build/Config/Binaries、InstalledBuild.txt、其它Intermediate/Saved、UBT自身重建、宽glob与junction逃逸均未获授权；源码复制或伪装命令仍受拒绝。现有UBT argv不会仅因可执行文件在Engine而被误拦。
- 影响面为框架源码中的策略渲染、任务派发和PM/Worker写入守卫；本次没有构建、安装或重载框架，现有业务进程不会因源码交付自动升级。

## 关键决策
- 采用字面窄路径授权而非UBT命令名特权；canonical Engine根拼固定锚点，拒绝junction迁移授权。
- 不新增配置或入口识别器，不将静态命令扫描称为OS沙箱；实际工具内部与子进程副作用不由静态扫描保证。
- TS/Python单写者并行，集成与最终验收由PM执行；独立审计边界PASS，其两个交付finding由PM复现修正并留证，不伪造二次独立审查。

## 触达面
- TS：shared/engine-policy、workspace-engine-guard、workspace-write-face、write-face，worker/worker-mode与engine-policy回归、dual golden。
- Python：mw_common、autopilot/write_face、autopilot/dispatch、engine_policy_probe、dual_engine_policy测试和旧标签断言。
- 用户契约：packages/multi-workers/docs/dual-engine-policy.md。

## 验收证据
最新TS四文件69 passed、Python五文件97 passed；完整隔离快照npm run check原链rc0（复制源码、必要生成JSON及依赖junction，不回写其它key文件）。14个交付文件SHA与受检快照相同。证据见evidence/quality-gate-report-20261120-1212.md及evidence/review/verify-recovery-20261120-1213.md。外部QG新结论pass，旧lint fix记录作为历史保留；交付签收由标准CLI及DONE硬门禁另行核验。

## 遗留
- 实际UBT/UHT编译、加载与插件功能验收：明确移交AssetsGate原业务key，在获授权安装/重载新框架后进行；本key不声称真实UE通过。
- 框架build/install/deploy与提交：用户未授权，未执行；后续另行授权，不属于本key缺失实现。
- 历史dp-w-type以及本轮QG executed回执接口返回input-incomplete、无字段诊断；保留真实失败，不补造、不以其它接口改写历史。新QG服务答复pass与已运行验证证据不受伪造追认。
- 隔离快照内格式化5个卡外文件，未回写共享树；原树是否单独格式化由所属key负责，本轮完整检查实际成功。

## 沉淀
- Pattern：无新增。
- 记忆更新：未修改_arch_snapshot.md或_pitfalls.md；结案后询问用户是否增量更新架构快照。
