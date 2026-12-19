import { spawn, spawnSync } from "node:child_process";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { fileURLToPath } from "node:url";
export const PYTHON_EXE = process.platform === "win32" ? "python" : "python3";
/** pi's global extensions dir — mirrors _global_ext_dir() in mw.py. */
function globalExtDir() {
    const envDir = process.env.PI_CODING_AGENT_DIR;
    const base = envDir ? envDir : path.join(os.homedir(), ".pi", "agent");
    return path.join(base, "extensions");
}
/**
 * Resolve mw.py, in order:
 *   1. MW_PY env override
 *   2. `.mw-py-path` sidecar written by `mw setup`/`mw build --install` — the
 *      reliable path when the bundle is loaded from the GLOBAL install dir in an
 *      unrelated project (where the repo-relative lookup below cannot resolve).
 *   3. relative from the extension source (development / project-local install)
 */
export function findMwPy() {
    const envPath = process.env.MW_PY;
    if (envPath && fs.existsSync(envPath))
        return envPath;
    try {
        const rec = path.join(globalExtDir(), ".mw-py-path");
        if (fs.existsSync(rec)) {
            const recorded = fs.readFileSync(rec, "utf8").trim();
            if (recorded && fs.existsSync(recorded))
                return recorded;
        }
    }
    catch {
        // Unreadable sidecar — fall through to the repo-relative lookup
    }
    try {
        // Works when jiti loads the source file (development); not in a bundled binary.
        const here = path.dirname(fileURLToPath(import.meta.url));
        const candidate = path.resolve(here, "../../../../../multi-workers/mw.py");
        if (fs.existsSync(candidate))
            return candidate;
    }
    catch {
        // import.meta.url is not a file URL (bundled binary) — fall through
    }
    return null;
}
/**
 * Rebuild the extension bundle and reinstall it globally via `mw.py build --install`.
 * Bash-free and cwd-independent (mw.py derives all paths from its own location),
 * so this works from any pi window. The new bundle loads on the next pi start.
 */
export function buildMw() {
    const mwPy = findMwPy();
    if (!mwPy)
        return { ok: false, error: "Could not find mw.py — set MW_PY env var." };
    const result = spawnSync(PYTHON_EXE, [mwPy, "build", "--install"], {
        encoding: "utf8",
        timeout: 120_000,
    });
    if (result.error) {
        return { ok: false, error: `Failed to spawn mw.py: ${result.error.message}` };
    }
    if (result.status !== 0) {
        const stderr = result.stderr?.trim();
        return { ok: false, error: stderr || `mw build exited with code ${result.status}` };
    }
    return { ok: true, output: (result.stdout || "").trim() };
}
function pidFilePath(projectDir) {
    return path.join(projectDir, ".mw", "mw.pid");
}
export function getMwStatus(projectDir) {
    const pidPath = pidFilePath(projectDir);
    if (!fs.existsSync(pidPath))
        return { running: false, pid: null };
    const raw = fs.readFileSync(pidPath, "utf8").trim();
    const pid = Number.parseInt(raw, 10);
    if (Number.isNaN(pid))
        return { running: false, pid: null };
    // Signal 0: check process liveness without sending a signal
    try {
        process.kill(pid, 0);
        return { running: true, pid };
    }
    catch {
        return { running: false, pid: null };
    }
}
/**
 * Run mw init via `mw.py init --project=<dir>` (synchronous — creates directory structure).
 * Returns { ok: true } on success, or { ok: false, error } on failure.
 */
export function initMw(projectDir) {
    const mwPy = findMwPy();
    if (!mwPy)
        return { ok: false, error: "Could not find mw.py — set MW_PY env var." };
    const result = spawnSync(PYTHON_EXE, [mwPy, "init", `--project=${projectDir}`], {
        encoding: "utf8",
        timeout: 30_000,
    });
    if (result.error) {
        return { ok: false, error: `Failed to spawn mw.py: ${result.error.message}` };
    }
    if (result.status !== 0) {
        const stderr = result.stderr?.trim();
        return { ok: false, error: stderr || `mw init exited with code ${result.status}` };
    }
    return { ok: true };
}
/**
 * Start mw in the background via `mw.py start --project=<dir>`.
 * Returns true if the spawn was attempted, false if mw.py could not be found.
 */
