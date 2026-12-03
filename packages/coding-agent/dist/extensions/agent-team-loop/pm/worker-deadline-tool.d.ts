import type { ExtensionAPI } from "../../../core/extensions/types.ts";
import { type RunState } from "../shared/run-store.ts";
export declare function workerDeadlineStatus(root: string, dir: string, run: RunState, now?: number, home?: string): {
    deadline: number;
    stop: import("../shared/worker-deadline.ts").DeadlineStop | undefined;
    version?: number | undefined;
    reviewAt?: number | undefined;
    availableExtensionMs?: number | undefined;
    availableApprovals?: number | undefined;
    budget?: {
        steps: number;
        cost: number;
        noProgress: number;
    } | undefined;
} | undefined;
/** Claim a review reminder once per run and deadline revision across PM restarts. */
export declare function takeDeadlineReview(root: string, dir: string, claim: string, now?: number, home?: string): {
    runId: string;
    progress: {
        status: "missing";
    } | {
        status: "other-run";
    } | {
        run_id: string;
        milestone?: (import("../shared/run-progress.ts").WorkerMilestone & {
            at: string;
        }) | undefined;
        activity?: import("../shared/run-progress.ts").WorkerActivity | undefined;
        status: string;
    };
    eta: string;
    version: number;
    deadline: number;
    availableExtensionMs: number;
    availableApprovals: number;
    budget: {
        steps: number;
        cost: number;
        noProgress: number;
    };
} | undefined;
export declare function registerWorkerDeadlineApproval(pi: ExtensionAPI, root: string, claim: () => string, home?: string): void;
//# sourceMappingURL=worker-deadline-tool.d.ts.map