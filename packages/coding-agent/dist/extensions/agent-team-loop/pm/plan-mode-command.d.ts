import type { ExtensionCommandContext } from "../../../core/extensions/types.ts";
import { type IndexStore } from "../shared/index-store.ts";
import { type RollingPlanNext } from "../shared/rolling-budget.ts";
export declare const PLAN_MODE_USAGE = "Usage: /mw plan [show] | /mw plan rolling [--next manual|auto] [--max-tasks <N>] [--max-min <M>] | /mw plan upfront";
export type ParsedPlanModeCommand = {
    ok: true;
    action: "show";
} | {
    ok: true;
    action: "upfront";
} | {
    ok: true;
    action: "rolling";
    planNext?: RollingPlanNext;
    maxTasks?: number;
    maxDurationMin?: number;
} | {
    ok: false;
    error: string;
};
export declare function parsePlanModeArgs(rawArgs: string): ParsedPlanModeCommand;
export interface PlanModeApplyResult {
    planMode: "upfront" | "rolling";
    planNext: RollingPlanNext | null;
    maxTasks: number | null;
    maxDurationMin: number | null;
    configPath: string;
    planPath: string;
    planUpdated: boolean;
}
export declare function applyPlanModeToPlanFile(agenticdocRoot: string, key: string, cmd: Exclude<ParsedPlanModeCommand, {
    ok: false;
} | {
    ok: true;
    action: "show";
}>): PlanModeApplyResult;
export declare function runPlanModeCommand(ctx: Pick<ExtensionCommandContext, "ui">, agenticdocRoot: string, indexStore: IndexStore | undefined, claimId: string, rawArgs: string, onUpdated?: (key: string) => void): boolean;
//# sourceMappingURL=plan-mode-command.d.ts.map