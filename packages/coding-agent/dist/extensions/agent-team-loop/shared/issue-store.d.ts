/**
 * shared/issue-store.ts — T-03 of key `mw-issue-feedback`: the UNIQUE TS host
 * store for MW product-feedback cards, development progress, reporter replies
 * and each same-machine project's own minimal ID/pending index.
 *
 * Design anchors: `spec.md` AC-001/002/003/004/006; `design.md` D-002, D-003,
 * §2, §4, §5 and §7; DRQ-2's append-only / O_EXCL / client-ID idempotency.
 * This module CONSUMES the accepted pure model (`issue-model.ts`) and the
 * explicit dev-root resolver (`issue-root.ts`); it does not fork their schema,
 * state vocabulary, preview, redaction, projection or root-discovery logic.
 *
 * Physical layout (all paths are derived from validated canonical roots, never
 * from a caller-supplied target file):
 *   <devRepo>/.agenticdoc/mw-issue-feedback/authority/
 *     authority.lock
 *     events/<feedback-id>.jsonl         append-only hash-chained event log
 *   <project>/.agenticdoc/mw-issue-feedback/
 *     index.lock
 *     index.json                        IDs + minimal pending/ack metadata
 *     pending/<feedback-id>.json        confirmed, redacted copy (offline only)
 *
 * Invariants:
 *  - One feedback ID has one authority log, whose FIRST and ONLY `created`
 *    event carries the confirmed redacted card. A same-ID/same-digest replay
 *    appends nothing; a same-ID/different-content replay refuses without
 *    overwriting either authority bytes or a local pending copy.
 *  - Authority writes and local ack are deliberately NOT a cross-file
 *    transaction. Before an authority attempt the local state is `in-flight`;
 *    if the ACK is lost, the user sees `待核实` and the next retry verifies by
 *    ID against the authority before marking `submitted`. An unavailable or
 *    ambiguous authority leaves a confirmed redacted pending copy and says
 *    `未提交`, never `已提交`.
 *  - All authority updates are serialized by a token-owned O_EXCL lock. Every
 *    event carries `seq`, `prev_sha256`, `sha256`, a tz-aware `at`, a trusted
 *    entry `source` and `by`. `dev_update` additionally carries a validated
 *    `DevUpdate`; `reporter_reply` carries a validated `ReporterReply`.
 *  - Any malformed UTF-8/JSON, duplicate JSON key, broken hash chain, wrong
 *    schema/key set, digest mismatch, missing authority row for a submitted
 *    local row, link/junction redirect or out-of-tree path is an explicit
 *    `IssueStoreError`. Corrupt bytes are NEVER filtered, rewritten or repaired.
 *  - Reads by project consult that project's local index FIRST. A foreign ID
 *    is not read from the authority; a no-ID list never enumerates authority
 *    files. When the authority is unavailable, status/list refuse to present
 *    any stale cached development state.
 *  - Writes require a trusted project/dev PM actor, a non-worker environment,
 *    a real confirmation and a canonical root match. This is an MW ENTRY-PATH
 *    gate only: a same-OS-user process that writes these files directly is
 *    outside this module's security guarantee. It is not an OS sandbox or ACL.
 *
 * No service, no network, no cwd discovery, no credential/env scan, no
 * automatic log/source upload, no auto-repair, no ID generation inside the pure
 * model, no cross-machine sync, no installation/restart and no UI wiring.
 * T-04 owns the trusted TUI confirmation and injectable-store command surface.
 */
