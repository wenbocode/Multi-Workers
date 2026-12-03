/**
 * r2 decision-handoff contract, schema v1 (`design.md` §4.1..§4.5, T01).
 *
 * PURE MODULE BOUNDARY — read this before using any API below:
 *   - This file is types + classification + shape/consistency validation ONLY.
 *   - It imports NOTHING, reads no file, opens no socket, mints no authority,
 *     produces no business effect and never refreshes a budget.
 *   - `source`, `owner`, `local_ref`, `decision_id` are DATA, not capabilities.
 *   - A successful `ContractValidation` is explicitly `host_source_verified: false`.
 *     It proves the JSON shape is internally consistent; it NEVER proves that
 *     the host binding, claim, files, digests or action/result refs are real.
 *   - Real host/file verification is the job of T02 (the unique TS host writer)
 *     and T03 (the Python strict reader): current live claim/owner, lock/path,
 *     card and file digests, actual tool_call/dispatch receipts and verifier
 *     output. Those checks are deliberately NOT implemented here.
 *   - `DecisionRef` is a discriminated union; a `local_ref` is never a DP id and
 *     a string prefix never grants a source. A real parent DP is referenced by
 *     a separate `kind: "dp"` field, never by a local record's own id.
 *
 * Every exported record type is JSON-serializable (optional fields are simply
 * absent in JSON when unknown; nothing is guessed or filled in).
 */
export declare const DECISION_HANDOFF_SCHEMA_VERSION = 1;
export declare const DECISION_HANDOFF_SCHEMA_ID = "decision-handoff/v1";
export type SchemaVersion = typeof DECISION_HANDOFF_SCHEMA_VERSION;
/** Closed 13-category feedback vocabulary (`design.md` §4.1). */
export declare const FEEDBACK_CATEGORIES: readonly ["answer", "advisory", "service-unavailable", "input-gap", "uncertain-answer", "binding-invalid", "integrity-error", "authority-required", "effect-unknown", "cancelled", "budget-exhausted", "exemption", "unclassified"];
export type FeedbackCategory = (typeof FEEDBACK_CATEGORIES)[number];
export declare const EFFECT_STATES: readonly ["none", "known", "unknown"];
export type EffectState = (typeof EFFECT_STATES)[number];
/** Scope of a stop/budget fact. `user-global` can ONLY come from a host stop
 *  signal; a service timeout is `service-request` and never stops the PM. */
export declare const STOP_SCOPES: readonly ["none", "service-request", "worker-run", "matter", "pm-or-key", "user-global", "unknown"];
export type StopScope = (typeof STOP_SCOPES)[number];
export declare const PM_DISPOSITION_KINDS: readonly ["self-decide", "collect-evidence", "reconcile", "replan", "await-worker", "await-external", "stopped", "resource-limited"];
export type PmDispositionKind = (typeof PM_DISPOSITION_KINDS)[number];
export declare const PM_DISPOSITION_STATUSES: readonly ["planned", "running", "observed", "superseded", "waiting", "stopped"];
export type PmDispositionStatus = (typeof PM_DISPOSITION_STATUSES)[number];
export declare const TOOL_NAMES: readonly ["read", "find", "grep", "ls", "bash", "write", "edit", "dispatch"];
export type ToolName = (typeof TOOL_NAMES)[number];
export declare const READ_ONLY_TOOLS: readonly ToolName[];
export declare const LOCAL_SOURCES: readonly ["pm", "worker-local"];
export type LocalSource = (typeof LOCAL_SOURCES)[number];
/** A local record must NEVER carry any of these DP facts. This is a schema
 *  list, not an authorization list: readers must reject these keys verbatim. */
export declare const FORBIDDEN_LOCAL_DP_FIELDS: readonly string[];
/** Transport reason vocabulary frozen by the existing Python service. Unknown
 *  reasons are NOT in this map and are classified `unclassified` with the raw
 *  text preserved — never folded into `authority-required`. */
export declare const TRANSPORT_REASON_CATEGORIES: Readonly<Record<string, FeedbackCategory>>;
export type JsonValue = string | number | boolean | null | JsonValue[] | {
    [key: string]: JsonValue;
};
/** Recursive, cycle-safe JSON-value guard. Untrusted input is always `unknown`. */
export declare function isJsonValue(value: unknown, seen?: Set<object>): value is JsonValue;
export interface ContractIssue {
    field: string;
    rule: string;
}
/** Every success is `host_source_verified: false`. Every failure is a
 *  fillable shape/consistency gap (`authority_required: false`): a missing
 *  budget or material is never fabricated into a human-authority question. */
