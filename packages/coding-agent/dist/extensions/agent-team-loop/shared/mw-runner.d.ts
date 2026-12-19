export interface MwStatus {
    running: boolean;
    pid: number | null;
}
export declare const PYTHON_EXE: string;
/**
 * Resolve mw.py, in order:
 *   1. MW_PY env override
 *   2. `.mw-py-path` sidecar written by `mw setup`/`mw build --install` — the
 *      reliable path when the bundle is loaded from the GLOBAL install dir in an
 *      unrelated project (where the repo-relative lookup below cannot resolve).
 *   3. relative from the extension source (development / project-local install)
 */
export declare function findMwPy(): string | null;
/**
 * Rebuild the extension bundle and reinstall it globally via `mw.py build --install`.
 * Bash-free and cwd-independent (mw.py derives all paths from its own location),
 * so this works from any pi window. The new bundle loads on the next pi start.
 */
export declare function buildMw(): {
    ok: true;
    output: string;
} | {
    ok: false;
    error: string;
};
export declare function getMwStatus(projectDir: string): MwStatus;
/**
 * Run mw init via `mw.py init --project=<dir>` (synchronous — creates directory structure).
 * Returns { ok: true } on success, or { ok: false, error } on failure.
 */
export declare function initMw(projectDir: string): {
    ok: true;
} | {
    ok: false;
    error: string;
};
/**
 * Start mw in the background via `mw.py start --project=<dir>`.
 * Returns true if the spawn was attempted, false if mw.py could not be found.
 */
export declare function startMw(projectDir: string): boolean;
/**
 * Wait for mw to be running by polling getMwStatus.
 * Call this after startMw() to confirm the service is actually up before the
 * agent's first turn.
 *
 * Stability window (mw-dispatch-reliability D-006): the PID file must stay
 * alive for `stableMs` after first sight before this reports started. mw serve
 * can die right after startup (e.g. route precheck failure) — the old
 * "PID file appeared" check reported a false "started" in that window.
 *
 * Returns true if mw is confirmed running within `timeoutMs`, false otherwise.
 */
export declare function waitForMwStart(projectDir: string, timeoutMs?: number, stableMs?: number): Promise<boolean>;
/**
 * Testable core of waitForMwStart: poll an injected status function until it
 * has been continuously `running` for `stableMs` (or the timeout elapses).
 * On timeout the instantaneous state decides — a service alive but observed
 * for less than the stable window still counts as started.
 */
export declare function waitForStart(statusFn: () => {
    running: boolean;
}, timeoutMs: number, stableMs: number, pollMs?: number): Promise<boolean>;
/**
 * Stop mw via `mw.py stop --project=<dir>` (synchronous, waits up to 10s via mw's own logic).
 * Returns true if the command was executed.
 */
export declare function stopMw(projectDir: string): boolean;
/** `.mw/serve.meta` written by mw serve at startup. T-13 added the code
 * identity fields (commit / dirty / code_digest / schema / code_mtime_ms);
 * every one is optional so a legacy meta (and an older writer) still parses. */
export interface MwServeMeta {
    pid: number;
    startedAtMs: number;
    /** The serve's own source tree — the staleness baseline. */
    codeDir?: string;
    /** Full 40-hex HEAD OID the serve was stamped with. */
    commit?: string;
    dirtyTracked?: number;
    dirtyUntracked?: number;
    /** Newest runtime-source mtime (ms) captured at serve start. */
    codeMtimeMs?: number;
    /** sha256 of the runtime file set (`sha256:<hex>`) — the authoritative
     * identity; absent on meta written before T-13. */
    codeDigest?: string;
    /** Identity schema version (absent == 0 == "predates the drift check"). */
    schema?: number;
}
export declare function readServeMeta(projectDir: string): MwServeMeta | null;
/**
 * Newest mtime among mw runtime sources (.py + providers.json) — the serve
 * staleness baseline. Serves load these at startup, so any file newer than
 * the serve's start means the running serve predates current code. Skips
 * tests (files `test_*` and the whole `test/` dir), dev scratch (`_*`),
 * `__pycache__`, and `dist` (bundle output).
 */
export declare function mwCodeNewestMtimeMs(mwPyOverride?: string): number | null;
export interface ServeStaleness {
    stale: boolean;
    /** Human-readable timestamps for the stale notification. */
    detail: string;
}
/**
 * mtime-based staleness (agreed design: simple; false positives from e.g.
 * git checkouts only cost a restart prompt, and a restart is safe — all state
 * lives in files). Falls back to the PID file's mtime for serves started
 * before serve.meta existed. Returns undefined when it cannot be determined
 * (no meta AND no PID file, or no mw source dir resolved).
 */