import { type Confirmation, type DevStateView, type DevStatus, type DevUpdate, type IssueCard, type IssueListRow, type IssuePreparation, type LocalEffectiveResult, type LocalEvidence, type ReporterReply, type SourceTag, type UserProjection } from "./issue-model.ts";
import { type IssueDevRootFailure, type IssueDevRootResolved } from "./issue-root.ts";
export declare const ISSUE_STORE_SCHEMA = 1;
export declare const ISSUE_ID_PREFIX = "fb-";
export declare const ISSUE_ID_PATTERN: RegExp;
export declare const ISSUE_LOCAL_DIR_PARTS: readonly [".agenticdoc", "mw-issue-feedback"];
export declare const ISSUE_AUTHORITY_DIR_PARTS: readonly [".agenticdoc", "mw-issue-feedback", "authority"];
export declare const ISSUE_EVENTS_DIR_BASENAME = "events";
export declare const ISSUE_PENDING_DIR_BASENAME = "pending";
export declare const ISSUE_LOCAL_INDEX_BASENAME = "index.json";
export declare const ISSUE_LOCAL_LOCK_BASENAME = "index.lock";
export declare const ISSUE_AUTHORITY_LOCK_BASENAME = "authority.lock";
export declare const ISSUE_LOCAL_INDEX_KIND = "mw-issue-local-index";
export declare const ISSUE_PENDING_COPY_KIND = "mw-issue-pending-copy";
export declare const ISSUE_AUTHORITY_EVENT_KIND = "mw-issue-authority-event";
export declare const GENESIS_SHA256: string;
export declare const ZERO_INSTANT = "1970-01-01T00:00:00.000Z";
export declare const ISSUE_DISPLAY_SUBMITTED = "\u5DF2\u63D0\u4EA4";
export declare const ISSUE_DISPLAY_VERIFY_PENDING = "\u5F85\u6838\u5B9E";
export declare const ISSUE_DISPLAY_NOT_SUBMITTED = "\u672A\u63D0\u4EA4";
export declare const ISSUE_DISPLAY_CONFLICT = "\u51B2\u7A81";
export declare const ISSUE_DISPLAY_REFUSED = "\u62D2\u7EDD";
export declare const ISSUE_DISPLAY_UNKNOWN = "\u672A\u77E5";
export declare const ISSUE_AUTHORITY_UNAVAILABLE_TEXT = "\u6743\u5A01\u8BB0\u5F55\u5165\u53E3\u4E0D\u53EF\u8FBE\uFF0C\u72B6\u6001\u65E0\u6CD5\u66F4\u65B0";
/** Explicit boundary statement for the command/UI and independent reviewers. */
export declare const ISSUE_STORE_ENTRY_ONLY_NOTICE = "MW entry-path write gate only; it does not stop a same-OS-user process from directly editing the pointer, authority files or a project's local index.";
export declare const ISSUE_LOCAL_STATES: readonly ["pending", "in-flight", "submitted", "conflict"];
export type IssueLocalState = (typeof ISSUE_LOCAL_STATES)[number];
export type IssueDisplayState = IssueLocalState | "none";
export declare const ISSUE_LAST_ERROR_KINDS: readonly ["unavailable", "lock-busy", "duplicate-conflict", "ack-lost", "corrupt", "authority-missing", "pending-copy-missing"];
export type IssueLastErrorKind = (typeof ISSUE_LAST_ERROR_KINDS)[number] | null;
export declare const ISSUE_EVENT_KINDS: readonly ["created", "dev_update", "reporter_reply"];
export type IssueEventKind = (typeof ISSUE_EVENT_KINDS)[number];
export declare const ISSUE_EVENT_SOURCES: readonly ["project-pm", "dev-pm"];
export type IssueEventSource = (typeof ISSUE_EVENT_SOURCES)[number];
export declare const ISSUE_ACTOR_ROLES: readonly ["pm", "worker", "unknown"];
export type IssueActorRole = (typeof ISSUE_ACTOR_ROLES)[number];
export declare const ISSUE_ACTOR_SCOPES: readonly ["project", "dev"];
export type IssueActorScope = (typeof ISSUE_ACTOR_SCOPES)[number];
export declare const ISSUE_OPERATION_CODES: readonly ["submitted", "already-submitted", "pending", "ack-lost", "duplicate-conflict", "unconfirmed", "credential-detected", "invalid-input", "worker-forbidden", "untrusted-window", "foreign-project", "authority-unavailable", "authority-missing", "pending-copy-missing", "missing-local-record", "not-owned", "lock-busy", "corrupt", "written", "ok"];
export type IssueOperationCode = (typeof ISSUE_OPERATION_CODES)[number];
export declare const ISSUE_STORE_ERROR_CODES: readonly ["E-ISSUE-STORE-INVALID_INPUT", "E-ISSUE-STORE-CORRUPT", "E-ISSUE-STORE-LOCK_BUSY", "E-ISSUE-STORE-LOCK_RELEASE_FAILED", "E-ISSUE-STORE-WRITE_FAILED", "E-ISSUE-STORE-AUTHORITY_MISSING"];
export type IssueStoreErrorCode = (typeof ISSUE_STORE_ERROR_CODES)[number];
/** Hard integrity / I/O failures. Business refusals use structured results. */
export declare class IssueStoreError extends Error {
    readonly code: IssueStoreErrorCode;
    readonly target: string | null;
    constructor(code: IssueStoreErrorCode, message: string, target?: string | null);
}
/** Host-observed actor facts. `role`, `trustedWindow` and `writeAuthorized`
 * are NOT model claims and are not OS authentication: T-04 passes them only
 * after a real TUI confirmation in a PM window. `PI_WORKER_TASK` is checked by
 * the store independently so a worker cannot self-promote with actor fields. */
