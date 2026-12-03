/** T15-J — typed, sender-origin PM STAGE admission from the authenticated
 *  same-OS `PmChannel` spool.
 *
 *  BOUNDARY: a receipt, a message id, copied text, an assistant observation or
 *  a JSON file in a workspace is NOT a machine grant. Only a request written by
 *  the private channel sender, carrying the closed `PmStageGrantV1` metadata,
 *  with its original receipt, the current window/session binding, the live
 *  authoritative claim, an exact pinned stage card and an unexpired finite
 *  deadline can become a `PmStageDirection`. The source is labelled
 *  `user-delegated-duty-pm`: never a direct-user signature, DP approval,
 *  human-only capability or P0 authority.
 *
 *  The ledger is a REPLAY-RESISTANT lifecycle, not a budget grant. It never
 *  resets counters, never borrows the producer's expired allowance and never
 *  accepts a second event id for an existing stage. The frozen runtime budget
 *  controller owns step/cost/no-progress accounting through the same session
 *  observations as every other registered source.
 */
import { IndexStore } from "../shared/index-store.ts";
import { type PmStageGrantV1 } from "./codex-channel.ts";
/** One product scope, NOT an event/project/key bypass. */
export declare const PM_STAGE_SCOPE = "pm-stage-source-qg-repair-v1";
export declare const PM_STAGE_MAX_STEPS = 4;
export declare const PM_STAGE_MAX_COST = 3;
export declare const PM_STAGE_MAX_NO_PROGRESS = 2;
export declare const PM_STAGE_MAX_WINDOW_MS: number;
export declare const PM_STAGE_ENTRY_TYPE = "mw-pm-stage-v1";
/** Session-authored typed source record, bound to the digest of the direction. */
export declare const PM_STAGE_SOURCE_ENTRY_TYPE = "mw-pm-stage-source-v1";
export type PmStageRead<T> = {
    ok: true;
    value: T;
} | {
    ok: false;
    gaps: string[];
    reason: string;
    eventId?: string;
};
/** Everything a host needs to register a REAL PM stage. No worker dispatch/run,
 *  no model parameter and no direct-user/DP signature is implied. */
export interface PmStageDirection {
    authority_kind: "user-delegated-duty-pm";
    event_id: string;
    key: string;
    claim_id: string;
    binding: string;
    session_id: string;
    received_at: number;
    observed_at: number;
    started_at: string;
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
    grant_digest: string;
    stage_ref: string;
    request_ref: string;
    receipt_ref: string;
    window_ref: string;
    grant: PmStageGrantV1;
}
export interface PmStageDiscoveryInput {
    projectDir: string;
    home?: string;
    sessionId: string;
    claimId?: string;
    /** Bound review/investigation of one exact event; production omits it. */
    eventId?: string;
    nowMs?: number;
    expectedScope?: string;
    /** Read-only revalidation after the native phase transition to VERIFY. */
    terminalProof?: boolean;
}
/** Scan the authenticated private spool for ONE current, machine-verifiable
 *  stage direction. A plain-text/receipt-only event produces the concrete
 *  `channel.typed-stage-grant-missing` refusal; it is never reinterpreted. */
export declare function findPmStageDirection(input: PmStageDiscoveryInput): PmStageRead<PmStageDirection>;
export interface PmStageSessionEntry {
    id?: string;
    type?: string;
    customType?: string;
    data?: unknown;
}
export interface PmStageSession {
    read(): {
        entries: readonly PmStageSessionEntry[];
    };
    append(customType: string, data: unknown): void;
}
export interface PmStageGenesis {
    id: string;
    kind: "genesis";
    authority_kind: "user-delegated-duty-pm";
    event_id: string;
    grant_digest: string;
    stage_id: string;
    matter_ref: string;
    parent_matter_ref?: string;
    scope_ref: string;
    card_path: string;
    card_sha256: string;
    claim_id: string;
    key: string;
    session_id: string;
    started_at: string;
    deadline: string;
    max_steps: number;
    remaining_cost: number;
    no_progress_limit: number;
    producer_matter_ref?: string;
    producer_steps_consumed?: number;
    producer_expired: boolean;
}
/** ONE genesis per stage lifecycle. A repeated restart/reload of the SAME event
 *  is a continuation (replayed), never a reset; a second event id or changed
 *  pin/scope/limits/deadline for the same stage is refused. */
export declare class PmStageLedger {
    admit(session: PmStageSession | undefined, direction: PmStageDirection): PmStageRead<{
        genesisRef: string;
        replayed: boolean;
    }>;
    /** Attribution report only. The expired producer allowance is NEVER used as
     *  the current stage budget, reset or renewed. */
    static attribution(direction: PmStageDirection): {
        authority_kind: "user-delegated-duty-pm";
        stage_matter_ref: string;
        stage_deadline: string;
        limits: {
            max_steps: number;
            remaining_cost: number;
            no_progress_limit: number;
        };
        producer: {
            matter_ref?: string;
            steps_consumed?: number;
            expired: true;
            immutable: true;
            borrowed: false;
        };
    };
}
/** Stable digest over sender-origin typed stage metadata. */
export declare function stageSourceDigest(direction: PmStageDirection): string;
/** Required shared index type is referenced here so a future store/schema fork
 *  is visible at this boundary; the live row is always re-read by the reader. */
export declare function stageIndexRoot(projectDir: string): IndexStore;
//# sourceMappingURL=pm-stage-source.d.ts.map