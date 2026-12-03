/**
 * Per-dp policy resolution (spec §14 AC-016, design D-048..D-051).
 *
 * One authority chain, mirrored byte-for-byte with
 * `packages/multi-workers/decision_points.py::resolve_policy`:
 *
 *   per-dp row in `.mw/decide-points.json`
 *     > declared keys of `.mw/decide.json`
 *       > built-in defaults (0.7 / 8 / 20)
 *
 * Lives in `shared/` (not `pm/`) because BOTH consumers need it: the worker
 * (`worker/worker-mode.ts`, dp3 thresholds) and the PM
 * (`pm/pm-orchestrator.ts`, dp2 gate). A `pm/` home would make the worker
 * extension import the PM layer, which the module layout forbids.
 *
 * Fail-soft by contract (AC-016): an illegal value is dropped with a
 * `problems` entry and the resolver falls through to the next layer. Nothing
 * here throws, and a missing/unreadable file is simply an empty layer.
 */
/** The three knobs of AC-016. Order is frozen (parity with Python). */
export declare const DECIDE_POLICY_KEYS: readonly ["min_confidence", "max_questions", "timeout_s"];
export type DecidePolicyKey = (typeof DECIDE_POLICY_KEYS)[number];
/** Built-in (last-resort) layer — the values that were hard-coded in TS. */
export declare const DECIDE_POLICY_BUILTIN: Readonly<Record<DecidePolicyKey, number>>;
/** Per-dp row domain (`POLICY_ROW_BOUNDS` in `decision_points.py`). */
export declare const DECIDE_POLICY_ROW_BOUNDS: Readonly<Record<DecidePolicyKey, readonly [number, number]>>;
/** Which layer decided an effective value (audit / `dp check` parity). */
export type DecidePolicyOrigin = "row" | "decide.json" | "builtin";
/** Effective per-dp policy plus the provenance `mw decide dp check` prints. */
export interface ResolvedDecidePolicy {
    minConfidence: number;
    maxQuestions: number;
    timeoutS: number;
    origins: Record<DecidePolicyKey, DecidePolicyOrigin>;
    /** One line per dropped value, e.g. `L8: min_confidence 1.5 is outside [0, 1]`. */
    problems: string[];
    /** Where the two files were read from (diagnostics only). */
    pointsPath: string;
    decidePath: string;
}
/** Validate one knob; `{ value }` or `{ problem }` — never throws. */
export declare function coerceDecidePolicyValue(key: DecidePolicyKey, value: unknown, perDp: boolean): {
    value: number;
    problem?: undefined;
} | {
    problem: string;
    value?: undefined;
};
/**
 * Resolve the effective per-dp policy for `dpId` under `projectDir`.
 *
 * The row layer is the raw `.mw/decide-points.json` `points[dpId]` object: a
 * missing row or a non-object row contributes nothing (Python keeps such a row
 * `enabled=false` / unparsed, and its policy fields are unset either way). The
 * global layer is the *declared* keys of `.mw/decide.json` — a dataclass default
 * is not a declaration, so an unset file never masks the built-in layer.
 */
export declare function resolveDecidePolicy(dpId: string, projectDir: string): ResolvedDecidePolicy;
/** Read-only pre-transport availability facts from the SAME two config files
 *  `resolveDecidePolicy` already owns. Only EXPLICIT declarations become known
 *  facts; an absent/ambiguous/unreadable value stays `unknown` so Python keeps
 *  the authorization verdict (D-036). This is not a new config source and never
 *  writes a live switch. `unconfigured` means the transport file is missing
 *  (`decision.py:DecisionConfig.from_project`); a corrupt file is `unknown`.
 *  `signoffDisabled` is a business exemption, never a service fault. */
/** Current effective per-dp mode fact from the SAME points row. Python's
 *  `_parse_row` starts at the registry default (`default_mode`, "auto" for
 *  every active entry), accepts only `auto|suggest` as a declared value and
 *  force-disables the row on an illegal declaration (L3). A missing table is
 *  that default; a corrupt/unreadable table or a non-object row stays `unknown`
 *  under the existing reader-error contract (Python keeps the verdict). This
 *  is a cache-invalidation fact, never a permission or budget grant. */
export type DecideModeFact = "auto" | "suggest" | "invalid" | "unknown";
export interface DecideConfigFacts {
    transport: "on" | "off" | "unconfigured" | "unknown";
    dpDisabled: boolean;
    signoffDisabled: boolean;
    /** Current effective per-dp mode from the real row reader. */
    mode: DecideModeFact;
    /** Relative config paths actually consulted (L0 evidence refs). */
    configRefs: string[];
}
export declare const DECIDE_CONFIG_REFS: {
    readonly points: ".mw/decide-points.json";
    readonly decide: ".mw/decide.json";
};
/** This P0 entry defaults off. Only an explicit, valid enabled row can route
 * a pending gate to automated handling. The handler owns the policy verdict. */