export type ContractValidation<T> = {
    ok: true;
    layer: string;
    value: T;
    verification: "shape-only";
    host_source_verified: false;
} | {
    ok: false;
    layer: string;
    issues: ContractIssue[];
    gaps: string[];
    authority_required: false;
};
export type HostRole = "pm" | "coding" | "research" | "review" | "unknown";
/** `owner` is resolved by the calling host. Absent = owner-unbound; a model
 *  parameter can never set it. `binding_version` is a host snapshot marker used
 *  to reject stale bindings; it is not an authorization token. */
export interface HostBinding {
    role: HostRole;
    owner?: string;
    claim_id?: string;
    key?: string;
    task_key?: string;
    run_id?: string;
    binding_version: string;
    observed_at: string;
}
/** A real, host-observed external authority gap (policy check), not p0 text. */
export interface AuthorityFact {
    policy_ref: string;
    condition: string;
}
/** A real, host-observed business exemption (e.g. signoff=disable config). */
export interface ExemptionFact {
    config_ref: string;
    kind: "signoff-disabled" | "dp-disabled" | "transport-unconfigured";
}
export type StopSignalKind = "user-stop" | "parent-cancel" | "worker-deadline" | "key-budget" | "service-timeout";
export interface StopSignal {
    signal_ref: string;
    kind: StopSignalKind;
}
/** Service-budget and task-budget exhaustion are separate facts. */
export interface BudgetExhaustionFact {
    budget_ref: string;
    scope: "service" | "task";
}
/** Trusted host snapshot supplied by the caller, never by the model. */
export interface HostFacts {
    binding: HostBinding;
    authority_gap?: AuthorityFact;
    exemption?: ExemptionFact;
    stop_signals?: StopSignal[];
    budget_facts?: BudgetExhaustionFact[];
    effect_unknown?: {
        action_ref: string;
    };
}
export declare function stopScopeForSignal(kind: StopSignalKind): StopScope;
export declare function stopScopeForBudgetFact(scope: BudgetExhaustionFact["scope"]): StopScope;
/** Shape-only validation of a host binding snapshot. It does NOT check that
 *  the claim/owner is live: that is T02/T03's real host verification. */
export declare function parseHostBinding(value: unknown): ContractValidation<HostBinding>;
export interface DpDecisionRef {
    kind: "dp";
    decision_id: string;
}
export interface LocalDecisionRef {
    kind: "local";
    local_ref: string;
}
export type DecisionRef = DpDecisionRef | LocalDecisionRef;
export declare function isDecisionRef(value: unknown): value is DecisionRef;
export declare function parseDecisionRef(value: unknown): ContractValidation<DecisionRef>;
export interface FeedbackEnvelope {
    /** Host-minted reference for this feedback record (never model-generated). */
    feedback_ref: string;
    matter_ref?: string;
    origin?: string;
    stage?: string;
    evidence_refs?: string[];
}
export interface FeedbackInput {
    envelope: FeedbackEnvelope;
    /** Trusted host snapshot; the untrusted observation is `raw`. */
    host: HostFacts;
    /** Verbatim, untrusted observation (transport reply / CLI / UI / worker). */
    raw: unknown;
}
export interface DecisionFeedback {
    schema_version: SchemaVersion;
    feedback_ref: string;
    matter_ref?: string;
    origin?: string;
    stage?: string;
    evidence_refs?: string[];
    category: FeedbackCategory;
    /** Verbatim reason text. Never truncated, even for oversize transport. */
    raw_reason?: string;
    /** Full untrusted payload when it is a JSON value; verbatim, not truncated. */
    raw_payload?: JsonValue;
    escalated_reason?: string;
    disable_scope?: string;
    confidence?: number;
    /** From `host.binding` only, never from a model `owner` field. */
    owner?: string;
    /** The available trusted binding snapshot; absent when host cannot supply. */
    binding?: HostBinding;
    /** Names of missing/unknowable fields, never guessed values. */
    gaps?: string[];
    effect_state: EffectState;
    stop_scope: StopScope;
    stop_signal_ref?: string;
    authority_fact?: AuthorityFact;
    exemption_fact?: ExemptionFact;
    budget_fact?: BudgetExhaustionFact;
    transport_oversize?: boolean;
    /** Model text claims (p0 / authority / stop) preserved by name, never
     *  promoted to host facts, external authority or a global stop. */
    untrusted_signals?: string[];
}
/** Classify ANY feedback. Reception requires only a real input/error plus the
 *  owner/matter clues the host actually has; it never requires a legal claim or
 *  a complete business envelope (design §4.3 layer 1).
 *
 *  Host facts dominate model text: `authority-required`, `exemption`,
 *  `cancelled`, `budget-exhausted` and `user-global` can only come from
 *  `HostFacts`. A service timeout stays `service-request`; p0 text stays an
 *  untrusted signal. Unknown reasons keep their raw text and are `unclassified`,
 *  never folded into `authority-required`. */
