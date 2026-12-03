/**
 * T06 — the PRODUCTION trusted-host adapter for the frozen local store.
 *
 * BOUNDARY — read this before changing anything here:
 *  - This module is the only implementation of `readTrustedContext` /
 *    `verifyExecution` for a real runtime. It reads REAL files only: the
 *    authoritative `_index.parallel` row (via `IndexStore`), the worker
 *    `run.json`, the dispatched `task.md` head and the pinned dispatch card
 *    (byte-verified with the recorded `card_sha256`).
 *  - It NEVER invents facts. A model self-report, `source: "pm"`, a PID, an
 *    `output.md`, a DP receipt, a selection or "the file exists" is NOT
 *    provenance. Every unreadable / ambiguous / missing fact is a concrete gap
 *    and the call yields `undefined` ⇒ the store fails closed
 *    (`trusted-context-refused`), never a default grant.
 *  - It does NOT fork the frozen schema: the card ceiling and host accounting
 *    snapshot are validated as `MatterBudgetV1`; missing host policy/accounting
 *    sources refuse. The stop kinds/scopes and proof use frozen contracts.
 *  - It does not write anything except through the store's single writer, does
 *    not dispatch, does not sign, does not decide, and never claims a business
 *    L2/VC pass. The target verifier proves TARGET BYTES ONLY.
 */
import { type ExtensionAPI, type ExtensionContext, type ToolCallEvent, type ToolCallEventResult, type ToolResultEvent } from "../../../core/extensions/types.ts";
import type { HostBinding, HostRole, LocalSource, MatterBudgetV1, StopSignal } from "../shared/decision-handoff.ts";
import type { CommitSelectionRequest, ExecutedActionTerminalProof, ExecutionProof, ExecutionVerificationRequest, ExpectedHostFacts, LocalSelectionHostAdapter, TrustedContextRequest } from "../shared/local-selection-store.ts";
import { type LocalQgDisposition, type LocalQgReview } from "./local-qg-consumer.ts";
import { PmStageLedger } from "./pm-stage-source.ts";
import { type RuntimeExecutionResult } from "./runtime-execution.ts";
export declare const RUNTIME_ADAPTER_VERSION = "t06-r1";
/** The r2 identity of the FIRST supported target verifier. */
export declare const TARGET_DIGEST_VERIFIER_ID = "target-digest-v1@t06-r1";
/** The matter version of a local selection matter (same as the submit tool). */
export declare const MATTER_VERSION = "decision-handoff/v1:local-selection-v1";
export type RuntimeFactRead<T> = {
    ok: true;
    value: T;
} | {
    ok: false;
    gaps: string[];
    reason: string;
};
/** Titles and blank lines are legal; the first section heading ends metadata.
 * Duplicate fields, even equal duplicates, are ambiguous, never last-wins. */
export declare function parseHead(text: string): RuntimeFactRead<Record<string, string>>;
export interface RuntimeBudgetDeclaration {
    budget_ref: string;
    matter_ref: string;
    parent_matter_ref?: string;
    /** `deadline` expressed as `<run start> + N minutes` in the card. */
    wall_minutes?: number;
    /** `deadline` expressed as an absolute ISO instant in the card. */
    deadline_iso?: string;
    max_steps: number;
    no_progress_limit: number;
    remaining_cost: number;
    steps_consumed: number;
    cost_consumed: number;
    no_progress_count: number;
    source_refs: string[];
}
/** Card declaration is an initial ceiling, NOT a live accounting source. */
export declare function buildMatterBudgetFromCard(cardText: string, input: {
    cardRef: string;
    cardSha256: string;
    runStartedAt?: string;
    runRef: string;
    indexRef: string;
}): RuntimeFactRead<{
    budget: MatterBudgetV1;
    declaration: RuntimeBudgetDeclaration;
}>;
/** Same-snapshot reservation preflight. IMPORTANT: the store already holds the
 *  shared intent lock while this runs, so this must not take it again (that
 *  would self-refuse `lock-busy`). It reserves ONE step / ONE cost unit against
 *  the FINITE remaining budget; `reserved_*` is a reservation, NEVER
 *  `cost_consumed`, and nothing is persisted. Absent budget ⇒ no grant. */
