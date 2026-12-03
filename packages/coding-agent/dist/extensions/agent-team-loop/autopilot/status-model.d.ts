/**
 * status-model.ts — the /autopilot console's stateless view model
 * (goal-autopilot T-15, design D-005/D-109/D-110, AC-015/AC-018).
 *
 * Everything here is DERIVED FROM FILES on every call — the console keeps no
 * process state (D-005: 断点重开 = 正常重开). One derivation feeds both the
 * human-readable view and `--json` (view parity, VC-017).
 *
 * File-family schemas are owned by the Python side; this module mirrors the
 * read-side rules it needs:
 *   - _roadmap.md                      → autopilot/roadmap.py (D-105 section
 *     schema; lenient view-side parse — malformed pieces become warnings,
 *     while the conductor is the one that hard-fails and skips its tick)
 *   - gates/gate-{seq:04d}.md          → autopilot/gates.py (12-field
 *     frontmatter YAML subset, status enum, seq-ordered directory scan)
 *   - timeline.jsonl + .1/.2 rotations → autopilot/timeline.py (query_events
 *     watermark / ev_filter / pruned semantics, D-109)
 *   - _autopilot/config.json           → autopilot/config.py (14 fields,
 *     D-110; present-but-invalid fails closed, missing file = defaults)
 *   - rounds derivation                → autopilot/state.py used_rounds
 *     (distinct attempt per loop label; a missing attempt label degrades to
 *     directory-identity counting — VC-020 locks both implementations to
 *     the same result over the same task dirs)
 *   - key phase                        → _index.parallel via shared/index-store.ts
 *
 * Loop families per key (design §4.1 round table): `l2:{key}:{edge}` → l2,
 * `l3:{key}` → l3, `exec:{key}:{stem}` and `repair:{key}` → retry. A
 * family's `used` is its most-consumed loop — budgets are enforced per loop
 * (AC-008/AC-011), so the maximum is the binding constraint; a key that
 * spent one round on each of several edges is NOT exhausted. `max` is
 * config round_budget for all three families (single source, AC-011).
 */
export declare function autopilotDir(projectDir: string): string;
export declare function roadmapPath(projectDir: string): string;
export declare function gatesDir(projectDir: string): string;
export declare function timelinePath(projectDir: string): string;
export declare function configPath(projectDir: string): string;
/** `.mw/gates.lock` — the O_CREAT|O_EXCL gate answer lock (D-105). */
export declare function gatesLockPath(projectDir: string): string;
/** `.mw/autopilot-config.lock` — the O_CREAT|O_EXCL lock guarding the
 * config.json read-modify-write (mw-autopilot-verify-cli D-006). Same path
 * family and protocol as the other `.mw/` locks; the Python writer takes the
 * byte-identical path (plan §2.2), so the two sides are mutually exclusive. */
