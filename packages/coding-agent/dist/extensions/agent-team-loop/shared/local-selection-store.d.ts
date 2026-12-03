/**
 * T02 — the UNIQUE TS host writer for frozen local decision records (schema v1).
 *
 * BOUNDARY — read this before using the API:
 *  - This store REUSES the frozen pure contract in `decision-handoff.ts`. It does
 *    NOT fork a second schema, field list, category or record shape. Records are
 *    produced by the frozen validators (`validateLocalBusinessSelection`,
 *    `parseLocalExecutionRecord`, `parsePmDisposition`) and checked by the frozen
 *    parsers/comparators. `schema_version` is always `DECISION_HANDOFF_SCHEMA_VERSION`.
 *  - A pure `parse*` success is `shape-only`; it is NEVER a host-source proof. The
 *    read methods are ALWAYS `verification: "shape-only"`, `host_source_verified:
 *    false`. Only a controlled write that passed the trusted-host checks reports
 *    `host_source_verified: true`.
 *  - The ONLY trusted entry point for host-owned facts is the injected
 *    `LocalSelectionHostAdapter`. T04..T15 wire it to production sources; tests
 *    inject L1 host fixtures. A model-supplied `HostFacts`, a `source: "pm"`
 *    string, a boolean `verified: true`, or "the file exists" is NEVER accepted
 *    as provenance. Missing adapter / trusted context / verifier ⇒ FAIL CLOSED.
 *  - The store reads the authoritative live binding ITSELF from `_index.parallel`
 *    (via `IndexStore.readAll`, the unique active EXACT-SELF row, never
 *    `_index.md`/`activeEntry`/latest/global). Old records are read-only recovery
 *    clues, never replayed or overwritten.
 *  - `selection != execution`: a selection is a PLAN (`action_state: planned`,
 *    `business_completed: false`, no action/result facts). An execution record is
 *    appended to a PHYSICALLY SEPARATE file only after a real verifier proof.
 *  - This is a primitive. It does not alter live asks/followup/gate/sign/Done,
 *    does not perform business effects, does not create a scheduler ledger, does
 *    not add budget grants and does not claim any product L2/VC pass.
 *
 * Physical layout is shared with T03 (Python strict reader) per
 * `evidence/acceptance/T01/contract-freeze-20261112.md`; T02 writes, T03 reads.
 */
import { type AuthorityFact, type BudgetExhaustionFact, type ExemptionFact, type HostBinding, type HostRole, type LocalBusinessSelectionInput, type LocalExecutionRecordV1, type LocalSelectionRecordV1, type LocalSource, type PmDisposition, type StopSignal } from "./decision-handoff.ts";
import { type LockOptions } from "./file-lock.ts";
export declare const SELECTION_FILE_SUFFIX = ".json";
export declare const EXECUTION_FILE_SUFFIX = ".execution.json";
export declare const DISPOSITION_FILE_SUFFIX = ".disposition.json";
/** PM base `<root>/<key>/evidence/decision-handoffs/`; worker base
 *  `<root>/<key>/workers/<task_key>/local-decisions/` (bound to task AND run by
 *  the trusted binding, not by a path segment). No caller-supplied target path. */
export declare const PM_HANDOFF_DIR: readonly ["evidence", "decision-handoffs"];
export declare const WORKER_DECISION_DIR = "local-decisions";
export declare const WORKERS_DIR = "workers";
/** Max logical ref size we encode. A longer ref returns a concrete failure; we
 *  NEVER truncate (a truncated ref is collision-prone). Keeps the base64url
 *  filename + suffix + tmp name below the Windows per-component limit. */
export declare const MAX_LOCAL_REF_BYTES = 120;
/** Shared intent lock name. It follows the existing O_EXCL `.mw/<name>.lock`
 *  convention (`index.lock`, `workers.lock`, `gates.lock`). The shared intent
 *  lock is acquired BEFORE the per-record local lock; both are released in
 *  reverse order. No network call is made while holding either. */
export declare const SHARED_INTENT_LOCK_BASENAME = "decision-handoff-intent.lock";
export declare function sharedIntentLockPath(agenticdocRoot: string): string;
/** Canonical RFC4648 base64url (NO padding) of the FULL UTF-8 ref bytes. The
 *  round-trip check rejects lone surrogates / non-canonical encodings. Returns
 *  undefined for blank / NUL / too-long / non-canonical refs (a concrete refusal,
 *  never a truncated name). Colons, slashes, dots are encoded away so Windows
 *  never sees a colon or a path separator in the filename. */
export declare function encodeLocalRef(ref: unknown): string | undefined;
/** Absolute path of a record file (for evidence / test fixtures). This does NOT
 *  perform the redirect/escape checks; use the store methods for real I/O. */
