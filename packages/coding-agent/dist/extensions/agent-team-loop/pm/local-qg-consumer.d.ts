/** T15-J explicit typed LOCAL QG consumer.
 *
 *  It separates three different facts that a frozen store never conflates:
 *   1. `local-selection` is a PLANNED choice (`business_completed:false`);
 *   2. `local-execution` + a REAL host tool_call/tool_result observation is an
 *      actual, target-verified effect — a byte manifest is NOT business proof;
 *   3. an independent, current-ref business review is the ONLY possible QG
 *      verification input. PARTIAL / empty / byte-only / selection-only results
 *      cannot release a gate or produce a QG PASS.
 *
 *  A PASS is possible ONLY from a provenance-bearing production review, i.e. a
 *  separate dispatched review run whose verified card/run/terminal artifact is
 *  bound to this exact local_ref/execution/tool_call. An editable blob that
 *  merely says `origin=independent-review` (or a PM self-review) carries no
 *  provenance and stays refused. Nothing here writes an execution, gate,
 *  sign-off, PASS or Done record; `business_completed` and `gate_released` stay
 *  false even for a legal QG PASS -- a PASS is not a gate release or a sign.
 */
import type { LocalExecutionRecordV1, LocalSelectionRecordV1 } from "../shared/decision-handoff.ts";
export declare const LOCAL_QG_VERIFIER = "independent-review:current-refs@local-qg-consumer-v1";
export interface LocalQgStageSource {
    authority_kind: "user-delegated-duty-pm";
    key: string;
    claim_id: string;
    stage_id: string;
    scope_ref: string;
    matter_ref: string;
    grant_digest: string;
}
/** Host-owned observation captured from real tool_call/tool_result events. */
export interface LocalQgExecutionObservation {
    tool_call_id: string;
    local_ref: string;
    result_ref: string;
    executor: string;
    run_id: string;
    is_error: boolean;
    completion: "complete" | "unknown";
}
/** Typed independent-review fact. `source_digest` binds the CURRENT findings to
 *  this exact selection/execution; PARTIAL is never silently upgraded to pass. */
export interface LocalQgReview {
    origin: "independent-review";
    verdict: "fix" | "partial" | "pass" | "empty";
    selection_ref: string;
    execution_ref: string;
    tool_call_ref: string;
    verifier_ref: string;
    reviewed_at: string;
    findings: string[];
    /** Host-verified unresolved findings. Any entry keeps a PASS refused: an
     *  unresolved finding is not a completed business verification. Absent is
     *  treated as none, never as an implicit PASS. */
    unresolved_findings?: string[];
    refs: string[];
    /** Host-verified provenance of the separate review run that produced this
     *  verdict. Absent for edited/model-authored review text: no trust bootstrap. */
    provenance?: LocalQgReviewProvenance;
    source_digest: string;
}
/** Facts a host producer re-derived from the REVIEWER's real dispatch: its own
 *  task card pin, its run record and its terminal verdict artifact. The
 *  consumer cannot re-read files, so it checks that this shape binds exactly
 *  THIS selection/execution and that the reviewer is a genuinely distinct
 *  review run -- never the implementer and never the PM itself. */
export interface LocalQgReviewProvenance {
    kind: "production-review-run";
    owner_key: string;
    review_kind: "review";
    reviewer_task_key: string;
    reviewer_run_id: string;
    reviewer_card_path: string;
    reviewer_card_sha256: string;
    artifact_ref: string;
    artifact_sha256: string;
    implementer_task_key: string;
    implementer_run_id: string;
    bound_local_ref: string;
    bound_execution_ref: string;
    bound_tool_call_ref: string;
    bound_material_digest: string;
    bound_basis_digest: string;
}
export interface LocalQgInput {
    stage: LocalQgStageSource | undefined;
    selection: LocalSelectionRecordV1 | undefined;
    execution: LocalExecutionRecordV1 | undefined;
    observation: LocalQgExecutionObservation | undefined;
    review: LocalQgReview | undefined;
    /** Host clock at judgement time. Without a finite current instant no upper
     *  bound exists, so a future/backdated `reviewed_at` could pose as current
     *  and the PASS path stays refused. Optional so an older caller still
     *  compiles -- and then gets a fail-closed gap instead of a PASS. */
    nowMs?: number | undefined;
}
export type LocalQgVerdict = "pass" | "repair-required" | "insufficient" | "unsupported-pass";
export interface LocalQgDisposition {
    verdict: LocalQgVerdict;
    /** A legal review (fix/partial/pass) is NOT a completed delivery.
     *  `qg_pass` is true only for a provenance-bearing current PASS; a PASS still
     *  releases no gate and writes no sign-off. */
    business_completed: false;
    qg_pass: boolean;
    gate_released: false;
    sign_written: false;
    source_kind: "user-delegated-duty-pm" | "missing";
    selection_ref?: string;
    execution_ref?: string;
    target_verifier: typeof LOCAL_QG_VERIFIER;
    result_consumer: "owning-pm:repair" | "owning-pm:sign";
    findings: string[];
    basis_refs: string[];
    gaps: string[];
    reason: string;
}
/** Digest of the CURRENT review facts, never of a copied/old report. */
export declare function localQgReviewDigest(review: Omit<LocalQgReview, "source_digest">): string;
/** Pure typed judgement. Every input is a host-owned fact; model report text is
 *  never promoted to source, execution or business verification. */
export declare function evaluateLocalQg(input: LocalQgInput): LocalQgDisposition;
//# sourceMappingURL=local-qg-consumer.d.ts.map