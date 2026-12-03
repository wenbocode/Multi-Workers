/** Registered PM/worker decision tools. One stdin envelope carries business
 * material, the independently prepared basis catalog, optional context and local
 * identity. Only the generated active entries and the registering window's role
 * can reach the service. A valid reply records consumption. Explicit receipts
 * describe subsequent actions. Signing uses its single dedicated writer. */
import { type TLiteral, Type } from "typebox";
import type { ExtensionAPI } from "../../../core/extensions/types.ts";
import { type DecideConfigFacts, type DecisionPreparation, type MaterialIssue, type MaterialReferenceIssue, type PmClaimReason, type PreparedBasis, validateDecisionMaterial } from "../shared/decide-policy.ts";
import { type DecisionFeedback, type ExemptionFact, type HostBinding, type HostFacts } from "../shared/decision-handoff.ts";
export { validateDecisionMaterial };
export type { MaterialIssue, MaterialValidation } from "../shared/decide-policy.ts";
import { type DecisionInputDiagnostics } from "./decision-input-diagnostics.ts";
import { type TaskStateSnapshot } from "./decision-task-state.ts";
import { resolvePmGateRoute } from "./gate-route.ts";
import type { SubmitDecisionHostHandle, SubmitOfferMetadata } from "./host-submit.ts";
/** Registered tool name (referenced by `activeToolsForType` wiring in index.ts). */
export declare const ASK_DECISION_TOOL = "ask_decision";
/** The receipt op: the asking agent records what it ACTUALLY did with a
 * selection (`executed`) and when this round of handling is done (`settled`).
 * It never records on the model's return alone (AC-014). */
export declare const DECISION_RECEIPT_TOOL = "decision_receipt";
/** Hard client-side wall for one `mw decide run` child (design D-017/D-006). */
export declare const ASK_DECISION_TIMEOUT_MS = 20000;
/** Same-dp blocks inside one turn before the tool loop is terminated. */
export declare const ASK_DECISION_MAX_BLOCKED_PER_TURN = 2;
/** The only failure action the model is ever told about (spec §5.1 fail-closed). */
export declare const ASK_DECISION_BLOCKED_ACTION = "blocked-ask-human";
/** Client-side canonical state budget for the LEGACY structured path only
 * (spec AC-013 / §5.4). Same number as the structured-input contract, taken
 * from it instead of restated here.
 *
 * It deliberately does NOT gate business material: the four material dps
 * (dp1/dp2/dp3/dp25) are bounded by the single published authority,
 * `decision_points.MAX_STATE_BYTES` (8192B), which refuses the WHOLE material
 * with zero POST and never truncates it. Mirroring that number here would be a
 * second authority, and lowering it would silently shrink real task material
 * the service already accepted (T08 gap 1). */
export declare const ASK_DECISION_MAX_STATE_BYTES = 2000;
/** IDs and per-entry eligibility follow the generated Python contracts. */
export declare const ASK_DECISION_DP_IDS: string[];
export type AskDecisionDpId = string;
export declare const ASK_DECISION_ENFORCED_STATE_DP_IDS: string[];
/** Frozen transport reasons (`decision.py:REASON_CODES`). A reason outside this
 * set is normalised to `upstream-error` exactly like `decision.py` does. */
export declare const ASK_DECISION_PYTHON_REASONS: ReadonlySet<string>;
/** TS-local refusal reasons (never produced by the Python service; the T-04
 * precedent D-028 keeps them distinct from the frozen 8-value set). */
export declare const ASK_DECISION_REASON_INPUT_INCOMPLETE = "input-incomplete";
export declare const ASK_DECISION_REASON_INPUT_OVERSIZE = "input-oversize";
/** Fixed phrase every unavailable payload carries (spec AC-005: no default
 * action, no guessing). */
export declare const ASK_DECISION_GUESS_DIRECTIVE = "\u4E0D\u8981\u81EA\u884C\u731C\u6D4B";
/** Stable machine reason carried ONLY by a local claim/key-binding refusal.
 *  PmClaimReason comes from the single inspectPmClaim pass; the two extra codes
 *  are the tool's own worker/role identity branches (never a PM claim reason,
 *  so a non-PM window is never told to re-claim or wait for a PM claim). */
export type ClaimDiagnosisReason = PmClaimReason | "worker-key-mismatch" | "unknown-role";
/** Independent, OPTIONAL diagnosis attached only to the ask/receipt claim
 *  refusals. It never enters the model material or metadata schema. */
export interface ClaimDiagnosis {
    reason: ClaimDiagnosisReason;
    message: string;
    recovery: string;
}
/** Structured result of one boundKey call: the gate value plus the diagnosis
 *  produced by the SAME single read. Diagnosis is present exactly when the
 *  binding was refused (key === undefined); success carries no diagnosis leak. */
export type BoundKeyResult = {
    key: string;
    owner?: string;
    diagnosis?: undefined;
} | {
    key: undefined;
    owner?: undefined;
    diagnosis: ClaimDiagnosis;
};
/** Common safety constraints reused by every reason-specific diagnosis: no
 *  foreign owner/key list, no absolute path, no raw exception, no extra
 *  MATERIAL field and no local recovery action. The two index-level reasons
 *  keep their separate, precise unknown boundaries below; `meta.key` is named
 *  only to say it is NOT a material field to add. */
export declare const CLAIM_DIAGNOSIS_MESSAGE: string;
/** PM reasons stop this round and wait for human coordination. This is human
 *  guidance only; the diagnosis never performs a reclaim or an index write. */
export declare const CLAIM_DIAGNOSIS_RECOVERY: string;
/** The real initiating role of a decision (lowercase: the vocabulary of the
 * Python lifecycle writer `decision_lifecycle.INITIATOR_ROLES`). The role is
 * structural — taken from the window that registered the tool, never from a
 * model-supplied parameter. */
export type DecisionToolRole = "pm" | "coding" | "research" | "review";
/** `unknown` is the honest role of a worker whose card cannot be read; Python
 * accepts it (`INITIATOR_ROLES`) and it never impersonates the PM. */