export function startMw(projectDir) {
    const mwPy = findMwPy();
    if (!mwPy)
        return false;
    const child = spawn(PYTHON_EXE, [mwPy, "start", `--project=${projectDir}`], {
        detached: true,
        stdio: "ignore",
        windowsHide: true,
    });
    child.unref();
    return true;
}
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
export async function waitForMwStart(projectDir, timeoutMs = 8000, stableMs = 3000) {
    return waitForStart(() => getMwStatus(projectDir), timeoutMs, stableMs);
}
/**
 * Testable core of waitForMwStart: poll an injected status function until it
 * has been continuously `running` for `stableMs` (or the timeout elapses).
 * On timeout the instantaneous state decides — a service alive but observed
 * for less than the stable window still counts as started.
 */
export async function waitForStart(statusFn, timeoutMs, stableMs, pollMs = 250) {
    const deadline = Date.now() + timeoutMs;
    let stableSince = null;
    while (Date.now() < deadline) {
        if (statusFn().running) {
            if (stableSince === null)
                stableSince = Date.now();
            if (Date.now() - stableSince >= stableMs)
                return true;
        }
        else {
            stableSince = null;
        }
        await new Promise((resolve) => setTimeout(resolve, pollMs));
    }
    return statusFn().running;
}
/**
 * Stop mw via `mw.py stop --project=<dir>` (synchronous, waits up to 10s via mw's own logic).
 * Returns true if the command was executed.
 */
export function stopMw(projectDir) {
    const mwPy = findMwPy();
    if (!mwPy)
        return false;
    // Inherit stdio so the stop message is visible to the caller
    const result = spawn(PYTHON_EXE, [mwPy, "stop", `--project=${projectDir}`], {
        stdio: "inherit",
    });
    result.unref();
    return true;
}
function serveMetaPath(projectDir) {
    return path.join(projectDir, ".mw", "serve.meta");
}
export function readServeMeta(projectDir) {
    try {
        const raw = fs.readFileSync(serveMetaPath(projectDir), "utf8");
        const m = JSON.parse(raw);
        if (typeof m.pid !== "number" || typeof m.started_at_ms !== "number")
            return null;
        const meta = { pid: m.pid, startedAtMs: m.started_at_ms };
        // Identity fields are optional: a missing key must never invalidate the
        // whole stamp (legacy serve.meta carries only pid/started_at_ms/code_dir).
        if (typeof m.code_dir === "string" && m.code_dir)
            meta.codeDir = m.code_dir;
        if (typeof m.commit === "string" && m.commit)
            meta.commit = m.commit;
        if (typeof m.dirty_tracked === "number")
            meta.dirtyTracked = m.dirty_tracked;
        if (typeof m.dirty_untracked === "number")
            meta.dirtyUntracked = m.dirty_untracked;
        if (typeof m.code_mtime_ms === "number")
            meta.codeMtimeMs = m.code_mtime_ms;
        if (typeof m.code_digest === "string" && m.code_digest)
            meta.codeDigest = m.code_digest;
        if (typeof m.schema === "number")
            meta.schema = m.schema;
        return meta;
    }
    catch {
        return null;
    }
}
/**
 * Newest mtime among mw runtime sources (.py + providers.json) — the serve
 * staleness baseline. Serves load these at startup, so any file newer than
 * the serve's start means the running serve predates current code. Skips
 * tests (files `test_*` and the whole `test/` dir), dev scratch (`_*`),
 * `__pycache__`, and `dist` (bundle output).
 */
export function mwCodeNewestMtimeMs(mwPyOverride) {
    const mwPy = mwPyOverride ?? findMwPy();
    if (!mwPy)
        return null;
    let newest = 0;
    const walk = (dir) => {
        let entries;
        try {
            entries = fs.readdirSync(dir, { withFileTypes: true });
        }
        catch {
            return;
        }
        for (const e of entries) {
            if (e.isDirectory()) {
                // .tmp holds the AgenticTask framework cache — not serve runtime
                // code. A cache pull must not turn a healthy serve stale (parity
                // with the Python side's _mw_code_newest_mtime skip set). `test`
                // is the same kind of false positive at directory scale: test/
                // fixtures are the majority of the files under the mw tree, and
                // editing one must not mark a healthy serve stale.
                if (e.name === "__pycache__" || e.name === "dist" || e.name === ".tmp" || e.name === "test")
                    continue;
                walk(path.join(dir, e.name));
                continue;
            }
            if (!e.isFile())
                continue;
            if (!/\.(py|json)$/.test(e.name))
                continue;
            if (e.name.startsWith("test_") || e.name.startsWith("_"))
                continue;
            try {
                const m = fs.statSync(path.join(dir, e.name)).mtimeMs;
                if (m > newest)
                    newest = m;
            }
            catch {
                // raced away — skip
            }
        }
    };
    walk(path.dirname(mwPy));
    return newest > 0 ? newest : null;
}
/**
 * mtime-based staleness (agreed design: simple; false positives from e.g.
 * git checkouts only cost a restart prompt, and a restart is safe — all state
 * lives in files). Falls back to the PID file's mtime for serves started
 * before serve.meta existed. Returns undefined when it cannot be determined
 * (no meta AND no PID file, or no mw source dir resolved).
 */