export declare function configLockPath(projectDir: string): string;
export interface AutopilotConfig {
    enabled: boolean;
    paused: boolean;
    poll_interval_sec: number;
    /** Key-layer concurrency UPPER BOUND (D-101): the effective concurrency is
     * min(this, dependency frontier). Floor 1 is the kill switch. */
    max_parallel_keys: number;
    /** Per-key concurrency UPPER BOUND (D-102): how many workers one key may
     * run at once. Floor 1 = one worker per key at a time. */
    max_workers_per_key: number;
    round_budget: number;
    worker_timeout_min: number;
    l2_read_file_cap: number;
    l2_read_byte_cap: number;
    /** Consecutive same-edge advance failures before the key is marked
     * stalled (mw-autopilot-stall-feedback AC-003). Optional in the file —
     * absent falls back to the default. */
    advance_stall_ticks: number;
    /** Cross-key red repair channel (xkey-repair-mechanism AC-008). Off by
     * default so every existing flow is untouched until a project opts in. */
    xkey_repair: boolean;
    /** Per-project verification argv — no shell, so a list is the contract
     * (D-007). */
    xkey_verify_cmd: string[];
    /** Conductor verification-subprocess timeout in seconds (>= 1). */
    xkey_verify_timeout_s: number;
    /** Workspace-root selector for xkey verification (conductor-resolved).
     * "" = auto (workspace_root). The schema only requires a string; the
     * root-name validity is resolved at parse time (plan §2.2). */
    xkey_verify_cwd: string;
    /** Automatic gate-decision kill switch (mw-autopilot-slot-capacity AC-018,
     * D-010): closed set off|shadow|live, default "off" leaves every existing
     * flow untouched. Project layer only — deliberately NOT in the Python
     * effective_config EFFECTIVE_KEYS, so a machine-layer entry cannot
     * silently turn automation on. Any other value fails closed. */
    auto_gate_mode: string;
    /** Launcher concurrency cap (T-18/D-027, AC-021): 1..64, default 8. Bounded
     * by default — an absent value (and an explicit `None` on the Python side)
     * must never mean "unbounded"; IN-3 spawned 66 workers at once that way. */
    launcher_max_workers: number;
    /** Max NEW queue rows one dispatch scan may add (T-17/D-026, AC-021). A
     * quota of rows, not of tasks; the rest of the scan is refused + alarmed. */
    dispatch_max_per_scan: number;
    /** Doctor `queue-burst-shape` threshold (T-18/D-027): more than this many
     * non-terminal rows AND > 90% of the queue non-terminal is the IN-3
     * fingerprint (252 rows, 0 terminal). 10..10000, default 50. */
    queue_alarm_delta: number;
    /** G1 dedicated `l3abort:` re-roll cap (T-02/D-003, AC-003): 0..10, default
     * 1. Counted on its own loop label, so it never spends the shared l3
     * budget. */
    l3_abort_retry_limit: number;
    /** G2 pending-gate reminder threshold in minutes (T-02/D-007, AC-005):
     * 1..1440, default 30. Capped at 24h so the active channel always fires
     * before `mw doctor`'s 24h/72h text. */
    gate_reminder_after_min: number;
    /** G2 reminders per gate (T-02/D-007, AC-005): closed 1..2, default 2. The
     * range max is 2 by design — a config can only lower the cap, never raise
     * it past AC-005's "at most 2". */
    gate_reminder_max: number;
}
export declare const DEFAULT_CONFIG: AutopilotConfig;
export declare const BOOL_FIELDS: readonly ["enabled", "paused", "xkey_repair", "envelope_fallback"];
/** Keys registered in a type registry but deliberately OUTSIDE the frozen
 * 21-key DEFAULT_CONFIG — the TS mirror of Python's `ENVELOPE_FALLBACK_KEY`.
 * Derived from the registries instead of hand-copied, so an optional key can
 * never be registered on one side only. `validateConfigData` admits exactly
 * these keys on top of the 21 defaults (config.py validate_config's
 * `- {ENVELOPE_FALLBACK_KEY}` allowance), while DEFAULT_CONFIG and the merged
 * read/write shape stay 21 keys: `saveConfig` never materializes an optional
 * key (Python's effective view drops it too). */
export declare const OPTIONAL_CONFIG_KEYS: readonly string[];
/** field → list of non-empty strings — identical to config.py _LIST_FIELDS. */
export declare const LIST_FIELDS: readonly ["xkey_verify_cmd"];
/** Plain string fields — identical to config.py _STRING_FIELDS. */
export declare const STR_FIELDS: readonly ["xkey_verify_cwd"];
/** field → closed set of allowed strings — identical to config.py
 * _ENUM_FIELDS. Membership is validated fail-closed like every other rule. */