export declare function storedRecordPath(agenticdocRoot: string, key: string, source: LocalSource, taskKey: string | undefined, ref: string, suffix: string): string;
/** Machine outcomes. `written`/`duplicate` are the only successes. Everything
 *  else is a fail-closed refusal (no record written, no controlled effect). */
export declare const LOCAL_STORE_CODES: readonly ["written", "duplicate", "conflict", "recovery-clue", "existing-corrupt", "existing-invalid", "effect-unknown", "trusted-context-missing", "trusted-context-refused", "binding-no-unique-active", "binding-ambiguous", "binding-foreign", "binding-stale-owner", "binding-stale-run", "parent-drift", "material-drift", "basis-drift", "matter-drift", "target-drift", "budget-invalid", "budget-preflight-missing", "budget-preflight-denied", "budget-exhausted", "stop-scope-blocked", "verifier-missing", "verifier-unproven", "selection-invalid", "execution-invalid", "disposition-invalid", "target-path-invalid", "redirect-detected", "out-of-bounds", "lock-busy", "write-failed", "absent", "ok"];
export type LocalStoreCode = (typeof LOCAL_STORE_CODES)[number];
/** Verification level of an API result. Reads are ALWAYS `shape-only`; the
 *  controlled write path always runs the fail-closed host-verification protocol
 *  and reports `host-context-checked` (pass ⇒ written/duplicate, fail ⇒ refusal). */
export type StoreVerification = "shape-only" | "host-context-checked";
export interface ExpectedHostFacts {
    matter_ref: string;
    matter_version: string;
    material_digest: string;
    basis_digest: string;
    budget_ref: string;
    /** Expected parent DP decision id (absent when there is no parent DP). */
    parent_decision_id?: string;
    /** Expected target digest for execution correlation, when known. */
    target_digest?: string;
}
/** Store-controlled write intent. It is NEVER supplied by a model-facing
 *  request: each controlled write method constructs the context request itself.
 *  The narrow terminal exception is available only for execution/disposition
 *  archival of an already executed, uniquely joined action. */
export type LocalWriteKind = "selection" | "execution" | "disposition";
export interface TrustedContextRequest {
    key: string;
    source: LocalSource;
    /** The record ref being committed (local_ref or disposition_ref). */
    ref: string;
    task_key?: string;
    run_id?: string;
    /** Internal only; absent means a normal business selection preflight. */
    write_kind?: LocalWriteKind;
}
/** Concrete facts the host observed from real card/run/material/basis/target
 *  files. NOT booleans, NOT model text. The store cross-checks them against the
 *  authoritative index and the produced record. */
export interface TrustedHostContext {
    /** Exact current-window claim id. The store finds the UNIQUE active row with
     *  this claimId in `_index.parallel`; 0/multiple/foreign ⇒ refused. */
    self_claim_id: string;
    /** Host snapshot marker (rejects stale bindings). */
    binding_version: string;
    role: HostRole;
    /** ISO timestamp of the host snapshot. FRESH on every read; this is the
     *  current clock used for the staleness/finite-deadline checks in
     *  `verifyTrusted`. It is intentionally NOT persisted into the binding. */
    observed_at: string;
    /** Immutable run-start ISO timestamp: the stable observation time of the
     *  authoritative binding identity for this one run. Persisted VERBATIM into
     *  `host_binding.observed_at` so selection / execution / disposition records
     *  of one run correlate byte-for-byte (complete immutable binding). This is
     *  NOT the current clock and never replaces it: freshness/staleness/deadline
     *  are still re-checked on EVERY read against the fresh `observed_at` above,
     *  and the last-await `finalRecheck` still re-reads that fresh clock. Optional
     *  so L1 host fixtures that predate this field keep their exact prior
     *  behaviour (fall back to `observed_at`). */
    binding_established_at?: string;
    /** Current worker task/run (required for worker-local). */
    task_key?: string;
    run_id?: string;
    expected: ExpectedHostFacts;
    /** Real FINITE matter budget from card/run state (validated by the store). */
    budget: unknown;
    /** Real budget/reservation preflight under the shared intent lock. Absent ⇒
     *  a fillable gap, never a default grant. `reserved_*` is NOT cost_consumed. */
    budget_preflight: unknown;
    stop_signals?: StopSignal[];
    budget_facts?: BudgetExhaustionFact[];
    authority_gap?: AuthorityFact;
    exemption?: ExemptionFact;
    effect_unknown?: {
        action_ref: string;
    };
    /** Narrow terminal bookkeeping proof from the trusted host. It is never a
     *  new grant, reservation, selection, clock or replay body. */
    executed_action?: ExecutedActionTerminalProof;
}
/** Exact, already-executed action whose terminal records remain to be written
 *  after its own final authorized budget unit was consumed. Every field is a
 *  real host observation; the store still rechecks identity, source, current
 *  files, stops, deadline, paths and the final trusted context. */
