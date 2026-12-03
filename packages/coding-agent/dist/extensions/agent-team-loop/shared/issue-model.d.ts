/**
 * shared/issue-model.ts — T-01 of key `mw-issue-feedback`: the SINGLE domain
 * model for MW product-issue scene facts, development progress and the
 * reporter-facing views.
 *
 * Design anchors: `design.md` D-001 (guided scene form, not a pasted log),
 * D-002 / §2 (one ID, development progress + supplement question/reply), §2
 * card fields and §3 flows; `spec.md` §3 AC-001/002/004/005. The store
 * (`shared/issue-store.ts`, T-03), the root locator (T-02) and the pi window
 * (`pm/issue-command.ts`, T-04) own all I/O; this module owns none.
 *
 * Invariants enforced here (all pure, deterministic, in-memory):
 *
 * - Three distinct times: failure occurrence (reporter-stated), submission and
 *   environment capture (window-recorded). A current reading NEVER fills a
 *   failure-time field; `observed` values in the failure-time environment are
 *   downgraded to unknown, and an `observed` value without a legal capture
 *   time is downgraded too (D-001: "当前实测不可冒充故障时快照").
 * - Every value carries `source = observed|user|unknown` and an observation
 *   time. A missing value is an explicit unknown; nothing is guessed or
 *   truncated. Reproduction may be unknown ("复现未知/仅发生一次").
 * - Known credentials and high-confidence token shapes are scrubbed from
 *   every text field that can enter the persistent payload. Only explicitly
 *   selected diagnostic fragments enter it. The full redacted preview is a
 *   complete render of exactly that payload (no summary, no truncation).
 * - Unconfirmed input stays in the in-memory `IssueDraft`/`IssuePreparation`.
 *   `confirmIssue` is the only producer of `ConfirmedIssue` and requires an
 *   explicit confirmation plus the digest of the complete preview. It performs
 *   no write, generates no ID and calls no clock: the caller (store/command)
 *   owns persistence, ID creation and the human confirmation UI.
 * - No role/approval gate is added here. AC-006 (reject an unauthorized worker
 *   write) belongs to the command/store write gate, not to the value model.
 *
 * Leaf module: `node:crypto` (hashing only) and `Date.parse` (pure) are the
 * only runtime facilities. No filesystem access, no network, no environment
 * lookup, no wall-clock call, no inline/dynamic imports.
 */
import { type IssueTextMode } from "./issue-text.ts";
export declare const SOURCE_TAGS: readonly ["observed", "user", "unknown"];
/** Where a value came from. `unknown` is a first-class value, never a guess. */
export type SourceTag = (typeof SOURCE_TAGS)[number];
/** spec §2 state vocabulary; no reject/duplicate/withdrawn words are added. */
export declare const DEV_STATUSES: readonly ["待分诊", "修复中", "已修复", "已发布"];
export type DevStatus = (typeof DEV_STATUSES)[number];
export declare const REPRODUCTION_FREQUENCIES: readonly ["每次", "偶发", "未知"];
export type ReproductionFrequency = (typeof REPRODUCTION_FREQUENCIES)[number];
export declare const LOCAL_EFFECTIVE_STATES: readonly ["verified", "not-verified", "unknown"];
export type LocalEffective = (typeof LOCAL_EFFECTIVE_STATES)[number];
/** Explicit missing-value label in every user-visible rendering. */
export declare const UNKNOWN = "\u672A\u77E5";
export declare const REDACTION_MARK = "[REDACTED]";
export declare const VERIFIED_PHRASE = "\u672C\u9879\u76EE\u5DF2\u9A8C\u8BC1\u5DF2\u7528\u4E0A\u4FEE\u590D";
export declare const NOT_VERIFIED_PHRASE = "\u672C\u9879\u76EE\u672A\u9A8C\u8BC1\u5DF2\u7528\u4E0A\u4FEE\u590D";
/** A scene value: text OR a tz-aware ISO instant (for time fields). `null`
 * means unknown. `at` is the observation/statement/capture time. */
export interface Observation {
    value: string | null;
    source: SourceTag;
    /** tz-aware ISO-8601 instant, or null when the time itself is unknown. */
    at: string | null;
}
export declare function unknownObservation(): Observation;
/** Reporter-stated value. `at` is the statement time when known. */
export declare function userObservation(value: string | null, at?: string | null): Observation;
/** Window-measured value; `at` is mandatory at normalization time. */
export declare function observedObservation(value: string | null, at: string | null): Observation;
/** A legal tz-aware ISO instant. Naive local times are refused: design §2
 * requires "均含时区或说明未知" (`unknown` is represented by null). */
