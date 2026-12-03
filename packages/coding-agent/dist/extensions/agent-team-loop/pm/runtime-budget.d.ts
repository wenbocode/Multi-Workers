import { type BudgetReservationResult, type MatterBudgetV1 } from "../shared/decision-handoff.ts";
/** Host-only identity. A matter/turn/card is NOT an authorization unit. The host
 * resolves every descendant to the SAME canonical unit and parent budget ref. */
export interface RuntimeBudgetBinding {
    authorization_unit: string;
    parent_budget_ref: string;
    matter_ref: string;
}
export interface RuntimeBudgetAction extends RuntimeBudgetBinding {
    /** Real run + toolCallId; never a model-provided action label. */
    call_id: string;
    max_cost: number;
    cost_unit: string;
    child_reservation_id?: string;
}
export interface RuntimeBudgetObservation extends RuntimeBudgetBinding {
    call_id: string;
    result_ref: string;
    outcome: "success" | "error" | "unknown";
    actual_cost: number;
    cost_unit: string;
}
export interface RuntimeBudgetChild extends RuntimeBudgetBinding {
    reservation_id: string;
    steps: number;
    cost: number;
    cost_unit: string;
    /** Fixed child deadline, no later than its parent. Canonical UTC ISO. */
    deadline: string;
}
export interface RuntimeBudgetSettlement extends RuntimeBudgetBinding {
    reservation_id: string;
}
/** Captured by a host closure reading authorized evidence, not tool text or
 * details. The controller hashes a copy immediately; no mutable bytes escape. */
export interface RuntimeBudgetEvidence {
    ref: string;
    bytes: Uint8Array;
}
export interface RuntimeBudgetEvidenceDigest {
    ref: string;
    sha256: string;
}
/** Existing host trace import boundary, not a new persistent journal. The host
 * must verify completeness/order/provenance through through_ref, including ALL
 * outstanding reservations, before returning it from readAuthorization. */
export type RuntimeBudgetReplayEvent = {
    at: number;
} & ({
    kind: "reserve";
    request: RuntimeBudgetAction;
    evidence: RuntimeBudgetEvidenceDigest[];
} | {
    kind: "observe";
    request: RuntimeBudgetObservation;
    evidence: RuntimeBudgetEvidenceDigest[];
} | {
    kind: "reserve-child";
    request: RuntimeBudgetChild;
} | {
    kind: "settle";
    request: RuntimeBudgetSettlement;
});
export interface RuntimeBudgetHistory {
    kind: "verified-empty" | "verified-replay";
    origin_ref: string;
    through_ref: string;
    events: RuntimeBudgetReplayEvent[];
}
export interface RuntimeBudgetAuthorization {
    authorization_unit: string;
    parent_budget_ref: string;
    /** Verified pinned-card GENESIS, with explicitly zero initial counters.
     * Nonzero current state is reconstructed by verified history, never reset. */
    initial: MatterBudgetV1;
    /** Smallest authorized accounting unit; counts must be safe integers.
     * E.g. the card's explicit tool-call-equivalent, NOT inferred currency. */
    cost_unit: string;
    started_at: string;
    history?: RuntimeBudgetHistory;
}
export interface RuntimeBudgetOptions {
    /** Same trusted clock closure as the adapter/store. Required; no timeout
     * derived allowance or fallback clock. Epoch milliseconds. */
    clock: () => number;
    /** Private host closure: verifies live authority, pinned card, canonical
     * unit mapping and COMPLETE existing trace. Never register this as a tool. */
    readAuthorization: (binding: RuntimeBudgetBinding) => RuntimeBudgetAuthorization | undefined;
    captureEvidence: (binding: RuntimeBudgetBinding) => readonly RuntimeBudgetEvidence[] | undefined;
}
export type RuntimeBudgetCode = "invalid-input" | "invalid-clock" | "authorization-missing" | "authorization-drift" | "history-missing" | "history-invalid" | "not-open" | "conflict" | "not-reserved" | "in-flight" | "budget-exhausted" | "insufficient-remaining" | "cost-overrun";
export type RuntimeBudgetResult<T> = {
    ok: true;
    value: T;
} | {
    ok: false;
    code: RuntimeBudgetCode;
    gap: string;
};
export interface RuntimeBudgetSnapshot {
    budget: MatterBudgetV1;
    cost_unit: string;
    available_steps: number;
    available_cost: number;
    held_steps: number;
    held_cost: number;
    in_flight: number;
    blocked: RuntimeBudgetCode | null;
}
export interface RuntimeBudgetActionResult {
    status: "reserved" | "observed" | "duplicate";
    /** ONLY a fresh reservation permits an actual tool action. */
    execute: boolean;
    progress: boolean;
    overrun: boolean;
}
export interface RuntimeBudgetChildResult {
    status: "reserved" | "settled" | "duplicate";
    released_steps: number;
    released_cost: number;
}
export interface RuntimeBudgetController {
    /** Call outside store readTrustedContext; it may initialize/replay/bind. */
    open(binding: RuntimeBudgetBinding): RuntimeBudgetResult<RuntimeBudgetSnapshot>;
    /** Both reads are pure: no binding, reservation, consumption or clock write. */
    snapshot(binding: RuntimeBudgetBinding): RuntimeBudgetResult<RuntimeBudgetSnapshot>;
    preflight(request: RuntimeBudgetAction): RuntimeBudgetResult<BudgetReservationResult>;
    reserve(request: RuntimeBudgetAction): RuntimeBudgetResult<RuntimeBudgetActionResult>;
    observe(request: RuntimeBudgetObservation): RuntimeBudgetResult<RuntimeBudgetActionResult>;
    /** Lost/unknown result: charge its full reserved cost, never refund/replay. */
    settleUnknown(binding: RuntimeBudgetBinding, callId: string, resultRef: string): RuntimeBudgetResult<RuntimeBudgetActionResult>;
    reserveChild(request: RuntimeBudgetChild): RuntimeBudgetResult<RuntimeBudgetChildResult>;
    /** Release unused child allowance ONLY when it has no outstanding calls. */
    settle(request: RuntimeBudgetSettlement): RuntimeBudgetResult<RuntimeBudgetChildResult>;
}
/** One controller per host authorization registry, shared across turns/cards.
 * All mutations are synchronous (no await/reentrant callback while committing).
 * No filesystem locks are acquired: the caller owns existing coordination;
 * frozen store may already own its intent lock. This is NOT a cross-process
 * budget server or a second selection/execution/DP writer. */
export declare function createRuntimeBudgetController(options: RuntimeBudgetOptions): RuntimeBudgetController;
//# sourceMappingURL=runtime-budget.d.ts.map