import type { IndexStore } from "./index-store.ts";
export type RollingPlanNext = "manual" | "auto";
export type PlanModeValue = "upfront" | "rolling";
export declare const PLAN_MODE_FILENAME = "plan-mode.json";
export interface PlanModeConfigRecord {
    plan_mode: PlanModeValue;
    plan_next: RollingPlanNext | null;
    rolling_max_tasks: number | null;
    rolling_max_duration_min: number | null;
    rolling_started_at?: string | null;
    updated_at: string;
}
export interface RollingBudgetSnapshot {
    key: string;
    planNext: RollingPlanNext;
    tasksUsed: number;
    tasksMax: number;
    tasksLeft: number;
    durationElapsedMin: number | null;
    durationMaxMin: number | null;
    durationLeftMin: number | null;
    lastTask: boolean;
    budgetExceeded: boolean;
}
interface ParsedRollingHeader {
    planMode: PlanModeValue;
    planNext: RollingPlanNext;
    maxTasks: number;
    maxDurationMin: number | null;
    startedAt: string | null;
}
export declare function planModeConfigPath(agenticdocRoot: string, key: string): string;
/** Read authoritative plan-mode.json when present; returns null when file is absent or unreadable. */
export declare function readPlanModeJson(agenticdocRoot: string, key: string): ParsedRollingHeader | null;
export declare function extractRetainedTaskIds(planText: string): string[];
/** Pure read-only derivation of one key's rolling budget snapshot.
 * Checks plan-mode.json first (immune to plan.md rewrites), falling back to plan.md header.
 * Returns null when the key is upfront (or has neither config). */
export declare function readRollingBudget(agenticdocRoot: string, key: string, nowMs?: number): RollingBudgetSnapshot | null;
/** Read rolling budget snapshots for all active keys in _index.parallel. */
export declare function readActiveRollingBudgets(agenticdocRoot: string, indexStore: IndexStore, nowMs?: number): RollingBudgetSnapshot[];
export declare function formatRollingBudgetLine(b: RollingBudgetSnapshot, options?: {
    prefix?: string;
    includeKey?: boolean;
}): string;
export {};
//# sourceMappingURL=rolling-budget.d.ts.map