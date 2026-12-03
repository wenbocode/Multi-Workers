import type { PreparedBasis } from "../shared/decide-policy.ts";
import type { JsonValue, LocalExecutionRecordV1, LocalSelectionRecordV1, LocalSource } from "../shared/decision-handoff.ts";
declare const TARGET_DPS: readonly ["dp-pm-steer", "dp-auto"];
declare const INTENT_STATUSES: readonly ["prepared", "requesting", "answered", "failed", "executed"];
declare const TASK_STATUSES: readonly ["not-queued", "pending", "running", "done", "failed", "needs-clarification", "lost", "unknown"];
type TargetDp = (typeof TARGET_DPS)[number];
type IntentStatus = (typeof INTENT_STATUSES)[number];
export type FollowupTaskStatus = (typeof TASK_STATUSES)[number];
export interface BoundPmIdentity {
    role: "pm";
    key: string;
    window_id: string;
}
export interface DecisionFollowupIntent {
    schema_version: 1;
    parent_ref: string;
    parent_logical_id: string;
    parent_decision_id: string;
    parent_matter_version: string;
    target_dp: TargetDp;
    material_version: string;
    basis_version: string;
    owner_key: string;
    task_key: string | null;
    prepared_by: BoundPmIdentity;
    restricted_action: string;
    restricted_executor: string;
    status: IntentStatus;
    request_ref: string | null;
    answer: string | null;
    failure_reason: string | null;
    /** F2: the frozen NATIVE transport/effect facts of the real failed reply,
     *  retained so a later ordinary ingress can re-read them instead of inferring
     *  from the reason string. Absent/unknown keeps an unchanged failure refused. */
    effect_facts?: DecisionEffectFacts;
    /** F2/P1-01 (host-minted witness): digest THIS host minted when it wrote this
     *  failed row from a reply it observed itself. Binding value only, NEVER
     *  authority: a row whose digest does not equal this process's own observation
     *  of THIS intent is unauthenticated coordination state (unknown, no resend).
     *  A rewritten counter set, a rewritten/foreign digest or a row copied onto a
     *  path this host never wrote all fail this check. Deliberately
     *  process-lifetime: authenticating a positive across a host restart needs a
     *  signed effect token or a zero-transport lifecycle query, neither of which
     *  exists in this surface, so a restart fails closed instead of trusting a row. */
    effect_witness?: string;
    action_evidence?: string;
}
/** Obtained from the current gate, prepared material, and bound PM window. */
export type ExpectedDecisionFollowup = Pick<DecisionFollowupIntent, (typeof BINDING_FIELDS)[number]>;
declare const BINDING_FIELDS: readonly ["parent_ref", "parent_logical_id", "parent_decision_id", "parent_matter_version", "material_version", "basis_version", "target_dp", "owner_key", "task_key", "restricted_action", "restricted_executor"];
/** This scope comes from the host, never the prepared intent or a tool argument. */
type LifecycleScope = {
    projectDir: string;
    parentEvidence?: {
        pmNote: string;
        modelBasis: string;
        stageNoteEvent?: string;
    };
} | {
    isolatedTestRoot: string;
    projectId: string;
};
export type DecisionFollowupRequestResult = {
    available: true;
    request_ref: string;
    answer: string;
} | {
    available: false;
    reason: string;
    effect_facts?: unknown;
};
/** The frozen wire/effect facts of one real request result. `0` attempts and 0
 *  transport attempts with no business decision and no replay is the ONLY
 *  positive no-effect fact set; anything else (or an absent set) is unknown. */
export interface DecisionEffectFacts {
    attempts: number;
    transport_attempts: number;
    business_decisions: number;
    replayed: boolean;
}
export type FollowupFailureEffect = "known-no-effect" | "unknown";
/** Positive only for a fully retained, zero-attempt/zero-business fact set.
 *  Missing, malformed or effect-bearing facts stay the conservative unknown
 *  that the ordinary ingress keeps refusing. */