export function serveStaleness(projectDir, codeMtimeMs) {
    const meta = readServeMeta(projectDir);
    let codeMs = codeMtimeMs ?? null;
    if (codeMs === null) {
        // Baseline tree = the serve's own tree (meta.code_dir), never the
        // checker's tree: MW_PY / the global `.mw-py-path` sidecar can point at
        // a different checkout, and comparing across trees yields opposite
        // verdicts (T-13 entry wiring; the mtime judge itself is unchanged).
        if (meta?.codeDir)
            codeMs = mwCodeNewestMtimeMs(path.join(meta.codeDir, "mw.py"));
        if (codeMs === null)
            codeMs = mwCodeNewestMtimeMs();
    }
    if (codeMs === null)
        return undefined;
    let startedAtMs = meta?.startedAtMs ?? null;
    if (startedAtMs === null) {
        try {
            startedAtMs = fs.statSync(pidFilePath(projectDir)).mtimeMs;
        }
        catch {
            return undefined;
        }
    }
    // 2s slack: FS timestamp granularity vs the serve's wall-clock stamp.
    const stale = codeMs > startedAtMs + 2000;
    return {
        stale,
        detail: `serve started ${new Date(startedAtMs).toISOString()}, mw code changed ${new Date(codeMs).toISOString()}`,
    };
}
/**
 * Testable restart core: graceful stop (stop-request + poll) then start +
 * confirm-up. Injected collaborators keep this unit-testable without real
 * processes.
 */
export async function restartSequence(isRunning, requestStop, start, waitUp, timeoutMs, pollMs = 250) {
    if (isRunning()) {
        requestStop();
        const deadline = Date.now() + timeoutMs;
        while (isRunning() && Date.now() < deadline) {
            await new Promise((resolve) => setTimeout(resolve, pollMs));
        }
        if (isRunning())
            return "stop-failed";
    }
    if (!start())
        return "start-failed";
    return (await waitUp()) ? "restarted" : "start-failed";
}
/**
 * Restart mw serve: same stop protocol as `mw.py stop` (stop-request file +
 * poll), then a fresh detached start. In-flight workers are NOT killed — the
 * new launcher's orphan reconcile adopts them. Returns "restarted" only when
 * the new serve is confirmed up (stability window applies).
 */
export async function restartMw(projectDir, timeoutMs = 30_000) {
    return restartSequence(() => getMwStatus(projectDir).running, () => {
        const stopReq = path.join(projectDir, ".mw", "mw.stop");
        fs.mkdirSync(path.dirname(stopReq), { recursive: true });
        fs.writeFileSync(stopReq, "stop", "utf8");
    }, () => startMw(projectDir), () => waitForMwStart(projectDir), timeoutMs);
}
/**
 * Run `mw.py doctor --project=<dir> --json` (single source of diagnostics —
 * the TS side never re-implements checks). `fix` adds --fix first.
 */