export interface IssueStoreActor {
    role: IssueActorRole;
    scope: IssueActorScope;
    projectRoot: string;
    projectLabel: string;
    by: string;
    trustedWindow: boolean;
    writeAuthorized: boolean;
}
export interface IssueLockOptions {
    retries?: number;
    baseDelayMs?: number;
}
export interface IssueAuthorityCommit {
    event: IssueAuthorityEvent;
    created: boolean;
    verifiedById: boolean;
}
/** Deterministic fault seams for offline fixtures. Production leaves these
 * undefined; all locks, real file reads/writes and strict parsers still run. */
export interface IssueStoreHooks {
    afterAuthorityCommit?: (commit: IssueAuthorityCommit) => void;
    beforeLocalAck?: (commit: IssueAuthorityCommit) => void;
}
export interface IssueStoreOptions {
    /** Absolute current-project root. No cwd fallback and no caller path. */
    projectRoot: string;
    /** Injected for offline fixtures; worker detection uses the SAME env. */
    env?: NodeJS.ProcessEnv;
    home?: string;
    pointerFile?: string;
    crossCheckRoots?: readonly string[];
    lockOptions?: IssueLockOptions;
    hooks?: IssueStoreHooks;
}
export interface IssueSubmitRequest {
    actor: IssueStoreActor;
    /** The complete model preparation shown to the user, never an IssueDraft. */
    preparation: IssuePreparation;
    /** Real TUI confirmation of the full redacted preview. */
    confirmation: Confirmation;
    /** Transient known secrets for fail-closed verification; NEVER persisted. */
    knownSecrets?: readonly string[];
}
export interface IssueRetryRequest {
    actor: IssueStoreActor;
    id: string;
}
export interface IssueProgressFields {
    status: DevStatus;
    statusNote: string;
    nextAction: string | null;
    fixCommit: string | null;
    releaseVersion: string | null;
    questionToReporter: string | null;
}
export interface IssueProgressRequest {
    actor: IssueStoreActor;
    id: string;
    update: IssueProgressFields;
    /** Complete redacted preview of exactly the fields written. */
    preview: string;
    confirmation: Confirmation;
    knownSecrets?: readonly string[];
}
export interface IssueReplyFields {
    text: string;
    /** Project replies are confirmed user statements, not window guesses. */
    source: SourceTag;
    inReplyTo: string | null;
}
export interface IssueReplyRequest {
    actor: IssueStoreActor;
    id: string;
    reply: IssueReplyFields;
    preview: string;
    confirmation: Confirmation;
    knownSecrets?: readonly string[];
}
export interface IssueStatusRequest {
    actor: IssueStoreActor;
    id: string;
    /** T-04 supplies real local evidence; absent means explicit unknown. */
    localEvidence?: LocalEvidence;
}
export interface IssueListRequest {
    actor: IssueStoreActor;
}
export interface IssueAuthorityAck {
    seq: number;
    event_sha256: string;
    at: string;
    verified_at: string;
}
export interface IssueLocalRecord {
    id: string;
    submission_digest: string;
    card_sha256: string;
    project_label: string;
    state: IssueLocalState;
    attempts: number;
    created_at: string;
    updated_at: string;
    last_error_kind: IssueLastErrorKind;
    authority_ack: IssueAuthorityAck | null;
}
export interface IssueLocalIndex {
    schema: 1;
    kind: "mw-issue-local-index";
    project_fingerprint: string;
    updated_at: string;
    records: IssueLocalRecord[];
}
export interface IssuePendingCopy {
    schema: 1;
    kind: "mw-issue-pending-copy";
    id: string;
    submission_digest: string;
    card_sha256: string;
    preview_sha256: string;
    confirmed_at: string;
    confirmed_by: string;
    project_label: string;
    card: IssueCard;
}
interface IssueEventBase {
    schema: 1;
    kind: IssueEventKind;
    id: string;
    seq: number;
    prev_sha256: string;
    sha256: string;
    submission_digest: string;
    project_label: string;
    at: string;
    source: IssueEventSource;
    by: string;
}
export interface IssueCreatedEvent extends IssueEventBase {
    kind: "created";
    card_sha256: string;
    preview_sha256: string;
    confirmed_at: string;
    confirmed_by: string;
    card: IssueCard;
}
export interface IssueDevUpdateEvent extends IssueEventBase {
    kind: "dev_update";
    update: DevUpdate;
}
export interface IssueReporterReplyEvent extends IssueEventBase {
    kind: "reporter_reply";
    reply: ReporterReply;
}
export type IssueAuthorityEvent = IssueCreatedEvent | IssueDevUpdateEvent | IssueReporterReplyEvent;
export type IssueAuthorityEventDraft = Omit<IssueCreatedEvent, "sha256"> | Omit<IssueDevUpdateEvent, "sha256"> | Omit<IssueReporterReplyEvent, "sha256">;
export interface IssueAuthorityState {
    exists: boolean;
    id: string;
    events: IssueAuthorityEvent[];
    created: IssueCreatedEvent | null;
    card: IssueCard | null;
    submissionDigest: string | null;
    cardSha256: string | null;
    projectLabel: string | null;
    lastSha256: string;
    lastSeq: number;
}
interface IssueOperationBase {
    ok: boolean;
    code: IssueOperationCode;
    id: string;
    state: IssueDisplayState;
    submitted: boolean;
    authorityReachable: boolean;
    display: string;
    message: string;
    reason: string;
    attempts: number;
    rootFailure: IssueDevRootFailure | null;
}
export interface IssueSubmitResult extends IssueOperationBase {
    created: boolean;
    verifiedById: boolean;
    event: IssueAuthorityEvent | null;
    localRecord: IssueLocalRecord | null;
}
export interface IssueMutationResult {
    ok: boolean;
    code: IssueOperationCode;
    id: string;
    authorityReachable: boolean;
    message: string;
    reason: string;
    event: IssueAuthorityEvent | null;
    card: IssueCard | null;
    seq: number;
    rootFailure: IssueDevRootFailure | null;
}
export interface IssueStoreListRow extends IssueListRow {
    localState: IssueLocalState;
    submitted: boolean;
    authorityVerified: boolean;
}
export interface IssueListResult {
    ok: boolean;
    code: IssueOperationCode;
    authorityReachable: boolean;
    rows: IssueStoreListRow[];
    message: string;
    reason: string;
    rootFailure: IssueDevRootFailure | null;
}
export interface IssueStatusResult {
    ok: boolean;
    code: IssueOperationCode;
    id: string;
    authorityReachable: boolean;
    authorityVerifiedById: boolean;
    localAck: boolean;
    localState: IssueDisplayState;
    submitted: boolean;
    display: string;
    message: string;
    reason: string;
    text: string;
    localRecord: IssueLocalRecord | null;
    card: IssueCard | null;
    projection: UserProjection | null;
    development: DevStateView | null;
    pendingQuestion: string | null;
    localEffective: LocalEffectiveResult | null;
    events: IssueAuthorityEvent[];
    rootFailure: IssueDevRootFailure | null;
}
/** Explicitly typed requests for the dev authority's own inbox. They are NOT
 * IssueListRequest/IssueStatusRequest: an incoming read must never carry (or
 * fabricate) localEvidence, a project local index, an ACK or a local state. */