export declare function classifyDecisionFeedback(input: FeedbackInput): DecisionFeedback;
/** Pure shape check of an untrusted `DecisionFeedback` JSON value. Success
 *  means "well-formed v1 shape", NOT "verified host source". */
export declare function parseDecisionFeedback(value: unknown): ContractValidation<DecisionFeedback>;
export interface DispositionAction {
    tool: ToolName;
    scope_ref: string;
    read_only: boolean;
}
/** Host-declared legal tool scope for one disposition (whitelist + write face). */
export interface ToolScope {
    tools: readonly ToolName[];
    scope_ref: string;
    read_only: boolean;
}
export interface PmDisposition {
    schema_version: SchemaVersion;
    disposition_ref: string;
    feedback_ref: string;
    matter_ref: string;
    kind: PmDispositionKind;
    /** From the trusted host snapshot, never model self-report. */
    owner: string;
    binding: HostBinding;
    goal_ref: string;
    gap_refs: string[];
    basis_refs?: string[];
    planned_action: DispositionAction;
    expected_result: string;
    result_consumer: string;
    budget_ref: string;
    status: PmDispositionStatus;
}
export interface CollectEvidenceInput {
    disposition_ref: string;
    feedback_ref: string;
    matter_ref: string;
    goal_ref: string;
    host: HostFacts;
    tool_scope: unknown;
    planned_action: unknown;
    gap_refs: unknown;
    basis_refs?: unknown;
    expected_result: string;
    result_consumer: string;
    /** Parent matter budget. A complete business basis_catalog is NOT required. */
    budget: unknown;
}
/** Layer 2: collect-evidence / coordination. Requires a legal host owner,
 *  a known goal, a legal tool scope and a parent budget. It deliberately does
 *  NOT require complete business material/preparation/basis — a missing final
 *  conclusion envelope never forbids ordinary evidence collection (§4.3). */
export declare function validateCollectEvidenceDisposition(input: CollectEvidenceInput): ContractValidation<PmDisposition>;
export declare function parsePmDisposition(value: unknown): ContractValidation<PmDisposition>;
export interface MaterialEnvelope {
    material_ref: string;
    fields: Record<string, JsonValue>;
    digest: string;
    evidence_refs: string[];
}
export interface BasisCatalogEntry {
    id: string;
    text: string;
    material_refs: string[];
    applies_to: string[];
}
export interface PreparationEnvelope {
    prepared_at: string;
    digest: string;
    basis_catalog: BasisCatalogEntry[];
}
export interface CandidateEnvelope {
    version: string;
    ids: string[];
}
/** A selection is a PLAN, not an execution: `action_state` is `planned`,
 *  `business_completed` is false, and it carries NO action/result facts. */
export interface LocalSelectionRecordV1 {
    schema_version: SchemaVersion;
    kind: "local-selection";
    origin: "local-decision";
    source: LocalSource;
    local_ref: string;
    /** A real parent DP is referenced only by this separate discriminated ref. */
    parent_decision_ref?: DpDecisionRef;
    feedback_ref?: string;
    matter_ref: string;
    host_binding: HostBinding;
    matter_version: string;
    material_digest: string;
    basis_digest: string;
    selected_action: string;
    selected_basis_id: string;
    budget_ref: string;
    action_state: "planned";
    business_completed: false;
    result_consumer?: string;
    created_at: string;
}
/** Formed ONLY by the later host writer after an actual tool/dispatch/object
 *  effect and a target verifier. Never from a PM self-report. */
