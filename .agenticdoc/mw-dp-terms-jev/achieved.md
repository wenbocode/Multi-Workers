# 引用正文/缩写入模及真实jev交付

## 系统行为变化

生产源码/运行时无变化。最新参考v0.5覆盖全部8DP，保留本地决策本、完整模型payload、返回反解/检查三部分和逐字段发送规则。state.references提供当前AC/VC、发现、剩余工作、准入条件、入口的完整正文/类型/对象范围/关联；state.terminology解释desc、材料、题干/选项与业务字段使用的AC/VC/QG/PM/DP/ID/CSV/ASCII等词和“独审/直执/补证/未测”。state.enum_meanings解释当前状态、业务代码与资源单位。旧C2别名统一成实际AC-002，避免模型猜测。

AC的缩写含义与具体AC内容分别发送；QG/sign的AC-001/002按各自对象定义，不能跨产物借用。VC按本项目Verification Contract定义。desc保持原最多10句/1000tokens合同，估计计量与精确计量分开；字典/引用正文计入整请求预算。旧v0.3真实wire/回包与v0.4body hash不变。仅引用本次必要词条，不灌全项目字典。

用户授权真实发jev。首轮8份实际HTTP200后，中文简称覆盖修正使5份输入变化，各验证一次新版本；3份字节未变，复用首轮真实原件，未重复发送。实际共13次调用，结果完整保留在evidence/live/和evidence/live-final/。最终8份请求HTTP200、官方解码与本地映射有效，实际Request.data与最终规范body逐字节一致。不是为提高confidence重试。

最终选择codingA、splitA、investigateA、fixB、approveA、continueA、retryA、route4；confidence分别1、0.92、0.98、0.64、1、1、0.16、0.99。QG fixB保留F1/F2全部原因，probability0.76与confidence0.64分别记录；auto retryA概率0.58/置信0.16保留真实歧义。最终8份记录usage13668 input/426 output；本轮13次真实调用总usage22788 input/701 output，不估算费用。无生产receipt、派工、gate/QG/sign或业务副作用。

## 验收证据

- AC-001：v05/cases/dp-QG及dp-sign-key的payload/definitions；AC full_name/meaning与AC-001/002完整content/scope实际在state中，VC/发现关系在当前references中可解。
- AC-002：全部8DP的terminology、references、enum_meanings、字段规则与完整body；28项机械反例覆盖未知缩写、中文简称漏解、编号悬空、缺AC正文、错对象定义；正则/注册表检查不冒称通用语义理解。
- AC-003：old-wire-manifest.json核旧请求/响应身份不变；v0.4角色/AC/VC/QG/原预算合同与desc边界保留。没有借词典创造通过、权限或独审身份。
- AC-004：evidence/live-final/summary.json和每DP request.json/response.json/reference-snapshot.json/result.json；首轮完整原件另在live/。8份最终body/hash/usage/解码逐项核验，3份标记同字节复用，5份新body实际调用。
- AC-005：v05/DP引用与术语_动态演示.html共8页/32面板，manifest正文无遗漏/重复，qa锚点、连续阅读、桌面/窄屏无横向溢出；已目视首页/总览/QG定义及长页底部/真实结果/实际回包底部。live-results.md和live-cases/八份完整body、原始响应和反解供阅读。
- evidence/verify_delivery.py只读复核参考、28反例、旧hash、实际请求/回包/用量、复用来源及HTML；正式Codex check覆盖AC-001..005。均为本PM自验，无新增独立语义审核。

## 遗留

本次是规范样例及真实接口验证，不是生产prepare Worker/组装器的实现或安装，也不是当前值守项目的review/QG/签收。机械覆盖针对当前注册词条与编号模式，PM/准备方仍须核新缩写、来源忠实和实际范围。不能从单次confidence或与v0.3不同上下文的变化得出术语提升准确率的因果结论；auto歧义没有被掩盖。后续生产实现和当前真实业务采样按原流程独立验收。