export declare function serveStaleness(projectDir: string, codeMtimeMs?: number): ServeStaleness | undefined;
export type RestartMwResult = "restarted" | "stop-failed" | "start-failed";
/**
 * Testable restart core: graceful stop (stop-request + poll) then start +
 * confirm-up. Injected collaborators keep this unit-testable without real
 * processes.
 */
export declare function restartSequence(isRunning: () => boolean, requestStop: () => void, start: () => boolean, waitUp: () => Promise<boolean>, timeoutMs: number, pollMs?: number): Promise<RestartMwResult>;
/**
 * Restart mw serve: same stop protocol as `mw.py stop` (stop-request file +
 * poll), then a fresh detached start. In-flight workers are NOT killed — the
 * new launcher's orphan reconcile adopts them. Returns "restarted" only when
 * the new serve is confirmed up (stability window applies).
 */
export declare function restartMw(projectDir: string, timeoutMs?: number): Promise<RestartMwResult>;
/** Minimal typed view of `mw.py doctor --json` output used by /mw doctor. */
export interface DoctorJson {
    service?: {
        running?: boolean;
        pid?: number | null;
        pid_file?: string;
    };
    proxy?: Array<{
        route?: string;
        port?: number;
        listening?: boolean;
    }>;
    orphan_proxy?: {
        detected?: boolean;
        ports?: Array<{
            port?: number;
            owner_pids?: number[];
        }>;
    };
    launcher_log?: {
        exists?: boolean;
        tail?: string[];
        error_count?: number;
        fatal?: boolean;
    };
    queue?: {
        non_terminal?: Array<{
            task_key?: string;
            status?: string;
            cli?: string;
            task_md_exists?: boolean;
        }>;
        stale_count?: number;
        archived_total?: number;
    };
    worker_liveness?: Array<{
        task_key?: string;
        last_heartbeat?: string | null;
        age_s?: number | null;
        verdict?: "alive" | "stale" | "no-heartbeat";
    }>;
    credentials?: {
        routes?: Array<{
            route?: string;
            available?: boolean;
            source?: {
                kind?: string;
                name?: string;
                path?: string;
            };
            missing?: string | null;
        }>;
        all_missing?: boolean;
    };
    bundle?: {
        available?: boolean;
        stale?: boolean | null;
        global_bundle_mtime?: string;
        source_newest_mtime?: string;
        note?: string;
    };
    pi_shell?: {
        status?: string;
        settings?: string;
        shell_path?: string | null;
        detected?: string | null;
        detail?: string;
    };
    dispatch?: {
        exists?: boolean;
        models?: Record<string, string>;
        window_model?: string;
        /** Per-role image capability ("yes"/"no"/"unknown", AC-010/AC-015),
         * written by mw.py only when the config parsed and has roles. Optional so
         * an older mw.py still renders (roles fall back to "unknown"). */
        images?: Record<string, string>;
        error?: string;
    };
    /** RAG section (mw.py `_doctor_rag`) — informational, all fields optional
     * so an older mw.py without the key renders nothing instead of crashing. */
    rag?: {
        exists?: boolean;
        machine_file?: string | null;
        project_file?: string | null;
        skill?: {
            status?: string;
            [k: string]: unknown;
        };
        error?: string;
        enabled?: string[];
        default_server?: string | null;
        fingerprint?: string | null;
        probe?: Record<string, {
            reachable?: boolean;
            transport?: string;
            error?: string | null;
        }>;
        required_missing?: number;
    };
    /** Serve code identity (T-13/AC-005). `verdict == "drift"` makes doctor
     * exit 1; this call site tolerates that (it parses stdout regardless). */
    serve_code?: {
        running?: boolean;
        verdict?: string;
        reason?: string | null;
        restart_required?: boolean;
        tree?: string | null;
        schema?: number | null;
        expected_schema?: number;
        commit_expected?: string | null;
        commit_actual?: string | null;
        drift_age_s?: number | null;
        detail?: string;
        fix?: string;
    };
    fix?: {
        applied?: unknown;
    };
    summary?: {
        healthy?: boolean;
        issues?: unknown;
        suggestions?: unknown;
    };
}
export type DoctorMwResult = {
    ok: true;
    report: DoctorJson;
} | {
    ok: false;
    error: string;
};
/**
 * Run `mw.py doctor --project=<dir> --json` (single source of diagnostics —
 * the TS side never re-implements checks). `fix` adds --fix first.
 */