export declare const ENUM_FIELDS: Record<string, readonly string[]>;
/** field → [min, max|null] — identical to config.py _INT_RANGES. */
export declare const INT_RANGES: Record<string, [number, number | null]>;
/** Validate a raw config object exactly like config.py validate_config:
 * unknown fields and out-of-range values fail closed, naming every offender.
 * Bool fields are checked before the int rules (JSON booleans would
 * otherwise pass number checks). Absent fields are fine — they fall back to
 * their defaults at read time. */
export declare function validateConfigData(data: unknown): string[];
export type ConfigResult = {
    ok: true;
    config: AutopilotConfig;
} | {
    ok: false;
    error: string;
};
/** Read _autopilot/config.json. A missing file is NOT an error — it means
 * "autopilot never enabled" and yields the defaults with zero footprint
 * (D-110). A present-but-invalid file fails closed with every offending
 * field named (config.py load_config semantics). Fields absent from a
 * partial file fall back to their defaults (view-side robustness; saves
 * normalize the file to the full canonical set). */
export declare function readConfig(projectDir: string): ConfigResult;
/** Validate, then atomically write config.json (tmp + rename, UTF-8, LF,
 * indent-2 + trailing newline — the exact shape config.py save_config
 * writes and parses back). The write always normalizes to the full
 * canonical field set in DEFAULT_CONFIG order. */
export declare function saveConfig(projectDir: string, config: AutopilotConfig): {
    ok: true;
} | {
    ok: false;
    error: string;
};
export declare const STAGE_STATUSES: readonly ["pending", "approved", "running", "closed", "closed-human", "halted"];
export declare const KEY_STATUSES: readonly ["running", "done", "stalled", "closed-legacy", "pending-review"];
/** Stage-status rank — the exact mirror of `conductor.py::_STAGE_STATUS_RANK`
 * (`pending`/`approved` = 0, `running` = 1, the terminal family = 2). The gate
 * suppression axis (mw-autopilot-gate-alarm-liveness AC-003 `stage-terminal`)
 * consumes this rank, the same one the Python stage-status write guard owns,
 * so both languages share one definition of "terminal stage". */
export declare const STAGE_STATUS_RANK: Record<string, number>;
/** `conductor.py::_STAGE_TERMINAL_RANK` — the threshold of the absorbing
 * terminal family. An unresolvable status (`undefined`/unknown) is NOT
 * terminal (fail-open: a missing record must never suppress a reminder). */
export declare const STAGE_TERMINAL_RANK = 2;
export declare function isStageTerminal(status: string | undefined): boolean;
export interface RoadmapKey {
    key: string;
    role: string;
    dependsOn: string[];
}
export interface RoadmapStage {
    number: number;
    title: string;
    goal: string;
    status: string;
    /** key → running|done|stalled|closed-legacy|pending-review (D-105 KEY_STATUSES).
     * `pending-review` (T-08 / D-005) is the non-terminal deferred-review state.
     * Values are kept verbatim; ones outside the enum surface as parse
     * warnings instead of being dropped. */
    keyStatus: Record<string, string>;
    keys: RoadmapKey[];
}
export interface RoadmapParse {
    stages: RoadmapStage[];
    warnings: string[];
}
/** Parse roadmap markdown into stages + warnings. Never throws — this is the
 * view side of roadmap.py's strict parser: structural problems the conductor
 * treats as skip-the-tick errors degrade here to warnings plus whatever
 * stages did parse, so the console always has something honest to show. */
export declare function parseRoadmapText(text: string): RoadmapParse;
export type RoadmapResult = {
    ok: true;
    stages: RoadmapStage[];
    warnings: string[];
} | {
    ok: false;
    error: string;
};
export declare function readRoadmap(projectDir: string): RoadmapResult;
export declare const GATE_KINDS: readonly ["stage-confirm", "stage-close", "stalled", "budget-exhausted", "goal-change", "xkey-authorize"];
export declare const GATE_STATUSES: readonly ["pending", "approved", "rejected"];
/** Closed six-value suppression-reason enum (mw-autopilot-gate-alarm-liveness
 * AC-003 / design D3). The five suppression values are ordered by the exact
 * funnel precedence of `conductor.pending_gate_reminders`
 * (`gate-queue-unreadable > key-in-flight > cap-reached > stage-terminal >
 * not-due`); `unresolved-scope` is deliberately orthogonal to suppression
 * (AC-002: an unresolvable key/stage must NEVER silence a reminder) and is
 * rendered as a scope marker beside `reason`, never as a `reason=` value. */
