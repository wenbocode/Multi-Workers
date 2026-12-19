import { agenticdocRoot } from "../shared/paths.js";
import { isGoalEstablished, readGoal } from "./goal-reader.js";
export function buildGoalWorkflowPrompt(projectDir, rawArgs) {
    const goal = readGoal(agenticdocRoot(projectDir));
    const established = isGoalEstablished(goal);
    const trimmedArgs = rawArgs.trim();
    const lines = [
        "[agent-team-loop] /goal：请立即执行项目总目标澄清工作流（workflow-goal），与用户共创并更新 `.agenticdoc/goal.md`。",
        established
            ? "当前 `.agenticdoc/goal.md` 已确立（status: active 或含已有内容）；请先读取现有内容并与用户确认要调整的部分，经用户确认后再更新。"
            : "当前 `.agenticdoc/goal.md` 尚未确立（缺失或 status: draft）；请从 Step 1（理解项目意图）开始，通过结构化提问共创 Goal / Context / Key Constraints 三段内容，经用户确认后写入并将 status 置为 active。",
        "参考已安装的 AgenticTask `workflow-goal` 工作流文档（如 `references/workflow-goal.md` 或 `.claude/skills/workflow-goal/SKILL.md`）。允许用户跳过或留空（软门禁语义）。",
    ];
    if (trimmedArgs) {
        lines.push(`用户补充说明：${trimmedArgs}`);
    }
    return lines.join("\n");
}
export function registerGoalCommand(pi, projectDir) {
    pi.registerCommand("goal", {
        description: "Co-create or update the project goal (.agenticdoc/goal.md)",
        handler: async (args, ctx) => {
            const prompt = buildGoalWorkflowPrompt(projectDir, args);
            if (ctx.isIdle()) {
                pi.sendUserMessage(prompt);
            }
            else {
                pi.sendUserMessage(prompt, { deliverAs: "followUp" });
            }
        },
    });
}
//# sourceMappingURL=goal-command.js.map