export type DecisionInitiatorRole = DecisionToolRole | "unknown";
export declare const ASK_DECISION_PM_ONLY_DP_IDS: string[];
export declare const ASK_DECISION_MATERIAL_DP_IDS: string[];
/** dp3 native dynamic-choice protocol (`decision_points.dynamic_choices_value_error`). */
export declare const DP3_ID = "dp3-worker-clarify";
export declare const DP3_HANDLING_MIN_OPTIONS = 2;
export declare const DP3_HANDLING_MAX_OPTIONS = 5;
export declare const DP3_HANDLING_LABEL_MAX = 80;
/** TS-local refusal reasons (never produced by the Python service, D-028). */
export declare const ASK_DECISION_REASON_ROLE_FORBIDDEN = "role-forbidden";
export declare const ASK_DECISION_REASON_UNKNOWN_DECISION = "unknown-decision";
export declare const ASK_DECISION_REASON_UNKNOWN_ACTION = "unknown-action";
/** Record version of the local envelope (design §4.1; T02's
 * `decision_lifecycle.RECORD_VERSION`). The meta never reaches the model. */
export declare const DECISION_RECORD_VERSION = 2;
export type AskDecisionMode = "auto" | "suggest";
/** `answers` is the registry question set echoed by the service: question id →
 * `{value, confidence?}`. Mutable JSON only. */
export type AskDecisionAnswers = Record<string, {
    value: unknown;
    confidence?: number | null;
}>;
/** The native choice resolved back to the candidate the ORIGINAL asker sent.
 * `label`/`description` are present only when this tool holds the candidate
 * list itself (dp3's `handling_options`); dp2/dp25 labels stay in the Python
 * registry and are never re-declared here. */
export interface DecisionSelection {
    question: string;
    id: string;
    label?: string;
    description?: string;
}
/** One feedback fact this consumer actually wrote / failed to write (AC-014). */
export interface DecisionFeedbackResult {
    stage: "consumed" | "executed" | "settled";
    /** The writer's own verdict. `written`/`duplicate` are recorded facts (a
     * duplicate is the SAME event replayed, never a second row); `failed` means
     * the ledger holds no fact for this stage. */
    status: "written" | "duplicate" | "failed";
    /** The writer's `recorded` flag, taken verbatim from its `--json` receipt. */
    recorded: boolean;
    reason?: string;
}
/** The two machine-readable dp-QG diagnoses; an unknown code is dropped. */
declare const QG_BALLOT_NOTICE_CODES: readonly ["qg-independent-review-required", "qg-review-incomplete"];
export type QgBallotNoticeCode = (typeof QG_BALLOT_NOTICE_CODES)[number];
/** A dp-QG conclusion withheld from the ballot, with its concrete reason.
 * Diagnosis only: it never changes `available`, `answers` or the receipt. */
export interface QgBallotNotice {
    code: QgBallotNoticeCode;
    withheld: string[];
    eligible: string[];
    reason: string;
}
/** mw-dp-auto-redesign: the fixed three-field conclusion on a successful
 * minimal dp-auto request. `rationale` is the selected prepared basis (the
 * candidate's own stated consequence), never free-form model prose. */
export interface AutoDecisionResult {
    selection: string;
    rationale: string;
    next: string;
}
export interface AskDecisionAvailable {
    available: true;
    decision_id: string;
    /** The child's execution mode. Omitted on the dp25 sign path: `decide sign`
     * has no mode verdict, and inventing one here would misreport authority. */
    mode?: AskDecisionMode;
    acted: boolean;
    answers: AskDecisionAnswers;
    confidence_source: string;
    latency_ms: number;
    /** Set on the prepared material path: the exact candidate the selection names. */
    selection?: DecisionSelection;
    basis?: PreparedBasis;
    /** Set on the prepared material path: the automatic `consumed` write result. */
    feedback?: DecisionFeedbackResult;
    /** Only dp-auto: the fixed three-field conclusion (mw-dp-auto-redesign). */
    decision_result?: AutoDecisionResult;
    /** Set on the dp25 path: the sign CLI's own receipt (one judgment, real
     * sign-off write or a concrete PM/user handoff). */
    signoff?: DecisionSignoffResult;
    /** T04A: the frozen T01 classification of THIS result. Independent of the
     * typed `feedback` lifecycle result above; never overwrites consumed/executed/
     * settled facts. Present on every public ask result. */
    decision_feedback?: DecisionFeedback;
    /** True only when an identical matter was already answered/failed and the
     * cached frozen feedback is replayed instead of sending a new DP request. */
    matter_suppressed?: true;
    /** Set only when dp-QG withheld `pass`: `qg-review-incomplete` when the
     *  PM's own review is missing or has non-met criteria, otherwise
     *  `qg-independent-review-required` when no current independent AC/VC
     *  evidence is bound to the same key. Passed through verbatim from
     *  `mw decide run --json`; absent on every other path. */
    ballot_notice?: QgBallotNotice;
}
/** The dp25 sign CLI's receipt, mapped 1:1 (no derived success).
 *
 * `status` is the CLI's `signoff_status`: `written`/`existing` mean the
 * `evidence/review/sign-final.md` file really validates for this
 * `logical_id`; `not-required` means continue/user-confirm wrote no file;
 * `failed`/`invalid-existing`/`disabled` are reported as-is. */