export declare const GATE_REASONS: readonly ["gate-queue-unreadable", "key-in-flight", "cap-reached", "stage-terminal", "not-due", "unresolved-scope"];
export type GateReason = (typeof GATE_REASONS)[number];
/** The suppression subset in funnel order (highest priority first). */
export declare const GATE_SUPPRESSION_PRIORITY: readonly ["gate-queue-unreadable", "key-in-flight", "cap-reached", "stage-terminal", "not-due"];
export type GateSuppressionReason = (typeof GATE_SUPPRESSION_PRIORITY)[number];
/** The orthogonal scope marker: a fact about resolvability, not a suppression. */
export declare const GATE_SCOPE_UNRESOLVED: GateReason;
/** Inputs of the pure suppression-reason derivation — all facts are read from
 * disk in the same tick (no persisted suppression state, design D3).
 *
 * `due` is tri-state on purpose: `null` means the gate's `created_at` is
 * unparsable, so "not due" would be a guess — the caller renders
 * `reason=-` plus the `unresolved-scope` marker instead of inventing an
 * answer (DRQ-2 C2 residual 5). */
export interface GateReasonInput {
    queueUnreadable: boolean;
    inFlightForKey: number;
    reminders: number;
    reminderMax: number;
    stageTerminal: boolean;
    due: boolean | null;
}
/** Pure funnel judgment (AC-003): the first condition that actually stops the
 * reminder wins, exactly as in `conductor.pending_gate_reminders`; `null`
 * means "no suppression — the gate is due and would be reminded". */
export declare function deriveGateReason(input: GateReasonInput): GateSuppressionReason | null;
/** Closed set of action types a gate may authorize (gates.py AUTHORIZES_ACTIONS,
 * design D-011). This is the ONE TS declaration of the set — `gate-writer.ts`
 * imports it, and `autopilot-gate-presentation.test.ts` locks it against the
 * Python side, so the two languages can never drift into separate copies.
 * `install` is deliberately excluded (no machine consumer). */
export declare const AUTHORIZES_ACTIONS: readonly ["contract-change", "retry"];
/** Closed set of blocker classes (gates.py BLOCKER_CLASSES, T-14 / AC-007,
 * design D6). `paperwork` = the blockage's evidence can be collected
 * deterministically; `judgment` = everything else, including an absent field.
 * This is the ONE TS declaration of the set — the cross-language lock in
 * `autopilot-gate-presentation.test.ts` compares it with the Python side. */
export declare const BLOCKER_CLASSES: readonly ["judgment", "paperwork"];
export type BlockerClass = (typeof BLOCKER_CLASSES)[number];
/** Judgment-layer fold of `blockerClass` (the TS mirror of
 * `conductor.blocker_class_of`, T-14 / AC-007): only an explicit
 * `"paperwork"` is paperwork; `null`/absent and every other value fold to
 * `"judgment"` (fail-closed — an unclassified gate is never auto-released).
 * Pure, so every derivation surface reads the same direction. */
export declare function blockerClassOf(record: {
    blockerClass: string | null;
}): BlockerClass;
/** Canonical frontmatter field order (gates.py FRONTMATTER_FIELDS). The first
 * 12 names are the frozen base schema; the remaining 28 are the additive v2
 * set (design D1.1 1..26 + the consumption record). Both sides fail closed on
 * an unknown field, so this list must stay item-for-item in the Python order
 * (VC-D6-06). */