export function doctorMw(projectDir, fix = false) {
    const mwPy = findMwPy();
    if (!mwPy)
        return { ok: false, error: "Could not find mw.py — set MW_PY env var." };
    const args = [mwPy, "doctor", `--project=${projectDir}`, "--json"];
    if (fix)
        args.push("--fix");
    const result = spawnSync(PYTHON_EXE, args, { encoding: "utf8", timeout: 15_000 });
    if (result.error) {
        return { ok: false, error: `Failed to spawn mw.py: ${result.error.message}` };
    }
    if (!result.stdout || !result.stdout.trim()) {
        // doctor exits 1 on issues but still prints JSON; empty stdout = real failure
        const stderr = result.stderr?.trim() ?? "";
        return { ok: false, error: stderr || `mw doctor exited with code ${result.status}` };
    }
    try {
        return { ok: true, report: JSON.parse(result.stdout) };
    }
    catch (err) {
        return { ok: false, error: `mw doctor returned non-JSON output: ${String(err)}` };
    }
}
/**
 * Run `mw.py <sub> <args...> --project=<dir>` and report the raw exit code
 * with the merged stdout+stderr text. The ok/error wrapper below collapses
 * every nonzero code into an error, which is wrong for `mw.py rag` (exit 1 is
 * "findings" — an expected warning, exit 2 is a usage/config error).
 *
 * `scopeProject = false` drops the trailing `--project=<dir>` for subcommands
 * whose ledger is machine-level (`stats`): appending it there would hide every
 * other project AND silently override an explicit `--project` the caller
 * passed (argparse keeps the last value).
 */
function runMwCliRaw(sub, projectDir, args, timeoutMs = 30_000, scopeProject = true, input, standalone) {
    const mwPy = standalone ?? findMwPy();
    if (!mwPy)
        return { code: -1, output: "", spawnError: "Could not find mw.py — set MW_PY env var." };
    const argv = standalone ? [mwPy, ...args] : [mwPy, sub, ...args];
    if (scopeProject)
        argv.push(`--project=${projectDir}`);
    const result = spawnSync(PYTHON_EXE, argv, {
        encoding: "utf8",
        timeout: timeoutMs,
        ...(input === undefined ? {} : { input, env: { ...process.env, PYTHONIOENCODING: "utf-8" } }),
    });
    if (result.error) {
        return { code: -1, output: "", spawnError: `Failed to spawn mw.py: ${result.error.message}` };
    }
    // mw.py config subcommands print their formatted lines to stdout and
    // failures to stderr with a nonzero exit; surface both through one text channel.
    const output = `${result.stdout ?? ""}${result.stderr ?? ""}`.trim();
    return { code: result.status ?? -1, output };
}
/**
 * Run `mw.py <sub> <args...> --project=<dir>` for the config subcommands
 * (target / model). The Python side stays the single source of parsing,
 * validation, and rendering — the TS side only forwards and displays.
 * `--project` is appended here so callers never forget the control root,
 * unless the subcommand opts out (`scopeProject = false`, see `statsMw`).
 */
function runMwCli(sub, projectDir, args, timeoutMs = 30_000, scopeProject = true, input, standalone) {
    const raw = runMwCliRaw(sub, projectDir, args, timeoutMs, scopeProject, input, standalone);
    if (raw.spawnError !== undefined)
        return { ok: false, error: raw.spawnError };
    if (raw.code !== 0)
        return { ok: false, error: raw.output || `mw ${sub} exited with code ${raw.code}` };
    return { ok: true, output: raw.output };
}
/** `mw.py target <args...>` — dual-workspace config (show / set / clear / on / off). */
export function targetMw(projectDir, args) {
    return runMwCli("target", projectDir, args);
}
/** `mw.py ue-deploy <args...>` — execute may include bounded toolchain validation. */
export function ueDeployMw(projectDir, args) {
    return runMwCli("ue-deploy", projectDir, args, args[0] === "execute" ? 20 * 60_000 : 30_000);
}
export function pmStateMw(projectDir, args, summary) {
    // The general MW pointer may follow a release that predates this command.
    let compactor;
    try {
        const installed = fs.readFileSync(path.join(globalExtDir(), ".mw-pm-state-path"), "utf8").trim();
        if (!path.isAbsolute(installed) || !fs.existsSync(installed)) {
            return { ok: false, error: "The installed PM state compactor path is invalid." };
        }
        compactor = installed;
    }
    catch (error) {
        if (error.code !== "ENOENT") {
            return { ok: false, error: `Could not read the installed PM state compactor path: ${String(error)}` };
        }
    }
    if (!compactor) {
        const mwPy = findMwPy();
        const sibling = mwPy && path.join(path.dirname(mwPy), "pm_state.py");
        if (!sibling || !fs.existsSync(sibling)) {
            return { ok: false, error: "Could not locate pm_state.py for this pi install." };
        }
        compactor = sibling;
    }
    return runMwCli("pm-state", projectDir, args, undefined, true, summary, compactor);
}
/** `mw.py partition <args...>` — partition-workspace config (set / show / clear / on / off). */
export function partitionMw(projectDir, args) {
    return runMwCli("partition", projectDir, args);
}
/** `mw.py model <args...>` — dispatch model defaults (show / set / clear) and the
 * ordered fallback chains (set-fallback / clear-fallback). */