export declare function failureEffectVerdict(value: unknown): FollowupFailureEffect;
export interface DecisionFollowupResult {
    state: "not-started" | "in-progress" | "answered" | "failed" | "executed" | "blocked" | "unknown";
    reason?: string;
    request_ref?: string;
    answer?: string;
    basis_id?: string;
    request_started: boolean;
    duplicate: boolean;
    parent_released: false;
    /** F2: re-read effect verdict of an unchanged persisted failure. Never a
     *  reason-only inference; only present for a `failed` result. */
    failure_effect?: FollowupFailureEffect;
    /** Set ONLY by the discriminated local path; the DP path leaves these absent. */
    verified_source?: "dp" | "local";
    ref?: string;
    action?: string;
    evidence?: string;
    local_progress?: LocalFollowupProgress;
}
interface ResumeInput {
    intent_path: string;
    expected: ExpectedDecisionFollowup;
    bound_pm: BoundPmIdentity | null;
    observe_task: (ownerKey: string, taskKey: string | null) => FollowupTaskStatus;
    request: (intent: Readonly<DecisionFollowupIntent>) => Promise<DecisionFollowupRequestResult>;
    lifecycle?: LifecycleScope;
}
interface ExecutedInput {
    intent_path: string;
    expected: ExpectedDecisionFollowup;
    bound_pm: BoundPmIdentity | null;
    request_ref: string;
    action_evidence: string;
    lifecycle?: LifecycleScope;
}
/** Fresh managed lifecycle read for a host-produced LOCAL offer. The gate
 * snapshot alone is insufficient: the same owner's parent must have actually
 * been consumed and not completed/released. This performs no write or request. */
export declare function decisionFollowupParentCurrent(scope: LifecycleScope, expected: ExpectedDecisionFollowup, boundPm: BoundPmIdentity): boolean;
/**
 * Resume one already-prepared PM follow-up. The intent file is coordination
 * state only: the real request still goes through the injected decision client.
 * A persisted `requesting` state is deliberately unknown after a crash, because
 * the filesystem and remote request are not one transaction.
 */
export declare function resumeDecisionFollowup(input: ResumeInput): Promise<DecisionFollowupResult>;
/** Record a real, already-performed follow-up action. This never performs the
 * action and never releases the parent gate; later consumers must independently
 * validate the action evidence and gate conditions. */
export declare function markDecisionFollowupExecuted(input: ExecutedInput): Promise<DecisionFollowupResult>;
export declare const LOCAL_FOLLOWUP_PROGRESS: readonly ["selected", "executing", "verified"];
export type LocalFollowupProgress = (typeof LOCAL_FOLLOWUP_PROGRESS)[number];
/** A local coordination record carries NO DP status / request_ref / answer. */
export interface LocalFollowupIntent {
    schema_version: 1;
    source: "local";
    local_ref: string;
    local_source: LocalSource;
    parent_ref: string;
    parent_logical_id: string;
    parent_decision_id: string;
    parent_matter_version: string;
    target_dp: TargetDp;
    material_version: string;
    basis_version: string;
    owner_key: string;
    task_key: string | null;
    prepared_by: BoundPmIdentity;
    restricted_action: string;
    restricted_executor: string;
    local_progress: LocalFollowupProgress | null;
    local_action_evidence: string | null;
}
export type LocalRecordStatus = "ok" | "absent" | "corrupt" | "invalid-shape" | "refused";
/** Committed records as read by the frozen store's shape-only readers. */
export interface LocalFollowupRecords {
    selection?: LocalSelectionRecordV1;
    execution?: LocalExecutionRecordV1;
    selection_status: LocalRecordStatus;
    execution_status: LocalRecordStatus;
}
/** Independent host execution/result verifier output. NEVER a bare boolean,
 *  NEVER model text, NEVER derived from the record it is verifying. */
export interface LocalExecutionVerdict {
    verifier_ref: string;
    target_digest: string;
    observed_effect: string;
    confirmed: boolean;
}
/** CURRENT authoritative owner/claim + expected projection from the host. */
export interface LocalFollowupOwner {
    owner_key: string;
    claim_id: string;
    window_id: string;
    unique_active: boolean;
    material_digest: string;
    basis_digest: string;
    parent_decision_id: string;
}
/** Strictly separate local child state under one shared matter coordination path.
 *  The DP intent keeps its original bytes at the shared path; the local child
 *  never overwrites it and uses the SAME shared O_EXCL lock. */
export declare function localFollowupSidecarPath(sharedIntentPath: string): string;
export declare function sharedFollowupLockPath(sharedIntentPath: string): string;
export type LocalFollowupCheckpoint = "initial-lock" | "before-write" | "before-verifier" | "after-verifier" | "final-lock" | "before-save";
/** Host certificate for the CURRENT run and ACTUAL toolCallId executor. This is
 *  never derived from a stored execution record or an arbitrary JSON string. */
export interface LocalTrustedExecutorCertificate {
    current: true;
    local_ref: string;
    run_id: string;
    tool_call_id: string;
    executor: string;
}
/** Explicit provenance for a production current-offer certificate. The PM
 *  consumer recomputes both canonical digests from these host-owned values; the
 *  historical offer digest domain is never silently equated with this one. */
