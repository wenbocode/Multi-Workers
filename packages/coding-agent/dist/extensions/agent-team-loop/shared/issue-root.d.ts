/**
 * shared/issue-root.ts — explicit, same-machine MW development repo binding
 * (mw-issue-feedback T-02, design D-003 / DRQ-1).
 *
 * The authority for product feedback lives in the MW DEVELOPMENT repo, not in
 * the project the pi window happens to be running in. The only way to locate
 * that repo is a machine-level pointer file written by an explicit,
 * user-confirmed bind performed from the dev repo's own pi window. Every other
 * project is a READ-ONLY consumer of that pointer.
 *
 * Hard rules:
 *  - No cwd discovery, no upward `.agenticdoc` probing, no `findMwPy()` /
 *    `.mw-py-path` / installed-bundle fallback, no `MW_PY` override. A missing,
 *    malformed, ambiguous or unreachable binding is a structured error, never a
 *    guess. `process.cwd()` is not called anywhere in this module.
 *  - Both sides of every comparison are canonicalized with realpath + Windows
 *    device-prefix/case folding (P-027/P-029), so 8.3 names, junctions and
 *    `..` aliases of ONE repo stay one repo.
 *  - The pointer plus three repo markers are structural checks only. They do
 *    NOT prove repo identity, authenticate a writer, or create an OS permission
 *    grant: another process running as the same OS user can edit the pointer or
 *    the authoritative files directly. AC-006 covers the MW entry path only.
 *  - Resolution never writes. Binding persists exactly one pointer file after
 *    confirmation + dev-window identity + marker checks all pass, and never
 *    creates directories (no machine-config side effects by default). During
 *    the short transaction it uses a fixed `.tmp` bind lock and a unique `wx`
 *    payload temp; each is removed only by the call that created it. A foreign
 *    `.tmp` is another writer's lock and must never be deleted.
 *  - `IssueDevRootLocator` is injectable (`env` / `home` / `pointerFile`) so
 *    offline two-project fixtures use temp dirs: no network, no real machine
 *    configuration, no global pointer writes.
 *
 * Downstream contract (T-03 store / T-04 window):
 *  - `resolveIssueDevRoot({ projectRoot, ... })` → canonicalRoot/canonicalMwPy
 *    for authoritative reads/writes; `projectRoot`/`mode` are for the CURRENT
 *    project's local ID/pending index only, never for deriving the authority.
 *  - `bindIssueDevRoot(...)` is the only writer; call it behind a real TUI
 *    `ctx.ui.confirm(...) === true` gate with the window's project root.
 *  - On `ok: false`, surface `formatIssueDevRootFailure(...)` to the user;
 *    never fall back to a guessed root.
 */
export declare const ISSUE_DEV_ROOT_SCHEMA = 1;
export declare const ISSUE_DEV_ROOT_KIND = "mw-issue-dev-root";
export declare const ISSUE_DEV_ROOT_WRITTEN_BY = "agent-team-loop/issue-root";
/** Whole-file override (absolute path). Injected by tests / explicit setup. */
export declare const ISSUE_DEV_ROOT_FILE_ENV = "MW_ISSUE_DEV_ROOT_FILE";
/** Machine-home override, checked before HOME/USERPROFILE. */
export declare const ISSUE_DEV_ROOT_HOME_ENV = "MW_ISSUE_DEV_ROOT_HOME";
export declare const ISSUE_DEV_ROOT_POINTER_DIR = ".agents";
export declare const ISSUE_DEV_ROOT_POINTER_BASENAME = "mw-issue-dev-root.json";
export declare const ISSUE_DEV_ROOT_MW_PY_RELATIVE = "packages/multi-workers/mw.py";
/** Stored verbatim in every pointer: the binding is a local fact, not a grant. */
export declare const ISSUE_DEV_ROOT_NOTICE: string;
export interface IssueDevRootMarker {
    readonly id: string;
    readonly relative: string;
    readonly kind: "file" | "dir";
}
/** Structural marker set. All three must be real entries inside the bound root. */
export declare const ISSUE_DEV_ROOT_MARKERS: readonly IssueDevRootMarker[];
/** Exact pointer key set — pinned by issue-root.test.ts. */
export declare const ISSUE_DEV_ROOT_POINTER_KEYS: readonly ["schema", "kind", "canonical_dev_root", "canonical_mw_py", "marker_fingerprint", "written_by", "written_at", "notice"];
export interface IssueDevRootPointer {
    schema: 1;
    kind: "mw-issue-dev-root";
    /** Absolute, canonical (realpath) path of the dev repo root. */
    canonical_dev_root: string;
    /** Absolute, canonical path of <root>/packages/multi-workers/mw.py. */
    canonical_mw_py: string;
    /** Structural fingerprint of the marker set (not identity/authorization). */
    marker_fingerprint: string;
    written_by: "agent-team-loop/issue-root";
    written_at: string;
    notice: string;
}
export type IssueDevRootErrorCode = "E-ISSUE-DEV-ROOT-NOT_CONFIGURED" | "E-ISSUE-DEV-ROOT-INVALID_POINTER" | "E-ISSUE-DEV-ROOT-UNREACHABLE" | "E-ISSUE-DEV-ROOT-AMBIGUOUS" | "E-ISSUE-DEV-ROOT-MARKER_MISMATCH" | "E-ISSUE-DEV-ROOT-PROJECT_UNREACHABLE" | "E-ISSUE-DEV-ROOT-BIND_NOT_CONFIRMED" | "E-ISSUE-DEV-ROOT-BIND_FOREIGN_WINDOW" | "E-ISSUE-DEV-ROOT-BIND_POINTER_UNREACHABLE";
export interface IssueDevRootFailure {
    ok: false;
    code: IssueDevRootErrorCode;
    /** Human-readable, explicit reason (no silent fallback). */
    reason: string;
    pointerPath: string | null;
    wrote: false;
}
export interface IssueDevRootResolved {
    ok: true;
    /** Canonical dev repo root: the only authority for feedback records. */
    canonicalRoot: string;
    canonicalMwPy: string;
    /** Validated absolute marker paths inside canonicalRoot. */
    markers: readonly string[];
    pointerPath: string;
    /** Canonical CURRENT project root; never an authority candidate. */
    projectRoot: string;
    mode: "local" | "external";
    source: "explicit-binding";
    wrote: false;
}
export interface IssueDevRootBound {
    ok: true;
    pointerPath: string;
    canonicalRoot: string;
    canonicalMwPy: string;
    pointer: IssueDevRootPointer;
    wrote: true;
}
export type IssueDevRootResult = IssueDevRootResolved | IssueDevRootFailure;
export type BindIssueDevRootResult = IssueDevRootBound | IssueDevRootFailure;
/** Injectable pointer discovery. Tests pass temp `home`/`pointerFile` so no
 * real machine config is read or written. */