export interface DecisionSignoffResult {
    status: "written" | "existing" | "not-required" | "failed" | "invalid-existing" | "disabled";
    path?: string;
    /** Always 0: the one judgment IS the sign-off (no second approval). */
    second_approval: number;
    /** The persisted dp25 result record status (`written`/`existing`/`failed:*`). */
    record_status?: string;
    /** False when the CLI replayed an existing result instead of calling the
     * model (a retry of the same logical id). */
    model_called?: boolean;
    /** The lifecycle feedback aggregate the CLI recorded (`recorded`/`partial`/...). */
    feedback_status?: string;
    feedback_stages?: Array<{
        stage?: string | null;
        status?: string | null;
        event_id?: string | null;
    }>;
    problems?: string[];
    /** continue/user-confirm: the concrete next step for the PM or the user. */
    handoff?: {
        owner?: string;
        kind?: string;
        signoff_writes?: number;
        instruction?: string;
    };
}
export interface AskDecisionUnavailable {
    available: false;
    unavailable: string;
    action: typeof ASK_DECISION_BLOCKED_ACTION | "pm-select-type" | "repair-material" | "decide-locally";
    /** Whether a tool-side fallback knows if the decision request was sent. */
    transport?: ReturnType<typeof dpAutoLocalResult>["transport"];
    /** The child's own escalation verdict (`decision_points.ESCALATED_REASONS`,
     * 7 values) passed through verbatim. `unavailable` keeps the frozen legacy
     * transport vocabulary; the two coexist, neither is folded into the other
     * (D-021 / `_DECIDE_RUN_REASON_MAP`). */
    escalated_reason?: string;
    /** State fields the registry requires and this call site could not supply
     * (names only, L0). Only present on a zero-spawn `input-incomplete` refusal. */
    missing_fields?: string[];
    /** Registry-owned validation rules/counts for locally refused material.
     * Present-but-invalid values are not reported as missing fields. */
    material_issues?: MaterialIssue[];
    /** Independent diagnosis for a LOCAL claim/key-binding refusal only. Never
     * present on the default unavailable payload or the pm-select-type path. */
    claim_diagnosis?: ClaimDiagnosis;
    /** T04A: the frozen T01 classification of THIS result, including verbatim
     * `raw_reason` captured before frozen-transport normalisation. */
    decision_feedback?: DecisionFeedback;
    /** True only on a same-matter replay (no new DP request was sent). */
    matter_suppressed?: true;
    input_diagnostics?: DecisionInputDiagnostics;
    preparation_status?: "needs-evidence" | "equivalent" | "needs-review";
    /** A validated dp-QG ballot diagnosis from the failed request's reply. */
    ballot_notice?: QgBallotNotice;
    original_blocked_event_id?: string;
}
export type AskDecisionPayload = AskDecisionAvailable | AskDecisionUnavailable;
/** Result of one tool attempt: the payload plus the exact text handed back. */
export interface AskDecisionOutcome {
    payload: AskDecisionPayload;
    /** Single-line JSON, plus the fixed directive line when unavailable. */
    text: string;
    /** False means the tool refused before any spawn (unregistered dp /
     * structurally incomplete state). Never a local authorization verdict. */
    spawned: boolean;
    /** The local envelope meta this call minted (material path only). It is the
     * join key of every feedback row and is NEVER handed to the model. */
    meta?: DecisionToolMeta;
    /** A started local action whose child exited before returning a result. */
    unconfirmedAction?: string;
    /** The host could not confirm that the reconciliation hold was saved. */
    reconciliationStatus?: Record<string, unknown>;
    /** INTERNAL ONLY. The verbatim untrusted observation captured BEFORE
     * `unavailable()` normalises a child reason into the frozen transport
     * vocabulary. Never serialised into the payload or the model text. */
    observation?: DecisionFeedbackObservation;
    /** T04A: the frozen T01 classification of this result. It lives on the
     * outcome (NOT inside the legacy `payload`), so the frozen D-036 payload
     * shape, its exact-key tests and the DP receipt join stay byte-identical.
     * The registered tool exposes it in `details` and as the second text line. */
    decision_feedback?: DecisionFeedback;
}
/** One real host-observed feedback source/stage. `raw` is verbatim data
 *  (child JSON, child stdout text or a local refusal fact), never model text
 *  promoted to an authority/stop fact. */
export interface DecisionFeedbackObservation {
    origin: string;
    stage: string;
    raw: unknown;
    evidenceRefs?: string[];
    /** A real host business exemption (signoff=disable), never a service fault. */
    exemption?: ExemptionFact;
    /** Set only when a structured service reply carried a missing, empty,
     *  non-string or unknown reason and was folded to `upstream-error`. The
     *  verbatim reply stays in `raw` for diagnosis; this flag stops the folded
     *  value from buying the legacy PM type-handoff permission. Internal only. */
    reasonFolded?: boolean;
}
/** Trusted host context for one public ask. `binding` is built ONLY from this
 *  window's live claim or its worker task/run record; model-supplied owner/p0/
 *  stop text can never enter `host`. `host.stop_signals`/`budget_facts` is a
 *  typed T06 connection point for real cancellation/budget signals; T04A
 *  leaves it absent by default and never invents a stop or a budget. */
/** Host-only typed PM stage coordinates. A model parameter can never mint one. */
export interface DecisionStageIdentity {
    key: string;
    claimId: string;
    stageId: string;
    scopeRef: string;
    matterRef: string;
    grantDigest: string;
}
export interface DecisionHostContext {
    host: HostFacts;
    binding: HostBinding;
    /** Stable matter identity: real binding coordinates + substantive request
     * facts + the frozen contract/mode version. Never includes trigger or turn. */
    matterRef: string;
    origin: string;
    stage: string;
    /** Verified PM stage source, when this window owns a real admitted stage. */
    stageSource?: DecisionStageIdentity;
}
/** Config facts reader (unit-injectable). Production uses the real reader. */
export type DecideConfigReader = (dp: string, projectDir: string) => DecideConfigFacts;
/** Real production reader: `readDecidePolicy` (the dispatch path's existing
 *  `.mw/decide.json` switch) plus the read-only per-dp/signoff facts from
 *  decide-policy's own `readJsonRecord` chain. A disagreement can only make a
 *  transport fact more conservative, never silently "on". */
export declare const readRealDecideConfigFacts: DecideConfigReader;
/** Matter digest: the dedup key AND `matter_ref`. `trigger` and turn are
 *  deliberately absent, so neither can buy another DP request or more scope
 *  budget. A genuinely changed material/preparation/context re-prepares. */
export declare function decisionMatterRef(parts: Record<string, unknown>): string;
/** The frozen contract/mode version of this public entry (T01 schema + the
 *  local envelope record version). It is part of every matter identity. */
export declare function decisionMatterVersion(): string;
/** Attach the frozen T01 classification to a public ask result. `raw` is the
 *  verbatim pre-normalisation observation when one exists; otherwise the local
 *  payload itself is the honest raw fact (nothing was lost upstream). The text
 *  suffix (directives/diagnosis) is preserved byte-for-byte. */
