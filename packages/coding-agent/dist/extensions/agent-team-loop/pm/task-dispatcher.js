import { execFile } from "node:child_process";
import * as fs from "node:fs";
import * as path from "node:path";
import { promisify } from "node:util";
import { TERMINAL_WORKER_STATUSES } from "../autopilot/status-model.js";
import { RAG_MARKER_V1, renderRagBlock } from "../rag/block.js";
import { loadRagConfig } from "../rag/config.js";
import { sha256EolNormalizedBytes } from "../shared/card-digest.js";
import { LOCAL_CODEX_PROVIDER } from "../shared/codex-proxy.js";
import { PREFIX_TO_PROVIDER_ID, parseModelValue } from "../shared/dispatch-models.js";
import { dualEnginePolicyLines } from "../shared/engine-policy.js";
import { acquireLock } from "../shared/file-lock.js";
import { allocationFile, deadlineAllocationFile, FIXED_PARENT_FIELD } from "../shared/fixed-child-budget.js";
import { atomicWriteJson } from "../shared/local-selection-store.js";
import { findMwPy, PYTHON_EXE } from "../shared/mw-runner.js";
import { controlRootFromTaskPath } from "../shared/paths.js";
import { renderToolchainCommand, resolveDispatchWorkspaceConfig, TargetConfigError, } from "../shared/target-config.js";
import { readTaskHeaderScalar, readTaskType } from "../shared/task-frontmatter.js";
import { workerOwnerKey } from "../shared/worker-store.js";
import { workspaceWriteFaceOptions } from "../shared/workspace-write-face.js";
import { parseWriteFace, writeFacesOverlap, } from "../shared/write-face.js";
import { PREPARE_PROFILE } from "./prepare-tool.js";
import { replanAdmissionWithEnvelope, requestReplan } from "./replan.js";
import { buildMatterBudgetFromCard, dispatchParentRunRefusal, } from "./runtime-host-adapter.js";
/** Sentinel opening the legacy (dual/single) profile block — makes
 * re-dispatch idempotent (the block is appended at most once per task.md).
 * Dual/single keep this marker and its rendered text byte-identical
 * (mw-target-partition AC-016d: the golden d baseline was recorded against
 * the v1 marker; the v2 marker is partition-only). */
const PROFILE_MARK = "<!-- mw-profile: v1 -->";
/** v2 marker (mw-target-partition D-005): a partition block carries an
 * explicit mode line right under the marker — the anchor both the
 * launcher's tear check (AC-020) and the switch-replacement boundary
 * (AC-019) read. */
const PROFILE_MARK_V2 = "<!-- mw-profile: v2 -->";
/** Does the resolved config carry anything worth injecting? Dual mode
 * alone qualifies: the control-root path is the key fact for a worker whose
 * cwd is the game root (D-005). Sections missing → their block is skipped
 * without blocking the dispatch (AC-007). */
function hasProfileContent(config) {
    return (config.mode === "dual" ||
        Object.keys(config.toolchain).length > 0 ||
        config.ignore.deny_globs.length > 0 ||
        config.contract.forbidden_paths.length > 0 ||
        config.contract.conventions !== null ||
        config.contract.docs.length > 0);
}
/** Render the workspace-profile essentials (AC-007: 要点, not the full file).
 * Line prefixes are deliberately not `key:`-shaped so the worker's
 * whole-file frontmatter scan (parseTaskMd) never misreads them.
 * `ignoreEnforced=false` (the task carries its own deny_globs) skips the
 * firewall section — rendering the yml defaults there would claim an
 * enforcement that is not active for this task. */
function renderProfileBlock(config, ignoreEnforced) {
    const lines = [
        PROFILE_MARK,
        "[mw] Workspace profile (target.yml essentials, injected at dispatch;",
        `full file: ${path.join(config.controlRoot, ".agenticdoc", "target.yml")})`,
    ];
    if (config.mode === "dual") {
        lines.push(`Control workspace: ${config.controlRoot}`);
        lines.push(`Game root: ${config.gameRoot}`);
        if (config.engineRoot !== null)
            lines.push(`Engine root: ${config.engineRoot}`);
        // Declared additional write roots (mw-dual-additional-write-roots
        // D-005): conditional section, byte-identical to Python's
        // render_dual_profile_md. No declaration → zero lines added (the dual
        // profile golden stays byte-exact).
        const additionalRoots = config.additionalWriteRoots ?? [];
        if (additionalRoots.length > 0) {
            lines.push("Additional write roots:");
            for (const root of additionalRoots)
                lines.push(`- ${root}`);
        }
        lines.push(...dualEnginePolicyLines(config));
    }
    const toolNames = Object.keys(config.toolchain);
    if (toolNames.length > 0) {
        lines.push("Toolchain commands (placeholders resolved):");
        for (const name of toolNames) {
            // Fail-closed render (AC-004): a referenced-but-unconfigured root
            // throws and the dispatch is refused — never a half-resolved command.
            lines.push(`- ${name}: ${renderToolchainCommand(config.toolchain[name], config)}`);
        }
    }
    if (ignoreEnforced && config.ignore.deny_globs.length > 0) {
        lines.push("Context firewall (deny globs, enforced by the read-scope layer):");
        for (const glob of config.ignore.deny_globs)
            lines.push(`- ${glob}`);
    }
    const contract = config.contract;
    if (contract.forbidden_paths.length > 0 || contract.conventions !== null || contract.docs.length > 0) {
        lines.push("Contract:");
        if (contract.forbidden_paths.length > 0) {
            lines.push(`- forbidden paths: ${contract.forbidden_paths.join(", ")}`);
        }
        if (contract.conventions !== null) {
            lines.push("- conventions:");
            for (const line of contract.conventions.split("\n"))
                lines.push(`  ${line}`);
        }
        if (contract.docs.length > 0) {
            lines.push("- docs (references, not inlined):");
            for (const doc of contract.docs)
                lines.push(`  - ${path.resolve(config.controlRoot, doc)}`);
        }
    }
    return lines.join("\n");
}
/** Locate the (single) profile block in a task.md: the index of the
 * earliest marker of either version — the replacement boundary (AC-019:
 * marker line to end of file, so a corrupt double block also clears
 * wholesale). */
