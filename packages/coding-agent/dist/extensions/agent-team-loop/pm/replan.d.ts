import type { ExtensionAPI } from "../../../core/extensions/types.ts";
export declare function requestReplan(project: string, args: Record<string, unknown>): Record<string, unknown>;
export interface ReplanInCardCorrection {
    attempt: number;
    max_attempts: number;
    source_task: string;
    correction: string;
}
export interface ReplanEnvelopeLineage {
    upstreamRuns: Array<{
        card: string;
        run_id: string;
    }>;
    replanSourceRun?: string;
    inCardCorrection?: ReplanInCardCorrection;
}
export interface ReplanAdmissionResult {
    reason?: string;
    detail?: string;
    envelope?: ReplanEnvelopeLineage;
}
export declare function validateContextRefsViaPython(project: string, ownerKey: string, refs: string[] | undefined): {
    ok: true;
    refs: string[];
} | {
    ok: false;
    reason: string;
};
export declare function replanAdmissionWithEnvelope(project: string, key: string, task: string, card: string, hash: string, hasFailure: boolean, supersedes?: string): ReplanAdmissionResult;
export declare function replanAdmission(project: string, key: string, task: string, card: string, hash: string, hasFailure: boolean, supersedes?: string): string | undefined;
export declare function registerReplanTool(pi: ExtensionAPI, project: string, claim: () => string): void;
//# sourceMappingURL=replan.d.ts.map