export declare function attachDecisionFeedback(outcome: AskDecisionOutcome, context: DecisionHostContext, observation?: DecisionFeedbackObservation): AskDecisionOutcome;
/** mw-dp-auto-redesign: dp-auto's window observation is host-derived, never a
 * PM tool parameter. The PM cannot forge the latest assistant output. */
export declare const WINDOW_EXCERPT_MAX_CHARS = 4000;
export declare const WINDOW_EXCERPT_MAX_BYTES = 16000;
export declare function boundedWindowExcerpt(value: string | undefined): string | undefined;
/** Latest assistant text from the real session branch; no second evidence search. */
export declare function hostWindowExcerpt(ctx: unknown): string | undefined;
/** Add the host observation to dp-auto's material. A PM-written value is
 * refused by the tool's execute path before this function is called. */
export declare function dpAutoHostMaterial(material: unknown, excerpt: string | undefined): Record<string, unknown>;
/** The protocol adapter, not a second PM-authored layer: one prepared basis per
 * PM-written candidate. No model_context, auto_comparison, terminology or
 * enumeration is invented; the existing prepared-request engine stays intact. */
export declare function dpAutoHostPreparation(material: unknown): DecisionPreparation | undefined;
/** Accept only the frozen dp-QG notice shape from a child reply. An unknown
 *  code or a malformed field is dropped rather than guessed into a claim. */
export declare function parseQgBallotNotice(value: unknown): QgBallotNotice | undefined;
/** True for the active IDs the tool exposes (and therefore for every id Python can
 * resolve); the enum itself is pinned to `DP_REGISTRY` by the suite. */
export declare function isRegisteredDp(dp: string): dp is AskDecisionDpId;
/** Code-point-safe UTF-8 truncation (never splits a surrogate pair). */
export declare function truncateUtf8(text: string, maxBytes: number): string;
export interface AskDecisionStateInput {
    dp: string;
    note?: string;
    taskKey?: string | null;
}
/**
 * Build the bounded structured `state` sent to the service (spec §5.4 L0/L1).
 *
 * Only registry-schema keys this call site actually knows are used
 * (`schema_version`/`decision_point`/`key`/`task_key`/`task_summary`): the dp's own required block
 * (`phase`/`risk`/`scope.*`/`progress.*`/`ambiguity.*`, ...) has no honest
 * source here, so it stays absent and {@link missingDecisionStateFields}
 * reports it instead of the envelope inventing values. Python fills
 * `questions_version` from the registry (`decision_points._state_builder`).
 * L2 material (code, transcripts, absolute paths) has no key to ride and the
 * prompt guidelines forbid putting it in `note`.
 */
export declare function buildDecisionState(input: AskDecisionStateInput): Record<string, unknown>;
/**
 * The refusal list `decide_for` step 5 would produce for `dp` and `state` —
 * field names only (L0), empty when the state is sendable.
 *
 * The field list is the GENERATED REGISTRY (`DECIDE_REGISTRY`, from
 * `decision_points.REQUIRED_STATE_FIELDS`), never a second local table: the four
 * DPs moved to the business contract in T01, so the old structured-input table
 * (`triage-client.REQUIRED_FIELDS_BY_DP`) no longer describes them. Identity
 * keys Python fills itself are not the caller's to supply.
 */
export declare function missingDecisionStateFields(dp: string, state: Record<string, unknown>): string[];
/** Serialise the request envelope (single line; questions come from the
 * registry because `--dp` is always given, design D-027). */
export declare function buildDecisionRequestJson(state: Record<string, unknown>): string;
/** The local envelope metadata (design §4.1). Never part of the material. */
export interface DecisionToolMeta {
    record_version: typeof DECISION_RECORD_VERSION;
    /** One fresh UUID per real decision; every feedback row joins on it. */
    logical_id: string;
    key: string;
    /** The REAL task this decision belongs to, or `null` (a PM decision with no
     * task). Never "the latest task" by inference (AC-010). */
    task_key: string | null;
    initiator_role: DecisionInitiatorRole;
    /** Set only when this decision retries another one (new id, points at前次). */
    retry_of: string | null;
    task_before?: TaskStateSnapshot;
}
/** The stdin payload for `mw decide run <dp> --stdin` (design §4.1). */
export interface DecisionToolEnvelope {
    parent_decision_ref?: string;
    preparation: DecisionPreparation;
    context?: Record<string, unknown>;
    material: Record<string, unknown>;
    meta: DecisionToolMeta;
    evidence_refs?: DecisionEvidenceRef[];
}
interface DecisionEvidenceRef {
    field: string;
    path: string;
    lines?: {
        start: number;
        end: number;
    };
}
/** True when `dp` is one the PM alone may prepare (checkpoint / sign-off). */
export declare function isPmOnlyDp(dp: string): boolean;
/** True when `dp` carries the business material contract instead of the legacy
 * L0/L1 `task_summary` state. */
export declare function isMaterialDp(dp: string): boolean;
/** Read the declared business paths of a material object (registry order). */
export declare function missingMaterialPaths(dp: string, material: unknown): string[];
/** Build the local envelope metadata for ONE new decision.
 *
 * A registered PM can supply its host-derived matter identity across sessions.
 * Other callers mint a fresh ID. An explicit retry points at its previous ID.
 */
export declare function buildDecisionToolMeta(input: {
    key: string;
    logicalId?: string;
    taskKey?: string | null;
    initiatorRole: DecisionInitiatorRole;
    retryOf?: string | null;
    taskBefore?: TaskStateSnapshot;
}): DecisionToolMeta;
/** Assemble the `{material, meta}` envelope after a last closed-set check. */
export declare function buildDecisionEnvelope(input: {
    dp: string;
    material: Record<string, unknown>;
    meta: DecisionToolMeta;
    /** Local reference supplied by the host consuming a prepared follow-up. */
    parentDecisionRef?: string;
    preparation?: DecisionPreparation;
    context?: Record<string, unknown>;
}): DecisionToolEnvelope;
/** The worker's real lifecycle role, read from its own card's `type:`.
 *
 * Framework types follow the approved Python `_FRAMEWORK_CARD_ROLES` mapping,
 * not the model-role buckets or the four-choice dispatch menu. Unknown, retired
 * and PM card types stay unknown; a caller option cannot upgrade the card. */