export declare const GATE_FRONTMATTER_FIELDS: readonly ["id", "kind", "stage", "key", "created_at", "created_by", "question", "context_refs", "status", "answered_at", "answered_by", "note", "reason_code", "evidence_refs", "loop", "used_rounds", "round_limit", "credits_used", "observed_at", "verdicts_final", "open_items", "subject_sha256", "roadmap_validation", "proposal_sha256", "goal_sha256", "constraints", "goal_sha256_before", "goal_sha256_after", "goal_diff", "write_scope", "blast_radius", "answer_source", "auto_policy_id", "expires_at", "evidence_anchor_mtime_ns", "default_action", "out_of_band_actions", "gate_schema", "consumed_at", "consumed_seq"];
/** The one missing-value sentinel (design D4/D6): every presentation layer
 * renders this exact literal for a field that is absent. Never prose, never a
 * guess, never derived from `question`/`note`. */
export declare const MISSING_FIELD_SENTINEL = "unknown (no field)";
interface GateDecisionFields {
    transport: string;
    business: string | null;
    effect: string;
    decisionRef: string | null;
    matterRef: string;
    substantiveVersion: string;
    pmNote: string;
    modelBasis: string | null;
    closureKind: string | null;
}
export interface GateRecord {
    decision?: GateDecisionFields;
    id: string;
    kind: string;
    status: string;
    stage: number | null;
    key: string | null;
    question: string;
    createdAt: string;
    path: string;
    /** v2 mirror (design D1.1) — parsed so the console can render the 13-line
     * card without re-reading the file. Absent fields are null / []. */
    contextRefs: string[];
    evidenceRefs: string[];
    reasonCode: string | null;
    observedAt: string | null;
    subjectSha256: string | null;
    proposalSha256: string | null;
    goalSha256: string | null;
    loop: string | null;
    usedRounds: number | null;
    roundLimit: number | null;
    creditsUsed: number | null;
    verdictsFinal: unknown;
    openItems: unknown;
    roadmapValidation: unknown;
    constraints: string[];
    answerSource: string | null;
    expiresAt: string | null;
    defaultAction: string | null;
    outOfBandActions: string[];
    /** G3 (D-011): recognized contract field OUTSIDE the frozen 40-name order,
     * declared as a single-line JSON array. [] / absent = not authorized. */
    authorizes: string[];
    /** T-14 / AC-007: recognized scalar field OUTSIDE the frozen 40-name
     * order. Raw parsed value; null when the field is absent. The `judgment`
     * fold is applied by `blockerClassOf` at the derivation layer, never in
     * the parser (absent and explicit-judgment stay distinguishable). */
    blockerClass: string | null;
    gateSchema: number;
    answeredAt: string | null;
    answeredBy: string | null;
    note: string | null;
}
/** Single-line JSON substring fields (gates.py _JSON_LIST_FIELDS/_JSON_OBJ_FIELDS).
 * `authorizes` is a recognized extension field: it is NOT in
 * GATE_FRONTMATTER_FIELDS (frozen 40-name cross-language order), but the parse
 * surface accepts it as a JSON-list field so Python and TS read the same
 * shape (D-011 REVISED). */
export declare const GATE_JSON_LIST_FIELDS: Set<string>;
/** Scalar extension fields recognized OUTSIDE the frozen 40-name order — the
 * `authorizes` pattern applied to a scalar (T-14 / AC-007). A scalar must NOT
 * join GATE_JSON_LIST_FIELDS: those members are JSON-decoded. */
export declare const GATE_SCALAR_EXTENSION_FIELDS: Set<string>;
/** Parse one gate file into a GateRecord. Throws GateFormatError on any
 * frontmatter/schema violation — corrupt gate files surface as errors, never
 * as silently wrong queue entries (gates.py parse semantics). */