export declare function isInstant(value: string | null | undefined): value is string;
export interface RedactionResult {
    text: string;
    /** Number of replacements actually made (for the preparation notes). */
    redactions: number;
}
/** Scrub exact known credential values (caller-supplied; they are NEVER stored
 * in the card) plus high-confidence token/assignment shapes. Pure string work:
 * no file or environment reading. The caller must pass real known secrets, not
 * short fragments that occur inside ordinary words. */
export declare function redactSecrets(text: string, knownSecrets?: readonly string[]): RedactionResult;
export interface EnvironmentFacts {
    mwVersion: Observation;
    piVersion: Observation;
    platform: Observation;
    windowType: Observation;
}
export interface ObservedEnvironmentFacts extends EnvironmentFacts {
    bundleStatus: Observation;
    serveStatus: Observation;
}
export interface DiagnosticCandidate {
    id: string;
    kind: "log" | "error" | "attachment-ref";
    /** Raw candidate text. Only selected ids (after redaction) reach the card. */
    text: string;
}
export interface ConfirmedFragment {
    id: string;
    kind: "log" | "error" | "attachment-ref";
    /** Redacted full text; never truncated. */
    text: string;
    /** Only the user can select a diagnostic fragment. */
    source: "user";
}
/** In-memory report form. NEVER persist this type: candidate fragment text and
 * unconfirmed values live here only. `id` is supplied by the store (this model
 * generates no ID), `title` is the one-line phenomenon. */
export interface IssueDraft {
    id: string;
    title: string;
    /** Non-sensitive identifier of the reporting project. */
    projectLabel: string;
    /** MW component/entry; unknown renders as "待分诊", never a guessed locator. */
    component: Observation;
    /** Failure occurrence time (reporter-stated, value is an ISO instant). */
    occurredAt: Observation;
    trigger: Observation;
    precondition: Observation;
    expected: Observation;
    actual: Observation;
    impact: Observation;
    reproductionSteps: Observation;
    reproductionFrequency: ReproductionFrequency | null;
    /** Verbatim key error text chosen by the user; no summary truncation. */
    errorExcerpt: Observation;
    /** Environment AS REPORTED for the failure moment: user/unknown only. */
    environmentAtFailure: EnvironmentFacts;
    /** Environment MEASURED NOW by the window: observed/unknown only. */
    observedEnvironment: ObservedEnvironmentFacts;
    diagnosticCandidates: readonly DiagnosticCandidate[];
    selectedFragmentIds: readonly string[];
}
export interface DevUpdate {
    /** tz-aware update time. */
    at: string;
    /** Author label (bookkeeping, NOT an approval/role gate). */
    by: string;
    status: DevStatus;
    /** Triage conclusion / status reason (development-side explanation). */
    statusNote: string;
    nextAction: string | null;
    /** Fix commit, kept separate from the release version (design §2). */
    fixCommit: string | null;
    /** Published version, kept separate from the fix commit. */
    releaseVersion: string | null;
    /** Concrete supplement question to the reporter, under the same ID. */
    questionToReporter: string | null;
}
export interface ReporterReply {
    at: string;
    /** Confirmed + redacted; appended, never overwriting the original scene. */
    text: string;
    source: SourceTag;
    inReplyTo: string | null;
}
/** The single persistent payload shape: normalized, source-tagged, redacted. */
export interface IssueCard {
    schema: 1;
    id: string;
    title: string;
    projectLabel: string;
    component: Observation;
    /** 故障发生时间 (user / unknown). */
    occurredAt: Observation;
    /** 提交时间 (window-recorded observed / unknown). */
    submittedAt: Observation;
    /** 环境采集时间 (window-recorded observed / unknown). */
    environmentObservedAt: Observation;
    scene: {
        trigger: Observation;
        precondition: Observation;
        expected: Observation;
        actual: Observation;
        impact: Observation;
        reproductionSteps: Observation;
        reproductionFrequency: ReproductionFrequency;
        errorExcerpt: Observation;
        environmentAtFailure: EnvironmentFacts;
        observedEnvironment: ObservedEnvironmentFacts;
    };
    diagnostics: ConfirmedFragment[];
    devTimeline: DevUpdate[];
    reporterReplies: ReporterReply[];
    /** In-memory projection ONLY, NEVER persisted: `questionEventHashes[i]` is
     * the sha256 of the dev_update authority event that produced
     * `devTimeline[i]`. Attached by the store after replaying the hash chain
     * (see `withQuestionIdentities`); a created card (empty timeline) and every
     * stored event never carry it, and it never enters canonicalPayload, the
     * preview or any digest. `appendDevUpdate` clears it because a dev-timeline
     * change invalidates the 1:1 alignment. `pendingQuestion` uses these stable
     * identities to decide whether a reply answers a specific question, instead
     * of comparing reply clocks. */
    questionEventHashes?: string[];
}
export interface PrepareOptions {
    /** Window-recorded submission instant (NOT the failure occurrence time). */
    submittedAt: string | null;
    /** Window-recorded environment capture instant. */
    environmentObservedAt: string | null;
    /** Known credential values; used transiently, never stored in the card. */
    knownSecrets?: readonly string[];
    /** Explicit in-memory text boundary: raw ingress or canonical replay/render. */
    textMode?: IssueTextMode;
}
export interface IssuePreparation {
    /** In-memory candidate payload. NOT approved for persistence. */
    card: IssueCard;
    /** Full redacted preview of exactly the payload that would be sent. */
    preview: string;
    previewSha256: string;
    /** Stable content digest (sha256 of the canonical payload, 16 hex chars)
     * for the store's same-ID idempotency check (T-03). */
    submissionDigest: string;
    redactions: number;
    /** Human-readable downgrades/drops; no raw sensitive text. */
    notes: string[];
}
export interface Confirmation {
    confirmed: boolean;
    /** tz-aware instant of the human confirmation. */
    confirmedAt: string | null;
    /** Digest of the COMPLETE preview the user actually saw. */
    previewSha256: string;
}
export interface ConfirmedIssue {
    /** Explicit hand-off marker for the store; the model itself writes nothing. */
    readonly approvedForPersistence: true;
    card: IssueCard;
    submissionDigest: string;
    confirmedAt: string;
}
/** Stable serialization for the store's byte/idempotency comparisons. Field
 * insertion order is fixed by the constructors in this module. */