export interface IssueIncomingListRequest {
    actor: IssueStoreActor;
}
export interface IssueIncomingReadRequest {
    actor: IssueStoreActor;
    id: string;
}
export type IssueIncomingCode = "ok" | "invalid-input" | "worker-forbidden" | "untrusted-window" | "foreign-project" | "authority-unavailable" | "authority-missing" | "corrupt";
/** One row of the dev authority's events directory. `needsReply` comes from
 * the model's stable dev_update.sha256 question identity, never from the last
 * dev update's questionToReporter field. No localState/submitted/ACK columns:
 * the dev window has no evidence about any project's installed artifact. */
export interface IssueIncomingRow extends IssueListRow {
    projectLabel: string;
}
export interface IssueIncomingListResult {
    ok: boolean;
    code: IssueIncomingCode;
    rows: IssueIncomingRow[];
    message: string;
    reason: string;
    rootFailure: IssueDevRootFailure | null;
}
export interface IssueIncomingReadResult {
    ok: boolean;
    code: IssueIncomingCode;
    id: string;
    message: string;
    reason: string;
    /** Complete, control-neutralized card render + explicit pending question.
     * No local-effectiveness claim: dev status is never any project's install. */
    text: string;
    projectLabel: string | null;
    /** In-memory replay ONLY (carries the store's questionEventHashes
     * projection). Never persisted: JSON.stringify of a replayed card WOULD
     * include that enumerable projection, so no digest/preview/persistence path
     * may consume this card as canonical bytes. */
    card: IssueCard | null;
    events: IssueAuthorityEvent[];
    development: DevStateView | null;
    /** Explicit single newest unanswered question by event sha256. */
    pendingQuestion: string | null;
    rootFailure: IssueDevRootFailure | null;
}
export declare function issueTextSha256(text: string): string;
/** The model's 16-hex submission digest, recomputed from the canonical card. */
export declare function issueSubmissionDigest(card: IssueCard): string;
export declare function issueCardSha256(card: IssueCard): string;
export declare function newIssueId(): string;
export declare function isIssueId(value: unknown): value is string;
export declare function issueLocalBasePath(projectRoot: string): string;
export declare function issueLocalIndexPath(projectRoot: string): string;
export declare function issueLocalLockPath(projectRoot: string): string;
export declare function issuePendingCopyPath(projectRoot: string, id: string): string;
export declare function issueAuthorityBasePath(devRoot: string): string;
export declare function issueAuthorityLockPath(devRoot: string): string;
export declare function issueAuthorityLogPath(devRoot: string, id: string): string;
interface RootResolution {
    ok: boolean;
    resolved: IssueDevRootResolved | null;
    failure: IssueDevRootFailure | null;
}
export interface IssueProgressPreviewContext {
    id: string;
    at: string;
    source: IssueEventSource;
    by: string;
}
export interface IssueReplyPreviewContext {
    id: string;
    at: string;
    source: IssueEventSource;
    by: string;
}
/** Full (never truncated) preview of exactly the progress fields written.
 * The caller MUST already have desensitized the text. The store rejects any
 * credential-shaped content rather than silently redacting a confirmation. */