export declare function parseGateFile(text: string, file: string): GateRecord;
/** All gates in the directory, ordered by seq — the directory scan IS the
 * queue (D-105). A missing directory is an empty queue. Corrupt gate files
 * are reported in `errors` (the console surfaces them as warnings) and
 * excluded from the list, mirroring gates.py enumerate()'s explicit errors.
 * T-21 R-3: a `readdir` failure that is NOT ENOENT (EACCES/EPERM/EBUSY/ENOTDIR
 * — e.g. the gates path is a plain file) is reported too: an unreadable queue
 * must never render as `0 pending` (AC-003). */
export declare function listGates(projectDir: string): {
    gates: GateRecord[];
    errors: string[];
};
/** One pending-gate reminder row from the autopilot ledger
 * (`.agenticdoc/_autopilot/auto-decisions.jsonl`, design D-006). The Python
 * conductor is the single writer and the only judge of "pending past
 * threshold"; the read side never recomputes the decision (D-005 — one judge,
 * no TS/Python threshold drift). Moved here (mw-autopilot-gate-alarm-liveness
 * T-10 / DRQ-2) so BOTH the PM poll loop and the monitor panel read the same
 * rows without a monitor → pm-orchestrator import cycle. */
export interface GateReminder {
    /** 1-based ledger position; the delivery watermark. */
    seq: number;
    gateId: string;
    gateKind: string;
    /** `gate.key`; "" for stage-level / keyless gates. */
    gateKey: string;
    /** 1-based reminder ordinal (1..`gate_reminder_max`, default 2). */
    reminderN: number;
    detail: string;
}
/** Read `phase:"remind"` rows from the autopilot ledger (read-only, D-005/
 * D-006). `agenticdocRoot` is the `.agenticdoc/` directory (same parameter as
 * the PM poll loop's original reader, so dual-root layouts stay byte-identical).
 * Malformed / torn lines are skipped: a broken ledger must never take the poll
 * loop down, and the conductor's per-line append makes a partial trailing line
 * the only realistic failure. Returns `[]` when the ledger is absent. */
export declare function readGateReminders(agenticdocRoot: string): GateReminder[];
/** Reminders already recorded for one gate — the ledger is the cap axis's only
 * authority (`conductor.py::_reminder_count`). Row count, not distinct
 * `reminder_n`: a malformed duplicate row still consumed an append slot, and
 * matching Python's counter is what keeps the two sides from drifting. */
export declare function reminderCountForGate(reminders: readonly GateReminder[], gateId: string): number;
/** Event type vocabulary (D-109). Used for the console's default beat-free
 * include-set — NOT for rejection: unknown ev values parse fine. */
export declare const EVENT_TYPES: Set<string>;
export declare const BEAT_EV = "beat";
/** The default timeline view's include-set: every event type except beats. */
export declare function nonBeatFilter(): Set<string>;
export interface TimelineEvent {
    ts: string;
    seq: number;
    ev: string;
    key: string;
    stage: number | null;
    detail: string;
    /** Optional structured payload (design D-009, e.g. `gate-auto-decision`).
     * Absent — never null — on legacy lines that carry none. */
    data?: Record<string, unknown>;
}
export interface TimelineQuery {
    /** Parsed lines with seq > watermark, sorted ascending (rotations
     * oldest → newest, then the current file). */
    events: TimelineEvent[];
    /** Events past the watermark that rotation no longer retains (超 2 代轮
     * 转) — never a silent gap. */
    pruned: number;
    /** Unparseable (torn) lines encountered — counted, not silently dropped. */
    skipped: number;
    /** Highest-seq event in the retained chain — the watermark to persist
     * (D-109: every status/timeline view stores {seq, ts}). */
    head: {
        seq: number;
        ts: string;
    } | undefined;
}
/** Replay timeline events with seq > watermark (D-109 回放协议): rotated
 * generations oldest → newest, then the current file; union filtered by seq,
 * sorted ascending. `evFilter` is an include-set (pass nonBeatFilter() for
 * the console's default beat-free view; undefined keeps every type).
 *
 * A watermark predating the oldest retained line yields a non-zero `pruned`
 * count — the replay explicitly reports what rotation ate instead of
 * silently starting mid-history. */