export declare function canonicalPayload(card: IssueCard): string;
/** Build the in-memory candidate card + full redacted preview + digests. No I/O,
 * no clock, no ID generation, no persistence, no mutation of the draft. */
export declare function prepareIssue(draft: IssueDraft, options: PrepareOptions): IssuePreparation;
/** The ONLY producer of a payload approved for persistence. Refusal, an invalid
 * confirmation time, a preview mismatch, or a forged preparation all yield
 * `null` — i.e. nothing the store could write (AC-002: 拒绝确认共享端新增=0). */
export declare function confirmIssue(prep: IssuePreparation, confirmation: Confirmation): ConfirmedIssue | null;
/** Append a development-side update; pure (returns a new card). All free text
 * is redacted. The original scene is never overwritten. */
export declare function appendDevUpdate(card: IssueCard, update: DevUpdate, knownSecrets?: readonly string[], textMode?: IssueTextMode): IssueCard;
/** Append a reporter reply under the SAME ID; pure and redacted. */
export declare function appendReporterReply(card: IssueCard, reply: ReporterReply, knownSecrets?: readonly string[], textMode?: IssueTextMode): IssueCard;
export interface DevStateView {
    status: DevStatus | typeof UNKNOWN;
    /** Development-side reason/triage conclusion; never a reporter fact. */
    statusNote: string;
    nextAction: string;
    /** Folded last non-null fix commit (separate from releaseVersion). */
    fixCommit: string;
    /** Folded last non-null release version. */
    releaseVersion: string;
    questionToReporter: string;
    updatedAt: string | null;
    by: string;
}
/** Latest visible development state. Status/note/next/question come from the
 * LAST update; fix commit and release version are folded across the timeline
 * (they are registered at different moments, design §2). Absent values are
 * explicit "未知". */
export declare function latestDevState(card: IssueCard): DevStateView;
/** Attach the stable authority-event identities to an in-memory replayed card.
 * Pure: returns a NEW card. `devUpdateEventHashes[i]` is the sha256 of the
 * dev_update authority event that produced `devTimeline[i]` (all real chain
 * hashes; nothing is forged here). This is projection metadata for
 * question/reply matching, NOT persistent schema: a created card (empty
 * timeline) and every stored event never carry it, and it never enters
 * canonicalPayload / preview / any digest. `appendDevUpdate` clears it because
 * a dev-timeline change invalidates the alignment. Only the store calls this,
 * after replaying the full hash chain, so the identities are authentic. */