export interface LocalExecutionRecordV1 {
    schema_version: SchemaVersion;
    kind: "local-execution";
    origin: "local-decision";
    source: LocalSource;
    local_ref: string;
    host_binding: HostBinding;
    action_ref: string;
    result_ref: string;
    executor: string;
    target_digest: string;
    observed_effect: string;
    effect_state: "known" | "unknown";
    verified_by: string;
    budget_ref: string;
    created_at: string;
}
export declare const LOCAL_SELECTION_FIELDS: readonly ["schema_version", "kind", "origin", "source", "local_ref", "parent_decision_ref", "feedback_ref", "matter_ref", "host_binding", "matter_version", "material_digest", "basis_digest", "selected_action", "selected_basis_id", "budget_ref", "action_state", "business_completed", "result_consumer", "created_at"];
export declare const LOCAL_EXECUTION_FIELDS: readonly ["schema_version", "kind", "origin", "source", "local_ref", "host_binding", "action_ref", "result_ref", "executor", "target_digest", "observed_effect", "effect_state", "verified_by", "budget_ref", "created_at"];
export interface LocalBusinessSelectionInput {
    local_ref: string;
    source: unknown;
    host: HostFacts;
    feedback_ref?: string;
    parent_decision_ref?: unknown;
    matter_ref: string;
    matter_version: string;
    /** Untrusted shapes go through type guards; `unknown`, never `any`. */
    material: unknown;
    preparation: unknown;
    candidates: unknown;
    selected_action: string;
    selected_basis_id: string;
    budget: unknown;
    result_consumer?: string;
    created_at: string;
}
/** Layer 3: a complete local business selection requires the applicable
 *  complete material, an independently prepared basis catalog, the CURRENT
 *  candidate set, a basis that applies to the chosen action and a valid host
 *  binding. A transport oversize flag is NOT proof of material completeness. */
export declare function validateLocalBusinessSelection(input: LocalBusinessSelectionInput): ContractValidation<LocalSelectionRecordV1>;
/** Strict shape check of an untrusted local selection JSON row. Rejects a
 *  selection that smuggles execution facts or any DP field. */
export declare function parseLocalSelectionRecord(value: unknown): ContractValidation<LocalSelectionRecordV1>;
/** Strict shape check of a local execution row. A record without real
 *  action/result refs (i.e. a selection) is rejected. */
export declare function parseLocalExecutionRecord(value: unknown): ContractValidation<LocalExecutionRecordV1>;
/** Compare a parsed local selection against the CURRENT host snapshot. This is
 *  shape/consistency only (stale binding, owner/role drift, stop/authority
 *  facts); it NEVER proves the snapshot is a real live host. T02/T03 must do
 *  the actual host/file verification. */
export declare function compareLocalSelectionToHost(record: LocalSelectionRecordV1, current: HostFacts): ContractValidation<LocalSelectionRecordV1>;
/** Explicit FINITE budget. Every number comes from the real task card / run
 *  state (`source_refs`); there is no default, no Infinity and no implicit
 *  unlimited value. `parent_matter_ref` ties child work to the same matter. */
export interface MatterBudgetV1 {
    schema_version: SchemaVersion;
    budget_ref: string;
    matter_ref: string;
    parent_matter_ref?: string;
    deadline: string;
    max_steps: number;
    no_progress_limit: number;
    remaining_cost: number;
    steps_consumed: number;
    cost_consumed: number;
    no_progress_count: number;
    source_refs: string[];
}
export declare const MATTER_BUDGET_FIELDS: readonly ["schema_version", "budget_ref", "matter_ref", "parent_matter_ref", "deadline", "max_steps", "no_progress_limit", "remaining_cost", "steps_consumed", "cost_consumed", "no_progress_count", "source_refs"];
/** Shape/consistency check. A missing budget returns fillable gaps and
 *  `authority_required: false` — never a fabricated human-authority question. */
export declare function validateMatterBudget(value: unknown): ContractValidation<MatterBudgetV1>;
export type BudgetRefreshReason = "new-turn" | "new-trigger" | "route" | "child-card" | "worker-restart";
/** Input contract for a continuation attempt. The caller must pass the SAME
 *  parent budget; this module never mints or refreshes one. */