export declare function queryTimeline(timelinePath: string, watermark: number, evFilter?: ReadonlySet<string>): TimelineQuery;
/** Map an --since ISO timestamp onto the seq watermark protocol: the highest
 * seq among events at-or-before that timestamp (0 = replay everything). */
export declare function watermarkFromSince(timelinePath: string, sinceIso: string): number;
/** Frontmatter scalar labels of one task.md (loop/attempt/origin/type...).
 * Lenient mirror of state.py parse_task_labels: a missing frontmatter or a
 * malformed line simply yields no label; nested blocks (read_scope lists)
 * are skipped, not parsed. The header boundary comes from the single-source
 * extractor (AC-005/P3) while the fenced-only semantics stay local: a task.md
 * with no `---` fence has no autopilot labels here. */
export declare function parseTaskLabels(taskMdPath: string): Map<string, string>;
/** Per-loop used-round counts from task.md loop/attempt labels — the VC-020
 * parity surface with state.py used_rounds. A round = one distinct attempt
 * value within a loop (D-111 round table): same-attempt repair dispatches
 * and orphan re-insertions do not add rounds. A task.md whose attempt label
 * is missing degrades to file-count semantics keyed by its directory, so
 * rewrites of the same dir never double-count. In-flight dispatches count —
 * their task.md exists from the dispatch transaction on (D-102). */
export declare function usedRounds(workersDirs: string[]): Map<string, number>;
export declare const STATUS_SCHEMA = "autopilot-status/1";
export interface RoundBudget {
    used: number;
    max: number;
}
export interface KeyRounds {
    l2: RoundBudget;
    l3: RoundBudget;
    retry: RoundBudget;
}
/** Per-key claim coverage (claim-driven-review T-05, design §3.4). Summed over
 * the key's worker `run.json` files that carry a `claims` subobject; the
 * subobject itself is written by the launcher (out of scope for T-05), so a
 * run without one contributes nothing and a key without any measured run has
 * no `claims` view at all. */
export interface ClaimMetricsView {
    total: number;
    closed: number;
    partial: number;
    unverified: number;
    fetches: number;
    /** `Σtokens / Σclosed`; `"n/a"` when a contributing run has no attributable
     * tokens or when `closed === 0` — never a fabricated `0`. */
    tokensPerClosedClaim: number | "n/a";
}
export interface StageKeyView {
    key: string;
    phase: string;
    state: string;
    rounds: KeyRounds;
    /** Optional so every pre-T-05 model shape (and every exact `toEqual` on it)
     * stays valid; set only when a run.json actually carries claims. */
    claims?: ClaimMetricsView;
    workerReachability?: WorkerReachabilityReport[];
}
export interface StageView {
    current: number;
    status: string;
    keys: StageKeyView[];
}
export interface WorkerReachabilityReport {
    taskKey: string;
    decisionId: string | null;
    choice: "terminate" | "investigate" | null;
    reason: string;
    completed: string;
    remaining: string;
    blockers: string;
    evidence: string;
    /** Optional display observation, never authority or a DP receipt. */
    local?: {
        source: "worker-local";
        localRef: string;
        choice: "continue" | "investigate" | "terminate";
        activity: boolean;
    };
}
/** Project only a terminal observation from the worker's own run. Legacy
 * outputs and progress snapshots cannot supply a missing conclusion. */
export declare function readWorkerReachability(taskDir: string, ownerKey: string, taskKey: string): WorkerReachabilityReport | undefined;
export interface GateView {
    decision?: GateDecisionFields;
    id: string;
    kind: string;
    status: string;
    /** Milliseconds since the gate file's `created_at` (D-009/AC-008), computed
     * at derivation time. `null` when the timestamp is unavailable — never a
     * fallback to `expires_at`: every historical (v1) gate lacks that field,
     * so keying age off it would report "unknown" forever (D-007). */
    ageMs: number | null;
}
/** Worker statuses that end a run — the `mw_common._TERMINAL_STATUSES` mirror
 * (T-20/D-022: `done`, `failed`, `needs-clarification`, `lost`). A row in any
 * of these is no longer in flight; `pending` and `running` are. */
