import type { ExtensionAPI, ExtensionContext, ToolCallEvent, ToolCallEventResult } from "../../../core/extensions/types.ts";
import { type RollingBudgetSnapshot } from "../shared/rolling-budget.ts";
import { type WorkerStore } from "../shared/worker-store.ts";
export declare const ROLLING_PLAN_PROTOCOL_MARKER = "[mw] \u6E10\u8FDB\u5F0F\u89C4\u5212\u534F\u8BAE\uFF08Rolling Plan\uFF09";
export interface RollingGuardDeps {
    projectDir: string;
    agenticdocRoot: string;
    workerStore: WorkerStore;
    getWatchKey: () => string | undefined;
    nowMs?: () => number;
}
/** Ensure rolling+auto has a durable start timestamp (idempotent; never resets an existing stamp). */
export declare function ensureRollingStartedAt(agenticdocRoot: string, key: string, nowIso: string): boolean;
export declare function formatRollingPlanSection(budget: RollingBudgetSnapshot): string;
export declare function evaluateRollingToolCall(event: ToolCallEvent, ctx: Pick<ExtensionContext, "hasUI" | "ui">, deps: RollingGuardDeps): Promise<ToolCallEventResult | undefined>;
export declare function registerRollingGuard(pi: ExtensionAPI, deps: RollingGuardDeps): void;
//# sourceMappingURL=rolling-guard.d.ts.map