export declare function doctorMw(projectDir: string, fix?: boolean): DoctorMwResult;
export type MwCliResult = {
    ok: true;
    output: string;
} | {
    ok: false;
    error: string;
};
/** `mw.py target <args...>` — dual-workspace config (show / set / clear / on / off). */
export declare function targetMw(projectDir: string, args: string[]): MwCliResult;
/** `mw.py ue-deploy <args...>` — execute may include bounded toolchain validation. */
export declare function ueDeployMw(projectDir: string, args: string[]): MwCliResult;
export declare function pmStateMw(projectDir: string, args: string[], summary?: string): MwCliResult;
/** `mw.py partition <args...>` — partition-workspace config (set / show / clear / on / off). */
export declare function partitionMw(projectDir: string, args: string[]): MwCliResult;
/** `mw.py model <args...>` — dispatch model defaults (show / set / clear) and the
 * ordered fallback chains (set-fallback / clear-fallback). */
export declare function modelMw(projectDir: string, args: string[]): MwCliResult;
/** `mw.py thinking <args...>` — worker thinking levels (show / set / clear).
 * Thin wrapper over the config CLI: the window face (/mw thinking) validates the
 * closed action/target/level set and forwards an argv array, Python stays the
 * single source of YAML parsing/validation/rendering, and `--project=<control
 * root>` is appended here (unless `--global` is passed) so callers never forget it. */
export declare function thinkingMw(projectDir: string, args: string[]): MwCliResult;
/** Launch `mw.py settings` detached so the local Web UI opens without blocking the pi TUI. */
export declare function launchSettingsMw(projectDir: string, args: string[]): MwCliResult;
/** `mw.py decide <args...>` — decision archive / dp authority / sign-off. The
 * window face only forwards: `/mw decide show|sign` sends
 * `sign --key <k> --dry-run --json` (read-only pre-judge) or
 * `sign --key <k> --json` (the decision model decides and writes) — no caller
 * conclusion, no human-sign exemption flag, and no `--auto`, so a project's
 * `signoff: disable` keeps working. Python stays the single source of parsing,
 * validation, verdicts and rendering. The argv tail is verbatim: the T12a
 * read-only faces (`dp list`, `dp show <id>`, `dp export`) and the bare
 * `monitor` arrive here exactly as `decideForwardArgs` built them, and
 * `--project=<control root>` is appended once so the dp table, the archive tail
 * and the monitor identity resolve against this window's project. */
export declare function decideMw(projectDir: string, args: string[]): MwCliResult;
export declare function prepareDecisionMw(projectDir: string, input: object): MwCliResult;
/** `mw.py stats [args...]` — token + wall-clock attribution over a time window
 * (mw-usage-monitor T-04/AC-006). Thin wrapper: Python owns the ledger scan,
 * the window/filter semantics and the rendering; the TS side only forwards the
 * argv tail and displays the text. The ledger is machine-level (`~/.mw/usage/
 * runs.jsonl` holds every project), so the window face does NOT append the
 * control root (`scopeProject = false`) — a bare `/mw stats` reports the whole
 * machine exactly like the bare CLI, and narrowing is an explicit
 * `--project <dir>` that now survives (before, the appended tail overrode it).
 * The timeout is minutes, not seconds: the report scans session logs across
 * the window. */
export declare function statsMw(projectDir: string, extraArgs: string[]): MwCliResult;
/** `mw.py rag` subcommands — must mirror mw.py `_RAG_ACTIONS`. Python stays the
 * single source of argument parsing/validation; this list only decides whether
 * a call is worth making and renders the usage line. */
export declare const RAG_SUBCOMMANDS: readonly ["list", "probe", "audit", "sync", "init"];
export type RagMwResult = {
    ok: boolean;
    code: number;
    output: string;
};
/**
 * `mw.py rag <sub> <args...> --project=<dir>` — the /mw rag thin wrapper.
 * Keeps the raw exit code so the caller can map 0/1/2 to info/warning/error
 * (audit exit 1 means "findings", not failure). A missing mw.py becomes error
 * text carrying the MW_PY hint; `ok` is simply "exit code 0".
 */
export declare function ragMw(projectDir: string, args: string[]): RagMwResult;
/**
 * `mw.py update-env [--apply]` — incremental self-check over the update
 * anchors (UPDATE.md §1). Like doctor, exit 1 means "findings", not failure:
 * any stdout is still the report. --apply may rebuild the bundle + pi dist
 * and reinstall the framework, so the timeout is minutes, not seconds.
 */
export declare function updateEnvMw(projectDir: string, apply: boolean): MwCliResult;
//# sourceMappingURL=mw-runner.d.ts.map