function findProfileBlock(content) {
    const v1 = content.indexOf(PROFILE_MARK);
    const v2 = content.indexOf(PROFILE_MARK_V2);
    if (v1 === -1 && v2 === -1)
        return null;
    if (v2 === -1)
        return v1;
    if (v1 === -1)
        return v2;
    return Math.min(v1, v2);
}
/** Drop the `<!-- mw-rag: v1 -->` block (marker line to EOF) from a task.md,
 * collapsing the tail whitespace to a single newline. The RAG block is always
 * the last block, so this re-anchors the profile boundary cleanly. */
function stripRagBlock(content) {
    const index = content.indexOf(RAG_MARKER_V1);
    if (index === -1)
        return content;
    return content.slice(0, index).replace(/\s+$/, "\n");
}
/** Positive-integer task.md header (`<header>      12`). */
function headerInt(content, header) {
    const match = new RegExp(`^${header}[ \\t]*(\\d+)[ \\t]*$`, "m").exec(content);
    if (match === null)
        return undefined;
    const value = Number(match[1]);
    return Number.isFinite(value) && value > 0 ? value : undefined;
}
/** Task metadata `renderRagBlock` needs, read from the task.md frontmatter.
 * `type:`/`phase:` go through the single-source header parser (AC-005): the
 * old `/^type:/m` and `/^phase:/m` regexes read the whole file, so a body line
 * could inject a header key into the RAG render. */
function parseRagTaskMeta(content) {
    return {
        type: readTaskType(content).type,
        phase: readTaskHeaderScalar(content, "phase"),
        chatBudget: headerInt(content, "rag_chat_budget:"),
        timeBudgetS: headerInt(content, "rag_time_budget_s:"),
    };
}
/** AC-019/FIX-2 freshness predicate: an existing block is fresh exactly
 * when it is byte-identical to what the current config renders — the
 * render is a pure function of the config, so a same-config re-dispatch is
 * byte-stable (AC-007 idempotency) while ANY config change under the same
 * mode (parent/partition/roots paths, toolchain, firewall, contract)
 * produces a different block and the stale one is replaced wholesale
 * (marker line to EOF). The firewall arm is rendered both ways because
 * that section depends on whether the task file already carries a
 * deny_globs line: a first dispatch inserts the line AND renders the
 * section, so both renders must count as fresh for the re-dispatch to
 * stay byte-identical. A config with nothing to inject (parked single)
 * renders no block at all — any existing block is stale and gets dropped. */
function blockIsFresh(existingText, config) {
    if (config.mode === "partition") {
        return (existingText === `${renderPartitionProfileBlock(config, true)}\n` ||
            existingText === `${renderPartitionProfileBlock(config, false)}\n`);
    }
    if (!hasProfileContent(config))
        return false;
    return (existingText === `${renderProfileBlock(config, true)}\n` ||
        existingText === `${renderProfileBlock(config, false)}\n`);
}
/** Render the partition workspace profile (mw-target-partition D-005,
 * AC-007): v2 marker + explicit mode line, then the same essentials shape
 * as the dual block — parent/partition/named roots replace the game/engine
 * lines (partition has neither). The toolchain/firewall/contract sections
 * are intentionally duplicated from renderProfileBlock rather than shared:
 * the dual render is frozen byte-exact by the AC-016d golden. The full-file
 * line always names target.yml (the single config file). */