export declare function gateApprovalRow(projectDir: string): "on" | "off" | "unreadable";
export declare function readDecideConfigFacts(dpId: string, projectDir: string): DecideConfigFacts;
/** Registered entries whose `.mw/decide-points.json` row is an explicit valid
 *  `enabled: true`. Mirrors Python's registry default (every entry is off) and
 *  `_parse_row`: only a boolean true enables, and an illegal row closes the dp.
 *  The transport switch is not consulted here. Read-only. */
export declare function enabledPointRows(projectDir: string): ReadonlySet<string>;
export interface PreparedBasis {
    id: string;
    text: string;
    material_refs: string[];
    applies_to: string[];
    finding_ids?: string[];
    remaining_ids?: string[];
}
export interface DecisionPreparation {
    prepared_at: string;
    basis_catalog: PreparedBasis[];
    model_context?: Record<string, unknown>;
}
export interface MaterialIssue {
    field: string;
    rule: string;
    /** Only `missing` means the field was absent; supplied invalid values keep
     * their actual constraint failure. Counts never include submitted text. */
    code?: "missing" | "type" | "blank" | "max-bytes" | "max-items" | "enum" | "unknown-field";
    allowed_choices?: readonly string[];
    received_choice?: string;
    actual?: number;
    limit?: number;
}
/** Local reference diagnosis; field names only, never submitted material values. */
export interface MaterialReferenceIssue extends MaterialIssue {
    allowed_fields: string[];
}
export type MaterialValidation = {
    ok: true;
    material: Record<string, unknown>;
} | {
    ok: false;
    issues: MaterialIssue[];
};
export declare function decisionIdRefusal(dp: string): string | undefined;
export declare function decisionActorAllowed(dp: string, role: unknown): boolean;
export declare function validateDecisionMaterial(dp: string, material: unknown): MaterialValidation;
export declare function decisionChoices(dp: string, material: Record<string, unknown>): readonly string[];
export declare function preparationProblems(dp: string, material: Record<string, unknown>, preparation: unknown, context: unknown, materialRefIssues?: MaterialReferenceIssue[], choiceIssues?: MaterialIssue[]): string[];
export declare function selectedDecisionBasis(dp: string, material: Record<string, unknown>, prep: DecisionPreparation, choice: unknown, basisId: unknown): PreparedBasis | undefined;
/** Stable machine reason for one PM claim inspection. `ok` means a unique,
 *  valid, self-owned active claim resolved; every other value is the exact
 *  failing observation from the SAME single readAll/evaluate pass that produced
 *  `key === undefined`. The two index-level reasons deliberately do NOT claim a
 *  precision the reader cannot have: readAll drops malformed lines and maps a
 *  missing file to `[]`, so missing / empty / all-lines-malformed are
 *  indistinguishable (index-empty-or-unparseable, explicitly unknown) and a
 *  thrown read can only be reported as unreadable, never as "no claim". */
export type PmClaimReason = "ok" | "index-unreadable" | "index-empty-or-unparseable" | "invalid-key" | "ambiguous-claim" | "key-not-found" | "key-inactive" | "foreign-owner" | "no-active-claim";
export interface PmClaimInspection {
    /** The resolved key — byte-for-byte the value the legacy claimedPmKey returns. */
    key: string | undefined;
    /** Why `key` resolved (ok) or the exact observation behind undefined. */
    reason: PmClaimReason;
}
/** Resolve the live claim AND its reason from ONE IndexStore.readAll snapshot.
 *  This is the single authority: claimedPmKey delegates to it (value-equal),
 *  and the PM decision tool reads `.reason` for the refusal diagnosis. The
 *  filter, normalizeKey, exact `===` claimId comparison, keyNameRefusal and the
 *  duplicate-key-row count are the original predicate, unchanged — only the
 *  return shape is richer. */
export declare function inspectPmClaim(projectDir: string, requested?: string): PmClaimInspection;
/** Resolve only an unambiguous live claim of this PM process, on every call.
 *  Value-compatible wrapper over inspectPmClaim: every input returns exactly
 *  the string/undefined the legacy predicate returned (all four existing
 *  consumers and canPmSelectType keep their `=== key` behavior). */
export declare function claimedPmKey(projectDir: string, requested?: string): string | undefined;
//# sourceMappingURL=decide-policy.d.ts.map