export interface BudgetRefreshAttempt {
    reason: BudgetRefreshReason;
    matter_ref: string;
    child_matter_ref: string;
    proposed_budget: MatterBudgetV1;
}
export interface BudgetContinuation {
    allowed: boolean;
    reason: "unchanged" | "budget-increase" | "deadline-extended" | "counter-reset" | "parent-mismatch" | "budget-exhausted" | "invalid-now" | "invalid-budget" | "identity-mismatch";
    issues: ContractIssue[];
    /** Always false: new turn / trigger / route / child never refresh budget. */
    budget_refreshed: false;
}
/** Reject any attempt to rebind the parent budget, change its matter/parent
 *  association, increase a limit/allowance, reset counters, or submit
 *  malformed / non-finite values. Both budgets are shape-validated BEFORE any
 *  numeric comparison, so NaN/Infinity/strings cannot slip through a false
 *  comparison. `now` is caller-supplied so this stays pure (no clock reads).
 *  Exhausted parents yield no new child action; always budget_refreshed=false. */
export declare function evaluateBudgetContinuation(parent: MatterBudgetV1, attempt: BudgetRefreshAttempt, now: string): BudgetContinuation;
/** Inputs/outputs only. T02/T06 perform the real atomic reservation under the
 *  shared intent lock; this pure module never reserves or spends anything. */
export interface BudgetReservationRequest {
    parent_budget_ref: string;
    matter_ref: string;
    child_matter_ref: string;
    requested_steps: number;
    requested_cost: number;
    lock_ref: string;
}
export interface BudgetReservationResult {
    granted: boolean;
    reserved_steps: number;
    reserved_cost: number;
    child_budget_ref?: string;
    remaining_after_steps: number;
    remaining_after_cost: number;
    reason: "granted" | "budget-exhausted" | "insufficient-remaining" | "parent-mismatch" | "lock-unverified";
}
export declare function parseBudgetReservationRequest(value: unknown): ContractValidation<BudgetReservationRequest>;
export declare function parseBudgetReservationResult(value: unknown): ContractValidation<BudgetReservationResult>;
export declare const SCHEMA_V1: {
    readonly id: "decision-handoff/v1";
    readonly schema_version: 1;
    readonly records: readonly ["decision-feedback", "pm-disposition", "local-selection", "local-execution", "matter-budget"];
    readonly feedback_categories: readonly ["answer", "advisory", "service-unavailable", "input-gap", "uncertain-answer", "binding-invalid", "integrity-error", "authority-required", "effect-unknown", "cancelled", "budget-exhausted", "exemption", "unclassified"];
    readonly effect_states: readonly ["none", "known", "unknown"];
    readonly stop_scopes: readonly ["none", "service-request", "worker-run", "matter", "pm-or-key", "user-global", "unknown"];
    readonly pm_disposition_kinds: readonly ["self-decide", "collect-evidence", "reconcile", "replan", "await-worker", "await-external", "stopped", "resource-limited"];
    readonly pm_disposition_statuses: readonly ["planned", "running", "observed", "superseded", "waiting", "stopped"];
    readonly local_sources: readonly ["pm", "worker-local"];
    readonly forbidden_dp_fields: readonly string[];
    readonly local_selection_fields: readonly ["schema_version", "kind", "origin", "source", "local_ref", "parent_decision_ref", "feedback_ref", "matter_ref", "host_binding", "matter_version", "material_digest", "basis_digest", "selected_action", "selected_basis_id", "budget_ref", "action_state", "business_completed", "result_consumer", "created_at"];
    readonly local_execution_fields: readonly ["schema_version", "kind", "origin", "source", "local_ref", "host_binding", "action_ref", "result_ref", "executor", "target_digest", "observed_effect", "effect_state", "verified_by", "budget_ref", "created_at"];
    readonly matter_budget_fields: readonly ["schema_version", "budget_ref", "matter_ref", "parent_matter_ref", "deadline", "max_steps", "no_progress_limit", "remaining_cost", "steps_consumed", "cost_consumed", "no_progress_count", "source_refs"];
    readonly decision_ref_kinds: readonly ["dp", "local"];
    readonly verification_scope: "shape-only";
    readonly host_source_verified: false;
};
//# sourceMappingURL=decision-handoff.d.ts.map