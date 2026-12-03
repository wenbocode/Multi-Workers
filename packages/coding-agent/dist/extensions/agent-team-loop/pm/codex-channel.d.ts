import type { ExtensionAPI } from "../../../core/extensions/types.ts";
import { IndexStore } from "../shared/index-store.ts";
/** Closed sender-origin label for MW/pi limited follow-up. It is a display and
 *  idempotence fact only: it carries no duty, stage or DP authority. */
export declare const MW_FOLLOWUP_SOURCE = "mw-followup";
export type PmChannelSource = typeof MW_FOLLOWUP_SOURCE;
export interface DutyEnvelope {
    shift: string;
    until: number;
    stopHash: string;
}
/** T15-J: sender-origin TYPED metadata. A private channel request carrying this
 *  closed object is a candidate machine direction; the receipt binds its digest.
 *  It is explicitly a user-delegated DUTY-PM direction, never a direct-user
 *  signature, DP approval, human-only capability or P0 authority. */
export interface PmStageProducerHistory {
    matter_ref: string;
    steps_consumed: number;
    deadline: string;
    expired: true;
    source_ref: string;
}
export interface PmStageGrantV1 {
    kind: "mw:pm-stage-grant-v1";
    authority: "user-delegated-duty-pm";
    project_ref: string;
    key: string;
    stage_id: string;
    scope_ref: string;
    matter_ref: string;
    parent_matter_ref?: string;
    card_path: string;
    card_sha256: string;
    write_face: string[];
    max_steps: number;
    remaining_cost: number;
    no_progress_limit: number;
    deadline: string;
    qg_consumer: "local-qg-consumer-v1";
    allowed_disposition: "repair-required";
    producer_history?: PmStageProducerHistory;
}
export declare function grantDigest(grant: PmStageGrantV1): string;
/** Closed strict parse. Unknown/DP-shaped keys are refused, never ignored. */
export declare function parsePmStageGrant(value: unknown): {
    ok: true;
    value: PmStageGrantV1;
} | {
    ok: false;
    gaps: string[];
};
export declare function currentDutyRequest(cwd: string, key: string, value: unknown): boolean;
/** A private per-user spool, outside worker workspaces. Callers run as the same trusted OS user. */
export declare class PmChannel {
    readonly dir: string;
    readonly index: IndexStore;
    constructor(project: string, home?: string);
    status(key: string): {
        key: string;
        phase: string;
        status: import("../shared/index-store.ts").IndexStatus;
        claim: string;
        connected: true;
        binding: string;
        activity: unknown;
        session: unknown;
        observedAt: number;
    } | {
        key: string;
        phase: string;
        status: import("../shared/index-store.ts").IndexStatus;
        claim: string;
        connected: false;
        binding: undefined;
    };
    messagePath(key: string, binding: string, id: string, type: "request" | "receipt"): string;
    /** Public path of the CURRENT window heartbeat for this claim. The reader
     *  re-checks its claim/binding/session; a copy in a workspace is not this file. */
    windowPath(key: string, claim: string): string;
    send(key: string, binding: string, id: string, text: string, duty?: DutyEnvelope, stage?: PmStageGrantV1, source?: PmChannelSource): Record<string, unknown>;
    receipt(key: string, binding: string, id: string): Record<string, unknown>;
}
export declare function registerPmChannel(pi: ExtensionAPI, home?: string): void;
//# sourceMappingURL=codex-channel.d.ts.map