export declare function renderDevUpdatePreview(fields: IssueProgressFields, context: IssueProgressPreviewContext): string;
export declare function renderReporterReplyPreview(fields: IssueReplyFields, context: IssueReplyPreviewContext): string;
export declare class IssueStore {
    readonly projectRoot: string;
    readonly env: NodeJS.ProcessEnv;
    readonly home: string | undefined;
    readonly pointerFile: string | undefined;
    readonly crossCheckRoots: readonly string[] | undefined;
    readonly lockOptions: IssueLockOptions;
    readonly hooks: IssueStoreHooks;
    constructor(options: IssueStoreOptions);
    /** The explicit resolved dev root is the ONLY authority root; a resolver
     * failure is surfaced verbatim with no cwd/installed-script fallback. */
    resolveRoot(): RootResolution;
    validateSubmission(request: IssueSubmitRequest): {
        result: IssueSubmitResult | null;
        pending: IssuePendingCopy | null;
    };
    conflictSubmission(identity: Pick<IssuePendingCopy, "id" | "submission_digest" | "card_sha256">, reason: string, state: IssueDisplayState, attempts: number): IssueSubmitResult;
    authorityMatchesRecord(state: IssueAuthorityState, record: IssueLocalRecord): boolean;
    writeOfflinePending(pending: IssuePendingCopy, code: IssueOperationCode, reason: string, rootFailure: IssueDevRootFailure | null, lastError: IssueLastErrorKind): Promise<IssueSubmitResult>;
    submit(request: IssueSubmitRequest): Promise<IssueSubmitResult>;
    retry(request: IssueRetryRequest): Promise<IssueSubmitResult>;
    appendProgress(request: IssueProgressRequest): Promise<IssueMutationResult>;
    reply(request: IssueReplyRequest): Promise<IssueMutationResult>;
    status(request: IssueStatusRequest): IssueStatusResult;
    list(request: IssueListRequest): IssueListResult;
    /** Dev read identity: the store's canonical current-project root must BE the
     * explicitly bound + marker-validated dev root (`mode=local`). An ordinary
     * project that merely holds a pointer resolves `mode=external` and is refused
     * here; a worker env, a non-PM/dev/untrusted actor and a foreign actor root
     * are refused BEFORE any authority file is read. No wrong-root fallback. */
    private incomingGate;
    /** Read-only events directory derived ONLY from the validated dev root. No
     * mkdir, no lock, no repair: a link/junction/outside-tree segment throws an
     * explicit E-ISSUE-STORE-CORRUPT. */
    private incomingEventsParent;
    /** Enumerate the dev authority's incoming cards. Each entry is strictly
     * validated and fully replayed through the accepted hash chain: ONE bad
     * entry or card makes the WHOLE enumeration fail, never a silently filtered
     * \"complete\" list. No project local index, ACK, state or install claim. */
    listIncoming(request: IssueIncomingListRequest): IssueIncomingListResult;
    /** Read ONE incoming card + its whole verified timeline. The ID/path is
     * derived from the validated dev root, never from a caller-supplied target;
     * a missing/broken/linked log is an explicit unknown/error with no fallback
     * to a foreign project's cwd, local index or a stored snapshot. */
    readIncoming(request: IssueIncomingReadRequest): IssueIncomingReadResult;
}
export {};
//# sourceMappingURL=issue-store.d.ts.map