export interface LocalTrustedOfferProvenance {
    origin: "host-submit:FrozenOffer";
    material: Record<string, JsonValue>;
    context: Record<string, JsonValue> | null;
    preparation: Record<string, JsonValue>;
    material_fields: string[];
    basis_catalog: readonly PreparedBasis[];
    basis_material_refs: string[];
    parent_ref: string;
    parent_logical_id: string;
    parent_decision_id: string;
    parent_matter_version: string;
    identity_task_key: string;
    current_offer_id: string;
}
/** Host certificate for the CURRENT, non-superseded offer and its canonical
 *  supplied-material/catalog mapping. Digest fields here are explicitly in the
 *  same canonical domain as ExpectedDecisionFollowup.material_version /
 *  basis_version; they are NOT the historical offer's unrelated digest domain. */
export interface LocalTrustedOfferCertificate {
    current: true;
    current_by_matter: true;
    offer_id: string;
    local_ref: string;
    parent_decision_id: string;
    parent_matter_version: string;
    matter_ref: string;
    matter_version: string;
    canonical_material_digest: string;
    canonical_catalog_digest: string;
    target_dp: string;
    selected_action: string;
    selected_basis_id: string;
    basis_applies_to: string[];
    /** Present on production host certificates; the host-owned identity task_key. */
    identity_task_key?: string;
    /** Present on production host certificates; older fixture-only certificates
     *  may omit it and remain their original explicitly labelled boundary. */
    provenance?: LocalTrustedOfferProvenance;
}
export interface VerifyLocalFollowupInput {
    intent_path: string;
    expected: ExpectedDecisionFollowup;
    bound_pm: BoundPmIdentity | null;
    source: LocalSource;
    local_ref: string;
    /** Trusted boundary 1: real committed local records (frozen store readers). */
    readRecords: (ref: string, source: LocalSource, taskKey: string | null) => LocalFollowupRecords;
    /** Trusted boundary 2: independent execution/result/target verifier. */
    verifyExecution: (execution: LocalExecutionRecordV1) => LocalExecutionVerdict | undefined | Promise<LocalExecutionVerdict | undefined>;
    /** Trusted boundary 3: CURRENT live unique-active owner/claim + projection. */
    readCurrentOwner: () => LocalFollowupOwner | undefined;
    /** Shared same-matter lock; when absent the local child's own lock is used by
     *  standalone fixtures. The registered consumer MUST pass the shared lock. */
    lock_path?: string;
    /** Trusted boundary 4: authoritative parent/config/watch/source-card/worker
     *  evidence and current-offer re-read at every await/save checkpoint. */
    readCurrentSource?: (checkpoint: LocalFollowupCheckpoint) => boolean | undefined;
    /** Trusted boundary 5: current run + actual toolCallId executor certificate. */
    readTrustedExecutor?: () => LocalTrustedExecutorCertificate | undefined;
    /** Trusted boundary 6: current non-superseded offer and canonical material,
     *  context, catalog, matter/version, target, choice and basis applicability. */
    readCurrentOffer?: () => LocalTrustedOfferCertificate | undefined;
}
/** Detect duplicated JSON object members on the RAW bytes, before any parse.
 *  `JSON.parse` keeps only the LAST member of a duplicated key, so a strictly
 *  shaped parsed value can hide contradictory or evidence-bearing bytes. The
 *  local sidecar must be qualified on its original text; malformed text also
 *  refuses closed (the normal parser rejects it anyway). Nested objects and
 *  escaped/unicode key spellings are compared after JSON string decoding. */
export declare function hasDuplicateJsonMembers(raw: string): boolean;
/** Prior-association marker carried in the recovered sidecar's EXISTING
 *  `local_action_evidence` field (no shape change). It is coordination evidence
 *  ONLY: never an execution result, never a host certificate and never an
 *  authentication. It records the old locator so a locator correction does not
 *  silently discard the child's earlier association. */
export declare const PRIOR_LOCAL_ASSOCIATION_PREFIX = "prior-local-association:";
export declare function parsePriorLocalAssociation(value: string | null): string[] | undefined;
export declare function priorLocalAssociationEvidence(refs: string[]): string;
/** Strict shape-only parser for an already-read local coordination value. The
 *  exact field set is part of the contract: extra facts are not silently
 *  normalized away by a recovery path. */
export declare function parseLocalIntentValue(value: unknown): LocalFollowupIntent | undefined;
/** Verify a discriminated LOCAL successor as continuation evidence. Mirrors the
 *  DP path's two-lock ordering, atomic writes, crash/unknown handling and
 *  idempotence. It NEVER performs the business action and NEVER releases the
 *  parent gate (`parent_released` stays false throughout). */
export declare function verifyLocalFollowupEvidence(input: VerifyLocalFollowupInput): Promise<DecisionFollowupResult>;
export {};
//# sourceMappingURL=decision-followup.d.ts.map