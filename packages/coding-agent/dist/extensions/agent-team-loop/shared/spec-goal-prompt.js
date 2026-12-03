export const SPEC_GOAL_MAX_LENGTH = 400;
export const SPEC_GOAL_GUIDANCE = "Write exactly two short plain-text lines (<=400 chars total): Goal ID: <key>/GOAL-01 and 目标: .... " +
    "Use the specification's language. State in 1-2 sentences who can do what through which entry and how that advances the project goal, high-level enough to guide all tasks under this key. " +
    "Do not list out-of-scope exclusions (keep those in the spec scope section) and do not write a static stop-line or repeat ACs. " +
    "Use only source facts. Mark any value requiring clarification with [NEEDS-CONFIRMATION].";
export const GOAL_PRUNING_PROTOCOL = "目标剪枝与禁止发散：每步规划、拆卡、重规划与验证都先对照当前 key 的 spec_goal 做剪枝——问“砍掉这项改动、验证或论证，目标主线是不是就不能正确跑通（含目标本身要求的关键失败态）？”能跑通就砍掉。禁止过程发散（例如：顺手重构无关代码、把内部修复扩成通用公共 API/新 CLI、把局部报错放大成底层重设计、为非目标产物自造额外对账/一致性校验脚本、围绕已跑通主线追加“以防万一”的边缘论证或加固卡）。";
export const GOAL_REANCHOR_PROMPT = "剪枝自检：下一步准备做的改动、验证或论证，如果砍掉，主线是不是就不能正确跑通（含目标本身要求的关键失败态）？能跑通就砍掉；禁止顺手重构无关代码、扩写无关 API/CLI、自造非目标对账脚本或追加边缘论证。";
//# sourceMappingURL=spec-goal-prompt.js.map