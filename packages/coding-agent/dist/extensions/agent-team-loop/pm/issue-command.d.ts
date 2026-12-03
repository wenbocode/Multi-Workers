/**
 * pm/issue-command.ts — T-04 of key `mw-issue-feedback`: the pi-window side of
 * `/mw issue report|retry|status|update|reply|bind`.
 *
 * This module owns the guided scene form, the FULL redacted preview, the real
 * UI confirmation, the same-ID dev progress / supplement-question / reporter
 * reply flow, the reporter-facing status projection and the explicit dev-root
 * bind confirmation. It consumes the frozen T-01 model, T-02 root locator and
 * T-03 store; it does NOT fork their schema, state vocabulary, redaction,
 * preview, idempotency, lock or root-discovery logic.
 *
 * Hard rules:
 *  - A shared write happens ONLY after `ui.confirm(title, FULL_PREVIEW)` returns
 *    exactly `true`. Cancellation, timeout, an undefined answer, a thrown
 *    dialog, a missing UI, an untrusted/unauthorized window or a refused actor
 *    leave BOTH the authority and the project's local index untouched.
 *  - Actor trust facts (role / trustedWindow / writeAuthorized / roots / by /
 *    label) come from the injected HOST (T-05 supplies real window facts) and
 *    are NEVER parsed from command arguments or defaulted to `true`. The store
 *    independently re-checks `PI_WORKER_TASK` because production uses
 *    `createIssueCommandStore()` without an env override.
 *  - `knownSecrets` is only the caller-supplied transient list. report /
 *    update / reply redact with that SAME list BEFORE the preview is rendered
 *    and pass the SAME list to the store. No auth/env scan, no log/source read,
 *    no automatic upload, no Python CLI, no cwd/root guessing.
 *  - `status.pendingQuestion` (not the last dev update's `text` line) is the
 *    latest supplement question still lacking a reply and is rendered
 *    explicitly. Development progress and reporter replies are appended under
 *    the same ID; the original scene / verbatim error text is never replaced.
 *  - Local effectiveness stays first-phase fail-closed: development
 *    "已修复/已发布" is never rendered as "本项目已验证已用上修复".
 *
 * T-05 wiring: `handleIssueCommand(args, { host, ui, store })` with
 * `store = createIssueCommandStore(projectDir)` and a `ui` adapter built from
 * the real `ExtensionCommandContext` (`ctx.ui` + `ctx.hasUI`). See the exported
 * contracts below for every host fact T-05 must prove.
 */
import { type DevStateView, type LocalEffectiveResult, type LocalEvidence, type ObservedEnvironmentFacts } from "../shared/issue-model.ts";
import { type BindIssueDevRootOptions, type BindIssueDevRootResult, type IssueDevRootFailure } from "../shared/issue-root.ts";
import { type IssueActorRole, type IssueIncomingListRequest, type IssueIncomingListResult, type IssueIncomingReadRequest, type IssueIncomingReadResult, type IssueListRequest, type IssueListResult, type IssueMutationResult, type IssueProgressRequest, type IssueReplyRequest, type IssueRetryRequest, type IssueStatusRequest, type IssueStatusResult, type IssueStoreListRow, type IssueSubmitRequest, type IssueSubmitResult } from "../shared/issue-store.ts";
export declare const ISSUE_SUBCOMMANDS: readonly ["report", "retry", "status", "inbox", "update", "reply", "bind"];
export type IssueSubcommand = (typeof ISSUE_SUBCOMMANDS)[number];
export interface IssueUIDialogOptions {
    readonly timeout?: number;
    readonly signal?: AbortSignal;
}
/** Narrow, fakeable view of `ctx.ui`. `hasUI` comes from `ExtensionContext`;
 * `confirm/input/editor/select/notify` map 1:1 to `ExtensionUIContext`.
 * `present` is an optional full-text surface (T-05 can use `ctx.ui.custom()`
 * or `ctx.ui.notify()`); when omitted, `notify` receives the COMPLETE text.
 * Nothing here is ever truncated: the exact same string is also passed as the
 * `message` of the real `confirm` dialog. */
export interface IssueCommandUI {
    readonly hasUI: boolean;
    confirm(title: string, message: string, opts?: IssueUIDialogOptions): Promise<boolean>;
    input(title: string, placeholder?: string, opts?: IssueUIDialogOptions): Promise<string | undefined>;
    editor(title: string, prefill?: string, opts?: IssueUIDialogOptions): Promise<string | undefined>;
    select(title: string, options: readonly string[], opts?: IssueUIDialogOptions): Promise<string | undefined>;
    notify(message: string, type?: "info" | "warning" | "error"): void;
    present?(title: string, text: string): void | Promise<void>;
}
/** Host-measured environment values. `observedAt` must be a real tz-aware
 * capture instant; without it every value stays unknown. The window does NOT
 * read versions/bundle/serve itself here — T-05 must supply observed facts. */
export interface IssueWindowEnvironment {
    readonly observedAt: string | null;
    readonly values: Partial<Record<keyof ObservedEnvironmentFacts, string>>;
}
/** Host facts T-05 MUST supply from the real pi window (never from args):
 *  - `projectRoot`: canonical current-project root; `devRoot`: canonical MW dev
 *    repo root for dev-scope update/bind; `pointerFile`: EXPLICIT pointer path
 *    for bind (no implicit machine-config write).
 *  - `role`, `trustedWindow`, `writeAuthorized`: real PM-window identity and
 *    authorization. No field defaults to `true`; absent/false is a refusal.
 *  - `projectLabel` (non-sensitive), `by` (window actor label).
 *  - `knownSecrets`: only transient caller-provided credential values.
 *  - `localEvidence`: real installed version / bundle / serve / entrypoint
 *    facts plus collection time; `null` means explicit unknown (fail-closed).
 *  - `observedEnvironment`: real window observations + capture instant.
 *  - `now`: window clock returning a tz-aware ISO instant. */
