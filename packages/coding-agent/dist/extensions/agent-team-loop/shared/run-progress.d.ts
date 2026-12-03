export declare const RUN_PROGRESS_FILE = "run-progress.json";
export declare const PROGRESS_STALE_MS: number;
export interface WorkerMilestone {
    completed: {
        acceptance: string;
        evidence: string;
    }[];
    current: string;
    remaining: string;
    blocker: string;
    next: string;
    eta?: string;
}
export interface WorkerActivity {
    at: string;
    source: string;
    tools: {
        name: string;
        started_at: string;
        last_activity_at: string;
    }[];
}
interface RunProgress {
    run_id: string;
    milestone?: WorkerMilestone & {
        at: string;
    };
    activity?: WorkerActivity;
}
export declare function readRunProgress(taskDir: string, runId: string, now?: number): {
    status: "missing";
} | {
    status: "other-run";
} | {
    run_id: string;
    milestone?: (WorkerMilestone & {
        at: string;
    }) | undefined;
    activity?: WorkerActivity | undefined;
    status: string;
};
export declare function recordRunProgress(taskDir: string, runId: string, update: Omit<RunProgress, "run_id">): boolean;
export declare function milestoneEvidence(taskDir: string, reference: string): string;
export {};
//# sourceMappingURL=run-progress.d.ts.map