export interface ExecutedActionTerminalProof {
    kind: "executed-action-terminal";
    source: LocalSource;
    key: string;
    role: HostRole;
    claim_id: string;
    task_key?: string;
    run_id: string;
    card_path: string;
    card_sha256: string;
    budget_started_at: string;
    authorization_unit: string;
    budget_ref: string;
    matter_ref: string;
    local_ref: string;
    action_ref: string;
    result_ref: string;
    disposition_ref: string;
    executor: string;
    observed_effect: string;
    before_digest: string;
    after_digest: string;
    reservation_ref: string;
    observation_ref: string;
    exhaustion_code: "budget-exhausted";
    preflight_reason: "budget-exhausted";
    available_steps: number;
    available_cost: number;
    held_steps: number;
    held_cost: number;
    in_flight: number;
    steps_consumed: number;
    max_steps: number;
    cost_consumed: number;
    remaining_cost: number;
    no_progress_count: number;
    no_progress_limit: number;
    deadline: string;
}
/** Structured PROOF of a real action/result/target effect, produced by the host
 *  verifier. A boolean or file-present is NOT an `ExecutionProof`; the store
 *  correlates every field with the request and the original selection. */
export interface ExecutionProof {
    action_ref: string;
    result_ref: string;
    /** Identity of the target verifier that produced this proof. */
    verifier_ref: string;
    target_digest: string;
    observed_effect: string;
    /** The verifier's observed effect state. "unknown" is recorded as unknown;
     *  a model self-report can never force "known". */
    effect_state: "known" | "unknown";
    /** Correlated record id (not a boolean). */
    local_ref: string;
    executor: string;
}
export interface ExecutionVerificationRequest {
    key: string;
    source: LocalSource;
    local_ref: string;
    action_ref: string;
    result_ref: string;
    executor: string;
    observed_effect: string;
    expected_target_digest?: string;
    /** The authoritative binding this effect must be correlated with. */
    binding: HostBinding;
}
/** The trusted host adapter. Wired to production by T04..T15; injected as L1
 *  host fixtures in tests. Omitting it, or an absent/refused/throwing method,
 *  makes every controlled write fail closed. */
export interface LocalSelectionHostAdapter {
    /** Return concrete host-observed facts, or undefined when unavailable. */
    readTrustedContext(request: TrustedContextRequest): Promise<TrustedHostContext | undefined>;
    /** Independently verify a real effect and return structured proof, or
     *  undefined when it cannot be established. Optional: absence ⇒ no execution
     *  record is ever written. */
    verifyExecution?(request: ExecutionVerificationRequest): Promise<ExecutionProof | undefined>;
}
/** `selection` is the host-assembled layer-3 business input (minus `host` and
 *  `budget`, which the store supplies from trusted context). */
export interface CommitSelectionRequest {
    source: LocalSource;
    local_ref: string;
    task_key?: string;
    run_id?: string;
    selection: Omit<LocalBusinessSelectionInput, "host" | "budget" | "source" | "local_ref">;
}
export interface AppendExecutionRequest {
    source: LocalSource;
    local_ref: string;
    task_key?: string;
    run_id?: string;
    action_ref: string;
    result_ref: string;
    executor: string;
    observed_effect: string;
    created_at: string;
    /** Untrusted model claim; NEVER sufficient without a verifier proof. */
    claimed_effect_state?: "known" | "unknown";
}
export interface SaveDispositionRequest {
    source: LocalSource;
    disposition_ref: string;
    task_key?: string;
    run_id?: string;
    /** The host-built PmDisposition JSON value (validated by parsePmDisposition). */
    disposition: unknown;
}
/** Pure shape-only read. `ref` is local_ref (selection/execution) or
 *  disposition_ref (disposition). Reads need NO adapter and stay available under
 *  a stop, so read-only recovery clues are preserved. */
export interface ReadRequest {
    source: LocalSource;
    ref: string;
    task_key?: string;
}
export type AnyLocalRecord = LocalSelectionRecordV1 | LocalExecutionRecordV1 | PmDisposition;
/** Result of a controlled write. `host_source_verified` is TRUE only for
 *  `written`/`duplicate` (adapter-relative, NOT a product L2/VC claim). */