export interface IssueDevRootLocator {
    env?: NodeJS.ProcessEnv;
    home?: string;
    pointerFile?: string;
}
export interface ResolveIssueDevRootOptions extends IssueDevRootLocator {
    /** Current project root (for local ID/pending index + mode only). */
    projectRoot: string;
    /** Optional caller-supplied roots to cross-check; disagreement is
     * AMBIGUOUS. This module itself never consults installed scripts. */
    crossCheckRoots?: readonly string[];
}
export interface BindIssueDevRootOptions {
    /** The pi window's own project root; must BE the dev repo root. */
    callerProjectRoot: string;
    /** Explicitly chosen dev repo root (not derived from cwd). */
    candidateRoot: string;
    /** Result of a real user confirmation in a trusted TUI window. */
    userConfirmed: boolean;
    /** Absolute pointer file to write. Required: never writes real machine
     * config implicitly, and its parent directory must already exist. */
    pointerFile: string;
    now?: () => Date;
}
/** Fingerprint of the marker structure, not of repo contents. */
export declare function issueDevRootMarkerFingerprint(): string;
/** Single-source pointer location. Precedence: explicit injection → whole-file
 * env override → machine-home override → HOME → USERPROFILE → os.homedir().
 * Exactly one path is consulted; nothing is created and no cwd is used. */
export declare function issueDevRootPointerPath(locator?: IssueDevRootLocator): string;
/** UTF-8 + LF, no BOM, fixed key order: one canonical on-disk format. */
export declare function serializeIssueDevRootPointer(pointer: IssueDevRootPointer): string;
export type PointerParseResult = {
    ok: true;
    pointer: IssueDevRootPointer;
} | {
    ok: false;
    reason: string;
};
/** Strict pointer parsing: exact key set, absolute canonical paths, pinned
 * schema/kind/writer/notice/marker fingerprint. Relative paths are rejected
 * instead of being resolved against cwd. */
export declare function parseIssueDevRootPointer(raw: string): PointerParseResult;
/** User-visible text for a failure; callers must not substitute a guessed root. */
export declare function formatIssueDevRootFailure(failure: IssueDevRootFailure): string;
/**
 * READ-ONLY resolution of the explicitly bound dev repo root. Missing,
 * malformed, ambiguous and unreachable bindings each produce a distinct
 * structured error. Nothing is created, written or derived from cwd/installed
 * scripts — not even a mkdir on a candidate root.
 */
export declare function resolveIssueDevRoot(options: ResolveIssueDevRootOptions): IssueDevRootResult;
/**
 * Explicit bind: only from the MW dev repo's own pi window, only after user
 * confirmation. Persists exactly one pointer file via a fixed `wx` bind lock,
 * a unique `wx` payload temp + rename; never creates directories and never
 * touches any candidate repo root. A competing bind fails visibly instead of
 * silently replacing the pointer, and cleanup removes only files this call
 * created. Pointer parent must already exist, so an offline fixture stays
 * fully self-contained.
 */
export declare function bindIssueDevRoot(options: BindIssueDevRootOptions): BindIssueDevRootResult;
//# sourceMappingURL=issue-root.d.ts.map