export interface IssueCommandHost {
    readonly projectRoot: string;
    readonly projectLabel: string;
    readonly by: string;
    readonly role: IssueActorRole;
    readonly trustedWindow: boolean;
    readonly writeAuthorized: boolean;
    readonly devRoot: string | null;
    readonly pointerFile: string | null;
    readonly knownSecrets: readonly string[];
    readonly localEvidence: LocalEvidence | null;
    readonly observedEnvironment: IssueWindowEnvironment | null;
    readonly now: () => string;
}
/** Structural subset of the real `IssueStore`. Production passes
 * `createIssueCommandStore()`; offline tests pass a real store with a temp
 * pointer or a spy for pure boundary checks. */
export interface IssueCommandStore {
    submit(request: IssueSubmitRequest): Promise<IssueSubmitResult> | IssueSubmitResult;
    retry(request: IssueRetryRequest): Promise<IssueSubmitResult> | IssueSubmitResult;
    status(request: IssueStatusRequest): IssueStatusResult | Promise<IssueStatusResult>;
    list(request: IssueListRequest): IssueListResult | Promise<IssueListResult>;
    appendProgress(request: IssueProgressRequest): Promise<IssueMutationResult> | IssueMutationResult;
    reply(request: IssueReplyRequest): Promise<IssueMutationResult> | IssueMutationResult;
    /** Dev-authority inbox reads (T-09B). Required, never optional: a store
     * double must delegate or refuse explicitly, so no old interface silently
     * turns a dev read into a project status/list read. */
    listIncoming(request: IssueIncomingListRequest): IssueIncomingListResult | Promise<IssueIncomingListResult>;
    readIncoming(request: IssueIncomingReadRequest): IssueIncomingReadResult | Promise<IssueIncomingReadResult>;
}
export interface IssueCommandDeps {
    readonly host: IssueCommandHost;
    readonly ui: IssueCommandUI;
    readonly store: IssueCommandStore;
    /** Injectable for offline bind tests; defaults to the real T-02 binder. */
    readonly bindRoot?: (options: BindIssueDevRootOptions) => BindIssueDevRootResult;
    /** Injectable ID generator; defaults to the store's `newIssueId()`. */
    readonly newId?: () => string;
}
/** Production store wiring. Deliberately passes NO `env`: the store reads
 * `PI_WORKER_TASK` itself, so a worker cannot self-promote via actor fields. */
export declare function createIssueCommandStore(projectRoot: string): IssueCommandStore;
export interface IssueCommandResult {
    readonly ok: boolean;
    readonly sub: IssueSubcommand | "unknown";
    readonly code: string;
    readonly message: string;
    /** Complete user-facing text shown via `ui.present`/`ui.notify`. */
    readonly text: string;
    readonly id: string | null;
    readonly display: string | null;
    /** Exact FULL redacted preview the user confirmed (never a summary). */
    readonly preview: string | null;
    readonly previewSha256: string | null;
    readonly pendingQuestion: string | null;
    readonly development: DevStateView | null;
    readonly localEffective: LocalEffectiveResult | null;
    readonly rows: readonly IssueStoreListRow[];
    readonly refused: boolean;
    readonly confirmed: boolean | null;
    /** Store/pointer write methods actually invoked (empty on every refusal). */
    readonly writesAttempted: readonly string[];
    readonly notes: readonly string[];
    readonly rootFailure: IssueDevRootFailure | null;
}
export interface IssueCommandArgs {
    readonly sub: IssueSubcommand | null;
    readonly id: string | null;
    readonly fields: ReadonlyMap<string, string>;
    readonly error: string | null;
}
export declare function parseIssueCommandArgs(raw: string): IssueCommandArgs;
/** User-facing status projection. `status.pendingQuestion` is rendered from
 * the result field, NOT from `status.text`'s last-update "待补充问题" line. */
export declare function renderIssueStatusText(status: IssueStatusResult): string;
export declare function renderIssueListText(list: IssueListResult): string;
/** No-ID inbox: enumerate the authority's incoming cards. `needsReply` comes
 * from the store's stable dev_update.sha256 identity projection; rows carry NO
 * localState/submitted/ACK/localEffective columns. */
export declare function renderIssueIncomingListText(list: IssueIncomingListResult): string;
/** With-ID inbox: the complete confirmed redacted card (three times, sources,
 * diagnostics, dev progress and same-ID replies) plus the EXPLICIT pending
 * question. The last dev update's `questionToReporter` is never used as the
 * pending question, and no local-effectiveness verdict is fabricated. */
export declare function renderIssueIncomingCardText(read: IssueIncomingReadResult): string;
/** `/mw issue <args>` handler face for T-05. All host facts, the UI adapter and
 * the store are injected; no cwd/env/credential discovery happens here. */
export declare function handleIssueCommand(rawArgs: string, deps: IssueCommandDeps): Promise<IssueCommandResult>;
//# sourceMappingURL=issue-command.d.ts.map