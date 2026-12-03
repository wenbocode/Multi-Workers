import type { HostBinding, LocalExecutionRecordV1, LocalSelectionRecordV1, LocalSource, PmDisposition, ToolName } from "../shared/decision-handoff.ts";
import type { CommitSelectionRequest, ExecutionProof, ExecutionVerificationRequest, LocalReadResult, LocalSelectionStore, LocalWriteResult } from "../shared/local-selection-store.ts";
export interface RuntimeTargetEntry {
    path: string;
    state: "file" | "absent";
    sha256?: string;
}
/** Exact project-relative POSIX paths, not globs. All targets are hashed, not
 * just the first. Host policy must supply the COMPLETE affected target set. */
export interface RuntimeTargetAuthorization {
    run_id: string;
    targets: readonly string[];
    write_face: readonly string[];
}
export interface RuntimeToolCall {
    source: LocalSource;
    local_ref: string;
    toolCallId: string;
    tool: ToolName;
}
export interface RuntimeToolResult {
    toolCallId: string;
    local_ref: string;
    run_id: string;
    executor: string;
    result_ref: string;
    isError: boolean;
    /** Host event completion, not an assessment of business correctness. */
    completion: "complete" | "unknown";
}
export interface RuntimeExecutionConfig {
    store: LocalSelectionStore;
    project_root: string;
    /** Current identity from the host's authoritative binding reader. */
    readBinding(): HostBinding | undefined;
    /** Live registered host policy; veto expired authority/budget before returning
     * the complete target set. NEVER derive authority from params/details. */
    readAuthorization(selection: Readonly<LocalSelectionRecordV1>, call: Readonly<RuntimeToolCall>): RuntimeTargetAuthorization | undefined;
    /** Host-built disposition from real handling facts, not a model payload.
     * Only observed collect-evidence/reconcile are supported here; final QG,
     * gate, sign and business correctness remain with their own consumers. */
    readDisposition?(context: Readonly<{
        selection: LocalSelectionRecordV1;
        call: RuntimeToolCall;
        proof: ExecutionProof;
        disposition_ref: string;
    }>): PmDisposition | undefined;
    clock?: () => number;
}
export type RuntimeExecutionCode = "selection-bound" | "call-observed" | "result-observed" | "duplicate" | "selection-unproven" | "binding-drift" | "authorization-gap" | "target-invalid" | "target-drift" | "unknown-call" | "out-of-order" | "call-conflict" | "result-conflict" | "result-missing" | "result-error" | "result-unknown" | "result-mismatch" | "store-result" | "submission-in-flight" | "reconciliation-required" | "disposition-unproven";
export interface RuntimeExecutionResult {
    code: RuntimeExecutionCode;
    effect_state: "known" | "unknown";
    gaps: string[];
    /** Always false: this API can only observe/read or write frozen records. */
    replay_allowed: false;
    store_result?: LocalWriteResult;
    recovery?: RuntimeExecutionRecovery;
}
export interface RuntimeExecutionRecovery {
    selection: LocalReadResult<LocalSelectionRecordV1>;
    execution: LocalReadResult<LocalExecutionRecordV1>;
    disposition?: LocalReadResult<PmDisposition>;
    /** A read-only CURRENT snapshot; not by itself evidence of execution. */
    current_targets?: readonly RuntimeTargetEntry[];
    gaps: string[];
}
/** Collision-free association; no call-id regex is an execution proof. */
export declare function runtimeExecutionExecutor(runId: string, toolCallId: string): string;
/** The controller captures actual observations in its private closure. A
 * shape-only store read, old action ref, or file bytes cannot populate it. */
export declare class RuntimeExecutionController {
    private readonly config;
    private readonly root;
    private readonly selections;
    private readonly actions;
    private readonly selectionCalls;
    private readonly orphanResults;
    private readonly resultCalls;
    private readonly failedDispositions;
    private readonly pendingDispositions;
    constructor(config: RuntimeExecutionConfig);
    /** Calls the SAME injected store, retaining only its successful verified
     * result. Unknown existing commits are recovery clues, NOT fresh permission
     * to execute. I must route the original commit through this wrapper; only
     * duplicates already observed by THIS controller can be rebound. */
    commitSelection(request: CommitSelectionRequest): Promise<RuntimeExecutionResult>;
    /** Synchronous: run at the real tool_call boundary BEFORE executing tool.
     * A refusal must veto that call in I; this module never executes it. */
    observeToolCall(event: RuntimeToolCall): RuntimeExecutionResult;
    /** Capture immediately on the REAL result event, including error results.
     * Result refs/executor come from host event identity, never result.details. */
    observeToolResult(event: RuntimeToolResult): RuntimeExecutionResult;
    /** Independent byte re-read, suitable as LocalSelectionHostAdapter.verifyExecution.
     * A current matching observation is mandatory even when bytes already exist. */
    verifyExecution(request: ExecutionVerificationRequest): Promise<ExecutionProof | undefined>;
    /** Record only; does NOT execute or repeat a tool. Failed attempts latch to
     * read-only recovery. A success can be rechecked by the store as duplicate. */
    appendExecution(toolCallId: string): Promise<RuntimeExecutionResult>;
    /** Save an observed evidence/reconciliation disposition through the SAME
     * store, only after its execution record and independent proof agree. */
    saveDisposition(toolCallId: string, dispositionRef: string): Promise<RuntimeExecutionResult>;
    /** No business callbacks, writes, retries or reconstructed action history. */
    reconcile(toolCallId: string): RuntimeExecutionRecovery;
    private currentBinding;
    private selectionCurrent;
    private current;
    private selectionKey;
    private observedEffect;
    private ancestorsMatch;
    /** Reject links/junctions at EVERY component, including project ancestors.
     * Descriptor + before/after lstat/realpath checks reject observable rename
     * races. Node stdlib cannot promise atomic openat traversal against a hostile
     * concurrent filesystem mutator; this is not an OS sandbox. */
    private snapshot;
}
//# sourceMappingURL=runtime-execution.d.ts.map