export declare function initiatorRoleFromWorkerTask(taskPath: string | undefined): DecisionInitiatorRole;
/** Resolve dp3's native `handling` answer to the candidate the asker supplied. */
export declare function resolveHandlingSelection(answers: unknown, options: unknown): DecisionSelection | undefined;
/** An unavailable service or an exhausted repair budget sends the decision back to the PM. */
export declare function dpAutoLocalResult(reason: string, transport?: "not-sent" | "sent" | "unknown"): {
    status: "decide-locally";
    action: "decide-locally";
    dp: "dp-auto";
    reason: string;
    transport: "not-sent" | "sent" | "unknown";
    done_when: string;
};
/** Structural hints for a local refusal. The window preview uses host preparation. */
export declare function previewDecisionInput(dp: string, material?: Record<string, unknown>, preparation?: DecisionPreparation, context?: Record<string, unknown>, refs?: readonly {
    field: string;
}[]): {
    preview: true;
    transport: "not-sent";
    allowed_choices: readonly string[];
    evidence_fields: string[];
    issues: MaterialIssue[];
};
/** The fixed material-preparation prompts handed to the asking agent
 * (design §2 "固定提示"). They are part of the tool contract, not UI copy. */
export declare const DECISION_MATERIAL_PROMPTS: {
    [k: string]: string;
};
/** Entries the PM may be instructed about: a valid explicit `enabled: true`
 *  row AND the transport switch on. Empty = no entry is on. Read-only. */
export declare function enabledDecisionPoints(projectDir: string): ReadonlySet<string>;
/** The `ask_decision` prompt lines for `enabled`. Entry-specific lines (the
 *  material prompts, the dp-w-type fallback, dp-QG, the dp-auto and
 *  dp-sign-key preparation rules, dp-pm-steer and the dp-sign-key branches)
 *  appear only for an enabled entry; the generic protocol always stays. With
 *  no enabled entry the list ends in the local rule, so an off entry is never
 *  suggested to the PM. */
export declare function askDecisionGuidelines(enabled: ReadonlySet<string>): string[];
/** The closed action set of T02's `decision_lifecycle.EXECUTED_ACTIONS`. An
 * action outside it is never recorded ("未知动作只未记录"). */
export declare const DECISION_EXECUTED_ACTIONS: readonly string[];
/** The closed outcome set of T02's `decision_lifecycle.OUTCOMES`. */
export declare const DECISION_OUTCOMES: readonly string[];
/** One lifecycle fact envelope (`mw decide lifecycle --stdin`). */
export interface DecisionLifecycleEnvelope {
    meta: DecisionToolMeta;
    decision_id: string;
    dp: string | null;
    stage: "consumed" | "executed" | "settled";
    event_id: string;
    task_after?: TaskStateSnapshot;
    answer?: string;
    action?: string;
    result?: string;
    outcome?: string;
    reason?: string;
}
/** One lifecycle child invocation (stdin payload included). */
export interface LifecycleRequest {
    projectDir: string;
    input: string;
    timeoutMs: number;
}
/** Injectable lifecycle runner (tests stub this; production spawns the CLI). */
export type LifecycleRunner = (request: LifecycleRequest) => Promise<RawDecideResult>;
/** Hard wall for one feedback child: a feedback write must never stall a tool. */
export declare const DECISION_LIFECYCLE_TIMEOUT_MS = 10000;
/** Build `python -X utf8 mw.py decide lifecycle --stdin --json ...` (T05
 * contract). `--json` makes the writer report its own `recorded`/`status`, so a
 * consumer never infers success from exit code 0 (a `duplicate` replay is a
 * recorded fact too, and the payload says which one it was). */
export declare function buildLifecycleArgv(mwPy: string, projectDir: string): string[];
/** The real feedback child: the payload rides stdin, never argv. */
export declare const runLifecycleMw: LifecycleRunner;
/** The dp25 sign-off conclusion point (the managed PM sign path). */
export declare const DP25_ID = "dp25-signoff-conclusion";
export declare const SIGN_KEY_ID = "dp-sign-key";
/** The three conclusions T05 accepts (`decision_signoff_result.CONCLUSIONS`). */
export declare const DECISION_SIGNOFF_CONCLUSIONS: readonly string[];
/** One `mw decide sign <key> --stdin --json` invocation. */
export interface SignRequest {
    preparedSnapshot?: string;
    projectDir: string;
    key: string;
    input: string;
    timeoutMs: number;
    explicitEvidence?: boolean;
}
/** Injectable sign runner (tests stub this; production spawns the CLI). */
export type SignRunner = (request: SignRequest) => Promise<RawDecideResult>;
/** Build `python -X utf8 mw.py decide sign <key> --stdin --json`.
 *
 * `--stdin` selects T05's versioned PM-material path; WITHOUT it the command
 * falls back to the legacy signoff-only auto path, which has no typed material
 * and therefore cannot be this feature's writer. */
export declare function buildSignArgv(mwPy: string, key: string, projectDir: string): string[];
/** The real sign child: the envelope rides stdin, never argv. */
export declare const runSignMw: SignRunner;
/** Write one feedback fact through the single Python lifecycle writer.
 *
 * Never throws and never claims success: a timeout, a non-zero exit, a missing
 * CLI, an unparsable receipt or `recorded:false` all become `status:"failed"`
 * with the child's own class, so the caller can report "反馈缺失" instead of
 * fabricating the row. A `duplicate` receipt is reported as `duplicate` (the
 * same event replayed), never silently rewritten to `written`.
 *
 * Exported because the dp1 dispatch consumer is a second real writer face: one
 * CLI writer implementation serves dp1, dp3 and dp25.
 */