export declare function preflightReservation(budget: MatterBudgetV1, nowMs?: number): RuntimeFactRead<Record<string, unknown>>;
interface RuntimeAuthority {
    claimId: string;
    bindingVersion: string;
    role: HostRole;
    taskKey?: string;
    runId?: string;
    cardPath: string;
    cardSha256: string;
    budget: MatterBudgetV1;
    stopSignals: StopSignal[];
}
/** Why the authority read produced no facts: every entry is a concrete gap. */
export type RuntimeAuthorityRead = RuntimeFactRead<RuntimeAuthority>;
/** Explicit host-only identity/pin. The PM never scans tasks to guess one.
 * localRef binds this authorization to the FULL frozen offer identity (including
 * material/basis/parent), while authorizationUnit remains the stable card unit. */
export interface RuntimeHostAuthorization {
    localRef: string;
    key: string;
    source: TrustedContextRequest["source"];
    role: HostRole;
    owningPmClaim: string;
    taskKey?: string;
    runId?: string;
    cardPath: string;
    cardSha256: string;
    budgetStartedAt: string;
    authorizationUnit: string;
    matterRef: string;
    /** Present only for a REAL PM stage admitted from the typed private channel.
     *  It is never a worker dispatch/run and never a second budget grant. */
    stageRef?: string;
}
/** Read authority, declaration and stops. For worker stop-only reads, the
 * dispatched envelope is the host pin; controlled submissions ALSO require
 * an independently registered RuntimeHostAuthorization. */
export declare function readRuntimeAuthority(input: {
    agenticdocRoot: string;
    key: string;
    source: TrustedContextRequest["source"];
    taskKey?: string;
    runId?: string;
    clockMs?: number;
    authorization?: RuntimeHostAuthorization;
}): RuntimeAuthorityRead;
/** What the host expects a reviewer's terminal verdict to bind. Every value is
 *  a CURRENT fact of the implementer's own verified action; a reviewer cannot
 *  attest a different action and a PM cannot attest its own work. */
export interface CurrentReviewExpected {
    ownerKey: string;
    localRef: string;
    executionRef: string;
    toolCallRef: string;
    materialDigest: string;
    basisDigest: string;
    implementerTaskKey: string;
    implementerRunId: string;
}
export interface CurrentReviewRequest {
    agenticdocRoot: string;
    /** The key that owns BOTH runs (same key, distinct tasks/runs). */
    key: string;
    reviewerTaskKey: string;
    reviewerRunId: string;
    expected: CurrentReviewExpected;
    clockMs?: number;
}
/**
 * Reads the REAL terminal artifact of a separately dispatched REVIEW run and
 * refuses unless the reviewer's own dispatch pin, run record, card pin and
 * artifact bytes are all current and bound to this exact implementer action.
 *
 * Trust comes only from these production facts. The verdict file alone is an
 * editable JSON blob: it is accepted solely after the separate review card/run
 * exist, the reviewer role is `review`, the reviewer's run/card/artifact hashes
 * verify, the reviewer is NOT the implementer run, and every bound field equals
 * the expected current facts. A missing/self/forged/stale/partial review yields
 * a concrete gap, never a PASS.
 */
export declare function readCurrentIndependentReview(input: CurrentReviewRequest): RuntimeFactRead<LocalQgReview>;
interface NativeReviewRequest extends CurrentReviewRequest {
    parentRunId: string;
    executionCreatedAt: string;
    budgetDeadline: string;
}
/** A disk artifact is only a locator. Read the live launcher's witnessed
 * review and match it to the PM's independently verified execution. */
export declare function readLauncherIndependentReview(input: NativeReviewRequest): RuntimeFactRead<LocalQgReview>;
/** Real, non-redirecting digest of ONE target file. A missing file, a
 *  directory, a symlink or a path outside the project is refused: a digest is
 *  only ever computed over real bytes. */
export declare function targetFileDigest(projectRoot: string, target: string): RuntimeFactRead<string>;
/** Canonical `target_digest`: sha256 over the sorted `path:sha256` lines. */
export declare function targetSetDigest(projectRoot: string, targets: readonly string[]): RuntimeFactRead<string>;
/** The frozen `effect_state` has only `known`/`unknown`; a drift can therefore
 *  never be reported as a third state. Drift returns NO proof (the store then
 *  refuses with `target-drift` / `verifier-unproven`). */