function renderPartitionProfileBlock(config, ignoreEnforced) {
    const lines = [
        PROFILE_MARK_V2,
        `[mw] mode: ${config.mode}`,
        "[mw] Workspace profile (target.yml essentials, injected at dispatch;",
        `full file: ${path.join(config.controlRoot, ".agenticdoc", "target.yml")})`,
        `Control workspace: ${config.controlRoot}`,
        `Parent root (extended workspace, writable): ${config.parentRoot}`,
        `Partition root (worker cwd): ${config.partitionRoot}`,
    ];
    const roots = config.roots ?? {};
    if (Object.keys(roots).length > 0) {
        lines.push("Named roots:");
        for (const [name, root] of Object.entries(roots))
            lines.push(`- ${name}: ${root}`);
    }
    const toolNames = Object.keys(config.toolchain);
    if (toolNames.length > 0) {
        lines.push("Toolchain commands (placeholders resolved):");
        for (const name of toolNames) {
            // Fail-closed render (AC-004): an undefined placeholder throws and
            // the dispatch is refused — never a half-resolved command.
            lines.push(`- ${name}: ${renderToolchainCommand(config.toolchain[name], config)}`);
        }
    }
    if (ignoreEnforced && config.ignore.deny_globs.length > 0) {
        lines.push("Context firewall (deny globs, enforced by the read-scope layer):");
        for (const glob of config.ignore.deny_globs)
            lines.push(`- ${glob}`);
    }
    const contract = config.contract;
    if (contract.forbidden_paths.length > 0 || contract.conventions !== null || contract.docs.length > 0) {
        lines.push("Contract:");
        if (contract.forbidden_paths.length > 0) {
            lines.push(`- forbidden paths: ${contract.forbidden_paths.join(", ")}`);
        }
        if (contract.conventions !== null) {
            lines.push("- conventions:");
            for (const line of contract.conventions.split("\n"))
                lines.push(`  ${line}`);
        }
        if (contract.docs.length > 0) {
            lines.push("- docs (references, not inlined):");
            for (const doc of contract.docs)
                lines.push(`  - ${path.resolve(config.controlRoot, doc)}`);
        }
    }
    return lines.join("\n");
}
/** Insert the deny_globs block into a task.md. When the file opens with a
 * `---` frontmatter pair, the block goes before the closing marker (same
 * shape as dispatch.py's renderer); otherwise it is prepended — the worker
 * parser scans the whole file, not just the frontmatter. An existing
 * `deny_globs:` line (task-level override) is never touched. */
function insertDenyGlobs(content, denyGlobs) {
    const block = ["deny_globs:", ...denyGlobs.map((g) => `  - '${g}'`)].join("\n");
    const lines = content.split("\n");
    if (lines[0]?.trim() === "---") {
        const close = lines.findIndex((line, i) => i > 0 && line.trim() === "---");
        if (close !== -1) {
            lines.splice(close, 0, block);
            return lines.join("\n");
        }
    }
    return `${block}\n${content}`;
}
/** Inject the workspace profile into a task.md at dispatch time (AC-007:
 * the worker reads task.md only — it never needs to know target.yml exists).
 * Throws TargetConfigError on an unusable target.yml (fail-closed: the
 * caller must refuse the dispatch, never queue an un-injected task.md).
 * An unreadable task.md skips injection (warned) — the queue row still
 * lands and the launcher's own task-file validation fails visibly.
 *
 * Marker semantics (mw-target-partition D-005): dual/single render the v1
 * marker exactly as before; partition renders the v2 marker + mode line.
 * Re-dispatch is idempotent while the existing block is byte-identical to
 * what the current config renders (FIX-2: staleness is content-based, not
 * mode-only — any same-mode config change replaces the block too); when
 * the block no longer matches, it is replaced wholesale from its marker
 * line to EOF (AC-019) — including a v1-marked legacy block under partition
 * activation, and a drop to nothing under a non-injecting mode (parked
 * single restores the pre-injection bytes). */