export declare function writeDecisionLifecycle(projectDir: string, envelope: DecisionLifecycleEnvelope, runner?: LifecycleRunner): Promise<DecisionFeedbackResult>;
export interface RawDecideResult {
    status: number | null;
    stdout: string;
    stderr: string;
    /** Spawn-level failure text (missing mw.py, ENOENT, aborted, ...). */
    error?: string;
    timedOut: boolean;
}
export interface SpawnWithTimeoutOptions {
    timeoutMs?: number;
    signal?: AbortSignal;
    /** Payload piped on the child's stdin and then closed (never argv). */
    stdin?: string;
}
/**
 * Spawn `argv` (no shell) and race it against a hard wall-clock timeout.
 *
 * `timedOut:true` means the child was killed after `timeoutMs`. The promise
 * settles on `close` (stdio drained); a killed child that never emits `close`
 * is force-resolved after a short grace so a tool call can never hang.
 */
export declare function spawnWithTimeout(argv: string[], options?: SpawnWithTimeoutOptions): Promise<RawDecideResult>;
export interface DecideRunRequest {
    preparedSnapshot?: string;
    projectDir: string;
    dp: string;
    /** Request JSON — piped on stdin (`viaStdin`) or written to a temp file. */
    input: string;
    timeoutMs: number;
    /** True for the four-dp material envelope: `{material, meta}` rides stdin
     * under `mw decide run <dp> --stdin` (design §4.1). The legacy 21 dps keep
     * the pre-existing `--request-file` + `{state}` path byte-identical. */
    viaStdin?: boolean;
    explicitEvidence?: boolean;
}
/** Injectable runner (tests replace this; production uses {@link runDecideMw}). */
export type DecideRunner = (request: DecideRunRequest, signal?: AbortSignal) => Promise<RawDecideResult>;
/** Build the `python -X utf8 mw.py decide run ...` argv.
 *
 * `viaStdin` (the four-dp envelope) carries routing only: the whole
 * `{material, meta}` payload rides stdin. The legacy path keeps riding a temp
 * `--request-file` (design D-003). The caller prepends {@link PYTHON_EXE}; this
 * list is platform-independent on purpose. */
export declare function buildDecideArgv(mwPy: string, request: DecideRunRequest, requestFile?: string): string[];
/**
 * The real child: reuse mw-runner's interpreter/path resolution. The four-dp
 * envelope is piped on stdin (`--stdin`); the legacy path writes the request to
 * a temp file and always cleans it up.
 */
export declare const runDecideMw: DecideRunner;
/** Parse a child's stdout: the whole payload first, then each non-empty line
 * from the last one backwards (a child may print a diagnostic after its JSON
 * receipt). Never throws. */
export declare function parseDecisionJson(stdout: string): Record<string, unknown> | undefined;
/** The fixed no-guessing line appended to every unavailable payload.
 *  r2: a DP failure is matter-scoped, never an unconditional human wait for
 *  the whole PM. `decision_feedback` carries the concrete category/gaps; only
 *  a REAL host stop/authority/budget fact stops wider work. */
export declare function unavailableDirective(reason: string, dp: string): string;
/** Terminal directive emitted once a dp hits the per-turn block cap. */
export declare function terminalDirective(dp: string, blocks: number): string;
export interface AskDecisionInput {
    preparedSnapshot?: string;
    /** Durable logical identity supplied by a registered PM, never by tool parameters. */
    logicalId?: string;
    projectDir: string;
    dp: string;
    /** Audit label for the trace line only; the decision id comes from Python. */
    trigger: string;
    question?: string;
    note?: string;
    /** Owner key, carried as `key`/`task_key` in the LEGACY state when known. */
    taskKey?: string | null;
    /** Owning AgenticTask key of the local envelope (material path). */
    key?: string;
    /** The REAL task this decision belongs to; `null` for a task-less PM decision. */
    initiatorRole?: DecisionInitiatorRole;
    /** Business material of the selected active entry, verbatim. */
    material?: Record<string, unknown>;
    /** Host-derived tail of the latest PM assistant output (dp-auto only). */
    windowExcerpt?: string;
    /** Set only by the registering PM window for the minimal dp-auto path.
     * Never a tool parameter; keeps legacy prepared dp-auto results unchanged. */
    minimalAuto?: boolean;
    /** Local reference supplied by the host consuming a prepared follow-up. */
    parentDecisionRef?: string;
    preparation?: DecisionPreparation;
    context?: Record<string, unknown>;
    evidenceRefs?: DecisionEvidenceRef[];
    /** Points at the previous `logical_id` when this call retries another one. */
    retryOf?: string | null;
    taskBefore?: TaskStateSnapshot;
    /** Runner override (tests); the real async child when omitted. */
    runner?: DecideRunner;
    /** Feedback runner override (tests); the real `decide lifecycle` child when omitted. */
    lifecycleRunner?: LifecycleRunner;
    /** dp25 sign runner override (tests); the real `decide sign` child when omitted. */
    signRunner?: SignRunner;
    timeoutMs?: number;
    signal?: AbortSignal;
    /** Trusted host context minted by the registering window (real claim /
     * worker task/run). A direct caller without a registered window gets an
     * owner-absent `unknown` binding, never a fabricated PM claim. */
    hostContext?: DecisionHostContext;
    /** Real typed host stop/budget/authority facts (T06 connection point).
     * T04A supplies none by default and never derives them from model text. */
    hostFacts?: HostFacts;
    /** Config-facts injection for isolated unit runs. Omitted production calls
     * always use `readRealDecideConfigFacts` (the existing readers). */
    configReader?: DecideConfigReader;
}
export declare function probeDecisionCapabilities(mwPy: string | null, signal?: AbortSignal): Promise<{
    explicitEvidence: boolean;
    inputDiagnostics: boolean;
}>;
/**
 * Ask one decision point. Never throws: every failure (unregistered dp, wrong
 * role, structurally incomplete material, missing mw.py, timeout, non-zero
 * exit, unparsable JSON, absent answer) returns the structured unavailable
 * payload plus the fixed directive.
 *
 * It performs no authorization check of its own beyond the ROLE surface
 * (a worker may not borrow the PM's dp2/dp25): `decide_for` owns
 * `enabled`/`mode`/`acted` (D-036) and this function only reports what the
 * child said.
 */
export declare function runAskDecision(input: AskDecisionInput): Promise<AskDecisionOutcome>;
/** Diagnostic for a locally refused call (no child ran). */
export declare function refusalOutcome(reason: string, dp: string, missing?: string[], materialRefIssues?: MaterialReferenceIssue[], materialIssues?: MaterialIssue[]): AskDecisionOutcome;
/** Build one reason-specific diagnosis from the stable reason union. Worker
 *  and unknown-role recoveries are card/identity checks, never PM claim advice. */