export declare function verifyTargetProof(input: {
    projectRoot: string;
    resultRef: string;
    actionRef: string;
    executor: string;
    observedEffect: string;
    expectedTargetDigest?: string;
}): RuntimeFactRead<ExecutionProof>;
/** Resolve the project root that a relative target path is anchored at. The
 *  control root is `<project>/.agenticdoc`; any other layout is refused. */
export declare function projectRootFromControlRoot(agenticdocRoot: string): string | undefined;
/** What the host offer contributes to the trusted expectation. The budget
 *  identity is NOT part of an offer: it is read from the pinned card by this
 *  adapter (`budget.budget_ref`), because the card is the only source of the
 *  authorized budget. Material/basis digests and the parent DP stay
 *  offer-derived. */
export type RuntimeOfferExpected = Omit<ExpectedHostFacts, "budget_ref"> & {
    budget_ref?: string;
    /** Raw business identity from the ask HOST closure, not the model params. */
    matter_identity?: string;
    /** Stable typed PM stage matter, host-derived; a new label cannot evade counters. */
    stage_matter_ref?: string;
    identity?: {
        key: string;
        source: TrustedContextRequest["source"];
        role: HostRole;
        claimId?: string;
        owner?: string;
        taskKey?: string;
        runId?: string;
        stageId?: string;
        scopeRef?: string;
    };
};
export interface RuntimeBudgetSnapshotRequest {
    request: TrustedContextRequest;
    authorization: RuntimeHostAuthorization;
    expected: RuntimeOfferExpected;
    /** Initial card ceiling. Not live consumption. */
    cardBudget: MatterBudgetV1;
    nowMs: number;
}
export interface RuntimeBudgetSnapshot {
    budget: MatterBudgetV1;
    preflight: unknown;
    /** Concrete host observation/history source; absent history must refuse. */
    observationRef: string;
    /** Present only for an exactly proven already-executed terminal action. */
    executed_action?: ExecutedActionTerminalProof;
}
export interface RuntimeHostAdapterConfig {
    agenticdocRoot: string;
    expectedFor?: (localRef: string) => RuntimeOfferExpected | undefined;
    /** Host registration policy must bind a SPECIFIC frozen offer to a pin and
     * stable authorization unit. This is never exposed as a business tool. */
    authorizationFor?: (localRef: string, expected: RuntimeOfferExpected) => RuntimeHostAuthorization | undefined;
    /** C/I junction: a read-only snapshot of real accounting/reservation facts.
     * Both store context reads must observe the same semantic snapshot. */
    budgetSnapshotFor?: (input: RuntimeBudgetSnapshotRequest) => RuntimeFactRead<RuntimeBudgetSnapshot>;
    /** D/I junction; absent real action observation yields no execution proof. */
    verifyExecution?: (request: ExecutionVerificationRequest) => Promise<ExecutionProof | undefined>;
    clock?: () => number;
}
/** Build the production adapter. When the runtime facts cannot be established
 *  `readTrustedContext` returns `undefined` ⇒ the store refuses
 *  `trusted-context-refused`; when no adapter is wired at all the store refuses
 *  `trusted-context-missing`. Both are fail-closed. */
export declare function createRuntimeHostAdapter(config: RuntimeHostAdapterConfig): LocalSelectionHostAdapter;
/** Boundary recheck used by the worker before it treats a tool call as real
 *  progress (T05 debt: a stop that appears AFTER a successful commit must stop
 *  the NEXT tool call, and must not be recorded as activity). Single-sourced
 *  with the commit path so the worker and the store can never disagree about
 *  which facts are a stop. Unreadable facts are NOT "no stop": they are
 *  reported as gaps and the caller must treat them as blocking. */
export declare function readRuntimeStopFacts(input: {
    agenticdocRoot: string;
    key: string;
    taskKey: string;
    runId: string;
    clockMs?: number;
}): {
    stop_signals: StopSignal[];
    gaps: string[];
};
/** A successor names the exact run. Completed runs may still have successors. */
export declare function dispatchParentRunRefusal(root: string, key: string, child: string, ref: string): string | undefined;
/** Existing pi session custom-entry channel. These entries are observations of
 *  real host events, never a second selection/execution/DP store or ledger. */