function injectWorkspaceProfile(taskPath, config, vision) {
    const controlRoot = controlRootFromTaskPath(taskPath);
    let original;
    try {
        original = fs.readFileSync(taskPath, "utf8");
    }
    catch (err) {
        if (vision)
            throw err;
        console.error(`[mw] profile injection skipped for ${taskPath}: ${err instanceof Error ? err.message : String(err)}`);
        return;
    }
    // The RAG block is the last block (marker line to EOF), so strip it before
    // the profile replacement boundary (also marker -> EOF) is computed, then
    // re-append the freshly rendered block at the very end. This keeps both
    // blocks idempotent under re-dispatch and drops a stale RAG block when the
    // project no longer enables RAG (D-009).
    let pinned = original;
    if (vision) {
        if (original !== vision.checked)
            throw new Error("Vision task changed during model verification");
        if (readTaskHeaderScalar(original, "model") !== vision.model) {
            const newline = original.includes("\r\n") ? "\r\n" : "\n";
            pinned = original.replace(/^\uFEFF?(?:[ \t]*---[ \t]*\r?\n)?/, (prefix) => `${prefix}model: ${vision.model}${newline}`);
        }
    }
    const base = stripRagBlock(pinned);
    const existing = findProfileBlock(base);
    const ownDenyGlobs = /^deny_globs:/m.test(base);
    let out = base;
    const profileFresh = existing !== null && blockIsFresh(base.slice(existing).replace(/\s+$/, "\n"), config);
    if (!profileFresh) {
        // Stale block: drop everything from its marker line (AC-019 wholesale
        // replacement — a mode switch, any same-mode config change, or a switch
        // to a non-injecting mode (parked single) that restores the pre-injection
        // bytes); fresh dispatch: anchor at the original content. The tail
        // collapses to a single newline so the replacement re-anchors cleanly.
        out = existing !== null ? base.slice(0, existing).replace(/\s+$/, "\n") : base;
        if (config.ignore.deny_globs.length > 0 && !ownDenyGlobs) {
            out = insertDenyGlobs(out, config.ignore.deny_globs);
        }
        if (config.mode === "partition") {
            // Partition always injects: the parent/partition roots are the key
            // facts for a worker whose cwd is the partition root (D-005).
            out = `${out.replace(/\s+$/, "\n")}\n${renderPartitionProfileBlock(config, !ownDenyGlobs)}\n`;
        }
        else if (hasProfileContent(config)) {
            out = `${out.replace(/\s+$/, "\n")}\n${renderProfileBlock(config, !ownDenyGlobs)}\n`;
        }
    }
    // Zero-impact when disabled: renderRagBlock returns null and writes not one
    // byte (D-014/AC-001).
    const ragBlock = renderRagBlock(loadRagConfig(controlRoot), parseRagTaskMeta(base));
    if (ragBlock !== null)
        out = `${out.replace(/\s+$/, "")}\n\n${ragBlock}\n`;
    if (out !== original)
        fs.writeFileSync(taskPath, out, "utf8");
}
export function deadlineOrphanEnvelope(taskPath) {
    try {
        const dir = path.dirname(taskPath);
        if (fs.realpathSync(dir) !== path.resolve(dir) ||
            fs.readdirSync(dir).some((name) => name !== "task.md") ||
            !fs.lstatSync(taskPath).isFile())
            return undefined;
        const text = fs.readFileSync(taskPath, "utf8");
        return readTaskHeaderScalar(text, "parent_worker_run") && readTaskHeaderScalar(text, "card_sha256")
            ? text
            : undefined;
    }
    catch {
        return undefined;
    }
}
function parentRunRefusal(root, owner, task, envelope, card) {
    const relative = card?.headerPath ?? readTaskHeaderScalar(envelope, "card_path");
    const pin = card?.sha256 ?? readTaskHeaderScalar(envelope, "card_sha256");
    const envelopeRef = card?.sections?.parentWorkerRun ?? readTaskHeaderScalar(envelope, "parent_worker_run");
    let reason;
    let cardRef;
    if (relative?.startsWith("tasks/") &&
        relative.split("/").every((part) => /^[A-Za-z0-9._-]+$/.test(part) && part !== "." && part !== "..")) {
        const cardPath = card?.resolvedPath ?? path.join(root, owner, relative);
        try {
            const bytes = fs.readFileSync(cardPath);
            if (!card && pin && sha256EolNormalizedBytes(bytes) !== pin)
                return {
                    ok: false,
                    code: "resource-limited",
                    reason: "dispatch-card-drift",
                    detail: "Pinned recovery card changed",
                };
            if (!card && FIXED_PARENT_FIELD.test(bytes.toString("utf8")))
                return {
                    ok: false,
                    code: "resource-limited",
                    reason: "fixed-child-recovery",
                    detail: "Fixed child requires original budgeted dispatch",
                };
            cardRef = readTaskHeaderScalar(bytes.toString("utf8"), "parent_worker_run");
            if ((cardRef !== undefined || envelopeRef !== undefined) && sha256EolNormalizedBytes(bytes) !== pin)
                reason = "parent-run-unavailable: dispatch card pin changed";
        }
        catch {
            if (!card && pin)
                return {
                    ok: false,
                    code: "resource-limited",
                    reason: "dispatch-card-unavailable",
                    detail: "Pinned recovery card unavailable",
                };
            // A declared envelope binding requires the pinned card below.
        }
    }
    if (reason === undefined && envelopeRef !== undefined && envelopeRef !== cardRef)
        reason = "parent-run-unavailable: dispatch envelope and card differ";
    if (reason === undefined && cardRef !== undefined)
        reason = dispatchParentRunRefusal(root, owner, task, cardRef);
    if (reason === undefined)
        return undefined;
    const code = reason.startsWith("parent-cancel:")
        ? "parent-cancel"
        : reason.startsWith("worker-deadline:")
            ? "worker-deadline"
            : "parent-run-unavailable";
    return { ok: false, code, reason, detail: reason };
}
// Use the installed launcher's read-only resolver. It owns task.md, YAML
// validation, CLI compatibility and window fallback. Pass task data as argv.
const READ_LAUNCH_MODEL = `import pathlib, sys
sys.path.insert(0, sys.argv[1])
import launcher
model, _ = launcher._resolve_entry_model({"task_path": sys.argv[2], "cli": sys.argv[3]}, pathlib.Path(sys.argv[4]))
print(model)`;
async function imageDispatchCapability(entry, options) {
    const unproven = { model: "", capability: "unknown" };
    const mw = findMwPy();
    if (!mw || entry.cli.toLowerCase() !== "pi")
        return unproven;
    try {
        const project = controlRootFromTaskPath(entry.taskPath);
        const { stdout } = await promisify(execFile)(PYTHON_EXE, [
            "-I",
            "-B",
            "-X",
            "utf8",
            "-c",
            READ_LAUNCH_MODEL,
            path.dirname(path.resolve(mw)),
            entry.taskPath,
            entry.cli,
            project,
        ], { timeout: 5000, windowsHide: true, maxBuffer: 65536 });
        const model = stdout.trim();
        if (!model || /\s/u.test(model))
            return unproven;
        const { prefix, modelId } = parseModelValue(model);
        if (prefix && !Object.hasOwn(PREFIX_TO_PROVIDER_ID, prefix))
            return unproven;
        const provider = prefix ? PREFIX_TO_PROVIDER_ID[prefix] : entry.provider.trim();
        if (!provider || !modelId)
            return unproven;
        if (options.imageCapability) {
            return {
                model,
                capability: options.imageCapability({
                    model,
                    provider,
                    cli: entry.cli,
                    taskType: "vision",
                    imagesRequired: true,
                }),
            };
        }
        const registry = options.modelRegistry;
        if (!registry)
            return unproven;
        const routedProvider = provider === "openai-codex" && registry.getAll().some((row) => row.provider === LOCAL_CODEX_PROVIDER)
            ? LOCAL_CODEX_PROVIDER
            : provider;
        const selected = registry.find(routedProvider, modelId);
        if (!selected || !Array.isArray(selected.input))
            return unproven;
        return { model, capability: selected.input.includes("image") ? "yes" : "no" };
    }
    catch {
        return unproven;
    }
}
export async function dispatchTask(entry, store, dispatchOptions = {}) {
    const userStop = {
        ok: false,
        code: "user-stop",
        reason: "user-stop",
        detail: "Worker dispatch cancelled before queue publication.",
    };
    if (dispatchOptions.signal?.aborted)
        return userStop;
    const now = new Date().toISOString();
    const full = {
        ...entry,
        dispatchedAt: now,
        updatedAt: now,
    };
    // The judgement, the profile injection and the row write share ONE
    // `.mw/workers.lock` critical section (D-005/AC-014), anchored on the SAME
    // queue/lock paths this store was constructed with (so the call site cannot
    // drift from `worker-store.ts`). `WorkerStore.upsert` may NOT be called
    // while this lock is held (a nested `acquireLock` backs off for 14.6h then
    // raises, RQ-D3), so the row write goes through the store's own lock-free
    // entry point (D-114: one writer implementation, no byte-mirror).
    const release = await acquireLock(store.lockFilePath);
    try {
        if (dispatchOptions.signal?.aborted)
            return userStop;
        const controlRoot = writeFaceBase(path.dirname(store.queuePath));
        const config = resolveDispatchWorkspaceConfig(controlRoot);
        const options = workspaceWriteFaceOptions(controlRoot, config);
        const taskControlRoot = controlRootFromTaskPath(entry.taskPath);
        const taskConfig = path.resolve(taskControlRoot) === path.resolve(controlRoot)
            ? config
            : resolveDispatchWorkspaceConfig(taskControlRoot);
        const owner = workerOwnerKey(full);
        const oldCard = dispatchOptions.card;
        const inputPath = oldCard?.resolvedPath ?? entry.taskPath;
        const pinnedBytes = fs.existsSync(inputPath) ? fs.readFileSync(inputPath) : Buffer.alloc(0);
        const prior = pinnedBytes.toString("utf8");
        const fixedChild = FIXED_PARENT_FIELD.test(prior);
        const prepareProfile = readTaskHeaderScalar(prior, "prepare_profile");
        const prepareModel = readTaskHeaderScalar(prior, "model");
        const prepareSources = (readTaskHeaderScalar(prior, "prepare_sources") ?? "")
            .split(",")
            .map((item) => item.trim());
        if (prepareProfile !== undefined) {
            const route = prepareModel ? parseModelValue(prepareModel) : undefined;
            if (prepareProfile !== PREPARE_PROFILE ||
                readTaskType(prior).type !== "decide_prepare" ||
                !oldCard ||
                !fixedChild ||
                entry.cli !== "pi" ||
                !route?.modelId ||
                !["claude", "deepseek", "openai", "toa", "zhient", "zai"].includes(route.prefix) ||
                !readTaskHeaderScalar(prior, "prepare_dp") ||
                prepareSources.length > 16 ||
                prepareSources.some((item) => !/^[^\\:\x00-\x1f]+$/.test(item) || item.split("/").some((part) => !part || part.startsWith(".")))) {
                const reason = "Restricted preparation requires a pinned decide_prepare card, original fixed budget, exact sources and an isolated model route.";
                return { ok: false, code: "resource-limited", reason: "invalid-prepare-profile", detail: reason };
            }
        }
        let deadlineRequest;
        let ownedDeadlineGrant;
        const checkStop = () => {
            if (dispatchOptions.signal?.aborted) {
                if (ownedDeadlineGrant)
                    atomicWriteJson(`${ownedDeadlineGrant}.cancelled`, { reason: "user-stop" });
                return userStop;
            }
            const refusal = parentRunRefusal(path.dirname(store.queuePath), owner, entry.taskKey, prior, oldCard);
            return deadlineRequest && refusal?.code === "worker-deadline" ? undefined : refusal;
        };
        const stopped = checkStop();
        let approval;
        if (stopped) {
            const parent = oldCard?.sections?.parentWorkerRun ?? readTaskHeaderScalar(prior, "parent_worker_run");
            if (stopped.code !== "worker-deadline" || !oldCard || !parent)
                return stopped;
            deadlineRequest = {
                operation: "deadline-successor",
                key: owner,
                task: entry.taskKey,
                card: oldCard.headerPath,
                card_hash: oldCard.sha256,
                parent,
            };
            const result = requestReplan(controlRoot, deadlineRequest);
            if (result.ok !== true ||
                typeof result.approval !== "object" ||
                result.approval === null ||
                !("claim" in result.approval) ||
                typeof result.approval.claim !== "string") {
                return { ...stopped, detail: String(result.reason ?? stopped.detail) };
            }
            approval = { ...result.approval };
        }
        const admission = replanAdmissionWithEnvelope(controlRoot, owner, entry.taskKey, oldCard?.headerPath ?? readTaskHeaderScalar(prior, "card_path") ?? "", oldCard?.sha256 ?? readTaskHeaderScalar(prior, "card_sha256") ?? "", store
            .readAll()
            .some((row) => workerOwnerKey(row) === owner && ["failed", "lost", "needs-clarification"].includes(row.status)), readTaskHeaderScalar(prior, "supersedes") ?? undefined);
        if (admission.reason) {
            const reason = admission.reason;
            const code = reason.startsWith("scope-review:") ? "scope-review" : "replan-required";
            return { ok: false, code, reason, detail: admission.detail ?? reason };
        }
        const beforePublish = checkStop();
        if (beforePublish)
            return beforePublish;
        if (dispatchOptions.publishCard && fs.existsSync(path.dirname(entry.taskPath))) {
            const orphan = deadlineRequest && deadlineOrphanEnvelope(entry.taskPath);
            if (!deadlineRequest ||
                !orphan ||
                readTaskHeaderScalar(orphan, "card_path") !== deadlineRequest.card ||
                readTaskHeaderScalar(orphan, "card_sha256") !== deadlineRequest.card_hash ||
                readTaskHeaderScalar(orphan, "parent_worker_run") !== deadlineRequest.parent) {
                return {
                    ok: false,
                    code: "resource-limited",
                    reason: "dispatch-task-exists",
                    detail: "Existing task cannot be recovered.",
                };
            }
        }
        else {
            dispatchOptions.publishCard?.(admission.envelope);
        }
        let content = "";
        try {
            content = fs.readFileSync(entry.taskPath, "utf8");
        }
        catch {
            // Unreadable task.md is "no information" (undeclared), never a
            // guessed face (D-003).
        }
        const refusal = writeFaceVerdict({ entry, content, store, options });
        if (refusal !== null)
            return refusal;
        const taskType = readTaskType(content).type ?? "";
        if (taskType === "ue-verify" && taskConfig.mode !== "dual") {
            return {
                ok: false,
                code: "resource-limited",
                reason: "ue-verify-requires-dual",
                detail: `${entry.taskKey}: type ue-verify requires dual mode (current mode=${taskConfig.mode})`,
            };
        }
        const imagesRequired = readTaskHeaderScalar(content, "images") === "yes";
        let vision;
        if (taskType === "vision" && imagesRequired) {
            const { model, capability } = await imageDispatchCapability(entry, dispatchOptions);
            if (capability !== "yes") {
                return {
                    ok: false,
                    code: "image-capability-unproven",
                    capability,
                    reason: `image-capability-unproven: ${capability}`,
                    detail: `${entry.taskKey}: vision image capability ${capability}; dispatch blocked`,
                };
            }
            // Model verification awaits a subprocess and may yield to config
            // edits. Revalidate before writing the profile or queue row.
            const currentConfig = resolveDispatchWorkspaceConfig(controlRoot);
            const currentTaskConfig = path.resolve(taskControlRoot) === path.resolve(controlRoot)
                ? currentConfig
                : resolveDispatchWorkspaceConfig(taskControlRoot);
            if (JSON.stringify(currentConfig) !== JSON.stringify(config) ||
                JSON.stringify(currentTaskConfig) !== JSON.stringify(taskConfig)) {
                throw new TargetConfigError("invalid-config", `target-config-changed: workspace configuration changed during dispatch for control root=${controlRoot}; retry dispatch with the current target.yml`);
            }
            vision = { checked: content, model };
        }
        const beforeProfile = checkStop();
        if (beforeProfile)
            return beforeProfile;
        injectWorkspaceProfile(entry.taskPath, taskConfig, vision);
        const beforeEnqueue = checkStop();
        if (beforeEnqueue)
            return beforeEnqueue;
        if (oldCard &&
            (sha256EolNormalizedBytes(pinnedBytes) !== oldCard.sha256 ||
                sha256EolNormalizedBytes(fs.readFileSync(inputPath)) !== oldCard.sha256))
            return {
                ok: false,
                code: "resource-limited",
                reason: "dispatch-card-drift",
                detail: "Dispatch card changed before queue publication",
            };
        if (oldCard && fixedChild) {
            const bytes = fs.readFileSync(inputPath);
            const budget = buildMatterBudgetFromCard(bytes.toString("utf8"), {
                cardRef: oldCard.headerPath,
                cardSha256: oldCard.sha256,
                runStartedAt: now,
                runRef: entry.taskKey,
                indexRef: "_index.parallel",
            });
            const parent = budget.ok && budget.value.budget.parent_matter_ref;
            if (entry.cli !== "pi")
                return {
                    ok: false,
                    code: "resource-limited",
                    reason: "unsupported-worker-budget",
                    detail: "Worker cannot enforce fixed allocation",
                };
            const refuseBudget = (reason) => ({
                ok: false,
                code: "resource-limited",
                reason,
                detail: reason,
            });
            if (sha256EolNormalizedBytes(bytes) !== oldCard.sha256 || !budget.ok || !parent) {
                return refuseBudget("invalid-child-budget");
            }
            const allocation = budget.value.budget;
            if (deadlineRequest &&
                (!budget.value.declaration.deadline_iso ||
                    allocation.steps_consumed !== 0 ||
                    allocation.cost_consumed !== 0 ||
                    allocation.no_progress_count !== 0)) {
                return refuseBudget("deadline successor requires a fresh budget with an absolute deadline");
            }
            const steps = Math.min(allocation.max_steps - allocation.steps_consumed, Math.floor(allocation.remaining_cost));
            let envelope = fs.readFileSync(entry.taskPath, "utf8");
            if (prepareProfile === PREPARE_PROFILE) {
                const scope = readTaskHeaderScalar(envelope, "read_scope") === undefined
                    ? `read_scope:\n${prepareSources.map((item) => `  - ${item}`).join("\n")}\n`
                    : "";
                envelope = `prepare_profile: ${PREPARE_PROFILE}\nprepare_model: ${prepareModel}\n${scope}${envelope}`;
            }
            const taskDir = path.dirname(entry.taskPath);
            const grantFile = deadlineRequest ? deadlineAllocationFile(taskDir, oldCard.sha256) : allocationFile(taskDir);
            const grant = {
                task: entry.taskKey,
                card: oldCard.headerPath,
                pin: oldCard.sha256,
                steps,
                deadline: allocation.deadline,
                ...(prepareProfile === PREPARE_PROFILE
                    ? {
                        prepare: {
                            parent_matter_ref: parent,
                            budget_ref: allocation.budget_ref,
                            dp: readTaskHeaderScalar(prior, "prepare_dp"),
                            model: prepareModel,
                        },
                    }
                    : {}),
            };
            fs.mkdirSync(path.dirname(grantFile), { recursive: true });
            if (deadlineRequest) {
                if (typeof approval?.claim !== "string")
                    return refuseBudget("deadline successor PM claim unavailable");
                if (!fs.existsSync(grantFile)) {
                    const reserved = dispatchOptions.budgetHost?.reserveDeadlineSuccessor(owner, entry.taskKey, oldCard.sha256, parent, allocation, approval.claim, envelope);
                    if (!reserved?.ok)
                        return refuseBudget(reserved?.reason ?? "parent-budget-unavailable");
                    atomicWriteJson(grantFile, {
                        ...grant,
                        cost: allocation.remaining_cost,
                        approval,
                        authority: reserved.authority,
                    });
                    ownedDeadlineGrant = grantFile;
                }
                const verified = requestReplan(controlRoot, { ...deadlineRequest, budget: true, envelope });
                const afterValidation = checkStop();
                if (afterValidation)
                    return afterValidation;
                if (verified.ok !== true)
                    return refuseBudget(String(verified.reason ?? "deadline successor budget unavailable"));
                ownedDeadlineGrant = grantFile;
            }
            else {
                const reason = dispatchOptions.budgetHost?.reserveDispatchedChild(owner, entry.taskKey, oldCard.sha256, parent, allocation) ?? "parent-budget-unavailable";
                if (reason)
                    return refuseBudget(reason);
                fs.writeFileSync(grantFile, JSON.stringify(grant), { flag: "wx" });
            }
            if (!deadlineRequest || readTaskHeaderScalar(envelope, "deadline_successor") !== "yes") {
                fs.writeFileSync(entry.taskPath, `${deadlineRequest ? "deadline_successor: yes\n" : ""}fixed_child_steps: ${steps}\nfixed_child_deadline: ${allocation.deadline}\n${envelope}`);
            }
            else if (readTaskHeaderScalar(envelope, "fixed_child_steps") !== String(steps) ||
                readTaskHeaderScalar(envelope, "fixed_child_deadline") !== allocation.deadline) {
                return refuseBudget("deadline successor orphan envelope allocation mismatch");
            }
        }
        if (deadlineRequest) {
            const stop = checkStop();
            if (stop)
                return stop;
            if (!fixedChild) {
                const verified = requestReplan(controlRoot, deadlineRequest);
                if (verified.ok !== true && stopped)
                    return { ...stopped, detail: String(verified.reason ?? stopped.detail) };
            }
        }
        store.upsertWithinLock(full);
    }
    finally {
        release();
    }
    return { ok: true };
}
/** Base for every write-face parse: the `.agenticdoc` parent — the same root
 * `WorkerStore` anchors its queue under. Given at the call site, never
 * inferred inside the operator (D-006/AC-007; mirrors
 * `dispatch.py::write_face_base`). */