export declare function claimDiagnosis(reason: ClaimDiagnosisReason): ClaimDiagnosis;
/** Zero-spawn claim refusal. Built here (NOT through unavailable()) so the
 *  DEFAULT unavailable payload and the pm-select-type three-key payload stay
 *  byte-for-byte unchanged; only these two branches carry claim_diagnosis. The
 *  generic no-guessing directive is kept and the supplied diagnosis's own
 *  message/recovery are appended verbatim. */
export declare function claimRefusalOutcome(dp: string, diagnosis: ClaimDiagnosis): AskDecisionOutcome;
export interface DecisionBlockCounter {
    /** Start a new turn: every per-dp count returns to zero. */
    reset(): void;
    /** Count one blocked attempt for `dp`; returns the new count. */
    recordBlock(dp: string): number;
    /** Drop the count for `dp` (a successful answer resolves the block). */
    clear(dp: string): void;
    countFor(dp: string): number;
}
/** Per-dp, per-turn block counter (design Q3 §3.3). One instance per worker
 * window; `turn_start` calls {@link DecisionBlockCounter.reset}. */
export declare function createDecisionBlockCounter(): DecisionBlockCounter;
export interface AskDecisionToolOptions {
    /** Route real PM windows through the durable receipt writer. */
    persistentPmReceipts?: boolean;
    /** Control workspace root (`.agenticdoc`'s parent). Defaults to the root
     * derived from `PI_WORKER_TASK`, else `process.cwd()`. */
    projectDir?: string;
    /** Worker task.md path (`PI_WORKER_TASK`); anchors trace.log + the key. */
    taskPath?: string;
    /** Explicit trace.log path (tests). */
    tracePath?: string;
    /** The registering window's real role: `pm` in the PM branch, the worker's own
     * card type in the worker branch. Defaults to the card's type, else
     * `unknown` (never inferred as the PM). */
    initiatorRole?: DecisionInitiatorRole;
    /** Owning AgenticTask key when the window has no worker task path (PM). */
    key?: string;
    /** The REAL task this window works on (worker); `null`/absent for the PM. */
    taskKey?: string | null;
    /** Runner override (tests). */
    runner?: DecideRunner;
    /** Feedback runner override (tests). */
    lifecycleRunner?: LifecycleRunner;
    /** dp25 sign runner override (tests). */
    signRunner?: SignRunner;
    /** Timeout override (tests); production is {@link ASK_DECISION_TIMEOUT_MS}. */
    timeoutMs?: number;
    /** Config-facts injection for isolated unit runs. Production omits this and
     * uses `readRealDecideConfigFacts` (existing real config readers). */
    configReader?: DecideConfigReader;
    /** Enabled entries for an isolated run (tests). Production omits this and reads
     * the live switches through `enabledDecisionPoints`; a run that injects a
     * runner without it keeps every entry (legacy test transport). */
    enabledDps?: readonly string[];
    /** Real trusted host stop/budget/authority facts (T06 connection point).
     * T04A never supplies or invents one; model text never enters host facts. */
    hostFacts?: HostFacts;
    /** Host-only reader of the CURRENT admitted PM stage; absent for ordinary
     * PM/worker windows. It is re-read at prepare AND submit revalidation. */
    stageSource?: () => DecisionStageIdentity | undefined;
    /** T04B: shared host offer/submit handle. When absent (all legacy callers)
     * the ask result stays byte-for-byte unchanged and NO offer is prepared. */
    submitHandle?: SubmitDecisionHostHandle;
}
/** `ask_decision` details: frozen legacy payload + T04A feedback. T04B adds
 *  `submit_offer` as an INDEPENDENT field only when a handle is shared in; the
 *  first-line legacy payload never gains a field. */
export type AskDecisionToolDetails = AskDecisionPayload & {
    blocked_event_id?: string;
    reconciliation_status?: Record<string, unknown>;
    gate_route?: ReturnType<typeof resolvePmGateRoute>;
    decision_feedback?: DecisionFeedback;
    matter_suppressed?: true;
    submit_offer?: SubmitOfferMetadata;
    next?: {
        owner: DecisionInitiatorRole;
        action: "reconcile-action";
        action_ref: string;
        draft_ref?: string;
        done_when: string;
    };
};
export interface AskDecisionToolHandle {
    projectDir: string;
    tracePath?: string;
    counter: DecisionBlockCounter;
}
/** DP enum schema. A tuple cast keeps `Static` at the literal union — a plain
 * mapped array widens to `TSchema[]` and `Static` would collapse to `never`. */