export declare const RUNTIME_BUDGET_ENTRY_TYPE = "mw-runtime-budget-v1";
interface RegisteredPmStage {
    eventId: string;
    grantDigest: string;
    stageId: string;
    scopeRef: string;
    matterRef: string;
    parentMatterRef?: string;
    authorityKind: "user-delegated-duty-pm";
    stageRef: string;
    receivedAt: number;
    deadline: string;
    genesisRef: string;
}
interface RegisteredSource {
    key: string;
    source: LocalSource;
    role: HostRole;
    claimId: string;
    taskKey: string;
    runId?: string;
    executionRunId: string;
    cardPath: string;
    sourcePin: string;
    budgetStartedAt: string;
    authorizationUnit: string;
    parentBudgetRef: string;
    matterRef: string;
    costUnit: string;
    writeFace: string[];
    initial: MatterBudgetV1;
    cardBudget: MatterBudgetV1;
    bindingVersion: string;
    stage?: RegisteredPmStage;
}
export interface RuntimeHostToolRuntime {
    key: string;
    commitSelection(request: CommitSelectionRequest): Promise<RuntimeExecutionResult>;
}
/** Locator fields only. The real task_key/run_id/toolCallId are read from the
 *  host's private active source, never supplied by a PM-owned watch value. */
export interface RuntimeExecutionCertificateScope {
    key: string;
    source: LocalSource;
    claim_id: string;
}
/** Host-only readonly correlation of the CURRENT active local_ref with the
 *  actual toolCallId/run_id observed in this host lifetime. The committed
 *  execution record is compared, never used as the source of the executor. */
export interface RuntimeCurrentExecutionCertificate {
    current: true;
    local_ref: string;
    run_id: string;
    tool_call_id: string;
    task_key: string;
    executor: string;
    action_ref: string;
    result_ref: string;
    effect_state: "known";
    verifier_ref: string;
    target_digest: string;
    binding: HostBinding;
    observed_at: string;
}
export interface RuntimeHostToolRuntimeSource {
    bindExpectedFor(reader: (localRef: string) => RuntimeOfferExpected | undefined): void;
    toolRuntime(): RuntimeHostToolRuntime | undefined;
    currentExecutionCertificateFor?(localRef: string, scope: RuntimeExecutionCertificateScope): RuntimeCurrentExecutionCertificate | undefined;
}
export interface RuntimeHostAdapterHooks extends Pick<RuntimeHostAdapterConfig, "authorizationFor" | "budgetSnapshotFor" | "verifyExecution"> {
    authorizationGapsFor?: (expected: RuntimeOfferExpected) => string[];
}
export interface RuntimeHostDispatchObservation {
    key: string;
    taskKey: string;
    claimId: string;
    taskMdPath: string;
    dispatchedAt: string;
}
export interface RuntimeHostWorkerActivation {
    agenticdocRoot: string;
    key: string;
    taskKey: string;
    runId: string;
    startedAt: string;
    kind: string;
    taskContent: string;
    writeFaceEntries?: readonly string[];
}
export interface RuntimeHostCounts {
    registered: number;
    reserves: number;
    observes: number;
    unknowns: number;
    blocks: number;
    /** Pre-body ADMISSION vetoes: refused before any allowance was reserved. */
    vetoes: number;
    appends: number;
    dispositions: number;
    childReserves: number;
    childSettles: number;
    selectionCommits: number;
    recordedWithDisposition: number;
    recordedWithoutDisposition: number;
    duplicateNoReplay: number;
    childBlockedInsufficient: number;
    busyIdleTransitions: number;
    duplicateShutdown: number;
    newCardTurnRefreshes: number;
    replayedActionRefs: number;
    stageAdmissions: number;
    stageRejections: number;
    shutdownOutcome: string;
    idleDisposition: boolean;
}
export interface RuntimeHostContinuationInput {
    agenticdocRoot: string;
    key: string;
    taskKey: string;
    runId: string;
    localRef: string;
    claimId: string;
    bindingVersion: string;
}
/** One host object per activated extension window. All authority is registered
 *  from exact dispatch/activation observations; ask parameters only join it. */