export declare const TERMINAL_WORKER_STATUSES: ReadonlySet<string>;
/** G2 `BLOCKED_ON_HUMAN` truth table (T-05, design D-008; per-key revision by
 * mw-autopilot-gate-alarm-liveness T-10 / design D2). A gate is human-blocked
 * when NO non-terminal worker row is in flight for that gate's OWN key.
 * Deliberately NOT `status == "running"` — a `pending` row starts on the next
 * tick, so counting it as "in flight" avoids a false reminder. An unresolvable
 * scope (empty key, key off the roadmap) NEVER suppresses (fail-open, AC-002):
 * such a gate is human-blocked by construction. The third axis (`conductor
 * still ticking`) is a TS render-time concern owned by `monitor.ts`'s
 * `tickStale`.
 *
 * BACK-COMPAT: callers that do not yet pass `perKey` keep the legacy
 * project-level axis (`nonTerminalRows === 0`). The per-key axis is wired by
 * T-11 in `monitor.ts` / `mw_common.py`; T-10 owns only this derivation. */
export interface BlockedOnHumanPerKey {
    /** Keys of the pending gates (null/"" = unresolved scope → fail-open). */
    gateKeys: ReadonlyArray<string | null>;
    /** Non-terminal worker rows per owning key (canonical ownership). */
    nonTerminalByKey: ReadonlyMap<string, number>;
}
export declare function blockedOnHuman(pendingGates: number, nonTerminalRows: number, perKey?: BlockedOnHumanPerKey): boolean;
export interface TimelineWatermark {
    seq: number;
    ts: string;
}
export interface StatusConfigView {
    enabled: boolean;
    poll_interval_sec: number;
    round_budget: number;
    max_parallel_keys: number;
    max_workers_per_key: number;
}
/** The versioned `/autopilot status --json` payload (design §4.1, D-109 N8).
 * Field set and shapes are locked by the design example. */
export interface AutopilotStatus {
    schema: typeof STATUS_SCHEMA;
    stage: StageView;
    gates: GateView[];
    timeline: TimelineWatermark;
    config: StatusConfigView;
}
/** Derivation outcome: `status` is the schema-exact JSON surface; `paused`
 * and `warnings` are human-view extras (the D-110 pause flag lives in the
 * config file, not the versioned status schema). */
export interface StatusModel {
    status: AutopilotStatus;
    paused: boolean;
    warnings: string[];
    /** T-14 / AC-007: per-gate folded blocker class (id -> paperwork|judgment)
     * computed by the derivation layer via `blockerClassOf`. Kept out of the
     * locked `GateView` (`autopilot-console.test.ts` exact `toEqual`), and
     * optional so hand-built models stay constructible. */
    gateBlockerClasses?: Record<string, BlockerClass>;
}
export type StatusModelResult = {
    ok: true;
    model: StatusModel;
} | {
    ok: false;
    error: string;
};
/** Derive the full status view from files alone (AC-015: a reopened console
 * rebuilds this in <10s with zero process state). The only hard failure is
 * an invalid config.json (D-110 fail-closed); a missing/parse-failed
 * roadmap, corrupt gate files, and an absent timeline all degrade to empty
 * views plus warnings. */
export declare function deriveStatusModel(projectDir: string, nowMs?: number): StatusModelResult;
/** Human-readable rendering of the SAME derivation that produced the --json
 * payload (view parity, VC-017): every number below is taken from the model
 * object, so the two views cannot drift. */
export declare function renderStatusText(model: StatusModel): string;
export {};
//# sourceMappingURL=status-model.d.ts.map