export declare function withQuestionIdentities(card: IssueCard, devUpdateEventHashes: readonly string[]): IssueCard;
/** The most recent supplement question still lacking its own answer, or null.
 *
 * The pending question is the SINGLE newest question-bearing dev_update (the
 * original single-latest-question rule is preserved: older questions are
 * superseded once a newer question is asked, matching latestDevState and the
 * window's reply target). Later dev updates with no question are skipped, so
 * they never swallow that pending question.
 *
 * "Answered" is decided by STABLE EVENT IDENTITY, never by a clock: that
 * newest question is cleared ONLY when some reply's `inReplyTo` equals the
 * sha256 of the exact dev_update event that owns it. Intentional consequences
 * (F3):
 *  - A late reply bound to an OLD question's event hash does not clear the
 *    newer pending question, even if the reply's time is later; only a reply
 *    naming the newest question's event clears it ("晚回复 Q1 不清 Q2 /
 *    明确回 Q2 才清 Q2").
 *  - Two questions sharing a timestamp stay distinguishable by their distinct
 *    event hashes.
 *  - null / created / no-question-update / time-based / unknown / foreign
 *    references are mere supplements: they never equal the question's event
 *    hash, so they clear nothing. A reply's clock is never consulted.
 *  - Old questions are NOT re-surfaced after the newest one is answered; the
 *    rule is applied uniformly here, in summarizeForList.needsReply and in
 *    store.status.pendingQuestion (all share this single projection).
 *  - A card with no identity projection (a pure in-memory card never replayed
 *    from an authority chain) resolves nothing, so it fail-closed keeps its
 *    newest question pending; it never infers "answered" from times. */
export declare function pendingQuestion(card: IssueCard): string | null;
export interface IssueListRow {
    id: string;
    title: string;
    status: DevStatus | typeof UNKNOWN;
    updatedAt: string | null;
    /** Whether the reporter still owes a supplement answer. */
    needsReply: boolean;
}
export declare function summarizeForList(card: IssueCard): IssueListRow;
/** Pure, no-ID list projection: ONLY cards of the current project are listed
 * (AC-004 "无 ID 时只列本项目登记的反馈"). Cross-project record access and the
 * worker write gate remain store/command responsibilities. */
export declare function listIssuesForProject(cards: readonly IssueCard[], projectLabel: string): IssueListRow[];
export interface LocalEvidence {
    /** Installed/running MW version; null = unknown. */
    localVersion: string | null;
    /** null = unknown (not verified either way). */
    bundleStale: boolean | null;
    serveStale: boolean | null;
    entrypointInstalled: boolean | null;
    /** When the local evidence was collected (tz-aware), null = unknown. */
    collectedAt: string | null;
}
export interface LocalEffectiveResult {
    state: LocalEffective;
    /** Exact user-facing phrase. Every result produced in this phase uses
     * NOT_VERIFIED_PHRASE; VERIFIED_PHRASE (and the `verified` state) stay
     * reserved for a future phase that supplies a verifiable identity chain. */
    phrase: string;
    reason: string;
}
export declare function parseVersion(value: string | null): {
    major: number;
    minor: number;
    patch: number;
} | null;
/**
 * Development-side "已修复/已发布" NEVER implies the local project uses the
 * fix (AC-005, D-005, VC-005; fail-closed).
 *
 * A comparable fix version, a comparable local version at or above it, an
 * installed entrypoint, fresh bundle/serve and a legal evidence collection
 * time are necessary but NOT sufficient to prove that the artifact built from
 * the dev-side fix is exactly what is installed AND loaded by the running MW
 * process: the same version string can belong to a different source tree, a
 * dirty tree, or a long-lived process that never reloaded the new bundle. The
 * first-phase `LocalEvidence` contract carries no verifiable
 * fix-artifact -> installed-artifact -> running-process identity chain (no
 * artifact digest, no loaded-module fingerprint), and this pure model must not
 * read the filesystem/process to invent one. Claiming `verified` from version
 * + staleness flags alone would be a guess, so this phase NEVER returns
 * `verified`: every outcome is `not-verified` or `unknown`, rendered with
 * NOT_VERIFIED_PHRASE, with an explicit reason and the version hint retained.
 * `verified` / VERIFIED_PHRASE stay reserved for a future phase that can
 * supply cryptographically bound, independently testable identity evidence.
 */
export declare function evaluateLocalEffective(card: IssueCard, evidence: LocalEvidence): LocalEffectiveResult;
/** FULL redacted preview: a complete render of exactly the candidate payload.
 * No summary, no truncation — key error text and reproduction steps survive
 * verbatim (after redaction). Shown to the user BEFORE confirmation. */
export declare function renderPreview(card: IssueCard): string;
export interface ProjectedFact {
    label: string;
    value: string;
    source: SourceTag;
    at: string | null;
}
export interface UserProjection {
    id: string;
    title: string;
    /** Reporter facts with explicit provenance for machine checks. */
    facts: ProjectedFact[];
    development: DevStateView;
    localEffective: LocalEffectiveResult;
    /** Fully rendered, human-readable projection. */
    text: string;
}
/** User-readable projection for `/mw issue status [ID]`: one-line phenomenon,
 * reproduction/impact, environment with sources, diagnostics, development
 * progress, then the SEPARATE local-effectiveness verdict. */
export declare function projectForUser(card: IssueCard, evidence: LocalEvidence): UserProjection;
export declare function renderForUser(card: IssueCard, evidence: LocalEvidence): string;
//# sourceMappingURL=issue-model.d.ts.map