type AskDecisionDpLiteral = TLiteral<AskDecisionDpId>;
/** Tool parameter schema (exported so tests can assert the dp enum surface). */
export declare const ASK_DECISION_PARAMETERS: Type.TObject<{
    dp: Type.TUnion<[AskDecisionDpLiteral, ...AskDecisionDpLiteral[]]>;
    draft_ref: Type.TOptional<Type.TString>;
    recovery_approval: Type.TOptional<Type.TString>;
    changes: Type.TOptional<Type.TArray<Type.TObject<{
        repair_id: Type.TString;
        value: Type.TUnknown;
    }>>>;
    preview: Type.TOptional<Type.TBoolean>;
    trigger: Type.TString;
    question: Type.TOptional<Type.TString>;
    note: Type.TOptional<Type.TString>;
    material: Type.TOptional<Type.TUnsafe<Record<string, unknown>>>;
    preparation: Type.TOptional<Type.TObject<{
        prepared_at: Type.TString;
        model_context: Type.TOptional<Type.TObject<{
            desc: Type.TArray<Type.TString>;
            terminology: Type.TOptional<Type.TRecord<"^.*$", Type.TString>>;
            enum_meanings: Type.TOptional<Type.TRecord<"^.*$", Type.TString>>;
            references: Type.TOptional<Type.TRecord<"^.*$", Type.TUnion<[Type.TObject<{
                kind: Type.TString;
                text: Type.TString;
            }>, Type.TObject<{
                kind: Type.TString;
                path: Type.TString;
                lines: Type.TOptional<Type.TObject<{
                    start: Type.TInteger;
                    end: Type.TInteger;
                }>>;
            }>]>>>;
            review: Type.TOptional<Type.TRecord<"^.*$", Type.TObject<{
                status: Type.TUnion<[TLiteral<"met">, TLiteral<"unmet">, TLiteral<"unverified">]>;
                evidence: Type.TString;
            }>>>;
            reasons: Type.TOptional<Type.TRecord<"^.*$", Type.TString>>;
            auto_comparison: Type.TOptional<Type.TObject<{
                budget: Type.TObject<{
                    remaining_seconds: Type.TInteger;
                    reserve_seconds: Type.TInteger;
                }>;
                priority: Type.TOptional<Type.TObject<{
                    rule: Type.TString;
                    source: Type.TUnion<[TLiteral<"background.task_goal">, TLiteral<"background.constraints">]>;
                }>>;
                paths: Type.TRecord<"^.*$", Type.TObject<{
                    max_seconds: Type.TInteger;
                    observation: Type.TString;
                    stop: Type.TString;
                    successor: Type.TString;
                    steps: Type.TArray<Type.TObject<{
                        id: Type.TString;
                        max_seconds: Type.TInteger;
                        on_success: Type.TUnion<[Type.TString, Type.TNull]>;
                        on_failure: Type.TUnion<[Type.TString, Type.TNull]>;
                    }>>;
                }>>;
                pairs: Type.TArray<Type.TObject<{
                    candidates: Type.TArray<Type.TString>;
                    criterion: Type.TString;
                    reversal: Type.TString;
                }>>;
            }>>;
        }>>;
        basis_catalog: Type.TArray<Type.TObject<{
            id: Type.TString;
            text: Type.TString;
            material_refs: Type.TArray<Type.TString>;
            applies_to: Type.TArray<Type.TString>;
            finding_ids: Type.TOptional<Type.TArray<Type.TString>>;
            remaining_ids: Type.TOptional<Type.TArray<Type.TString>>;
        }>>;
    }>>;
    evidence_refs: Type.TOptional<Type.TArray<Type.TObject<{
        field: Type.TString;
        path: Type.TString;
        lines: Type.TOptional<Type.TObject<{
            start: Type.TInteger;
            end: Type.TInteger;
        }>>;
    }>>>;
    context: Type.TOptional<Type.TRecord<"^.*$", Type.TUnknown>>;
    key: Type.TOptional<Type.TString>;
    task_before: Type.TOptional<Type.TObject<{
        status: Type.TUnion<TLiteral<"done" | "failed" | "lost" | "needs-clarification" | "not-queued" | "pending" | "running" | "unknown">[]>;
        source: TLiteral<"agent-report">;
        observed_at: Type.TString;
        completed: Type.TUnion<[Type.TArray<Type.TString>, Type.TNull]>;
        remaining: Type.TUnion<[Type.TArray<Type.TString>, Type.TNull]>;
        blockers: Type.TUnion<[Type.TArray<Type.TString>, Type.TNull]>;
    }>>;
    task_key: Type.TOptional<Type.TString>;
}>;
/** Receipt parameters: the ONLY way `executed`/`settled` are ever recorded. */
export declare const DECISION_RECEIPT_PARAMETERS: Type.TObject<{
    decision_id: Type.TString;
    stage: Type.TUnion<[TLiteral<"executed">, TLiteral<"settled">]>;
    action: Type.TOptional<Type.TString>;
    result: Type.TOptional<Type.TString>;
    outcome: Type.TOptional<Type.TString>;
    reason: Type.TOptional<Type.TString>;
    event_id: Type.TOptional<Type.TString>;
    task_after: Type.TOptional<Type.TUnion<[Type.TObject<{
        status: Type.TUnion<TLiteral<"done" | "failed" | "lost" | "needs-clarification" | "not-queued" | "pending" | "running" | "unknown">[]>;
        source: TLiteral<"agent-report">;
        observed_at: Type.TString;
        completed: Type.TUnion<[Type.TArray<Type.TString>, Type.TNull]>;
        remaining: Type.TUnion<[Type.TArray<Type.TString>, Type.TNull]>;
        blockers: Type.TUnion<[Type.TArray<Type.TString>, Type.TNull]>;
    }>, Type.TNull]>>;
}>;
/** Receipt tool details: the outcome of ONE receipt attempt. */
interface DecisionReceiptNext {
    owner: DecisionInitiatorRole;
    action: "repair-receipt" | "recover-receipt-binding" | "reconcile-receipt";
    field?: "task_after" | "action" | "outcome" | "decision_id";
    event_id?: string;
    done_when: string;
}
export interface DecisionReceiptDetails {
    decision_id: string;
    dp: string | null;
    stage: string;
    status: DecisionFeedbackResult["status"] | "refused";
    unavailable?: string;
    /** Same independent diagnosis on a LOCAL claim/key-binding receipt refusal. */
    claim_diagnosis?: ClaimDiagnosis;
    next?: DecisionReceiptNext;
}
/**
 * Register the shared decision tools (`ask_decision` + `decision_receipt`).
 *
 * The SAME entry serves both asking roles (design D002): the worker branch calls
 * it with the worker's own card role, the PM branch with `initiatorRole: "pm"`.
 * The role is structural, so a worker cannot reach a PM-only dp (dp2/dp25) even
 * by naming it, and no model parameter can claim to be the PM (AC-006/AC-010).
 *
 * Visibility: the tool is registered unconditionally and then appended to the
 * per-turn active set by a `before_agent_start` handler that runs AFTER the
 * worker's own handler (index.ts registers this module after
 * `workerModeActivate`), so the append wins over the role allowlist
 * recomputation. It never enters `TOOL_ALLOWLISTS` (T-17 Python parity lock).
 *
 * Worker receipts keep the local run's decision binding. PM production
 * receipts verify the original decision against the current key and ledger.
 */
export declare function registerAskDecisionTool(pi: ExtensionAPI, options?: AskDecisionToolOptions): AskDecisionToolHandle;
//# sourceMappingURL=decision-tool.d.ts.map