export function writeFaceBase(agenticdocRoot) {
    return path.resolve(agenticdocRoot, "..");
}
/** Explicit case mode for the write-face operator (D-006/AC-007): mirrors
 * `dispatch.py::write_face_case_insensitive` (`os.name == "nt"`). */
export function writeFaceCaseInsensitive() {
    return process.platform === "win32";
}
/** The in-flight worker's own task.md `write_face:` head, or `null` when it is
 * missing / unreadable / undeclared — a side that did not declare cannot prove
 * an overlap (D-003; mirrors `dispatch.py::_parse_inflight_write_face`). */
function parseInflightWriteFace(taskPath, options) {
    if (taskPath.trim() === "")
        return null;
    let text;
    try {
        text = fs.readFileSync(taskPath, "utf8");
    }
    catch {
        return null;
    }
    const parsed = parseWriteFace(text, options);
    return parsed.kind === "declared" ? parsed.face : null;
}
/** D-001..D-008 gate, called INSIDE the `workers.lock` critical section.
 * Returns `null` to proceed, or a zero-side-effect refusal. The in-flight set
 * is recomputed in place from the live queue (AC-008; no queue column is
 * added) using the single owner predicate and the single terminal-status set. */
function writeFaceVerdict(input) {
    const taskKey = input.entry.taskKey;
    const parsed = parseWriteFace(input.content, input.options);
    // A card-backed dispatch carries `card_path:`; a hand-written internal /
    // orphan task does not. Only a card-backed undeclared face is held
    // serial-only — a card-less dispatch has no author surface to fix, so
    // refusing it would manufacture a permanent stall (dispatch.py
    // `_write_face_verdict` card-less exemption).
    const cardBacked = (readTaskHeaderScalar(input.content, "card_path") ?? "") !== "";
    const ownerKey = workerOwnerKey({ taskPath: input.entry.taskPath });
    // `workerOwnerKey` is "" when the task path is not under
    // `.agenticdoc/<key>/workers/` (the contract an unanchored path violates).
    // An unknown owner cannot establish a same-owner set, and grouping every
    // unknown under "" would invent overlap that is not provable — the same
    // direction as D-003 (no information is not evidence of a conflict).
    const inFlight = ownerKey === ""
        ? []
        : input.store
            .readQueue()
            .rows.filter((row) => row.taskKey !== taskKey &&
            workerOwnerKey(row) === ownerKey &&
            !TERMINAL_WORKER_STATUSES.has(row.status));
    if (parsed.kind === "rejected") {
        // `reason` mirrors the conductor's `DispatchResult.reason`
        // (`dispatch.py:1169`: `f"{code}: {detail}"`), so the PM audit line
        // derived from it (`writeFaceRefusalDetail` ->
        // `.agenticdoc/_autopilot/auto-decisions.jsonl`) carries the same
        // refusal detail as the conductor's `timeline.jsonl` event. `detail`
        // keeps the conductor's timeline shape (`_write_face_audit`:
        // `"<task_key>: <code> <detail>"`). Both degrade to the bare `code`
        // when the operator supplies no detail — never `"code: undefined"`.
        const tail = parsed.detail === undefined ? "" : ` ${parsed.detail}`;
        return {
            ok: false,
            code: parsed.code,
            reason: parsed.detail === undefined ? parsed.code : `${parsed.code}: ${parsed.detail}`,
            detail: `${taskKey}: ${parsed.code}${tail}`,
        };
    }
    if (parsed.kind === "undeclared") {
        // D-003: an undeclared card-backed face is serial-only. With no same-owner
        // worker in flight there is nothing to serialize against, so the dispatch
        // proceeds (byte-identical to the pre-gate flow).
        if (inFlight.length === 0 || !cardBacked)
            return null;
        return {
            ok: false,
            code: "write-face-undeclared",
            serialOnly: true,
            inFlight: inFlight.length,
            reason: `write-face-undeclared: serial-only (${inFlight.length} same-owner worker(s) in flight)`,
            detail: `${taskKey}: write_face undeclared; ${inFlight.length} same-owner worker(s) in flight`,
        };
    }
    for (const row of inFlight) {
        const otherFace = parseInflightWriteFace(row.taskPath, input.options);
        if (otherFace === null)
            continue; // D-003: cannot prove an overlap
        const result = writeFacesOverlap(parsed.face, otherFace);
        if (result === null)
            continue;
        if ("unsupported" in result) {
            // D-006 conservative fallback: an undecidable pair IS an overlap.
            return {
                ok: false,
                code: "write-face-overlap",
                overlapWith: row.taskKey,
                reason: `write-face-overlap: overlap-with:${row.taskKey} unsupported=${result.unsupported}`,
                detail: `${taskKey}: undecidable overlap with ${row.taskKey} (${result.unsupported}) treated as overlap`,
            };
        }
        return {
            ok: false,
            code: "write-face-overlap",
            overlapWith: row.taskKey,
            sample: result.sample,
            reason: `write-face-overlap: overlap-with:${row.taskKey} sample=${result.sample}`,
            detail: `${taskKey}: overlap with ${row.taskKey} at ${result.sample} (${result.rule} vs ${result.other})`,
        };
    }
    return null;
}
//# sourceMappingURL=task-dispatcher.js.map