export declare class ProductionRuntimeHost implements RuntimeHostToolRuntimeSource {
    private readonly projectRoot;
    private readonly root;
    private readonly clock;
    private readonly sourcesByTask;
    private readonly sourcesByUnit;
    private readonly pendingCalls;
    private readonly observedResults;
    private readonly settledUnknown;
    private readonly counts;
    private expectedFor;
    private session;
    private controllers;
    private frozenKey;
    private activeLocalRef;
    private activeSource;
    private activeMatterRef;
    /** Submission context is not an executable selection binding. */
    private committingSource;
    private selectionAttempted;
    private lastLocalRef;
    private lastToolCallId;
    private lastDispositionRef;
    /** R1 authentic disposition_ref -> offer local_ref joins, registered only
     *  at finish() for real finishing actions. Never a synthetic trusted ref. */
    private readonly dispositionRefToLocalRef;
    private shutdownClosed;
    private historyFailed;
    private observationFailed;
    private controlBlocked;
    private terminalArchival;
    private stageDirection;
    private stageChannel;
    private stageRefusal;
    private stageGenesisRef;
    private readonly observedToolResults;
    /** Locator from the terminal Worker readback. The launcher authenticates the run. */
    private currentReviewer;
    constructor(projectDir: string, clock?: () => number);
    bindExpectedFor(reader: (localRef: string) => RuntimeOfferExpected | undefined): void;
    countsSnapshot(): RuntimeHostCounts;
    /** Real session shutdown: ONE busy → idle transition; no finalization on an
     *  ordinary agent_end/turn boundary. A duplicate shutdown is counted, never
     *  replayed as another disposition. */
    onAgentEnd(reason: string): void;
    private storeRecordState;
    toolRuntime(): RuntimeHostToolRuntime | undefined;
    /** Read the host's PRIVATE current action observation and correlate it with
     *  the single frozen store's committed execution. The executor, run and
     *  toolCallId come from host state; the record fields are equality checks.
     *  The strict RuntimeExecutionController verifier remains a separate
     *  boundary and is not replaced or relaxed here. */
    currentExecutionCertificateFor(localRef: string, scope: RuntimeExecutionCertificateScope): RuntimeCurrentExecutionCertificate | undefined;
    adapterHooks(): RuntimeHostAdapterHooks;
    /** PM session_start composition: read the ORIGINAL private channel request +
     *  receipt, verify typed sender-origin scope and admit a REAL PM stage. A
     *  plain-text historical event records a concrete refusal; it never grants. */
    admitPmStageFromChannel(input: {
        projectDir: string;
        sessionId: string;
        home?: string;
        claimId?: string;
        nowMs?: number;
    }): RuntimeFactRead<RegisteredSource>;
    /** Host-only registration of a verified stage direction. No worker dispatch,
     *  no run.json, no fake source and no model-supplied grant. The same stage
     *  across turn/card/offer/restart reuses the SAME session ledger/unit. */
    private registerPmStage;
    /** Current host-derived stage identity for ask/offer. Re-reads the live claim,
     *  current session and absolute deadline on EVERY ask; a stale stage is gone. */
    stageIdentity(terminalProof?: boolean): {
        key: string;
        claimId: string;
        stageId: string;
        scopeRef: string;
        matterRef: string;
        grantDigest: string;
    } | undefined;
    /** Exact refusal/attribution for the PM report; no source facts are invented. */
    stageAdmissionState(): {
        admitted: boolean;
        refusal?: {
            gaps: string[];
            reason: string;
            eventId?: string;
        };
        attribution?: ReturnType<typeof PmStageLedger.attribution>;
        genesisRef?: string;
    };
    /** Register the dispatched REVIEW run the PM arranged for this stage. A
     *  registration alone produces no verdict; the producer still verifies it. */
    setCurrentReviewer(reviewer: {
        taskKey: string;
        runId: string;
    } | undefined): void;
    consumeTerminalLocalReview(key: string, taskKey: string): void;
    currentOfflineGateExecution(localRef: string, scope: RuntimeExecutionCertificateScope, expected: RuntimeOfferExpected, action: string): (RuntimeCurrentExecutionCertificate & {
        qg_refs: string[];
        qg_sha256: string;
        review_run_id: string;
        review_artifact_ref: string;
        review_artifact_sha256: string;
    }) | undefined;
    /** Typed QG consumer. It reads the frozen records and the REAL tool_call/
     *  tool_result observation; no PASS/gate/sign/Done can be produced here.
     *  The review is ALWAYS the registered producer's terminal artifact: there is
     *  no caller-supplied review parameter, so a crafted typed verdict cannot
     *  bypass `readCurrentIndependentReview`. */
    evaluateLocalQg(input: {
        localRef: string;
        actionToolCallId: string;
        clockMs?: number;
    }): LocalQgDisposition;
    private localQgInput;
    /** Production attachment: read the registered reviewer's terminal artifact.
     *  Any refusal yields `undefined`, which the consumer already refuses -- a
     *  failed read is never upgraded into a PASS. */
    private readRegisteredReview;
    /** The PM's authored typed session source must carry the host-derived
     *  direction digest. Copied request text, an assistant observation or a
     *  byte proof cannot mint a session-backed source. */
    private pmStageSource;
    private stageStop;
    attachSession(ctx: ExtensionContext, append: (customType: string, data: unknown) => void): void;
    registerWorkerActivation(input: RuntimeHostWorkerActivation): RuntimeFactRead<RegisteredSource>;
    registerPmDispatch(input: RuntimeHostDispatchObservation): RuntimeFactRead<RegisteredSource>;
    /** Exact canonical card locator into observations made by registerPmDispatch.
     * A locator never registers a source or supplies task/claim/budget authority.
     * Every read rechecks the pin, live authority/stops and existing accounting;
     * neither the budget start nor its counters are changed here. */
    readPmDispatchSource(input: {
        key: string;
        claimId: string;
        cardPath: string;
    }): RuntimeFactRead<{
        identity: RuntimeOfferExpected["identity"];
        matterRef: string;
        signature: string;
    }>;
    readContinuationFacts(input: RuntimeHostContinuationInput): {
        stop_signals: StopSignal[];
        gaps: string[];
    };
    reserveDispatchedChild(key: string, task: string, pin: string, parent: string, budget: MatterBudgetV1, reservationId?: string): string;
    reserveDeadlineSuccessor(key: string, task: string, pin: string, parent: string, budget: MatterBudgetV1, claim: string, envelope: string): {
        ok: false;
        reason: string;
        authority?: undefined;
    } | {
        reason?: undefined;
        ok: true;
        authority: {
            channel: string;
            request: string;
            request_sha256: string;
            receipt: string;
            session: string;
            session_id: string;
            event_id: string;
            grant_digest: string;
            unit: string;
            stage_card: string;
            stage_pin: string;
        };
    };
    reserveChild(request: {
        taskKey: string;
        reservationId: string;
        steps: number;
        cost: number;
        deadline: string;
    }): RuntimeFactRead<{
        status: string;
    }>;
    settleChild(taskKey: string, reservationId: string, terminalRef: string): RuntimeFactRead<{
        status: string;
    }>;
    /** Capture ONE terminal proof only after the real final action's budget
     *  observation, session event and host evidence are all present. This does
     *  not reserve, grant, replay or execute anything. */
    private captureTerminalArchival;
    /** Re-read the live source, stop, authority, current snapshot and exact
     *  action join on EVERY terminal use. A second archive or a foreign ref is
     *  refused; there is no blanket zero-budget exemption. */
    private terminalArchivalFor;
    beforeToolCall(event: ToolCallEvent): ToolCallEventResult | undefined;
    afterToolResult(event: ToolResultEvent): Promise<void>;
    private recordLocalQg;
    settleUnknown(): void;
    private commitSelection;
    private finish;
    private settleUnknownCall;
    private activeSourceFor;
    private binding;
    private registerSource;
    private ensureControllers;
    private authorizationFor;
    authorizationGapsFor(expected: RuntimeOfferExpected): string[];
    private budgetSnapshotFor;
    private readBudgetAuthorization;
    private readBinding;
    private readTargetAuthorization;
    private readDisposition;
    private captureEvidence;
    private evidence;
    private appendObservation;
    private appendEvent;
    private attachSource;
    private historyFor;
}
/** Register the SAME host object's event observers. No model-callable tool is
 *  added; the existing three-string submit and ask tools remain the surface. */
export declare function registerProductionRuntimeEvents(pi: ExtensionAPI, host: ProductionRuntimeHost, options?: {
    pmStage?: {
        projectDir: string;
        home?: string;
        claimId?: string;
        nowMs?: number;
    };
}): void;
export {};
//# sourceMappingURL=runtime-host-adapter.d.ts.map