export interface LocalWriteResult {
    code: LocalStoreCode;
    /** True only for `written` / `duplicate` (idempotent success). */
    ok: boolean;
    verification: StoreVerification;
    host_source_verified: boolean;
    /** Execution outcome: "known"/"unknown"; absent for selection/disposition. */
    effect_state?: "known" | "unknown";
    /** The committed / duplicate record, when available. */
    record?: AnyLocalRecord;
    /** Fillable gaps for refusals that a consumer can supply (never a grant). */
    gaps: string[];
    reason: string;
    /** Derived physical path (evidence only). */
    path?: string;
    /** Read-only recovery clue for an old-run/foreign existing record. */
    recovery_clue?: RecoveryClue;
}
export interface RecoveryClue {
    path: string;
    /** Shape-only parsed record; NEVER a current capability, never replayed. */
    record: AnyLocalRecord;
    reason: string;
}
/** Result of a pure shape-only read. NEVER reports source verified. */
export interface LocalReadResult<T> {
    verification: "shape-only";
    host_source_verified: false;
    status: "ok" | "absent" | "corrupt" | "invalid-shape" | "refused";
    code: LocalStoreCode;
    /** Shape-valid parsed record, present only for status "ok". */
    record?: T;
    reason: string;
    path: string;
}
export interface LocalStoreConfig {
    /** The `.agenticdoc` root. */
    agenticdoc_root: string;
    key: string;
    /** Trusted host adapter (T04..T15 production wiring; L1 fixtures in tests).
     *  Omitted ⇒ every controlled write fails closed. */
    host_adapter?: LocalSelectionHostAdapter;
    /** Test-only fault seam for the atomic writer. Production leaves undefined;
     *  the default uses real tmp/wx+fsync+rename. NOT a full mock: all locks,
     *  path checks, parsers and host verification still run for real. */
    atomic_write?: (file: string, value: unknown) => void;
    /** Best-effort diagnostic log path; failures here NEVER affect the result
     *  (diagnostic log failure does not globally stop the PM). */
    diagnostic_log?: string;
    /** O_EXCL lock retry tuning, shared by the intent and local locks. */
    lock_options?: LockOptions;
    /** Trusted current-clock reading (epoch ms) for the budget/freshness checks.
     *  Production leaves it undefined: the default is the REAL host clock
     *  (`Date.now`). Tests may inject a deterministic finite clock. A missing or
     *  non-finite reading is a fail-closed refusal, never an unlimited default. */
    clock?: () => number;
}
/** Real atomic write: O_EXCL temp, fsync, rename; finally cleans only OUR temp
 *  file (never another writer's lock/file). Matches `decision-followup.ts`. */
export declare function atomicWriteJson(file: string, value: unknown): void;
export declare class LocalSelectionStore {
    private readonly root;
    private readonly key;
    private readonly adapter;
    private readonly write;
    private readonly diagnosticLog;
    private readonly lockOptions;
    private readonly indexStore;
    private readonly intentLockPath;
    private readonly clock;
    constructor(config: LocalStoreConfig);
    readSelection(req: ReadRequest): LocalReadResult<LocalSelectionRecordV1>;
    readExecution(req: ReadRequest): LocalReadResult<LocalExecutionRecordV1>;
    readDisposition(req: ReadRequest): LocalReadResult<PmDisposition>;
    private readShape;
    /** Commit a PLANNED local selection (never an execution). */
    commitSelection(req: CommitSelectionRequest): Promise<LocalWriteResult>;
    /** Append a REAL execution record (physically separate) only after the
     *  original selection is consistent and a host verifier produced proof. */
    appendExecution(req: AppendExecutionRequest): Promise<LocalWriteResult>;
    /** Persist a necessary PmDisposition to its own physically separate file. */
    saveDisposition(req: SaveDispositionRequest): Promise<LocalWriteResult>;
    private acquireWriteLocks;
    private verifyTrusted;
    /** Cross-check the produced/original record against the host's CURRENT
     *  expected matter/material/basis/parent/budget (drift ⇒ fail closed). */
    private crossCheckExpected;
    /** Duplicate = canonical semantic equal. Conflict = any decision-field
     *  difference. Corrupt/invalid/foreign-or-old-run existing ⇒ reject and never
     *  overwrite. Returns undefined when the file is absent (safe to write). */
    private classifyExisting;
    /** Exact association of the original selection with BOTH the request and
     *  the current trusted identity. Shape validity alone is not association: a
     *  valid record for another ref/source/key/task/run at this filename must
     *  not authorize an execution for the requested identity. Absent↔present
     *  task/run differences are drift too. */
    private originalVerdict;
    private finalRecheck;
    /** "Re-read then commit": re-resolve the authoritative row just before the
     *  write and refuse if the binding drifted while we held the intent lock. */
    private recheckBinding;
    /** Best-effort diagnostic log: a failure here NEVER changes the result. */
    private diagnose;
}
export declare const LOCAL_STORE_SCHEMA_ID = "decision-handoff/v1";
//# sourceMappingURL=local-selection-store.d.ts.map