export function modelMw(projectDir, args) {
    return runMwCli("model", projectDir, args, 30_000, !args.includes("--global"));
}
/** `mw.py thinking <args...>` — worker thinking levels (show / set / clear).
 * Thin wrapper over the config CLI: the window face (/mw thinking) validates the
 * closed action/target/level set and forwards an argv array, Python stays the
 * single source of YAML parsing/validation/rendering, and `--project=<control
 * root>` is appended here (unless `--global` is passed) so callers never forget it. */
export function thinkingMw(projectDir, args) {
    return runMwCli("thinking", projectDir, args, 30_000, !args.includes("--global"));
}
/** Launch `mw.py settings` detached so the local Web UI opens without blocking the pi TUI. */
export function launchSettingsMw(projectDir, args) {
    const mwPy = findMwPy();
    if (!mwPy)
        return { ok: false, error: "Could not locate mw.py for this pi install." };
    const fullArgs = [mwPy, "settings", `--project=${projectDir}`, ...args];
    try {
        const child = spawn(PYTHON_EXE, fullArgs, {
            cwd: projectDir,
            detached: true,
            stdio: "ignore",
            windowsHide: true,
        });
        child.unref();
        return {
            ok: true,
            output: "MW Settings Web UI starting in browser (global: ~/.mw/dispatch.yml; click '停止服务' in page when done).",
        };
    }
    catch (error) {
        return { ok: false, error: `Failed to start mw settings: ${String(error)}` };
    }
}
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
export function decideMw(projectDir, args) {
    return runMwCli("decide", projectDir, args);
}
export function prepareDecisionMw(projectDir, input) {
    return runMwCli("decide", projectDir, ["prepare", "--stdin"], 15_000, true, JSON.stringify(input));
}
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
export function statsMw(projectDir, extraArgs) {
    return runMwCli("stats", projectDir, extraArgs, 180_000, false);
}
/** `mw.py rag` subcommands — must mirror mw.py `_RAG_ACTIONS`. Python stays the
 * single source of argument parsing/validation; this list only decides whether
 * a call is worth making and renders the usage line. */
export const RAG_SUBCOMMANDS = ["list", "probe", "audit", "sync", "init"];
/**
 * `mw.py rag <sub> <args...> --project=<dir>` — the /mw rag thin wrapper.
 * Keeps the raw exit code so the caller can map 0/1/2 to info/warning/error
 * (audit exit 1 means "findings", not failure). A missing mw.py becomes error
 * text carrying the MW_PY hint; `ok` is simply "exit code 0".
 */
export function ragMw(projectDir, args) {
    const raw = runMwCliRaw("rag", projectDir, args);
    if (raw.spawnError !== undefined)
        return { ok: false, code: raw.code, output: raw.spawnError };
    return { ok: raw.code === 0, code: raw.code, output: raw.output };
}
/**
 * `mw.py update-env [--apply]` — incremental self-check over the update
 * anchors (UPDATE.md §1). Like doctor, exit 1 means "findings", not failure:
 * any stdout is still the report. --apply may rebuild the bundle + pi dist
 * and reinstall the framework, so the timeout is minutes, not seconds.
 */
export function updateEnvMw(projectDir, apply) {
    const mwPy = findMwPy();
    if (!mwPy)
        return { ok: false, error: "Could not find mw.py — set MW_PY env var." };
    const args = [mwPy, "update-env", `--project=${projectDir}`];
    if (apply)
        args.push("--apply");
    const result = spawnSync(PYTHON_EXE, args, { encoding: "utf8", timeout: 600_000 });
    if (result.error) {
        return { ok: false, error: `Failed to spawn mw.py: ${result.error.message}` };
    }
    const output = `${result.stdout ?? ""}${result.stderr ?? ""}`.trim();
    if (!output) {
        return { ok: false, error: `mw update-env exited with code ${result.status}` };
    }
    return { ok: true, output };
}
//# sourceMappingURL=mw-runner.js.map