import { type RunState } from "./run-store.ts";
export interface DeadlineUsage {
    steps: number;
    cost: number;
    noProgress: number;
    evidenceVersions?: string[];
}
export interface WorkerDeadlineBinding {
    claim: string;
    policy: string;
    initial: number;
    ceiling: number;
    started: number;
    fixedSteps?: number;
    usage: DeadlineUsage;
}
interface Policy {
    card_sha256: string;
    expires_at: number;
    review_after_ms: number;
    max_run_ms: number;
    max_extension_ms: number;
    max_total_extension_ms: number;
    max_approvals: number;
    max_steps: number;
    max_cost: number;
    no_progress_limit: number;
    cancelled?: boolean;
}
export interface DeadlineApproval {
    requestId: string;
    version: number;
    deadline: number;
    reviewAt: number;
    reason: string;
    next: string;
}
interface Receipt extends DeadlineApproval {
    workspace: string;
    key: string;
    task: string;
    runId: string;
    claim: string;
    policy: string;
    at: number;
    evidence: string;
}
export type DeadlineStop = "worker-deadline" | "user-stop" | "parent-cancel" | "authority-revoked" | "budget-exhausted";
/** Private PM channel storage is outside the worker workspace. Policy is operator provisioned. */
export declare function workerDeadlineFiles(root: string, key: string, task: string, runId: string, home?: string): {
    workspace: string;
    policy: string;
    journal: string;
};
export declare function startWorkerDeadline(root: string, dir: string, run: RunState, started: number, deadline: number, ceilingLimit: number, fixedSteps?: number, home?: string): WorkerDeadlineBinding | undefined;
export declare function deadlineEvidence(dir: string, runId: string, now: number): {
    version: string;
    reportedAt: number;
} | undefined;
/** Every reader evaluates the same persisted deadline version and stop facts. */
export declare function readWorkerDeadline(root: string, dir: string, run: RunState, now?: number, home?: string): {
    deadline: number;
    stop: DeadlineStop;
} | {
    deadline: number;
    stop: "budget-exhausted" | "worker-deadline" | undefined;
    budget: {
        steps: number;
        cost: number;
        noProgress: number;
    };
    history: Receipt[];
    files: {
        workspace: string;
        policy: string;
        journal: string;
    };
    policy: Policy;
    version: number;
    reviewAt: number;
    availableExtensionMs: number;
    availableApprovals: number;
} | undefined;
export declare function approveWorkerDeadline(root: string, dir: string, claim: string, runId: string, request: DeadlineApproval, options?: {
    home?: string;
    now?: () => number;
    signal?: AbortSignal;
}): Promise<Receipt>;
export {};
//# sourceMappingURL=worker-deadline.d.ts.map