import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import * as fs from "node:fs";
import * as path from "node:path";
import { Type } from "typebox";
import { autoStartMonitor, registerAutopilotCommands } from "../autopilot/console.js";
import { stopMonitor } from "../autopilot/monitor.js";
import { gatesDir, parseGateFile, readConfig, readGateReminders } from "../autopilot/status-model.js";
import { registerRagTools } from "../rag/tools.js";
import { AckStore } from "../shared/ack-store.js";
import { inspectPlanGate } from "../shared/agentic-scripts.js";
import { claimedPmKey, preparationProblems, validateDecisionMaterial } from "../shared/decide-policy.js";
import { DECIDE_REGISTRY } from "../shared/decide-registry.generated.js";
import { ENVELOPE_SECTION_LABELS, ENVELOPE_SECTIONS, inspectEnvelope, isKnownDispatchType, typeExtrasMissing, } from "../shared/dispatch-card.js";
import { registerMainWindowModel } from "../shared/dispatch-models.js";
import { acquireLock } from "../shared/file-lock.js";
import { formatHeartbeatAge, readTaskProgress } from "../shared/heartbeat.js";
import { conductorClaimState, IndexStore, keyHasOwnerTraces, keyStateDocPaths, ownerEvidenceCurrent, } from "../shared/index-store.js";
import { appendKeyGoal, formatKeyGoalReanchor } from "../shared/key-goal.js";
import { LocalSelectionStore } from "../shared/local-selection-store.js";
import { findMwPy, getMwStatus, initMw, PYTHON_EXE, serveStaleness, startMw, waitForMwStart, } from "../shared/mw-runner.js";
import { readLastProductSectionBody } from "../shared/output-sections.js";
import { agenticdocRoot as resolveAgenticdocRoot, SCRATCH_WORKERS_KEY } from "../shared/paths.js";
import { dispatchDocGaps, readPhaseDocs } from "../shared/phase-docs.js";
import { syncPmStateClaimId } from "../shared/pm-state-claim.js";
import { registerPmStateGuard } from "../shared/pm-state-guard.js";
import { readRollingBudget } from "../shared/rolling-budget.js";
import { registerRunDetachedTool } from "../shared/run-detached.js";
import { evaluateRunIdentity, parseSupersedes, RUN_FILE_NAME, readRunState, } from "../shared/run-store.js";
import { GOAL_PRUNING_PROTOCOL, SPEC_GOAL_GUIDANCE } from "../shared/spec-goal-prompt.js";
import { readTaskHeaderScalar, readTaskType } from "../shared/task-frontmatter.js";
import { WorkerStore, workerOwnerKey } from "../shared/worker-store.js";
import { registerPmWriteJournal } from "../shared/write-journal.js";
import { decisionFollowupParentCurrent, hasDuplicateJsonMembers, localFollowupSidecarPath, markDecisionFollowupExecuted, parseLocalIntentValue, parsePriorLocalAssociation, priorLocalAssociationEvidence, resumeDecisionFollowup, sharedFollowupLockPath, verifyLocalFollowupEvidence, } from "./decision-followup.js";
import { captureDecisionTaskState } from "./decision-task-state.js";
import { ASK_DECISION_PARAMETERS, readRealDecideConfigFacts, runAskDecision, } from "./decision-tool.js";
import { PM_GATE_ROUTING_RULE } from "./gate-route.js";
import { isGoalEstablished, readGoal } from "./goal-reader.js";
import { runOfflineSignoff } from "./offline-signoff.js";
import { formatRollingPlanSection, ROLLING_PLAN_PROTOCOL_MARKER, registerRollingGuard } from "./rolling-guard.js";
import { parseHead, } from "./runtime-host-adapter.js";
import { StateManager } from "./state-manager.js";
import { dispatchTask } from "./task-dispatcher.js";
import { canonicalStateJson } from "./triage-client.js";
import { buildUeBuildPromptSection, createUeBuildNotifyState, formatUeBuildAlerts, takeNewUeBuildReceipts, UE_BUILD_PROMPT_MARKER, } from "./ue-build-notify.js";
import { applyWatchWidget, claimState, claimSyncWarningText, deliverPmAlert, deliverWorkerResult, displaySummary, extractCardSections, makeScopedDocGateNotifier, ownerKeyOf, readOutputBody, readSpawnFailure, registerAdvancePhaseTool, registerMwCommands, registerMwTools, registerPmKeyCommands, registerPmSaveCommand, registerSwitchKeyTool, registerWatchCommand, registerWorkerCommands, registerWorkerTools, renderWatchLines, setWatchWidget, takeOverKey, WATCH_ENTRY_TYPE, windowClaimId, } from "./ui-bridge.js";
import { takeDeadlineReview } from "./worker-deadline-tool.js";
/**
 * Terminal-readback watermark semantics (AC-011 / AC-012 / AC-013):
 *
 * - `notified` (process-local Set, one per window session) is the DELIVERY
 *   watermark: the open-time baseline ∪ rows consumed silently while no key is
 *   watched (C3) ∪ rows actually delivered after the owner gate (C1). A row in
 *   it is never delivered again by this window. A row whose owner key differs
 *   from the watched key is deliberately NOT recorded, so taking over that key
 *   later still delivers it exactly once.
 * - `readbackDelivered` (process-local Set) is the subset of `notified` that was
 *   actually delivered. It feeds ONLY the AC-012/AC-013 unread counter — it
 *   never suppresses a delivery (the `notified` check does that).
 * - `AckStore` (`_workers.acked`, project-level, persisted) is the PM's HANDLING
 *   watermark, NOT a delivery ledger: `done` rows need no ack, an unacked row is
 *   not therefore undelivered, `ack()` rewrites `ackedAt` on re-ack, and it is
 *   read only for the widget/unread split. No branch ever replays a readback
 *   because of ack state.
 */
const POLL_INTERVAL_MS = 4000; // < 5s per AC-001
function isTerminal(status) {
    return status === "done" || status === "failed" || status === "needs-clarification" || status === "lost";
}
/** AC-012/AC-013 unread count: terminal queue rows whose readback this window
 * never delivered and which the PM never acked. Pure; the caller supplies the
 * already-read `acked` set so one tick reads `_workers.acked` at most once. */
function countUnreadTerminal(entries, acked, readbackDelivered) {
    let n = 0;
    for (const e of entries) {
        if (!isTerminal(e.status))
            continue;
        if (acked.has(e.taskKey) || readbackDelivered.has(e.taskKey))
            continue;
        n += 1;
    }
    return n;
}
/** The phase-doc write/edit target, when the tool path resolves to
 * {agenticdocRoot}/{key}/spec.md | design.md | plan.md — the PM phase docs that
 * mean "this window is now executing this key". Any other path (or file) is
 * not a claim signal. */
function docWriteTarget(toolName, args, projectDir, agenticdocRoot) {
    if (toolName !== "write" && toolName !== "edit")
        return undefined;
    const filePath = args?.path;
    if (typeof filePath !== "string" || filePath === "")
        return undefined;
    const rel = path.relative(path.resolve(agenticdocRoot), path.resolve(projectDir, filePath));
    if (rel.startsWith("..") || path.isAbsolute(rel))
        return undefined; // outside .agenticdoc
    const parts = rel.split(path.sep);
    const doc = parts.length === 2 ? parts[1] : undefined;
    if (doc !== "spec.md" && doc !== "design.md" && doc !== "plan.md")
        return undefined;
    const key = parts[0] ?? "";
    if (!key || key.startsWith("_") || key.startsWith("."))
        return undefined;
    return { key, doc };
}
/** The key a phase-doc write/edit belongs to (see docWriteTarget). */
export function keyFromDocWrite(toolName, args, projectDir, agenticdocRoot) {
    return docWriteTarget(toolName, args, projectDir, agenticdocRoot)?.key;
}
/** Which phase doc was written/edited (see docWriteTarget). */
export function docFromWrite(toolName, args, projectDir, agenticdocRoot) {
    return docWriteTarget(toolName, args, projectDir, agenticdocRoot)?.doc;
}
/** The evidence-note write target, when the tool path resolves to
 * {agenticdocRoot}/{key}/evidence/research/spec-*.md | design-*.md. Not a
 * claim signal (only phase docs are) — but the moment evidence lands is the
 * moment an already-written phase doc's claims can be re-reviewed against
 * it. */
export function evidencePhaseFromWrite(toolName, args, projectDir, agenticdocRoot) {
    if (toolName !== "write" && toolName !== "edit")
        return undefined;
    const filePath = args?.path;
    if (typeof filePath !== "string" || filePath === "")
        return undefined;
    const rel = path.relative(path.resolve(agenticdocRoot), path.resolve(projectDir, filePath));
    if (rel.startsWith("..") || path.isAbsolute(rel))
        return undefined; // outside .agenticdoc
    const parts = rel.split(path.sep);
    if (parts.length !== 4 || parts[1] !== "evidence" || parts[2] !== "research")
        return undefined;
    const note = parts[3] ?? "";
    if (!note.endsWith(".md"))
        return undefined;
    const phase = note.startsWith("spec-")
        ? "spec"
        : note.startsWith("design-")
            ? "design"
            : undefined;
    if (!phase)
        return undefined;
    const key = parts[0] ?? "";
    if (!key || key.startsWith("_") || key.startsWith("."))
        return undefined;
    return { key, phase };
}
/** UI notice when a phase doc and its research evidence coexist — the
 * "re-review when evidence is generated" protocol, as a *notice*, not an
 * injected instruction (mw-evidence-nudge-notify): the old sendUserMessage
 * form made the model treat the automatic nudge as the user ordering an
 * immediate review pass, so the window agent started rewriting the doc with
 * no consent and no chance to veto, hijacking the turn. The framework's role
 * is to flag the moment; the user decides when (and whether) to run the
 * review. Fires once per (key, phase) per session, only when both the phase
 * doc (>= 500 bytes) and >= 1 evidence note exist: the review needs both
 * sides of the comparison. */
export function evidenceReviewNotice(ctx, key, phase, agenticdocRoot, notified) {
    const dedup = `${key}:${phase}`;
    if (notified.has(dedup))
        return;
    const docs = readPhaseDocs(agenticdocRoot, key);
    const docOk = phase === "spec" ? docs.spec : docs.design;
    const evidence = phase === "spec" ? docs.specEvidence : docs.designEvidence;
    if (!docOk || evidence < 1)
        return;
    notified.add(dedup);
    const doc = phase === "spec" ? "spec.md" : "design.md";
    ctx.ui.notify(`[mw] ${key}: ${phase} 阶段证据已就位（${evidence} 份 research note）——建议对照 evidence/research/ 复查 ${doc}（断言-证据对照 / 数字口径 / 内部一致性 / 可证伪性）。何时执行复查由你决定。`, "info");
}
/** Nudge the user toward the /goal brainstorm when the project goal is not
 * yet established. Headless sessions (print/-p) skip the nudge entirely:
 * sendUserMessage starts a generation immediately, and the queued -p prompt
 * would collide with it ("Agent is already processing") before ever reaching
 * the model — `pi -p` in any project without an established goal.md would
 * hard-fail at startup. */
export function nudgeGoalUnestablished(pi, agenticdocRoot, hasUI) {
    const goal = readGoal(agenticdocRoot);
    if (hasUI && !isGoalEstablished(goal)) {
        pi.sendUserMessage("[agent-team-loop] 项目总目标（.agenticdoc/goal.md）尚未确立。\n" +
            "建议先运行 /goal，与我对话共创项目总目标——它是后续每个 spec 对齐的锚点。\n" +
            "（也可直接编辑 .agenticdoc/goal.md 填好三段内容并把 status 改为 active。）");
    }
}
/** Auto-takeover on phase-doc write: writing/editing {key}/spec.md, design.md,
 * or plan.md is this window saying "I am now executing key X" — claim it and
 * watch it, exactly like /pm-key switch. A live foreign claim blocks the claim
 * (watch-only) but never the watch itself. Writing plan.md still warns about
 * a missing or undersized design. */
export async function autoTakeOverFromDoc(pi, indexStore, watch, refreshWatch, key, doc, agenticdocRoot, ctx) {
    if (doc === "plan.md" && !readPhaseDocs(agenticdocRoot, key).design) {
        ctx.ui.notify(`[mw] ${key}: design.md missing or under 500 bytes — required before plan (run the system-design workflow).`, "warning");
    }
    const row = indexStore.findByKey(key);
    const wasWatching = watch.key === key;
    const wasClaimed = row?.claimId === windowClaimId();
    if (wasWatching && wasClaimed)
        return; // already ours — nothing to do
    const result = await takeOverKey(indexStore, key, false, agenticdocRoot);
    watch.key = key;
    pi.appendEntry(WATCH_ENTRY_TYPE, { key, claimed: result.ok });
    refreshWatch(ctx);
    if (result.ok) {
        ctx.ui.notify(`[mw] claimed key '${key}' (doc write detected) — watching it${result.created ? " (new key registered)" : ""}.`, "info");
        if (result.audit.length > 0)
            ctx.ui.notify(result.audit.join("\n"), "warning");
    }
    else {
        ctx.ui.notify(`[mw] key '${key}' is claimed by another live window (${result.blockedBy}) — watching only.`, "warning");
    }
}
/** Restore this window's watched key from the session file (survives restart
 * and resume) and re-render the bottom widget. A watch that came with a key
 * takeover re-claims the key with this process's identity — quietly, unless
 * another live window took it over in the meantime. */
export async function restoreWatch(pi, watch, indexStore, workerStore, ackStore, agenticdocRoot, ctx) {
    let data;
    try {
        const entries = ctx.sessionManager.getEntries();
        for (let i = entries.length - 1; i >= 0; i--) {
            const e = entries[i];
            if (e.type === "custom" && e.customType === WATCH_ENTRY_TYPE) {
                data = e.data;
                break;
            }
        }
    }
    catch {
        return; // session entries unavailable — nothing to restore
    }
    if (!data?.key)
        return;
    const key = data.key;
    watch.key = key;
    // T-16c: the restart restore path may take a key back from THIS host's
    // conductor (a `held-conductor` synthetic claim is yieldable — T-16b). That
    // handover is correct (human priority) but must not be silent: the goal is
    // that "who took the key from the conductor, and when" stays explainable.
    // Recorded on existing surfaces only — no new event name, no new entry type:
    //   * the `_index.parallel` Claim cell (and the pm-state.md mirror) flips to
    //     this window — the state surface;
    //   * `tookOverFromConductor` rides the EXISTING `agent-team-loop:watch`
    //     session entry shape, giving the durable machine-readable act record;
    //   * a transcript notice via the existing `displaySummary` channel states
    //     the holder change out loud (passive — it never spends an agent turn).
    // The timeline is deliberately NOT written here: it has a single writer (the
    // conductor, `timeline.py` D-109) and a second seq counter would corrupt it.
    // Set only in the `held-conductor` branch, so a second restart (row now this
    // window's, or stale) leaves exactly the same record count — idempotent by
    // construction.
    let tookOverFromConductor;
    if (data.claimed) {
        const row = indexStore.findByKey(key);
        if (row) {
            const self = windowClaimId();
            const previousClaim = row.claimId.trim();
            const holder = claimState(previousClaim, self);
            if (holder === "held-live") {
                // Another window took over while this one was closed — keep the
                // watch (display-only) and say so; do not touch the shared row.
                // Unchanged by T-16c (requirement 3): a truly live foreign claim
                // is still never taken silently.
                ctx.ui.notify(`[mw] key '${key}' is claimed by another window (${row.claimId}) — watching only.`, "warning");
            }
            else {
                // Our previous process is gone; re-bind ownership through the
                // atomic claim — a window that raced us to this key wins and we
                // degrade to watch-only (review M2). Quiet re-claim: no demote of
                // other active rows, no status flip; only claimId/updated move.
                const outcome = await indexStore.claim(key, self, (id) => claimState(id, self) === "held-live", {
                    demoteOthers: false,
                    activate: false,
                });
                if (!outcome.ok) {
                    ctx.ui.notify(`[mw] key '${key}' is claimed by another window (${outcome.blockedBy}) — watching only.`, "warning");
                }
                else {
                    // This path flips the index row's Claim column too, so the
                    // pm-state.md mirror must be synced as well (D-108). A failed
                    // mirror never reverts the claim — the index row is
                    // authoritative — but the divergence must be visible.
                    const sync = syncPmStateClaimId(agenticdocRoot, key, self);
                    const syncWarning = claimSyncWarningText(key, sync);
                    if (syncWarning !== "")
                        ctx.ui.notify(syncWarning, "warning");
                    if (holder === "held-conductor") {
                        tookOverFromConductor = previousClaim;
                        displaySummary(pi, `[mw] 窗口重启恢复：key '${key}' 原由本机 autopilot conductor 接管（合成 claim ${previousClaim}），` +
                            `已改由本窗口接管（${self}）。人工优先，conductor 下次 tick 让位且不再抢回；` +
                            "记录面：_index.parallel 的 Claim 单元 + 本 session 的 agent-team-loop:watch entry（tookOverFromConductor）。");
                    }
                }
            }
        }
    }
    setWatchWidget(ctx, renderWatchLines(indexStore, workerStore, ackStore, agenticdocRoot, key, watch.dispatchedTaskKeys));
    // Re-stamp the entry so it lands in the (possibly new) session file.
    // T-16c: `tookOverFromConductor` (the pre-takeover synthetic claim id) is
    // added ONLY on the handover restore, so the act record is exactly one entry
    // regardless of how often the window restarts afterwards.
    pi.appendEntry(WATCH_ENTRY_TYPE, {
        key,
        claimed: data.claimed ?? false,
        ...(tookOverFromConductor === undefined ? {} : { tookOverFromConductor }),
    });
    // Saved working context (pm-save): point the user at it — a notice, never
    // an injected instruction (same principle as evidenceReviewNotice: the
    // framework flags, the user decides whether the agent reads it).
    const pmStatePath = path.join(agenticdocRoot, key, "pm-state.md");
    if (fs.existsSync(pmStatePath)) {
        const updated = fs.statSync(pmStatePath).mtime.toISOString();
        ctx.ui.notify(`[mw] key '${key}' 有已保存的 pm-state.md（更新于 ${updated}）。如需接续上次的工作上下文，让 agent 读取 ${key}/pm-state.md 的 Notes 区。`, "info");
    }
}
function pickWorkerRoute(taskContent) {
    // Global default is pi/timi: review/research are routing HINTS for the
    // agent, not claude redirects (design D-005) — a claude worker requires an
    // explicit `cli` param on dispatch_worker / /worker, where missing
    // credentials fail per-task instead of silently degrading the route.
    // The reading comes from the single-source header parser (AC-005/F-6): the
    // old `/^type:\s*codex/im` full-text regex let one body line flip the
    // dispatch CLI, outside the shared `type:` matrix.
    if (readTaskType(taskContent).type === "codex")
        return { cli: "codex", provider: "" };
    return { cli: "pi", provider: "timi" };
}
// Optional `model:` line in task.md → passed through to the launcher as --model/-m.
function readModel(taskContent) {
    const m = taskContent.match(/^model:\s*(.+)$/im);
    return m ? m[1].trim() : "";
}
// Conductor-origin marker line (D-104): `origin: conductor`. Conductor task.md
// files are rendered by autopilot/dispatch.py render_task_md; the value is the
// literal token "conductor" (line-exact, CRLF-tolerant).
const ORIGIN_LINE_RE = /^origin:[ \t]*(\S+)[ \t\r]*$/m;
/** Dispatch origin of a task.md, when it carries an `origin:` line. */
function readTaskOrigin(taskContent) {
    return ORIGIN_LINE_RE.exec(taskContent)?.[1];
}
/** Is this a conductor-owned task (D-104)? Such tasks are queued by the
 * conductor alone — the TS scan must never upsert them, closing both the
 * scan/upsert race and the re-insert-as-pending path that a launcher restart
 * (or an archived row) would otherwise open. Manual/legacy tasks carry no
 * marker and behave exactly as before (AC-012 zero regression). Unreadable
 * task.md returns false so the dispatch loop hits the same read error it
 * always did. */
function isConductorTask(taskMdPath) {
    try {
        return readTaskOrigin(fs.readFileSync(taskMdPath, "utf8")) === "conductor";
    }
    catch {
        return false;
    }
}
/** Alarm kinds that are NOT refusals — the scan made a scope/ownership
 * observation. Their text must stay neutral (`[mw] dispatch 提示：…`); only
 * real refusal kinds may say `[mw] dispatch 已拒绝：…` (AC-011/T-19). */
export const NOTICE_DISPATCH_ALARM_KINDS = new Set([
    "out-of-scope",
    "orphaned-keys",
    "orphan-repair-skipped",
    // AC-006: a run of model-error terminals refuses nothing — it is an
    // observation about the model layer, so its text must read as `提示`.
    "model-error",
    // T-03: DP-1 triage rows refuse nothing — the advice is advisory and the
    // unavailable notice is informational, so both read as `提示`.
    "triage-suggestion",
    "triage-unavailable",
]);
/** Is this alarm a notice (neutral wording) rather than a refusal? */
export function isNoticeDispatchAlarm(kind) {
    return NOTICE_DISPATCH_ALARM_KINDS.has(kind);
}
/** Autopilot ledger path (shared with the Python conductor). */
const AUTO_DECISIONS_FILE = "auto-decisions.jsonl";
/** One-line human text for a refused dispatch scan (AC-020/AC-021). Notice
 * kinds carry neutral wording; the verdict prefix is added by
 * {@link formatDispatchAlarm} (AC-011/T-19). */
export function describeDispatchAlarm(alarm) {
    switch (alarm.kind) {
        case "queue-rows-unparsable":
            return `${alarm.count} unreadable row(s) in _workers.parallel — dispatch refused (fix the row; nothing was queued)${alarm.detail ? `: ${alarm.detail}` : ""}`;
        case "queue-unreadable":
            return `the queue looks empty while the work has already run (key ${alarm.detail ?? "?"}) — dispatch refused instead of re-running ${alarm.count} task(s)`;
        case "dispatch-quota":
            return `scan quota reached after ${alarm.count} task(s) — the rest of this scan was refused`;
        case "out-of-scope":
            return `${alarm.count} key(s) with undispatched work but no owner record, outside this window's write scope (${alarm.detail ?? "?"}) — scanned read-only, nothing written. Action required: register the key first (switch_key <key> or dispatch_worker(key=<key>)), then dispatch; its work sits in {key}/workers/<task-key>/task.md`;
        case "orphaned-keys":
            return `${alarm.count} orphaned key(s) with undispatched work, no live claim and no live run (${alarm.detail ?? "?"}) — claim-free repair dispatch applied (the conductor stays eligible); no _index.parallel claim was written`;
        case "orphan-repair-skipped":
            return `${alarm.count} key(s) with work but stale owner evidence — claim-free repair skipped, nothing written (${alarm.detail ?? "?"})`;
        case "run-ledger-conflict":
            return `${alarm.count} task(s) already have a terminal run.json while the queue has no row for them — not re-queued${alarm.detail ? `: ${alarm.detail}` : ""}`;
        case "no-product":
            return `${alarm.count} read-only run(s) settled without a product — needs-clarification, awaiting human judgement${alarm.detail ? `: ${alarm.detail}` : ""}`;
        case "write-scope-risk":
            return `${alarm.count} write-scope residual-risk row(s) (blocked=false, risk=deny-basename)${alarm.detail ? ` on ${alarm.detail}` : ""} — the guard allowed them by contract; review the audited target`;
        case "write-face-refusal":
            return `write_face gate refused ${alarm.count} task(s)${alarm.detail ? `: ${alarm.detail}` : ""} — not queued`;
        case "model-error":
            return `${alarm.count} consecutive worker run(s) ended with model-unavailable evidence${alarm.detail ? ` (latest: ${alarm.detail})` : ""} — the same key keeps settling against a failing model; check the provider route/credential or the fallback model list before the next dispatch`;
        case "triage-suggestion":
            return `${alarm.count} pre-dispatch triage suggestion(s), advisory only — the dispatch type/role/model were NOT changed${alarm.detail ? `: ${alarm.detail}` : ""}`;
        case "triage-unavailable":
            return `pre-dispatch triage produced no suggestion — dispatch proceeds unchanged${alarm.detail ? ` (${alarm.detail})` : ""}`;
    }
}
/** The full PM alert line for one alarm (AC-011/T-19): only real refusal kinds
 * carry the `已拒绝` verdict — a notice (`out-of-scope` / `orphaned-keys`) says
 * `提示` and never reads as a refusal. */
export function formatDispatchAlarm(alarm) {
    const verdict = isNoticeDispatchAlarm(alarm.kind) ? "提示" : "已拒绝";
    return `[mw] dispatch ${verdict}：${describeDispatchAlarm(alarm)}`;
}
/** Append one machine-readable alarm row to the autopilot ledger
 * (`.agenticdoc/_autopilot/auto-decisions.jsonl`, AC-020/AC-021). The shape
 * mirrors the Python single writer (`conductor._append_auto_decision_row`):
 * one JSON object per line, 1-based `seq`. Decision consumers filter on
 * `phase == "decide"`, so `phase: "dispatch-alarm"` is invisible to them while
 * staying visible to humans, `mw doctor` and later consumers. Best-effort by
 * design: losing the alarm must never break dispatch. */
export function recordDispatchAlarm(agenticdocRoot, alarm) {
    try {
        const ledger = path.join(agenticdocRoot, "_autopilot", AUTO_DECISIONS_FILE);
        let seq = 1;
        try {
            seq =
                fs
                    .readFileSync(ledger, "utf8")
                    .split("\n")
                    .filter((l) => l.trim() !== "").length + 1;
        }
        catch {
            seq = 1;
        }
        const row = { seq, phase: "dispatch-alarm", kind: alarm.kind, count: alarm.count, detail: alarm.detail ?? "" };
        fs.mkdirSync(path.dirname(ledger), { recursive: true });
        fs.appendFileSync(ledger, `${JSON.stringify(row)}\n`, "utf8");
    }
    catch (err) {
        console.error(`[mw] dispatch alarm not recorded: ${err instanceof Error ? err.message : String(err)}`);
    }
}
/** Count the write-guard residual-risk audit rows in one worker trace
 * (AC-007/T-03): `[WRITE_SCOPE]` lines carrying BOTH `blocked=false` and
 * `risk=deny-basename`. The filter is deliberately the two-field pair and never
 * `rule=allow-unknown` alone (design-write-guard-landing §5.5): the unknown tier
 * is the contract, the deny-list basename is the residual risk. Best-effort — a
 * missing/unreadable trace is zero, never an error. */
export function countWriteScopeResidualRisks(taskDir) {
    let raw;
    try {
        raw = fs.readFileSync(path.join(taskDir, "trace.log"), "utf8");
    }
    catch {
        return 0;
    }
    let count = 0;
    for (const line of raw.split("\n")) {
        if (!line.startsWith("[WRITE_SCOPE] "))
            continue;
        if (!line.includes("blocked=false"))
            continue;
        if (!line.includes("risk=deny-basename"))
            continue;
        count += 1;
    }
    return count;
}
/** PM-side exit for the write-guard residual risk (AC-007/DD-08): the worker
 * was allowed through by contract, so the ledger row is the remaining defence.
 * Reuses the single dispatch-alarm channel and its unchanged row shape; returns
 * the number of residual-risk rows found (0 ⇒ nothing written). */
export function recordWriteScopeResidualRisks(agenticdocRoot, taskKey, taskDir) {
    const count = countWriteScopeResidualRisks(taskDir);
    if (count === 0)
        return 0;
    recordDispatchAlarm(agenticdocRoot, { kind: "write-scope-risk", count, detail: taskKey });
    return count;
}
/** Exit-Reason prefix every model-exhausted worker writes (design §4; the
 * worker-side T-01 half of this key). */
export const MODEL_UNAVAILABLE_PREFIX = "model unavailable:";
/** Consecutive model-error terminals before the PM records one `model-error`
 * alarm (AC-006; K=2 per design §3.4/D7). */
export const MODEL_ERROR_STREAK_K = 2;
/** `run.json.model_exhausted === true` (design §4: the worker sets it on the
 * model-exhausted terminal, exit 3). Read raw rather than through the shared
 * `RunState` type because that field is added by the worker protocol (T-01) and
 * `shared/run-store.ts` is not this file's write face; a missing, unreadable or
 * malformed record is simply `false` (never throws — the poll loop calls this
 * on every terminal row). */
export function runModelExhausted(taskDir) {
    let raw;
    try {
        raw = fs.readFileSync(path.join(taskDir, RUN_FILE_NAME), "utf8");
    }
    catch {
        return false;
    }
    try {
        const parsed = JSON.parse(raw);
        if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed))
            return false;
        return parsed.model_exhausted === true;
    }
    catch {
        return false;
    }
}
/** Does this terminal run carry model-unavailable evidence (AC-006/design
 * §3.4)? Two independent sources, OR'd: the worker's own
 * `run.json.model_exhausted` flag and the `## Exit Reason` body starting with
 * `model unavailable:`. Reading failures degrade to `false`, never throw. */
export function isModelErrorTerminal(taskDir) {
    if (runModelExhausted(taskDir))
        return true;
    const reason = readLastProductSectionBody(taskDir, ["Exit Reason"]);
    return (reason ?? "").trimStart().startsWith(MODEL_UNAVAILABLE_PREFIX);
}
/** Bump (model-error) or clear (every other terminal) one key's consecutive
 * model-error streak. The pure half of AC-006, exported so tests can drive the
 * sequence without standing up the poll loop. */
export function bumpModelErrorStreak(streaks, key, modelError) {
    if (!modelError) {
        streaks.delete(key);
        return 0;
    }
    const next = (streaks.get(key) ?? 0) + 1;
    streaks.set(key, next);
    return next;
}
/** PM-side model-error perception for one terminal worker row (AC-006, design
 * §3.4/D7). Called once per terminal transition on the poll loop's ownership
 * branch: bumps the owning key's streak, clears it on any non-model-error
 * terminal, and records ONE `model-error` alarm row through the single
 * dispatch-alarm channel once the streak reaches {@link MODEL_ERROR_STREAK_K}.
 * `detail` is the task key of the terminal that triggered the alarm. PERCEPTION
 * ONLY: the return value is never used to block or alter a re-dispatch. */
export function recordModelErrorTerminal(agenticdocRoot, streakKey, taskKey, taskDir, streaks) {
    const count = bumpModelErrorStreak(streaks, streakKey, isModelErrorTerminal(taskDir));
    if (count < MODEL_ERROR_STREAK_K)
        return count;
    recordDispatchAlarm(agenticdocRoot, { kind: "model-error", count, detail: taskKey });
    return count;
}
/** The 6 terminal-state mapping (design D-013):
 *
 * | terminal | outcome |
 * | --- | --- |
 * | `done` (exit 0) | `ok` |
 * | `failed` | `rework` |
 * | `failed` + exit 3 / `model_exhausted` | `inconclusive` |
 * | `needs-clarification` | NO row (the human is the next settle subject) |
 * | `lost` | `pending` + `note=lost` |
 * | superseded (replacement landed) | `rollback` |
 *
 * `done` is `ok` without re-reading the contract sections: the worker folds the
 * contract verdict into the exit code (`evidence.delivered && gaps.ok ? 0 : 2`),
 * so a second PM-side oracle could only disagree with the run record. */
export function mapTerminalToSettle(input) {
    switch (input.status) {
        case "done":
            if (input.runExit !== undefined && input.runExit !== 0) {
                // Contradictory record (status says delivered, exit says otherwise): do not
                // invent an outcome; leave the decision pending and report the anomaly.
                return { ok: false, reason: "inconsistent-run" };
            }
            return { ok: true, outcome: "ok" };
        case "failed":
            // exit 3 / model_exhausted never says anything about the work: it stays out
            // of the denominator instead of counting as rework.
            return input.modelError || input.runExit === 3
                ? { ok: true, outcome: "inconclusive" }
                : { ok: true, outcome: "rework" };
        case "lost":
            // Process gone, result unknown: the explicit registration row is what closes
            // the correlation loop (without it the archive reads "still running" forever).
            return { ok: true, outcome: "pending", note: "lost" };
        case "needs-clarification":
            return { ok: false, reason: "needs-clarification" };
        default:
            return { ok: false, reason: "not-terminal" };
    }
}
/** `<dp>:<trigger_id>` split on the FIRST `:` (design D-023: trigger ids may
 * contain `:`, dp ids are kebab-case registry ids). Rejects empty halves and
 * any whitespace so a free-text value can never become a decision id. */
export function splitDecisionId(decisionId) {
    const at = decisionId.indexOf(":");
    if (at <= 0 || at === decisionId.length - 1)
        return undefined;
    if (/\s/.test(decisionId))
        return undefined;
    return { dp: decisionId.slice(0, at), triggerId: decisionId.slice(at + 1) };
}
/** Read the settle rows of the decision archive, tolerating foreign/broken
 * lines (a half-written tail row is not this reader's error). Returns `[]` when
 * the archive does not exist yet. */
export function readDecisionSettles(archivePath) {
    let content;
    try {
        content = fs.readFileSync(archivePath, "utf8");
    }
    catch {
        return [];
    }
    const rows = [];
    for (const line of content.split("\n")) {
        if (line.trim() === "")
            continue;
        let parsed;
        try {
            parsed = JSON.parse(line);
        }
        catch {
            continue;
        }
        if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed))
            continue;
        const row = parsed;
        if (row.kind !== "settle")
            continue;
        if (typeof row.decision_id !== "string" || typeof row.outcome !== "string")
            continue;
        rows.push({
            decisionId: row.decision_id,
            outcome: row.outcome,
            runId: typeof row.evidence_ref === "string" && row.evidence_ref !== "" ? row.evidence_ref : null,
        });
    }
    return rows;
}
/** Decide whether one settle row may be appended (pure): idempotency on
 * `(decision_id, outcome, run_id)` (a PM restart replay writes nothing) and the
 * `rollback` ordering rule (a rollback only exists for a decision that already
 * settled `ok` — otherwise it would fabricate a reversal that never happened).
 * Multiple settles per decision ARE legal: the fold takes the LAST one, which is
 * the only way `ok → rollback` can ever be recorded (design D-013). */
export function planDecisionSettle(input) {
    const split = splitDecisionId(input.decisionId);
    if (!split)
        return { ok: false, reason: "no-decision-header" };
    // Both rules are per DECISION: another decision settling `ok` on the same run
    // says nothing about this one (and must not license a rollback for it).
    const prior = input.prior.filter((row) => row.decisionId === input.decisionId);
    if (input.outcome === "rollback" && !prior.some((row) => row.outcome === "ok")) {
        return { ok: false, reason: "rollback-without-ok" };
    }
    if (prior.some((row) => row.outcome === input.outcome && row.runId === input.runId)) {
        return { ok: false, reason: "duplicate-settle" };
    }
    return {
        ok: true,
        row: {
            decisionId: input.decisionId,
            dp: split.dp,
            key: input.ownerKey,
            taskKey: input.taskKey,
            outcome: input.outcome,
            settledBy: "pm-auto",
            evidenceRef: input.runId,
            note: input.note ?? null,
        },
    };
}
/** In-process delegate to the archive's SINGLE writer (`decide_archive.py`):
 * no `mw decide settle` subcommand exists yet, so the interpreter imports the
 * module and `append_settle` receives the row as JSON on stdin (state is never
 * argv — the same rule `mw decide run` follows). Delegating, instead of
 * re-implementing the `prev_sha` chain, the lock and the row validation here,
 * keeps exactly one writer for `decisions.jsonl` (design §2.7 / D2-S0). */
const APPEND_SETTLE_PROGRAM = [
    "import sys, json, pathlib",
    "sys.path.insert(0, sys.argv[1])",
    "import decide_archive",
    "payload = json.loads(sys.stdin.read())",
    "decide_archive.append_settle(",
    "    pathlib.Path(payload['archive_path']),",
    "    decision_id=payload['decision_id'],",
    "    dp=payload['dp'],",
    "    key=payload['key'],",
    "    task_key=payload['task_key'],",
    "    outcome=payload['outcome'],",
    "    settled_by=payload['settled_by'],",
    "    evidence_ref=payload['evidence_ref'],",
    "    note=payload['note'],",
    ")",
].join("\n");
function archiveSettleAppender(archivePath) {
    return (row) => {
        const mwPy = findMwPy();
        if (!mwPy)
            return { ok: false, error: "mw.py not found" };
        const payload = JSON.stringify({
            archive_path: archivePath,
            decision_id: row.decisionId,
            dp: row.dp,
            key: row.key,
            task_key: row.taskKey,
            outcome: row.outcome,
            settled_by: row.settledBy,
            evidence_ref: row.evidenceRef,
            note: row.note,
        });
        const result = spawnSync(PYTHON_EXE, ["-X", "utf8", "-c", APPEND_SETTLE_PROGRAM, path.dirname(mwPy)], {
            input: payload,
            encoding: "utf8",
            timeout: 20_000,
            windowsHide: true,
        });
        if (result.error)
            return { ok: false, error: result.error.message };
        if (result.status !== 0) {
            return { ok: false, error: (result.stderr ?? "").trim() || `exit ${result.status ?? "?"}` };
        }
        return { ok: true };
    };
}
/** Settle the decision one terminal worker row executes (spec §6.2 / D-013).
 *
 * Called once per terminal transition from the poll loop (the `notified` set is
 * the per-task-per-session bound, exactly like `recordWriteScopeResidualRisks` /
 * `recordModelErrorTerminal` next to it). The decision id is reverse-looked up
 * from the task's own `decision:` head line; a task without one stays
 * un-associated (never guessed). A `supersedes:` task that settled `ok` also
 * records the `rollback` of the decision it replaced. Fail-soft: an unwritable
 * archive is reported in the result, never thrown into the poll loop. */
export function recordDecisionSettle(agenticdocRoot, ownerKey, entry, taskDir, hooks = {}) {
    const result = { written: [], skipped: [] };
    let taskContent;
    try {
        taskContent = fs.readFileSync(path.join(taskDir, "task.md"), "utf8");
    }
    catch {
        result.skipped.push({ decisionId: "", reason: "unreadable-task-md" });
        return result;
    }
    const decisionId = (readTaskHeaderScalar(taskContent, "decision") ?? "").trim();
    if (decisionId === "") {
        result.skipped.push({ decisionId: "", reason: "no-decision-header" });
        return result;
    }
    const readRun = hooks.readRun ?? readRunState;
    const run = readRun(taskDir);
    const mapping = mapTerminalToSettle({
        status: entry.status,
        runExit: run?.exit,
        modelError: (hooks.modelError ?? isModelErrorTerminal)(taskDir),
    });
    if (!mapping.ok) {
        result.skipped.push({ decisionId, reason: mapping.reason });
        return result;
    }
    const archivePath = hooks.archivePath ?? path.join(agenticdocRoot, "_autopilot", "decisions.jsonl");
    const append = hooks.append ?? archiveSettleAppender(archivePath);
    const appendOne = (targetDecisionId, targetTaskKey, runId, outcome, note) => {
        const plan = planDecisionSettle({
            decisionId: targetDecisionId,
            ownerKey,
            taskKey: targetTaskKey,
            runId,
            outcome,
            note,
            // Re-read per append: the rollback leg must see the `ok` settle this same
            // call may have just written, and a restarted PM must see the whole file.
            prior: readDecisionSettles(archivePath),
        });
        if (!plan.ok) {
            result.skipped.push({ decisionId: targetDecisionId, reason: plan.reason });
            return;
        }
        const written = append(plan.row);
        if (!written.ok) {
            result.skipped.push({ decisionId: targetDecisionId, reason: "append-failed" });
            return;
        }
        result.written.push(plan.row);
    };
    appendOne(decisionId, entry.taskKey, run?.run_id ?? null, mapping.outcome, mapping.note);
    // Rollback leg (design D-013): `supersedes:` is the only way to replace a
    // finished run. Recorded only when the replacement actually landed (`ok`) — a
    // half-failed re-dispatch must not rewrite a decision that is still in force.
    const superseded = (parseSupersedes(taskContent) ?? "").trim();
    if (superseded === "" || mapping.outcome !== "ok")
        return result;
    const supersededDir = path.join(path.dirname(taskDir), superseded);
    let supersededContent;
    try {
        supersededContent = fs.readFileSync(path.join(supersededDir, "task.md"), "utf8");
    }
    catch {
        result.skipped.push({ decisionId: "", reason: "unreadable-task-md" });
        return result;
    }
    const supersededDecisionId = (readTaskHeaderScalar(supersededContent, "decision") ?? "").trim();
    if (supersededDecisionId === "") {
        result.skipped.push({ decisionId: "", reason: "no-decision-header" });
        return result;
    }
    // The rollback belongs to the REPLACED run: its task key and its run id (the
    // idempotency discriminator), so a re-dispatch can never dedupe against the
    // replacement's settle.
    appendOne(supersededDecisionId, superseded, readRun(supersededDir)?.run_id ?? null, "rollback");
    return result;
}
/** The one-line ledger detail for a PM-side write-face refusal (AC-003/D-008).
 * `DispatchRefusal.reason` is byte-identical to the conductor's
 * `DispatchResult.reason`, so it already carries the stable refusal `code`, the
 * `overlap-with:<task_key>` pair and the conflict `sample` when the gate could
 * prove one. The refused task key prefixes it because the alarm row has no key
 * column of its own. */
export function writeFaceRefusalDetail(taskKey, refusal) {
    return `${taskKey}: ${refusal.reason}`;
}
/** Consume one non-ok `DispatchOutcome` on the PM dispatch path (AC-003/D-008,
 * card T-W-I13): the refusal is a zero-side-effect return value, so the caller
 * must NOT count the task as queued. It is turned into a durable ledger row
 * through the single {@link recordDispatchAlarm} channel (best-effort by
 * design: a lossy audit must never break dispatch) plus a short human-visible
 * PM alert. The two are deliberately separate — the alert is not the audit. */
function reportWriteFaceRefusal(agenticdocRoot, taskKey, refusal, onRefusal) {
    const alarm = {
        kind: "write-face-refusal",
        count: 1,
        detail: writeFaceRefusalDetail(taskKey, refusal),
    };
    recordDispatchAlarm(agenticdocRoot, alarm);
    onRefusal?.(formatDispatchAlarm(alarm));
}
/** Single-scan dispatch quota (AC-021). A scan that wants to queue more rows
 * than this is looking at something it does not understand (IN-3 queued 252 in
 * one scan and the launcher spawned 66 workers at once). */
export const DEFAULT_DISPATCH_MAX_PER_SCAN = 3;
/** `dispatch_max_per_scan` from the project's autopilot config (D-026/AC-021).
 *
 * An explicit `DispatchScanOptions.maxPerScan` wins (tests and refreshers);
 * otherwise the project config decides. Read-only and fail-soft: a missing,
 * unreadable or out-of-range config falls back to
 * {@link DEFAULT_DISPATCH_MAX_PER_SCAN} — a broken file must never be able to
 * disable the quota (the IN-3 direction of the failure is *more* dispatching,
 * never less). */
export function readDispatchMaxPerScan(agenticdocRoot) {
    try {
        const result = readConfig(path.dirname(agenticdocRoot));
        if (!result.ok)
            return DEFAULT_DISPATCH_MAX_PER_SCAN;
        const value = result.config.dispatch_max_per_scan;
        return Number.isInteger(value) && value >= 1 ? value : DEFAULT_DISPATCH_MAX_PER_SCAN;
    }
    catch {
        return DEFAULT_DISPATCH_MAX_PER_SCAN;
    }
}
/** Product evidence for {@link dispatchNewTasks}'s empty-queue guard (AC-020):
 * files the worker itself writes into its own directory. A task dir holding
 * only `task.md` has never run — that is a fresh project, not a lost queue. */
function hasProductEvidence(taskDir) {
    for (const name of ["output.md", "report.md", "run.json", "trace.log"]) {
        if (fs.existsSync(path.join(taskDir, name)))
            return true;
    }
    return false;
}
/** T-24 req. 1b: the terminal product of a task run. A task dir that already
 * holds `output.md` is HISTORY, never "undispatched work" — C-30's repair queued
 * `ga-spec-review-1` / `mw-dr-glm53` / `mw-dr-keyed-probe` precisely because
 * their months-old dirs had this file (the queue then reaped them `done` in 4s).
 * Deliberately narrower than {@link hasProductEvidence}: only the worker's final
 * product counts here, not `trace.log`/`run.json` (a fresh run may have a trace
 * without an output yet). */
function hasTerminalProduct(taskDir) {
    return fs.existsSync(path.join(taskDir, "output.md"));
}
/** Does the key's own current state (`pm-state.md` / `plan.md`) name this
 * task-key (T-24 req. 1c)? Boundary-anchored so `task-1` never matches
 * `task-12`. Read-only and best-effort: a missing/unreadable doc is no match. */
function stateDocReferencesTask(agenticdocRoot, key, taskKey) {
    const boundary = "[^A-Za-z0-9._-]";
    const escaped = taskKey.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const re = new RegExp(`(^|${boundary})${escaped}($|${boundary})`);
    for (const doc of keyStateDocPaths(agenticdocRoot, key)) {
        let text;
        try {
            text = fs.readFileSync(doc, "utf8");
        }
        catch {
            continue;
        }
        if (re.test(text))
            return true;
    }
    return false;
}
/** T-24 scope narrowing for one out-of-scope key (C-30). Two gates:
 *
 *   1. work (req. 1): drop every candidate whose dir already has `output.md`;
 *      when the key publishes state documents AND its owner evidence is stale,
 *      also drop candidates its own `pm-state.md` / `plan.md` does not name (1c);
 *   2. owner evidence (req. 2): an `idle` / `done` index row with no fresh state
 *      document and no live claim is stale — the key is history, never a repair
 *      target (req. 3).
 *
 * The reference filter (1c) is applied only on the stale-evidence path: for a
 * CURRENT owner the frozen T-19/T-22 contract deliberately repairs a trace-only
 * key whose task is not yet written into its plan (a real in-flight task). See
 * the T-24 report for this deviation from the card's unconditional 1c. */
function judgeOrphanScope(agenticdocRoot, key, candidates, row) {
    const live = candidates.filter(({ taskMdPath }) => !hasTerminalProduct(path.dirname(taskMdPath)));
    const evidence = ownerEvidenceCurrent(agenticdocRoot, key, row);
    if (evidence.current)
        return { repairable: live };
    return {
        repairable: live.filter(({ taskKey }) => stateDocReferencesTask(agenticdocRoot, key, taskKey)),
        blockReason: evidence.reason ?? "owner 证据已过期",
    };
}
// ── Claim-free orphan repair (AC-011/T-19) ─────────────────────────────────
/** Marker/skeleton of the service-layer envelope fallback, byte-mirrored from
 * `packages/multi-workers/launcher.py` (T-14, `envelope_fallback_inject`): the
 * same marker keeps the injection idempotent, and the same `[ENVELOPE_FALLBACK]`
 * audit token makes the fallback greppable on both sides. */
export const ENVELOPE_FALLBACK_MARKER = "<!-- mw-envelope-fallback -->";
export const ENVELOPE_FALLBACK_AUDIT = "[ENVELOPE_FALLBACK]";
const ENVELOPE_FALLBACK_SECTION_BODY = `${ENVELOPE_FALLBACK_AUDIT} 服务层兜底注入：原 producer 未提供本段。` +
    "这是让该行可 spawn 的最小骨架，不是任务内容，也不改变任何写面判据；" +
    "请以任务卡与 PM 指令为准，并在升级 producer 后重新派发。";
const ENVELOPE_FALLBACK_EXTRA_LINES = {
    写入允许面: `${ENVELOPE_FALLBACK_AUDIT} 写入允许面: 服务层兜底骨架（原 producer 未声明；写面判据不变）`,
    写入禁止面: `${ENVELOPE_FALLBACK_AUDIT} 写入禁止面: 服务层兜底骨架（原 producer 未声明；写面判据不变）`,
    验收命令: `${ENVELOPE_FALLBACK_AUDIT} 验收命令: 服务层兜底骨架（原 producer 未声明）`,
    改动历史: `${ENVELOPE_FALLBACK_AUDIT} 改动历史: 服务层兜底骨架（原 producer 未声明）；trace.log 写入事件`,
    唯一证据文件: `${ENVELOPE_FALLBACK_AUDIT} 唯一证据文件: 服务层兜底骨架（原 producer 未声明）`,
    审计目标: `${ENVELOPE_FALLBACK_AUDIT} 审计目标: 服务层兜底骨架（原 producer 未声明）`,
    未覆盖面声明: `${ENVELOPE_FALLBACK_AUDIT} 未覆盖面声明: 服务层兜底骨架（原 producer 未声明）`,
};
/** Canonical-envelope skeleton for a refused card, or `null` when the card
 * cannot be made compliant without inventing facts (missing/unknown `type:`).
 *
 * AC-011e / T-14 semantics, re-implemented on the TS side so a claim-free
 * repair does not depend on the project's `envelope_fallback` config (the very
 * config an old-form project does not have): only the MISSING pieces are
 * appended — the card's own frontmatter and body are untouched — and the
 * result is re-judged before it is returned. A skeleton that still fails yields
 * `null` and the caller stays fail-closed. Existing `[ENVELOPE_FALLBACK]`
 * marker ⇒ idempotent passthrough. */
export function synthesizeEnvelopeFallback(text) {
    if (text.includes(ENVELOPE_FALLBACK_MARKER))
        return text;
    const envelope = inspectEnvelope(text);
    if (envelope.type === "" || !isKnownDispatchType(envelope.type))
        return null;
    const additions = [ENVELOPE_FALLBACK_MARKER];
    for (const section of ENVELOPE_SECTIONS) {
        if (!envelope.missing.includes(section))
            continue;
        additions.push("", `## ${ENVELOPE_SECTION_LABELS[section]}`, "", ENVELOPE_FALLBACK_SECTION_BODY);
    }
    for (const item of typeExtrasMissing(envelope.type, text)) {
        const line = ENVELOPE_FALLBACK_EXTRA_LINES[item];
        if (line === undefined)
            return null;
        additions.push("", line);
    }
    if (additions.length === 1)
        return null; // nothing to inject
    const injected = `${text.replace(/\n+$/, "")}\n${additions.join("\n")}\n`;
    const after = inspectEnvelope(injected);
    const extrasAfter = after.type === "" ? [] : typeExtrasMissing(after.type, injected);
    if (!after.ok || extrasAfter.length > 0)
        return null;
    return injected;
}
/** Default run-identity gate for the repair path: the product decides, exactly
 * as the automatic scan's wiring does (`evaluateRunIdentity`, AC-022). */
function defaultOrphanRunVerdict(agenticdocRoot, ownerKey) {
    return (task) => evaluateRunIdentity({
        taskDir: task.taskDir,
        readTaskContent: task.readTaskContent,
        resolveTaskDir: (supersededKey) => {
            const dir = path.join(agenticdocRoot, ownerKey, "workers", supersededKey);
            return fs.existsSync(dir) ? dir : undefined;
        },
    });
}
/** Make one old-form task.md dispatchable through the service-layer skeleton,
 * appending an `[ENVELOPE_FALLBACK]` audit fact to its trace.log. `"ok"` = the
 * card already carries a complete envelope; `"synthesized"` = rewritten;
 * `"unsynthesizable"` = missing/unknown `type:`, fail-closed. */
function ensureServiceEnvelope(taskMdPath, key, taskKey) {
    let text;
    try {
        text = fs.readFileSync(taskMdPath, "utf8");
    }
    catch {
        return "unsynthesizable";
    }
    const envelope = inspectEnvelope(text);
    if (envelope.ok && typeExtrasMissing(envelope.type, text).length === 0)
        return "ok";
    const injected = synthesizeEnvelopeFallback(text);
    if (injected === null)
        return "unsynthesizable";
    try {
        fs.writeFileSync(taskMdPath, injected, "utf8");
        const audit = `${ENVELOPE_FALLBACK_AUDIT} ${new Date().toISOString()} ${key}/${taskKey} ` +
            "kind=repair synthesized=canonical-envelope-skeleton " +
            "(claim-free orphan repair; envelope judgement only — write-face judgement unchanged)";
        fs.appendFileSync(path.join(path.dirname(taskMdPath), "trace.log"), `${audit}\n`, "utf8");
    }
    catch {
        return "unsynthesizable";
    }
    return "synthesized";
}
/** Dispatch already-collected repair candidates and NEVER touch
 * `_index.parallel` — the whole point of the repair path is that the key keeps
 * its claim cell (dead/free), so `conductor.py`'s
 * `if claim == state.CLAIM_LIVE: … continue` stays false and the conductor can
 * resume driving the key at any time (AC-011). */
async function dispatchOrphanCandidates(workerStore, agenticdocRoot, key, candidates, maxPerScan, runVerdict, onRefusal) {
    const result = {
        key,
        queued: [],
        refused: [],
        synthesized: [],
        unsynthesizable: [],
    };
    for (const { taskKey, taskMdPath } of candidates) {
        if (result.queued.length >= maxPerScan)
            break;
        const taskDir = path.dirname(taskMdPath);
        const verdict = runVerdict({
            taskKey,
            taskDir,
            readTaskContent: () => fs.readFileSync(taskMdPath, "utf8"),
        });
        if (!verdict.ok) {
            result.refused.push({ taskKey, reason: verdict.reason, detail: verdict.detail });
            continue;
        }
        const envelope = ensureServiceEnvelope(taskMdPath, key, taskKey);
        if (envelope === "unsynthesizable") {
            result.unsynthesizable.push(taskKey);
            continue;
        }
        if (envelope === "synthesized")
            result.synthesized.push(taskKey);
        const taskContent = fs.readFileSync(taskMdPath, "utf8");
        const { cli, provider } = pickWorkerRoute(taskContent);
        const model = readModel(taskContent);
        try {
            const outcome = await dispatchTask({ taskKey, status: "pending", cli, provider, model, taskPath: taskMdPath }, workerStore);
            if (outcome.ok) {
                result.queued.push(taskKey);
            }
            else {
                // AC-003/D-008: a refused task is never counted as queued, and the
                // refusal leaves its own durable ledger row (best-effort).
                reportWriteFaceRefusal(agenticdocRoot, taskKey, outcome, onRefusal);
            }
        }
        catch (err) {
            // Same fail-closed per-task isolation as the normal scan (AC-007): one
            // unusable target.yml never blocks the rest of the repair.
            console.error(`[mw] orphan repair refused for ${taskKey}: ${err instanceof Error ? err.message : String(err)}`);
        }
    }
    return result;
}
/** Claim-free repair dispatch for one ORPHANED key (AC-011/T-19).
 *
 * Scans `{key}/workers/<task-key>/task.md`, skips already-queued and conductor-owned
 * tasks, applies the run-identity gate, synthesizes the service-layer envelope
 * for old-form cards (with an `[ENVELOPE_FALLBACK]` audit), and queues the
 * candidate through {@link dispatchTask}. It never reads-modify-writes
 * `_index.parallel`, so the conductor's eligibility predicate is untouched: the
 * repair does not "take over" the key, it only unblocks its undispatched work. */
export async function repairDispatchOrphanedKey(workerStore, agenticdocRoot, key, opts = {}) {
    const empty = { key, queued: [], refused: [], synthesized: [], unsynthesizable: [] };
    const queue = workerStore.readQueue();
    const dispatched = new Set(queue.rows.map((e) => e.taskKey));
    const maxPerScan = opts.maxPerScan ?? readDispatchMaxPerScan(agenticdocRoot);
    const runVerdict = opts.runVerdict ?? defaultOrphanRunVerdict(agenticdocRoot, key);
    let taskDirs;
    try {
        taskDirs = fs.readdirSync(path.join(agenticdocRoot, key, "workers"), { withFileTypes: true });
    }
    catch {
        return empty;
    }
    const candidates = [];
    for (const taskDir of taskDirs) {
        if (!taskDir.isDirectory() || taskDir.name.startsWith("."))
            continue;
        const taskKey = taskDir.name;
        if (dispatched.has(taskKey))
            continue;
        const taskMdPath = path.join(agenticdocRoot, key, "workers", taskKey, "task.md");
        if (!fs.existsSync(taskMdPath))
            continue;
        if (isConductorTask(taskMdPath))
            continue;
        candidates.push({ taskKey, taskMdPath });
    }
    if (candidates.length === 0)
        return empty;
    return dispatchOrphanCandidates(workerStore, agenticdocRoot, key, candidates, maxPerScan, runVerdict, opts.onRefusal);
}
/** Does `key` have a live run? `run.json` pending/running (the worker's own
 * product, AC-022) or a queue row pending/running (the ledger's cache) both
 * count — an ORPHANED key must have neither (AC-011/T-19). */
function keyHasLiveRun(rows, key) {
    for (const row of rows) {
        if (row.status !== "pending" && row.status !== "running")
            continue;
        if (workerOwnerKey(row) === key)
            return true;
    }
    return false;
}
export async function dispatchNewTasks(workerStore, agenticdocRoot, opts = {}) {
    // Worker tasks live under {key}/workers/<task-key>/task.md (owner = AgenticTask
    // key) or _scratch/workers/<task-key>/task.md (keyless ad-hoc). Root-level
    // task dirs are no longer dispatched - they polluted the key namespace.
    if (!fs.existsSync(agenticdocRoot))
        return;
    // Read the queue once, through `readQueue()`: its rows drive the
    // already-queued set, and any unreadable row aborts the whole scan
    // (AC-020/AC-023). This is the guard IN-3 lacked — the old code built the set
    // from `readAll()`, so a row the parser silently dropped looked like a task
    // that had never run and the entire project was re-queued (252 rows within
    // one second, 2026-10-10T02:50:05Z, peak 66 concurrent workers).
    const queue = workerStore.readQueue();
    if (queue.unparsable.length > 0) {
        opts.onAlarm?.({
            kind: "queue-rows-unparsable",
            count: queue.unparsable.length,
            detail: queue.unparsable[0]?.reason,
        });
        return;
    }
    const dispatched = new Set(queue.rows.map((e) => e.taskKey));
    const scope = opts.scope ?? "cli";
    const maxPerScan = opts.maxPerScan ?? readDispatchMaxPerScan(agenticdocRoot);
    const queueIsEmpty = queue.rows.length === 0;
    let queued = 0;
    // Visibility for the "skipped, not refused" classes (T-19/T-20): keys
    // outside this window's scope, ORPHANED keys, and candidates whose product
    // already ended the run. They are aggregated per scan and go through the same
    // alarm channel (once per kind per session at the wiring), so a healthy
    // project sees at most one row per session instead of one per candidate.
    const outOfScope = [];
    // Only keys NOT already alerted this session (T-19: one `orphaned-keys`
    // alarm per key per session — a key that stays orphaned must not re-wake the
    // PM on every settled turn).
    const orphanedFresh = [];
    // T-24 (C-30): out-of-scope keys whose work was judged but whose owner
    // evidence is stale (`idle`/`done` row, no fresh state doc, no live claim).
    // They are NOT repaired; one neutral notice per key per session. `work` is
    // the RAW candidate list (what was judged), not the narrowed list, so the
    // PM can see which historical dirs triggered the judgement.
    const orphanBlocked = [];
    const runRefused = [];
    const flushScanAlarms = () => {
        if (outOfScope.length > 0) {
            opts.onAlarm?.({
                kind: "out-of-scope",
                count: outOfScope.length,
                detail: `${outOfScope.slice(0, 3).join(",")}${outOfScope.length > 3 ? ",…" : ""}`,
            });
        }
        if (orphanedFresh.length > 0) {
            opts.onAlarm?.({
                kind: "orphaned-keys",
                count: orphanedFresh.length,
                detail: `${orphanedFresh.slice(0, 3).join(",")}${orphanedFresh.length > 3 ? ",…" : ""}`,
            });
        }
        if (orphanBlocked.length > 0) {
            const shown = orphanBlocked
                .slice(0, 3)
                .map((b) => `${b.key}(工作=[${b.work.join(",")}]; 原因=${b.reason})`)
                .join(", ");
            opts.onAlarm?.({
                kind: "orphan-repair-skipped",
                count: orphanBlocked.length,
                detail: `${shown}${orphanBlocked.length > 3 ? ",…" : ""}`,
            });
        }
        if (runRefused.length > 0) {
            // Aggregate, bounded: the PM needs to see WHICH tasks and WHY (the
            // distinct reasons are what tells a stale ledger from a live run),
            // without one ledger row per candidate.
            const reasons = [...new Set(runRefused.map((r) => r.reason))].sort().join(",");
            const shown = runRefused
                .slice(0, 3)
                .map((r) => `${r.taskKey}:${r.reason}${r.detail ? `(${r.detail})` : ""}`)
                .join(",");
            opts.onAlarm?.({
                kind: "run-ledger-conflict",
                count: runRefused.length,
                detail: `${runRefused.length} refused (${reasons}): ${shown}${runRefused.length > 3 ? ",…" : ""}`,
            });
        }
    };
    let owners;
    try {
        owners = fs.readdirSync(agenticdocRoot, { withFileTypes: true });
    }
    catch {
        return;
    }
    const indexStore = new IndexStore(agenticdocRoot);
    for (const owner of owners) {
        if (!owner.isDirectory() || owner.name.startsWith("."))
            continue;
        // T-19: every owner directory is READ (the ownership scan is global and
        // read-only); the WRITE right is decided per key below. `scope: "cli"`
        // callers keep the historical whole-project behaviour.
        const inScope = scope === "cli" || owner.name === SCRATCH_WORKERS_KEY || owner.name === opts.watchedKey;
        const workersDir = path.join(agenticdocRoot, owner.name, "workers");
        let taskDirs;
        try {
            taskDirs = fs.readdirSync(workersDir, { withFileTypes: true });
        }
        catch {
            continue; // owner has no workers/ dir (plain key or meta entry)
        }
        // Collect undispatched tasks FIRST (AC-010): a key with nothing new to
        // queue must not even evaluate the docs gate — fully-queued undoc keys
        // are historical, not actionable, and gate noise for them drowns real
        // blockage in multi-key projects.
        const undispatched = [];
        for (const taskDir of taskDirs) {
            if (!taskDir.isDirectory() || taskDir.name.startsWith("."))
                continue;
            const taskKey = taskDir.name;
            if (dispatched.has(taskKey))
                continue;
            const taskMdPath = path.join(workersDir, taskKey, "task.md");
            if (!fs.existsSync(taskMdPath))
                continue;
            // D-104: conductor-owned tasks (origin: conductor) never enter the TS
            // dispatch path — not queued, not upserted, and not counted as
            // undispatched work for the docs gate below. The conductor is their
            // only queue writer; its reconciliation is the sole repair path.
            if (isConductorTask(taskMdPath))
                continue;
            // AC-022 (T-20): the product carries the run's own terminal state. A task
            // whose run.json already ended is never re-queued (the queue row is a
            // cache, the product is the truth) and a live run is never duplicated;
            // more work on a finished task means a NEW task_key declaring
            // `supersedes:`. Candidates without any run record keep the pre-T-20
            // behaviour (zero backfill, P-018). The task.md read is lazy, so a
            // candidate that already has a run record is decided without any read.
            if (opts.runVerdict) {
                const verdict = opts.runVerdict({
                    taskKey,
                    taskDir: path.join(workersDir, taskKey),
                    readTaskContent: () => fs.readFileSync(taskMdPath, "utf8"),
                });
                if (!verdict.ok) {
                    runRefused.push({ taskKey, reason: verdict.reason, detail: verdict.detail });
                    continue;
                }
            }
            undispatched.push({ taskKey, taskMdPath });
        }
        if (!inScope) {
            // Ownership classification only (T-19/T-22) — never write an
            // out-of-scope key from the automatic scan. A live claim (conductor
            // language: `state.CLAIM_LIVE`) means somebody else owns it; a live run
            // means it is already executing. Otherwise the key is a repair candidate
            // ONLY when it carries owner evidence: an `_index.parallel` row (T-19) OR
            // the key's own owner traces (`pm-state.md` machine lines / a worker
            // `trace.log`, T-22) — the row may have been lost to index rotation or the
            // non-atomic `dispatch_worker(key=…)` create-then-register pair. A bare
            // directory holding only `task.md` files is NOT ORPHANED: there is no
            // owner fact to reconstruct a row from, so it stays an actionable,
            // once-per-key notice and the scan writes nothing.
            const row = indexStore.findByKey(owner.name);
            if (row !== undefined && conductorClaimState(row.claimId) === "live")
                continue; // owned elsewhere — never write
            if (row === undefined && !keyHasOwnerTraces(agenticdocRoot, owner.name)) {
                if (undispatched.some((t) => !hasTerminalProduct(path.dirname(t.taskMdPath))) &&
                    opts.watchedKey !== undefined &&
                    !(opts.unregisteredWarned?.has(owner.name) ?? false)) {
                    opts.unregisteredWarned?.add(owner.name);
                    outOfScope.push(owner.name);
                }
                continue;
            }
            if (keyHasLiveRun(queue.rows, owner.name))
                continue; // running — not orphaned
            if (undispatched.length === 0)
                continue; // nothing to repair
            // T-24 (C-30): narrow the work (drop dirs with a terminal `output.md`;
            // for a stale owner, require the key's own state to name the task) and
            // require the owner evidence to still be current. A key whose only
            // evidence is an `idle`/`done` row with stale state docs is history:
            // never repaired, one neutral notice (req. 2/3). The reference filter
            // is part of the block path only — see the T-24 report.
            const scopeVerdict = judgeOrphanScope(agenticdocRoot, owner.name, undispatched, row);
            if (scopeVerdict.blockReason !== undefined) {
                if (!(opts.orphanedWarned?.has(owner.name) ?? false)) {
                    opts.orphanedWarned?.add(owner.name);
                    orphanBlocked.push({
                        key: owner.name,
                        work: undispatched.map((t) => t.taskKey),
                        reason: scopeVerdict.blockReason,
                    });
                }
                continue;
            }
            if (scopeVerdict.repairable.length === 0)
                continue; // only history left
            if (queued >= maxPerScan) {
                flushScanAlarms();
                opts.onAlarm?.({ kind: "dispatch-quota", count: queued });
                return;
            }
            const repair = await dispatchOrphanCandidates(workerStore, agenticdocRoot, owner.name, scopeVerdict.repairable, maxPerScan - queued, opts.runVerdict ?? defaultOrphanRunVerdict(agenticdocRoot, owner.name), opts.onRefusal);
            queued += repair.queued.length;
            if (!(opts.orphanedWarned?.has(owner.name) ?? false)) {
                opts.orphanedWarned?.add(owner.name);
                orphanedFresh.push(owner.name);
            }
            continue;
        }
        if (undispatched.length === 0)
            continue;
        // AC-020: an empty queue plus product evidence in the very tasks we are
        // about to queue is the IN-3 shape — the queue lost its rows while the
        // work had already run. Refuse the whole scan instead of re-running
        // history; a real fresh project has no such evidence and dispatches.
        if (queueIsEmpty && undispatched.some((t) => hasProductEvidence(path.dirname(t.taskMdPath)))) {
            flushScanAlarms();
            opts.onAlarm?.({ kind: "queue-unreadable", count: undispatched.length, detail: owner.name });
            return;
        }
        // Docs gate, phase-tiered (mw-worker-visibility-gate D-110): the tier comes
        // from the SCAN KEY's own phase (its pm-state '- Phase:' line), never from
        // this window's watch — the background scan and the dispatch_worker tool
        // entry must not diverge. _scratch is the ad-hoc escape hatch. Report
        // each blocked key at most once.
        if (owner.name !== SCRATCH_WORKERS_KEY) {
            const ownerPhase = new StateManager(agenticdocRoot, owner.name).read().phase ?? "";
            const gaps = dispatchDocGaps(agenticdocRoot, owner.name, ownerPhase);
            if (gaps.length > 0) {
                if (!opts.warnedKeys?.has(owner.name)) {
                    // Mark as warned only when the notifier actually broadcast —
                    // a suppressed broadcast (scoped to another window's key) must
                    // not burn this key's once-per-session slot (review m1).
                    if (opts.onDocGate?.(owner.name, gaps) !== false) {
                        opts.warnedKeys?.add(owner.name);
                    }
                }
                continue;
            }
        }
        for (const { taskKey, taskMdPath } of undispatched) {
            // AC-021: one scan may queue at most `maxPerScan` rows. Exceeding the
            // quota means the scan is looking at something it does not understand,
            // not that hundreds of tasks need running.
            if (queued >= maxPerScan) {
                flushScanAlarms();
                opts.onAlarm?.({ kind: "dispatch-quota", count: queued });
                return;
            }
            const taskContent = fs.readFileSync(taskMdPath, "utf8");
            const { cli, provider } = pickWorkerRoute(taskContent);
            const model = readModel(taskContent);
            try {
                const outcome = await dispatchTask({
                    taskKey,
                    status: "pending",
                    cli,
                    provider,
                    model,
                    taskPath: taskMdPath,
                }, workerStore);
                if (outcome.ok) {
                    queued += 1;
                    const row = workerStore.findByKey(taskKey);
                    const claimId = indexStore.findByKey(owner.name)?.claimId;
                    const head = parseHead(taskContent);
                    if (row !== undefined &&
                        claimId !== undefined &&
                        head.ok &&
                        head.value.card_path &&
                        head.value.card_sha256)
                        opts.onDispatchObserved?.({
                            key: owner.name,
                            taskKey,
                            claimId,
                            taskMdPath,
                            dispatchedAt: row.dispatchedAt,
                        });
                }
                else {
                    // AC-003/D-008: a write-face refusal is a return value, not a
                    // throw — counting it as queued would both falsify the quota and
                    // leave the refusal without any durable trace.
                    reportWriteFaceRefusal(agenticdocRoot, taskKey, outcome, opts.onRefusal);
                }
            }
            catch (err) {
                // Fail-closed (mw-dual-workspace AC-007): an unusable target.yml
                // must never silently degrade to an un-injected task.md — the task
                // stays undispatched and is retried on the next scan once the
                // config is fixed. Per-task isolation: one bad task never blocks
                // the rest of the scan.
                console.error(`[mw] dispatch refused for ${taskKey}: ${err instanceof Error ? err.message : String(err)}`);
            }
        }
    }
    flushScanAlarms();
}
/** Continuation directive appended to terminal worker results: the finish
 * call wakes an idle PM (triggerTurn) — this line tells it what "continue the
 * PM loop" means per terminal status, so results are processed and the next
 * task is dispatched without the user re-prompting. Timeout failures get an
 * explicit retry policy (AC-004/D-005): the Exit Reason in the readback body
 * distinguishes idle (true hang) from wall (healthy but out of budget). */
const PM_CONTINUE_HINT = "先看该任务的终态证据。仅在剩余计划确需改变、重派被 replan-required 拒绝或用户要求重规划时，对该任务调用 replan_tasks inspect。已有 issue/snapshot 且证据未变化时复用。提出变更时 preview，再 apply。收窄、拆卡和接手可以由 PM 直接发布，接手完成时附验收证据。已有匹配裁决可随 apply 提交。上抛须用匹配的 dp-pm-steer 裁决，并向用户提出具体问题。凭裁决接手或上抛时先完成动作，再将 executed 回执的 event_id 作为 action_evidence 提交。资源等待可先排独立工作。ack_worker_result 只确认已读。";
/** Runtime stats for terminal worker summaries (AC-013):
 * ` (6m-style coarse duration, ph i/n)`. Preference order: exact [START]→[END]
 * interval from trace.log (present on every new-bundle terminal task), ≥2
 * [HEARTBEAT] lines (older format), then the queue row's dispatchedAt→updatedAt
 * (coarse but always present). Empty when nothing is derivable. */
function heartbeatStatsSuffix(taskDir, entry) {
    const prog = readTaskProgress(taskDir);
    if (prog?.startTs && prog.endTs) {
        const durMs = Math.max(0, Date.parse(prog.endTs) - Date.parse(prog.startTs));
        const ph = prog.endPhases && prog.endPhases !== "-" ? `, ph ${prog.endPhases}` : "";
        return ` (${formatHeartbeatAge(durMs)}${ph})`;
    }
    const hb = prog?.heartbeat;
    if (hb && hb.count >= 2) {
        const durMs = Math.max(0, Date.parse(hb.lastTs) - Date.parse(hb.firstTs));
        const ph = hb.phase === "-" ? "" : `, ph ${hb.phase}/${hb.phaseTotal}`;
        return ` (${formatHeartbeatAge(durMs)}${ph})`;
    }
    const durMs = Date.parse(entry.updatedAt) - Date.parse(entry.dispatchedAt);
    if (!Number.isNaN(durMs) && durMs > 0)
        return ` (${formatHeartbeatAge(durMs)})`;
    return "";
}
/** Session entry type recording a delivered gate reminder. Read back on
 * restart/resume so the same ledger row is never pushed twice (design D-010).
 * Same mechanism as WATCH_ENTRY_TYPE / AUTOPILOT_SEEN_ENTRY_TYPE. */
export const GATE_REMINDER_ENTRY_TYPE = "agent-team-loop:gate-reminder-seen";
/** Session entry type recording a DROPPED gate reminder (mw-autopilot-gate-
 * alarm-liveness AC-010): "no watch", "other key" and "read error" drops must
 * leave a visible record, never vanish silently. Deliberately a SEPARATE type
 * and WITHOUT `seq`: the delivery resume path reads `e.data?.seq` from
 * {@link GATE_REMINDER_ENTRY_TYPE} entries to advance `reminderWatermark`, so a
 * drop record carrying a `seq` would suppress the real delivery that follows
 * it (DRQ-2 C5 counter-example). */
export const GATE_REMINDER_DROPPED_ENTRY_TYPE = "agent-team-loop:gate-reminder-dropped";
/** Record one dropped reminder into the session (visible via the transcript /
 * session file). Deduplicated per `${gateId}:${n}:${reason}` for this process:
 * the poll loop runs every 4 s, so an undeduped drop would append an entry per
 * tick forever. `reason` is one of the three literal drop causes. */
export function recordDroppedGateReminder(pi, seen, reminder, reason, error) {
    const dedup = `${reminder.gateId}:${reminder.reminderN}:${reason}`;
    if (seen.has(dedup))
        return;
    seen.add(dedup);
    pi.appendEntry(GATE_REMINDER_DROPPED_ENTRY_TYPE, {
        gateId: reminder.gateId,
        n: reminder.reminderN,
        gateKey: reminder.gateKey,
        reason,
        ...(error === undefined ? {} : { error }),
    });
}
// ── dp2 checkpoint request (PM-initiated only; mw-decision-context T03) ──────
//
// dp2's registry question and labels stay untouched, but the MACHINE never asks
// dp2 and never acts on an answer. The checkpoint loop below only wakes the PM
// (the generic watchdog alert). The PM can narrow, split or take over within
// its authority. Escalation uses the managed decision tool and asks the user
// about the specific boundary. The poll loop also leaves `steer-dp2.md` to the PM.
//
// {@link decideDp2Checkpoint} remains the request/normalisation seam a PM-
// initiated dp2 call can use; it has no caller in the machine loop.
/** Decision-point id (registry authority: packages/multi-workers/decision_points.py). */
export const DP2_CHECKPOINT_ID = "dp-pm-steer";
/** Registry question id whose value carries the dp2 answer. */
export const DP2_CHECKPOINT_QUESTION = DECIDE_REGISTRY[DP2_CHECKPOINT_ID].businessQuestionId;
/** Steer request file the PM writes into the worker's task dir. The worker
 * consumes it at its next checkpoint tick (design §5.3: file transport keeps
 * coordination file-driven and the PM the single writer). */
export const DP2_STEER_FILE = "steer-dp2.md";
/** Attribution marker of the narrowed-scope steer (the worker injects it as a
 * followUp; kept here so the PM-written request file and its consumer cannot
 * drift). The machine no longer writes a steer itself (T03). */
export const DP2_NARROW_MARKER = "[mw dp2-narrow]";
/** Machine header line of a PM-written steer request (`steer-dp2.md`). Kept as
 * the consumer-side contract (`worker-mode` strips exactly this line); the
 * machine loop no longer writes the file itself (T03). */
export const DP2_STEER_REQUEST_HEADER = "[dp2-narrow-request]";
export const DP2_QUESTIONS_VERSION = DECIDE_REGISTRY[DP2_CHECKPOINT_ID].questionsVersion;
/** Line prefix of the convergence checkpoint (format: worker/output-writer.ts
 * `appendCheckpoint`, parsed in full by shared/heartbeat.ts CHECKPOINT_LINE_RE).
 * Re-scanned here only because {@link readTaskProgress} keeps the LAST line,
 * while dp2 needs the series plus the checkpoint sequence (`#ckpt<N>`). */
const DP2_CHECKPOINT_LINE_RE = /^\[CHECKPOINT\] \S+ elapsed=(\d+)s reads=(\d+) writes=(\d+) phases=\S+ uniq_targets=\d+ repeat_top=\d+ risk=(?:low|mid|high)/;
/** Checkpoint series of one task dir: `total` is the number of `[CHECKPOINT]`
 * lines (the `#ckpt<N>` sequence number), `points` the last `limit` of them in
 * file order. Empty/zero when trace.log is unreadable. */
export function readCheckpointTrend(taskDir, limit = 3) {
    let content;
    try {
        content = fs.readFileSync(path.join(taskDir, "trace.log"), "utf8");
    }
    catch {
        return { total: 0, points: [] };
    }
    const all = [];
    for (const line of content.split("\n")) {
        const match = DP2_CHECKPOINT_LINE_RE.exec(line);
        if (!match)
            continue;
        all.push({
            elapsedMin: Math.round(Number(match[1]) / 60),
            reads: Number(match[2]),
            writes: Number(match[3]),
        });
    }
    return { total: all.length, points: all.slice(-limit) };
}
/** Mirror of the `force_off` half of `decision_points.py::_parse_row`
 * (decision_points.py:884-968): a row that is not an object (L2) — handled by
 * the caller — or whose `mode`/`note`/`tier` is not a string of the accepted
 * shape, or whose `enabled` is not a boolean (L3/L5), is `enabled=false` for
 * that dp only.
 *
 * Deliberately NOT force-off: L4 (tier value outside P0|P1|P2) and L7 (tier
 * differs from the registry) are advisory — the registry tier wins and the row
 * stays enabled, exactly like `_parse_row`. If Python's rules change, THIS is
 * the one function to fix: Python is authoritative. */
function dp2RowForceOff(row) {
    if ("mode" in row && row.mode !== "auto" && row.mode !== "suggest")
        return true;
    if ("note" in row && typeof row.note !== "string")
        return true;
    if ("tier" in row && typeof row.tier !== "string")
        return true;
    return "enabled" in row && typeof row.enabled !== "boolean";
}
export function readDp2Authorization(projectDir) {
    const fallback = { enabled: true, source: "default" };
    let raw;
    try {
        raw = JSON.parse(fs.readFileSync(path.join(projectDir, ".mw", "decide-points.json"), "utf8"));
    }
    catch {
        return fallback;
    }
    // L1 (unparsable file, or no `points` object): every dp keeps the registry
    // default, so dp2 (P2) stays enabled.
    const points = recordOf(recordOf(raw)?.points);
    if (points === undefined || !Object.hasOwn(points, DP2_CHECKPOINT_ID))
        return fallback;
    // L2: a present-but-non-object row forces dp2 OFF — Python never falls back
    // to the registry default for a row it could not parse as an object.
    const row = recordOf(points[DP2_CHECKPOINT_ID]);
    if (row === undefined)
        return { enabled: false, source: "invalid" };
    if (dp2RowForceOff(row))
        return { enabled: false, source: "invalid" };
    // A usable row: `enabled` defaults to the registry default (P2 → true).
    return { enabled: row.enabled !== false, source: "config" };
}
function recordOf(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value)
        ? value
        : undefined;
}
/** RETIRED (2026-10-23 user revision, mw-decision-context T08): the automatic
 * dp2 seam that lived here (`buildDp2CheckpointState`, `decideDp2Checkpoint`,
 * the artifact/header helpers and the steer/narrow fallback) is gone. dp2 is a
 * PM-INITIATED decision only: the checkpoint loop wakes the PM and the PM asks
 * through the managed `ask_decision` tool with its own business material. No
 * machine path re-introduces a local answer, a local confidence gate or a
 * machine-written steer. The worker-side consume contract (`DP2_STEER_FILE`,
 * `DP2_NARROW_MARKER`, `DP2_STEER_REQUEST_HEADER`) stays, because a PM may
 * still hand-write that request file. */
export function startWorkerPollLoop(pi, workerStore, ackStore, indexStore, agenticdocRoot, watch, ui, pollIntervalMs = POLL_INTERVAL_MS, onTerminalReview) {
    // Baseline snapshot: rows already terminal when this window opens are
    // history — never replay their summaries. Only transitions observed while
    // this session is open are notified, at most once each.
    const notified = new Set(workerStore
        .readAll()
        .filter((e) => isTerminal(e.status))
        .map((e) => e.taskKey));
    // AC-011/AC-012: subset of `notified` actually delivered this session. Feeds the
    // unread counter only (see the module note above) — never a suppression.
    const readbackDelivered = new Set();
    // Running workers already escalated for divergence (AC-004): one PM wake
    // per task, at the first mid/high convergence checkpoint.
    const escalated = new Set();
    // AC-006 (design §3.4/D7): consecutive model-error terminals per owned key,
    // process-local for this PM window's lifetime. Keyed by the owning project key
    // (not the task key) because the loop the alarm must expose spans DIFFERENT
    // task keys of the same key; any non-model-error terminal clears the streak.
    const modelErrorStreaks = new Map();
    let widgetShown = false;
    // Pending-gate reminder delivery (AC-005/AC-018; design D-005/D-006/D-010).
    // The conductor (Python) is the sole decider and writer; this loop is the
    // only channel that wakes an idle PM (deliverPmAlert → triggerTurn). The same
    // ledger row must never wake the PM twice:
    //   - `reminderWatermark` = highest delivered ledger `seq`, persisted per
    //     session as a pi entry: a restart/resume continues where it left off and
    //     an append-only ledger row can never be re-delivered;
    //   - `unsequencedSeen` is the process-local fallback for a row missing `seq`
    //     (the conductor always sets it, so this is belt-and-braces only).
    // The watermark starts at the ledger's high-water mark at window open, so a
    // fresh window does not replay reminders that predate it (mirrors the
    // `notified` worker baseline). `reminderHistoryRead` gates the one-shot
    // resume path: when this session already recorded deliveries, the watermark
    // drops back to the last recorded seq so rows appended while the window was
    // down still reach the PM.
    const unsequencedSeen = new Set();
    // AC-010: dropped reminders leave a visible record; dedup is process-local.
    const droppedRemindersSeen = new Set();
    let reminderWatermark = 0;
    {
        const rows = readGateReminders(agenticdocRoot);
        for (const r of rows)
            if (r.seq > reminderWatermark)
                reminderWatermark = r.seq;
    }
    let reminderHistoryRead = false;
    const ueBuildState = createUeBuildNotifyState();
    const ueBuildControlRoot = path.dirname(agenticdocRoot);
    // dp2 is PM-initiated only (T03 / design D-003): this loop has no decision
    // hook and no project-dir seam for one.
    return setInterval(() => {
        try {
            const entries = workerStore.readAll();
            // AC-012/AC-013 unread counter input. `acked` is read only when the queue
            // actually holds terminal rows, so a queue with none adds no I/O. The
            // counter itself runs on the rows already read here (no second queue read).
            const acked = entries.some((e) => isTerminal(e.status)) ? new Set(ackStore.readAll().keys()) : undefined;
            // Live bottom widget for the watched key (per-window state, NOT the
            // shared _index.parallel active set — every window decides its own key).
            if (watch.key) {
                const lines = renderWatchLines(indexStore, workerStore, ackStore, agenticdocRoot, watch.key, watch.dispatchedTaskKeys);
                // AC-012 (option B): an open-time terminal row is not replayed, but the
                // unread tail keeps it visible until acked.
                const unread = acked
                    ? countUnreadTerminal(entries.filter((e) => ownerKeyOf(e, agenticdocRoot) === watch.key), acked, readbackDelivered)
                    : 0;
                if (unread > 0)
                    lines.push(`  ${unread} unread — terminal result(s) not delivered this session`);
                applyWatchWidget(ui, lines);
                widgetShown = true;
            }
            else {
                // AC-013: with no watched key the window renders at most ONE line — the
                // unread count over the whole queue — and never broadcasts a message.
                const unread = acked ? countUnreadTerminal(entries, acked, readbackDelivered) : 0;
                if (unread > 0) {
                    applyWatchWidget(ui, [`[mw] no watched key | ${unread} unread terminal result(s)`]);
                    widgetShown = true;
                }
                else if (widgetShown) {
                    applyWatchWidget(ui, undefined);
                    widgetShown = false;
                }
            }
            // Divergence escalation (AC-004): running workers past the convergence
            // checkpoint whose machine risk is mid/high wake the PM once per task
            // with the evidence — the PM (fullest context) decides continue /
            // descope / kill + split / takeover. Low-risk checkpoints stay in the
            // widget only; no cross-window broadcast (scoped to the watched key ∪
            // this window's dispatched tasks — mw-crosskey-risk-escalation D-101).
            for (const entry of entries) {
                if (entry.status !== "running")
                    continue;
                // Ownership is "watched key OR dispatched by this window": a task this
                // window sent across keys (explicit `key:` dispatch, gate fallback to
                // _scratch) is still this PM's work, while other windows' workers stay
                // silent. `!watch.key` stays first: a window watching nothing must not
                // start delivering off historical dispatch records.
                const ownerKey = ownerKeyOf(entry, agenticdocRoot);
                const owned = watch.dispatchedTaskKeys?.has(entry.taskKey) ?? false;
                if (!watch.key || (ownerKey !== watch.key && !owned))
                    continue;
                const taskDir = path.dirname(entry.taskPath);
                const review = takeDeadlineReview(agenticdocRoot, taskDir, windowClaimId());
                if (review) {
                    deliverPmAlert(pi, `[mw] Worker 截止复核 ${entry.taskKey} ${JSON.stringify(review)}`);
                }
                if (escalated.has(entry.taskKey))
                    continue;
                const ck = readTaskProgress(taskDir)?.checkpoint;
                if (!ck || ck.risk === "low")
                    continue;
                escalated.add(entry.taskKey);
                // T03 / design D-003: dp2 is PM-INITIATED only. The checkpoint loop
                // deliberately asks no decision and executes no answer: the machine may
                // not narrow, split, take over or authorize anything on its own. The
                // generic watchdog wake below is the preserved behaviour; the PM's dp2
                // tool call (T04, `ask_decision`) is the only trigger.
                // Cross-key alerts carry the owner key right after the worker name
                // (D-102) so the PM can tell an off-watch task from a watched-key one;
                // the watched-key label keeps the byte-exact `'name' ` form (AC-004).
                const workerLabel = ownerKey === watch.key ? `'${entry.taskKey}' ` : `'${entry.taskKey}'（owner key=${ownerKey}）`;
                deliverPmAlert(pi, `[mw] 发散风险：worker ${workerLabel}检查点 risk=${ck.risk}` +
                    `（elapsed ${Math.round(ck.elapsedS / 60)}m，reads=${ck.reads} writes=${ck.writes}，phases=${ck.phases}，` +
                    `重复读 top=${ck.repeatTop}）。机器判据仅供参考——请结合本 key 最全上下文判断：继续等待 / steer 收窄范围 / 终止并分拆重派 / PM 直执。` +
                    `证据：${path.join(taskDir, "trace.log")}（[CHECKPOINT] 行）与 ${path.join(taskDir, "progress.md")}（自评行；无写工具角色另含框架机器行）。`);
            }
            for (const entry of entries) {
                if (notified.has(entry.taskKey) || !isTerminal(entry.status))
                    continue;
                // C3 — no watched key: stay silent (no cross-window broadcast), but
                // consume the terminal transition for this session so adopting a key
                // later cannot resurrect it (locked by "stays silent without a watched
                // key and for tasks under other keys"). NOT counted as delivered: the
                // AC-013 unread counter must still surface it.
                if (!watch.key) {
                    notified.add(entry.taskKey);
                    continue;
                }
                // C1 — another key's terminal row: not this window's business AND not
                // consumed, so the owner window (or this window after a key takeover)
                // still gets its one readback. No I/O on this path (R5).
                if (ownerKeyOf(entry, agenticdocRoot) !== watch.key)
                    continue;
                // Owned + watched: account the delivery exactly once. This stays before
                // `recordWriteScopeResidualRisks` below — `notified` is also the
                // per-task-per-session bound for that alarm (`recordDispatchAlarm` has no
                // dedup of its own).
                notified.add(entry.taskKey);
                readbackDelivered.add(entry.taskKey);
                // Task dir from the queue row taskPath: works for keyed {key}/workers/<task-key>/ and legacy root paths.
                const taskDir = path.dirname(entry.taskPath);
                if (entry.status === "done")
                    onTerminalReview?.(watch.key, entry.taskKey);
                // AC-007/DD-08 residual risk: a contract-allowed write whose basename
                // still names a deny-list artifact is only observable here (the guard
                // wrote `blocked=false risk=deny-basename` and moved on). Reuses the
                // single dispatch-alarm ledger channel; `notified` above bounds it to
                // once per task per session.
                recordWriteScopeResidualRisks(agenticdocRoot, entry.taskKey, taskDir);
                // AC-006/design §3.4 (D7): model-error perception for this terminal
                // transition. Same `notified` dedup as the line above — one evaluation
                // per task per session — and deliberately perception only: it records a
                // ledger alarm and never touches the re-dispatch decision.
                recordModelErrorTerminal(agenticdocRoot, ownerKeyOf(entry, agenticdocRoot), entry.taskKey, taskDir, modelErrorStreaks);
                // T-08 (spec §6.2 / design D-013): settle the decision this task
                // executes. Same once-per-terminal-transition bound as the two cells
                // above (`notified`, which also arms the per-session dedup) and
                // idempotent on (decision_id, outcome, run_id), so a PM restart replay
                // writes nothing. A task without a `decision:` head line stays
                // un-associated — the 5 un-associable classes of spec §6.2 are never
                // guessed at.
                const settled = recordDecisionSettle(agenticdocRoot, ownerKeyOf(entry, agenticdocRoot), entry, taskDir);
                // An archive write failure is the one settle outcome that must be loud
                // (D2-S0: the archive is a correctness dependency): the decision stays
                // without its result correlation and the PM says so in the transcript.
                for (const skip of settled.skipped) {
                    if (skip.reason !== "append-failed")
                        continue;
                    displaySummary(pi, `[mw] decision settle 写入失败：${skip.decisionId || entry.taskKey} 的档案行未追加（decisions.jsonl 不可写），关联结果未落地。`);
                }
                // Terminal readback (AC-014): inject the full output.md body into
                // the conversation so worker results reach the PM without manual
                // file reads. Falls through to the spawn-failure / no-output
                // notices when there is nothing to read back. Sent via
                // deliverWorkerResult (triggerTurn) so an idle PM wakes up,
                // processes the result, and runs the next step — the finish call
                // of dispatch → monitor → finish call → pm run (AC-015).
                const header = `[${entry.taskKey}] ${entry.status}${heartbeatStatsSuffix(taskDir, entry)}`;
                const run = readRunState(taskDir);
                const parentHint = run?.task_key === entry.taskKey && run.owner_key === watch.key && run.run_id
                    ? run.stop_kind === "worker-deadline"
                        ? `\nworker-deadline: ${run.run_id}。用 read_worker_progress 按 run ID 查看最后进度和活动，用 replan_tasks inspect 核对验收与产物。`
                        : entry.status === "done"
                            ? "\n下游依赖卡可直接 L0 派发（宿主自动绑定上游 run_id）；如需附新证据路径请使用 dispatch_worker 的 context_refs，不要手改冻结卡。"
                            : `\n若走 L1 amend 或续跑失败卡，在后继卡头部使用 parent_worker_run: ${run.run_id}。`
                    : "";
                const goalAnchor = formatKeyGoalReanchor(agenticdocRoot, watch.key);
                const continuation = (entry.status === "done"
                    ? "[mw] worker 已完成：验收本次交付，按现有计划推进就绪工作。ack_worker_result（或 /mw ack all）只确认已读。"
                    : `[mw] worker 终态回读（key=${watch.key}, task=${entry.taskKey}）。${PM_CONTINUE_HINT}`) +
                    parentHint +
                    (goalAnchor ? `\n\n${goalAnchor}` : "");
                const body = readOutputBody(taskDir);
                if (body) {
                    deliverWorkerResult(pi, `${header}:\n\n${body}\n\n${continuation}`);
                }
                else {
                    // Terminal but no output.md summary — never stay silent. Prefer the
                    // launcher's exact spawn-failure reason (e.g. missing credential) over
                    // the generic crash/timeout guess; both point at the per-task log.
                    const logPath = path.join(taskDir, "worker.log");
                    const spawnFailure = readSpawnFailure(taskDir);
                    deliverWorkerResult(pi, `${header} — ${spawnFailure
                        ? `${spawnFailure}。日志：${logPath}`
                        : `无 output.md 摘要（worker 可能崩溃/超时）。日志：${logPath}`}\n\n${continuation}`);
                }
            }
            // Pending-gate reminders (appended last: the worker terminal-readback
            // order above must not change). Read-only — the ledger belongs to the
            // conductor; this branch never writes it.
            const reminders = readGateReminders(agenticdocRoot);
            if (!reminderHistoryRead) {
                reminderHistoryRead = true;
                let delivered = 0;
                try {
                    for (const e of ui.ctx?.sessionManager.getEntries() ?? []) {
                        if (e.type !== "custom" || e.customType !== GATE_REMINDER_ENTRY_TYPE)
                            continue;
                        const data = e.data;
                        if (typeof data?.seq === "number" && data.seq > delivered)
                            delivered = data.seq;
                    }
                }
                catch {
                    // Session entries unavailable — treat this as a fresh window.
                }
                // Resume from the recorded point (may be below the open-time baseline,
                // so rows appended while this window was down are still delivered);
                // a fresh session keeps the no-replay baseline.
                if (delivered > 0)
                    reminderWatermark = delivered;
            }
            for (const reminder of reminders) {
                // Multi-window scope (D-010): a keyed gate is only this window's
                // business when it watches that key; keyless/stage-level gates fall
                // through to the per-session watermark. A window watching nothing
                // stays silent, like the worker summaries above — but AC-010 forbids
                // a SILENT drop, so each discard is recorded first.
                if (!watch.key) {
                    recordDroppedGateReminder(pi, droppedRemindersSeen, reminder, "no-watch");
                    continue;
                }
                if (reminder.gateKey !== "" && reminder.gateKey !== watch.key) {
                    recordDroppedGateReminder(pi, droppedRemindersSeen, reminder, "other-key");
                    continue;
                }
                const dedup = `${reminder.gateId}:${reminder.reminderN}`;
                if (reminder.seq > 0) {
                    // Session watermark: the row was delivered already (this tick or a
                    // previous session) whenever its seq is not ahead of the mark.
                    if (reminder.seq <= reminderWatermark)
                        continue;
                    reminderWatermark = reminder.seq;
                }
                else {
                    if (unsequencedSeen.has(dedup))
                        continue;
                    unsequencedSeen.add(dedup);
                }
                // Persist the delivery so /new, /resume and restarts do not replay it.
                pi.appendEntry(GATE_REMINDER_ENTRY_TYPE, {
                    seq: reminder.seq,
                    gateId: reminder.gateId,
                    n: reminder.reminderN,
                });
                const scope = reminder.gateKey === "" ? "stage" : `key=${reminder.gateKey}`;
                deliverPmAlert(pi, `[mw] 门提醒（${reminder.reminderN}）：gate ${reminder.gateId}（kind=${reminder.gateKind}，${scope}）已 pending 超阈，等待人工应答。` +
                    `（判定由 conductor 完成；用 /autopilot gates 查看，/autopilot gate ${reminder.gateId} approve|reject 应答。）` +
                    (reminder.detail ? ` ${reminder.detail}` : ""));
            }
            // Dual-mode UE coalescing build queue receipts (mw-dual-ue-build-queue).
            const ueReceipts = takeNewUeBuildReceipts(ueBuildControlRoot, watch.key, ueBuildState);
            if (ueReceipts.length > 0) {
                deliverPmAlert(pi, formatUeBuildAlerts(ueReceipts));
            }
        }
        catch (err) {
            // Transient I/O error (e.g. EACCES during concurrent rename) — skip this
            // tick, but AC-010 forbids a silent drop: leave one visible read-error
            // record (deduplicated, no `seq`, so it cannot advance the watermark).
            recordDroppedGateReminder(pi, droppedRemindersSeen, { gateId: "-", reminderN: 0, gateKey: "" }, "read-error", err instanceof Error ? err.message : String(err));
        }
    }, pollIntervalMs);
}
/** Marker opening the upfront/parallel plan protocol block, and the idempotency
 * guard: a handler that already sees it in the chained system prompt must not
 * append it a second time (two loaded bundle copies would otherwise duplicate
 * the text on every run). */
export const PARALLEL_PLAN_PROTOCOL_MARKER = "[mw] 并行优先协议";
export const GOAL_REANCHOR_ENTRY_TYPE = "agent-team-loop:goal-reanchor";
/** Mode-independent PM discipline shared by both PARALLEL_PLAN_PROTOCOL and
 * ROLLING_PLAN_PROTOCOL (vertical slice, spec_goal, pruning, FLOW table). */
const PM_COMMON_PROTOCOL_BEFORE_PLAN = [
    "一个 key 交付一个竖切。先定一条能在目标环境走通的用户路径，再在一页 spec 写可独立验收的结果、下游实际依赖的接口或产物和不超过 5 条 AC，然后写卡。预计超过 10 张卡就在 spec 阶段拆 key，并明确各自验收归属。",
    `在 spec.md 的 §0 写 ### spec_goal，replan 沿用已确认的目标和 AC。${SPEC_GOAL_GUIDANCE}`,
    GOAL_PRUNING_PROTOCOL,
    "先执行最小验证，按观察结果推进。可直接读代码回答的问题由 PM 查证。确需独立调研时用 type: research，每卡写一份独立证据。用户仅要求讨论时按讨论范围回答，缺少授权时说明具体待决事项。",
    "在 design.md 的 Function Flow 写“### 必要功能路径”表，列 | FLOW-001 | 真实入口或触发 | 可观察结果 | 逗号分隔的 VC |，覆盖必要的正常和失败路径。",
];
const PM_COMMON_PROTOCOL_CARD_RULE = "每张卡声明 type，写明首个可验证结果、取得它的命令或操作、可观察结果和命令退出码，并至少经真实入口调用一次；脚本或测试能触达就不拉真机，重型真机留证只在竖切收口做一次。中间 coding 卡只验编译通过、最小正例和必要的破坏性负例（中途取消、目标失效、底层不可用时不得报就绪），防伪留证走宿主工具，非 spec_goal 产品禁止要求自写证据一致性对账脚本。PM 先复核实际 diff，改动涉及异步、取消、绑定或失败态路径时另派独立评审。write_face 覆盖所有编辑目标。research/review 卡的 timeout 至少 30 分钟。修改与自验放在同一卡，图片或截图任务用 type: vision。";
const PM_COMMON_PROTOCOL_TAIL = [
    "只读任务有可核验的进展时，PM 可用 extend_worker_deadline 为本次运行续期一次。",
    "正常接续 key、worker 成功或继续派发现有任务时沿用现有计划，不例行调用 replan_tasks。剩余计划确需变更时 inspect 具体任务，证据未变就复用 issue/snapshot。后继卡走原派发入口。",
    PM_GATE_ROUTING_RULE,
];
/** Upfront full-plan + parallel batch dispatch protocol (mutually exclusive with
 * ROLLING_PLAN_PROTOCOL). A static suffix keeps the PM prompt prefix cacheable. */
export const PARALLEL_PLAN_PROTOCOL = [
    `${PARALLEL_PLAN_PROTOCOL_MARKER}（PM 常驻规则）`,
    "最大并行铁律：凡 depends_on 满足且 write_face 不重叠的就绪卡，同轮并发调用多个 dispatch_worker 一次全派，禁止只派 1 张就停等；research/review 默认全派，coding 按不重叠写面拆卡。",
    ...PM_COMMON_PROTOCOL_BEFORE_PLAN,
    "在 plan.md 用“## 计划裁剪”说明取舍；“## 保留任务”表列 | T-001-slug | 产出 |（注明依赖与并行波次）；“## 闭环覆盖”表为每条 AC/FLOW 列 | ID | 任务 ID 或 existing: evidence/文件 | VC |。复用先实测留证，按 docs/plan-closure.md 写 scope-review.json，过门禁后拆卡。",
    PM_COMMON_PROTOCOL_CARD_RULE,
    ...PM_COMMON_PROTOCOL_TAIL,
].join("\n");
/** Rolling single-task protocol (mutually exclusive with PARALLEL_PLAN_PROTOCOL):
 * preserves all common PM rules while replacing upfront full-plan & parallel
 * batch dispatch with one-task-at-a-time rolling rules and live budget. */
export function buildRollingPlanProtocol(budget) {
    return [
        `${ROLLING_PLAN_PROTOCOL_MARKER}（PM 常驻规则）`,
        ...PM_COMMON_PROTOCOL_BEFORE_PLAN,
        formatRollingPlanSection(budget),
        PM_COMMON_PROTOCOL_CARD_RULE,
        ...PM_COMMON_PROTOCOL_TAIL,
    ].join("\n");
}
/** Build the PM turn system prompt: rolling keys get ROLLING_PLAN_PROTOCOL and
 * upfront/unbound keys get PARALLEL_PLAN_PROTOCOL — strictly mutually exclusive,
 * while both share the common PM discipline. */
export function buildPmRolePrompt(base, agenticdocRoot, key, nowMs) {
    const rollingBudget = key ? readRollingBudget(agenticdocRoot, key, nowMs) : null;
    let withRole = base;
    if (rollingBudget !== null) {
        if (!base.includes(ROLLING_PLAN_PROTOCOL_MARKER)) {
            const block = buildRollingPlanProtocol(rollingBudget);
            withRole = base ? `${base}\n\n${block}` : block;
        }
    }
    else if (!base.includes(PARALLEL_PLAN_PROTOCOL_MARKER)) {
        withRole = base ? `${base}\n\n${PARALLEL_PLAN_PROTOCOL}` : PARALLEL_PLAN_PROTOCOL;
    }
    const withGoal = appendKeyGoal(withRole, agenticdocRoot, key);
    if (!withGoal.includes(UE_BUILD_PROMPT_MARKER)) {
        const ueBuildBlock = buildUeBuildPromptSection(path.dirname(agenticdocRoot));
        if (ueBuildBlock) {
            return withGoal ? `${withGoal}\n\n${ueBuildBlock}` : ueBuildBlock;
        }
    }
    return withGoal;
}
const STEER_NEXT = {
    narrow: "Continue the original deliverables within the prepared main-line scope.",
    split: "Dispatch independent approved work units through dispatch_worker after its claim and write-scope checks.",
    "direct-exec": "Use the current PM window's context. Coordinate all live writers before touching their files.",
    escalate: "Ask the concrete human question identified by the selected basis. Leave the gated work pending.",
};
function controlledPath(root, file) {
    return (!fs.lstatSync(root).isSymbolicLink() &&
        path.resolve(file).startsWith(path.resolve(root) + path.sep) &&
        fs.realpathSync(file) === path.join(fs.realpathSync(root), path.relative(root, file)));
}
function followupWorkerEvidence(doc, workers, key, task) {
    if (!/^[\w-][\w.-]*$/.test(task) || task.includes(".."))
        return undefined;
    const observation = captureDecisionTaskState(workers, key, task);
    if (observation.status === "not-queued" || observation.status === "unknown")
        return undefined;
    const dir = path.join(doc, key, "workers", task);
    const taskFile = path.join(dir, "task.md");
    if (!controlledPath(doc, taskFile) || !controlledPath(doc, path.join(dir, "trace.log")))
        return undefined;
    const progress = readTaskProgress(dir);
    if (!progress ||
        !(progress.startTs || progress.heartbeat || progress.checkpoint || progress.lastAction || progress.endTs))
        return undefined;
    // Persisted observations have a stable version across idle polls. Elapsed
    // wall-clock time changes even when no new worker evidence exists.
    const { startTs, endTs, exitCode, lastAction, checkpoint } = progress;
    const writeFace = extractCardSections(fs.readFileSync(taskFile, "utf8")).extras.find((extra) => extra.title === "写入允许面")?.body;
    return canonicalStateJson({
        task_key: task,
        status: observation.status,
        startTs,
        endTs,
        exitCode,
        lastAction,
        checkpoint,
        lastHeartbeat: progress.heartbeat?.lastTs,
        writeFace,
    });
}
function nonEmptyText(value) {
    return typeof value === "string" && value.trim() !== "" && !value.includes("\0");
}
/** N1/N2/R4: a local child may be rewritten ONLY after RAW duplicate-member
 *  detection, strict shape/source/owner/window/binding checks and a trusted
 *  absence check from the frozen store's shape-only readers. Null
 *  progress/evidence alone is not a history proof. The ONLY permitted changed
 *  fields are `local_ref`, `restricted_executor` and the prior-association
 *  marker in `local_action_evidence`; the new executor comes from a fresh
 *  certificate or the current-window fallback, never from the stored row.
 *  A locator correction MUST carry the old locator forward as coordination
 *  evidence (frozen-store key absence is not host effect-history proof).
 *  Malformed, duplicate, DP-mixed, wrong-owner, executing/unknown and
 *  untrusted evidence-bearing bytes are preserved. */
function strictLocalRecoveryPermitted(input) {
    if (input.rawDuplicate || !input.claimCurrent || !input.sourceCurrent || !input.sharedHistoryCurrent)
        return false;
    const persisted = parseLocalIntentValue(input.persisted);
    if (persisted === undefined)
        return false;
    const desired = input.desired;
    // Non-null evidence is accepted ONLY when it is the prior-association marker
    // this recovery path wrote; an untrusted evidence string must refuse.
    const priorRefs = parsePriorLocalAssociation(persisted.local_action_evidence);
    if (priorRefs === undefined)
        return false;
    const expectedRefs = persisted.local_ref === desired.local_ref ? priorRefs : [...priorRefs, persisted.local_ref];
    const expectedEvidence = expectedRefs.length === 0 ? null : priorLocalAssociationEvidence(expectedRefs);
    if (desired.local_action_evidence !== expectedEvidence)
        return false;
    if (persisted.local_progress !== null ||
        persisted.owner_key !== input.key ||
        persisted.owner_key !== desired.owner_key ||
        desired.owner_key !== input.key ||
        persisted.local_source !== "pm" ||
        desired.local_source !== "pm" ||
        persisted.source !== "local" ||
        desired.source !== "local" ||
        persisted.schema_version !== 1 ||
        desired.schema_version !== 1)
        return false;
    const sameBoundPm = (value) => value.role === "pm" && value.key === input.boundPm.key && value.window_id === input.boundPm.window_id;
    if (!sameBoundPm(persisted.prepared_by) ||
        !sameBoundPm(desired.prepared_by) ||
        input.boundPm.window_id !== input.windowId)
        return false;
    const frozenFields = [
        "schema_version",
        "source",
        "local_source",
        "parent_ref",
        "parent_logical_id",
        "parent_decision_id",
        "parent_matter_version",
        "target_dp",
        "material_version",
        "basis_version",
        "owner_key",
        "task_key",
        "restricted_action",
        "local_progress",
    ];
    if (frozenFields.some((field) => persisted[field] !== desired[field]))
        return false;
    if (!nonEmptyText(persisted.local_ref) ||
        !nonEmptyText(desired.local_ref) ||
        !nonEmptyText(persisted.restricted_executor) ||
        !nonEmptyText(desired.restricted_executor))
        return false;
    if (input.currentExecutor !== undefined) {
        const certificate = input.currentExecutor;
        if (certificate.current !== true ||
            certificate.local_ref !== desired.local_ref ||
            !nonEmptyText(certificate.run_id) ||
            !nonEmptyText(certificate.tool_call_id) ||
            !nonEmptyText(certificate.executor) ||
            certificate.executor !== desired.restricted_executor)
            return false;
    }
    else if (desired.restricted_executor !== input.fallbackExecutor) {
        return false;
    }
    // Existing trusted absence evidence: the frozen store's shape-only readers
    // report no committed local selection/execution for BOTH the old locator and
    // the new locator. This does NOT certify host effect history; a missing
    // interface stays an explicit PM-retained gap.
    const noCommittedHistory = (ref) => {
        try {
            const records = input.readRecords(ref, "pm", desired.task_key);
            return (records.selection_status === "absent" &&
                records.execution_status === "absent" &&
                records.selection === undefined &&
                records.execution === undefined);
        }
        catch {
            return false;
        }
    };
    return noCommittedHistory(persisted.local_ref) && noCommittedHistory(desired.local_ref);
}
/** Register only in a PM window. The tool coordinates a prepared request; the
 * normal task tools and the T10 writer remain the only authorities for work. */
export function registerPmGateFollowup(pi, projectDir, workers, watch, decide = runAskDecision, 
/** Optional host junctions for the discriminated LOCAL follow-up branch.
 *  `submitHandle` supplies the real host-bound offer projection; `host`
 *  supplies the independent runtime execution/result verifier. When either
 *  is absent the local branch fails closed with a precise missing-interface
 *  reason; it never fakes success and never stops the DP branch. */
localHost) {
    const doc = resolveAgenticdocRoot(projectDir);
    const reply = (value) => ({
        content: [{ type: "text", text: JSON.stringify(value) }],
        details: value,
    });
    const refuse = (reason) => reply({ state: "blocked", reason, parent_released: false });
    pi.registerTool({
        name: "pm_gate_followup",
        label: "PM gate follow-up",
        description: "Resume a PM-prepared steer/need_fix gate in the currently claimed key. Supply the prepared material and basis. Use source_card for a task's original text, and action_event only after the already-authorized action was recorded.",
        parameters: Type.Object({
            gate_id: Type.String({ pattern: "^gate-[0-9]+$" }),
            source_card: Type.Optional(Type.String({ description: "Original task card stem within the claimed key" })),
            source_worker: Type.Optional(Type.String({ description: "Existing worker whose progress and write scope inform the PM decision" })),
            task_key: Type.Optional(Type.String({
                description: "Actual task associated with the successor; omit for a task-less PM decision",
            })),
            restricted_action: Type.String({ minLength: 1, maxLength: 128 }),
            material: Type.Record(Type.String(), Type.Unknown()),
            preparation: ASK_DECISION_PARAMETERS.properties.preparation,
            action_event: Type.Optional(Type.String({ description: "An existing T10 executed event id" })),
            request_ref: Type.Optional(Type.String({ description: "The actual successor decision id for the action receipt" })),
            local_ref: Type.Optional(Type.String({ description: "Host-bound local selection ref; selects the local follow-up branch" })),
            sign_material: Type.Optional(Type.Record(Type.String(), Type.Unknown(), {
                description: "Four-part sign-off material for a current offline stage with independent QG",
            })),
        }, { additionalProperties: false }),
        executionMode: "sequential",
        execute: async (_id, params, signal) => {
            const key = claimedPmKey(projectDir, watch.key);
            if (!key || key !== watch.key)
                return refuse("pm-claim-missing");
            const preparation = params.preparation;
            if (!preparation)
                return refuse("successor-not-prepared");
            if (Boolean(params.action_event) !== Boolean(params.request_ref))
                return refuse("action-reference-missing");
            if (!/^gate-\d+$/.test(params.gate_id))
                return refuse("invalid-gate-id");
            const gatePath = path.join(gatesDir(projectDir), `${params.gate_id}.md`);
            const ownerDir = path.join(doc, key);
            const window = windowClaimId();
            const bound = { role: "pm", key, window_id: window };
            const readParent = () => {
                const config = readConfig(projectDir);
                if (claimedPmKey(projectDir, key) !== key ||
                    watch.key !== key ||
                    !config.ok ||
                    !config.config.enabled ||
                    config.config.paused ||
                    config.config.auto_gate_mode !== "live" ||
                    !controlledPath(doc, gatePath))
                    return undefined;
                const gate = parseGateFile(fs.readFileSync(gatePath, "utf8"), gatePath);
                const decision = gate.decision;
                const stageScoped = gate.key === null &&
                    (gate.kind === "stage-confirm" || gate.kind === "stage-close") &&
                    gate.stage !== null &&
                    Number.isSafeInteger(gate.stage) &&
                    gate.stage > 0;
                if (gate.id !== params.gate_id ||
                    (gate.key !== key && !stageScoped) ||
                    !decision ||
                    decision.transport !== "answered" ||
                    (decision.business !== "steer" && decision.business !== "need_fix") ||
                    !decision.decisionRef?.startsWith("dp-gate-approve:") ||
                    !decision.pmNote ||
                    !decision.modelBasis ||
                    (decision.effect !== "not-started" && decision.effect !== "blocked"))
                    return undefined;
                const stageNoteEvent = stageScoped
                    ? `nt:stage-gate:${createHash("sha256")
                        .update(JSON.stringify([
                        key,
                        gate.id,
                        gate.stage,
                        decision.matterRef,
                        decision.substantiveVersion,
                        decision.decisionRef,
                    ]))
                        .digest("hex")}`
                    : undefined;
                return { ...decision, ...(stageNoteEvent ? { stageNoteEvent } : {}) };
            };
            try {
                if (params.local_ref && localHost?.host && localHost.submitHandle && controlledPath(doc, gatePath)) {
                    const gateBytes = fs.readFileSync(gatePath);
                    const gate = parseGateFile(gateBytes.toString("utf8"), gatePath);
                    const decision = gate.decision;
                    if (decision && decision.transport !== "answered" && decision.decisionRef === null) {
                        const stage = localHost.host.stageIdentity();
                        const config = readConfig(projectDir);
                        const gateDigest = createHash("sha256").update(gateBytes).digest("hex");
                        if (!config.ok ||
                            !config.config.enabled ||
                            config.config.paused ||
                            config.config.auto_gate_mode !== "live" ||
                            gate.id !== params.gate_id ||
                            gate.key !== key ||
                            (gate.kind !== "stage-confirm" && gate.kind !== "stage-close") ||
                            (decision.effect !== "not-started" && decision.effect !== "blocked") ||
                            stage?.key !== key ||
                            stage.claimId !== window ||
                            stage.matterRef !== decision.matterRef ||
                            stage.scopeRef !== `${gate.id}.${gateDigest}` ||
                            params.action_event !== undefined ||
                            params.request_ref !== undefined ||
                            params.source_card !== undefined ||
                            params.source_worker !== undefined ||
                            params.task_key !== undefined)
                            return refuse("offline-gate-scope-unbound");
                        const offer = localHost.submitHandle.hostExpectedFor(params.local_ref);
                        const digest = (value) => createHash("sha256").update(canonicalStateJson(value)).digest("hex");
                        if (offer?.identity?.scopeRef !== stage.scopeRef ||
                            offer.stage_matter_ref !== stage.matterRef ||
                            offer.parent_decision_id !== undefined ||
                            offer.material_digest !== digest({ material: params.material, context: null }) ||
                            offer.basis_digest !== digest({ basis_catalog: preparation.basis_catalog }))
                            return refuse("offline-gate-offer-unbound");
                        const { host, submitHandle } = localHost;
                        const localRef = params.local_ref;
                        const readProof = () => {
                            const currentOffer = submitHandle.hostExpectedFor(localRef);
                            const currentConfig = readConfig(projectDir);
                            if (watch.key !== key ||
                                claimedPmKey(projectDir, key) !== key ||
                                !currentConfig.ok ||
                                !currentConfig.config.enabled ||
                                currentConfig.config.paused ||
                                currentConfig.config.auto_gate_mode !== "live" ||
                                // After VERIFY the stage cannot offer new work. The host
                                // only revalidates this already completed, pinned action.
                                ((currentOffer !== undefined || host.stageIdentity() !== undefined) &&
                                    canonicalStateJson(currentOffer ?? null) !== canonicalStateJson(offer)) ||
                                !controlledPath(doc, gatePath) ||
                                !fs.readFileSync(gatePath).equals(gateBytes))
                                return undefined;
                            const execution = host.currentOfflineGateExecution(localRef, { key, source: "pm", claim_id: window }, offer, params.restricted_action);
                            if (!execution || !fs.readFileSync(gatePath).equals(gateBytes))
                                return undefined;
                            return {
                                state: "executed",
                                source: "local",
                                verified_source: "local",
                                local_progress: "verified",
                                ref: execution.local_ref,
                                action: params.restricted_action,
                                evidence: execution.result_ref,
                                gate_id: gate.id,
                                gate_sha256: gateDigest,
                                matter_ref: decision.matterRef,
                                matter_version: decision.substantiveVersion,
                                parent_released: false,
                                run_id: execution.run_id,
                                target_digest: execution.target_digest,
                                qg_refs: execution.qg_refs,
                                qg_sha256: execution.qg_sha256,
                                review_run_id: execution.review_run_id,
                                review_artifact_ref: execution.review_artifact_ref,
                                review_artifact_sha256: execution.review_artifact_sha256,
                                material_sha256: offer.material_digest,
                                basis_sha256: offer.basis_digest,
                            };
                        };
                        const followup = readProof();
                        if (!followup)
                            return refuse("offline-gate-execution-unverified");
                        if (params.sign_material === undefined)
                            return reply(followup);
                        const material = structuredClone(params.sign_material);
                        const signoff = await runOfflineSignoff(projectDir, key, () => {
                            const current = readProof();
                            if (!current)
                                return undefined;
                            return { key, claim_id: window, followup: current, material };
                        }, signal);
                        return reply({ ...followup, signoff });
                    }
                }
                if (params.sign_material !== undefined)
                    return refuse("offline-signoff-requires-local-gate");
                const parent = readParent();
                if (!parent?.decisionRef || !parent.modelBasis || !controlledPath(doc, ownerDir))
                    return refuse("gate-or-authority-unavailable");
                const parentRef = parent.decisionRef;
                const target = parent.business === "steer" ? "dp-pm-steer" : "dp-auto";
                const taskKey = params.task_key ?? null;
                if (taskKey !== null && (!/^[\w-][\w.-]*$/.test(taskKey) || taskKey.includes("..")))
                    return refuse("invalid-task-key");
                const material = { ...params.material };
                let sourcePath;
                let originalTask;
                if (params.source_card) {
                    if (!/^[\w-][\w.-]*$/.test(params.source_card) || params.source_card.includes(".."))
                        return refuse("invalid-source-card");
                    sourcePath = path.join(ownerDir, "tasks", `${params.source_card}.md`);
                    if (!controlledPath(doc, sourcePath))
                        return refuse("unbound-source-card");
                    originalTask = fs.readFileSync(sourcePath, "utf8");
                    if (target === "dp-pm-steer") {
                        const source = extractCardSections(originalTask);
                        Object.assign(material, {
                            task_goal: source.context,
                            task_requirements: source.requirements,
                            task_deliverables: source.deliverables,
                        });
                    }
                }
                const sourceWorker = params.source_worker ??
                    (target === "dp-pm-steer" && "worker_execution" in material ? taskKey : undefined);
                if (params.source_worker || "worker_execution" in material) {
                    if (target !== "dp-pm-steer" || !sourceWorker)
                        return refuse("worker-evidence-unbound");
                    const observations = followupWorkerEvidence(doc, workers, key, sourceWorker);
                    if (!observations)
                        return refuse("worker-evidence-missing");
                    material.worker_execution = observations;
                }
                const validated = validateDecisionMaterial(target, material);
                if (!validated.ok || preparationProblems(target, material, preparation, undefined).length) {
                    return refuse("successor-not-prepared");
                }
                const digest = (data) => createHash("sha256").update(canonicalStateJson(data)).digest("hex");
                const binding = {
                    parent_ref: parent.matterRef,
                    parent_decision_id: parentRef,
                    parent_logical_id: parentRef.slice("dp-gate-approve:".length),
                    parent_matter_version: parent.substantiveVersion,
                    target_dp: target,
                    material_version: digest(material),
                    basis_version: digest(preparation),
                    owner_key: key,
                    task_key: taskKey,
                    restricted_action: params.restricted_action,
                    restricted_executor: `pm:${window}`,
                };
                // Shared authoritative parent/source currentness predicate. The DP
                // branch aliases it below; the local branch calls it at every lock
                // and verifier-await checkpoint instead of trusting a captured snapshot.
                const sourceStillCurrent = () => {
                    const now = readParent();
                    return (now !== undefined &&
                        canonicalStateJson(now) === canonicalStateJson(parent) &&
                        (!sourceWorker ||
                            followupWorkerEvidence(doc, workers, key, sourceWorker) === material.worker_execution) &&
                        (!sourcePath ||
                            (controlledPath(doc, sourcePath) && fs.readFileSync(sourcePath, "utf8") === originalTask)));
                };
                let dir = ownerDir;
                for (const part of ["evidence", "decision-followups"]) {
                    dir = path.join(dir, part);
                    if (!fs.existsSync(dir))
                        fs.mkdirSync(dir, { recursive: true });
                    if (!controlledPath(doc, dir))
                        return refuse("intent-path-unbound");
                }
                // A single path per owner/matter/version across gate ids and labels.
                const file = path.join(dir, `${digest([key, parent.matterRef, parent.substantiveVersion])}.json`);
                // Discriminated LOCAL follow-up (design.md §4.6). A `local_ref` is ONLY
                // a locator to a real committed local selection/execution: never a DP
                // decision id and never authority. The consumer reads the real frozen
                // store records, the current host-bound offer projection and the live
                // claim, and delegates final execution certification to the independent
                // host verifier. A missing junction fails closed with a precise
                // missing-interface reason; this branch NEVER releases the parent gate
                // and NEVER writes to the DP lifecycle ledger.
                if (params.local_ref !== undefined) {
                    if (params.action_event !== undefined || params.request_ref !== undefined)
                        return refuse("local-conflicts-with-action-receipt");
                    const localRef = params.local_ref;
                    if (localRef.length === 0 || localRef.length > 120 || localRef.includes("\0"))
                        return refuse("invalid-local-ref");
                    // F2: the original DP intent keeps `file`; local state is a strict
                    // child under the SAME shared matter lock. Neither source erases
                    // or rewrites the other's truthful bytes.
                    const sharedIntentPath = file;
                    const intentPath = localFollowupSidecarPath(sharedIntentPath);
                    const sharedLockPath = sharedFollowupLockPath(sharedIntentPath);
                    const offerScope = {
                        key,
                        source: "pm",
                        claim_id: window,
                        parent_ref: parent.matterRef,
                        parent_decision_id: parentRef,
                        parent_logical_id: binding.parent_logical_id,
                        parent_matter_version: parent.substantiveVersion,
                        target_dp: target,
                        material_version: binding.material_version,
                        basis_version: binding.basis_version,
                        restricted_action: params.restricted_action,
                    };
                    const executionScope = {
                        key,
                        source: "pm",
                        claim_id: window,
                    };
                    const productionCertificates = localHost?.host !== undefined && localHost.submitHandle !== undefined
                        ? {
                            readTrustedExecutor: (requestedRef) => {
                                if (requestedRef !== localRef)
                                    return undefined;
                                const certificate = localHost.host?.currentExecutionCertificateFor(localRef, executionScope);
                                if (certificate === undefined)
                                    return undefined;
                                return {
                                    current: true,
                                    local_ref: localRef,
                                    run_id: certificate.run_id,
                                    tool_call_id: certificate.tool_call_id,
                                    executor: certificate.executor,
                                };
                            },
                            readCurrentOffer: (requestedRef) => requestedRef === localRef
                                ? localHost.submitHandle?.currentOfferCertificateFor?.(localRef, offerScope)
                                : undefined,
                        }
                        : undefined;
                    const certificates = localHost?.certificates ?? productionCertificates;
                    const executorCertificate = certificates?.readTrustedExecutor(localRef);
                    const localBinding = executorCertificate === undefined
                        ? binding
                        : { ...binding, restricted_executor: executorCertificate.executor };
                    const initialProjection = localHost?.submitHandle?.hostExpectedFor(localRef);
                    const initialProjectionJson = initialProjection === undefined ? null : canonicalStateJson(initialProjection);
                    const initialOfferCertificate = certificates?.readCurrentOffer(localRef);
                    const initialOfferJson = initialOfferCertificate === undefined ? null : canonicalStateJson(initialOfferCertificate);
                    const initialExecutorJson = executorCertificate === undefined ? null : canonicalStateJson(executorCertificate);
                    const readCurrentSource = (_checkpoint) => {
                        if (!sourceStillCurrent())
                            return false;
                        const projection = localHost?.submitHandle?.hostExpectedFor(localRef);
                        if ((projection === undefined ? null : canonicalStateJson(projection)) !== initialProjectionJson)
                            return false;
                        const offer = certificates?.readCurrentOffer(localRef);
                        if ((offer === undefined ? null : canonicalStateJson(offer)) !== initialOfferJson)
                            return false;
                        const executor = certificates?.readTrustedExecutor(localRef);
                        if ((executor === undefined ? null : canonicalStateJson(executor)) !== initialExecutorJson)
                            return false;
                        if (executor !== undefined && executor.executor !== localBinding.restricted_executor)
                            return false;
                        try {
                            const raw = fs.readFileSync(intentPath, "utf8");
                            if (hasDuplicateJsonMembers(raw))
                                return false;
                            const persisted = JSON.parse(raw);
                            if (typeof persisted !== "object" || persisted === null || Array.isArray(persisted))
                                return false;
                            const row = persisted;
                            return (row.local_ref === localRef &&
                                row.local_source === "pm" &&
                                row.owner_key === key &&
                                row.prepared_by !== undefined &&
                                row.prepared_by.window_id === window);
                        }
                        catch {
                            return false;
                        }
                    };
                    const store = new LocalSelectionStore({ agenticdoc_root: doc, key });
                    const readRecords = (ref, source, taskKey) => {
                        const readReq = { source, ref, ...(taskKey === null ? {} : { task_key: taskKey }) };
                        const selection = store.readSelection(readReq);
                        const execution = store.readExecution(readReq);
                        return {
                            selection: selection.status === "ok" ? selection.record : undefined,
                            execution: execution.status === "ok" ? execution.record : undefined,
                            selection_status: selection.status,
                            execution_status: execution.status,
                        };
                    };
                    const createUnlock = await acquireLock(sharedLockPath);
                    try {
                        // N1/N2: validate CURRENT source and the shared failed-DP bytes
                        // UNDER the shared matter lock, BEFORE minting or rewriting an
                        // authoritative child. A parent/config/watch/card/worker drift
                        // while this lock was being waited on must never pin stale facts.
                        const sourceCurrent = sourceStillCurrent();
                        if (!sourceCurrent)
                            return refuse("source-evidence-not-current:create-lock");
                        const readSharedBytes = () => {
                            try {
                                return fs.existsSync(sharedIntentPath) ? fs.readFileSync(sharedIntentPath, "utf8") : null;
                            }
                            catch {
                                return null;
                            }
                        };
                        const sharedBytesBefore = readSharedBytes();
                        if (!fs.existsSync(intentPath)) {
                            const localIntent = {
                                schema_version: 1,
                                source: "local",
                                local_ref: localRef,
                                local_source: "pm",
                                ...localBinding,
                                prepared_by: bound,
                                local_progress: null,
                                local_action_evidence: null,
                            };
                            fs.writeFileSync(intentPath, `${JSON.stringify(localIntent)}\n`, { flag: "wx", mode: 0o600 });
                        }
                        if (!controlledPath(doc, intentPath))
                            return refuse("intent-path-unbound");
                        // N1 SAFE RECOVERY: only a strictly validated, current-owner,
                        // no-progress placeholder may be re-initialized, and ONLY its
                        // locator/executor may change. The executor comes from a
                        // FRESH certificate or the current-window fallback, never the old
                        // stored value. Frozen-store absent records for both locators are
                        // the available trusted absence evidence; that is NOT a host effect
                        // history certificate. Malformed/duplicate/DP-mixed/wrong-owner/
                        // unknown, executing/verified/evidence-bearing rows and shared
                        // failed-DP bytes are preserved without any blind rebinding or
                        // erasure. R4: a locator correction records the old locator as
                        // prior-association coordination evidence in the recovered child.
                        let sidecarRaw;
                        try {
                            sidecarRaw = fs.readFileSync(intentPath, "utf8");
                        }
                        catch {
                            sidecarRaw = undefined;
                        }
                        const sidecarDuplicateMembers = sidecarRaw === undefined || hasDuplicateJsonMembers(sidecarRaw);
                        // H2: duplicated members are ambiguous RAW bytes. JSON.parse would
                        // keep only the last value; refuse BEFORE any parse/locator rewrite
                        // so the original bytes stay untouched.
                        if (sidecarRaw === undefined || sidecarDuplicateMembers)
                            return refuse("local-sidecar-duplicate-members");
                        let persisted;
                        try {
                            persisted = JSON.parse(sidecarRaw);
                        }
                        catch {
                            persisted = undefined;
                        }
                        const persistedRow = parseLocalIntentValue(persisted);
                        const priorRefs = persistedRow === undefined
                            ? []
                            : (parsePriorLocalAssociation(persistedRow.local_action_evidence) ?? []);
                        const oldRef = persistedRow?.local_ref;
                        const carriedRefs = oldRef !== undefined && oldRef !== localRef ? [...priorRefs, oldRef] : priorRefs;
                        const desiredEvidence = carriedRefs.length === 0 ? null : priorLocalAssociationEvidence(carriedRefs);
                        const desired = {
                            schema_version: 1,
                            source: "local",
                            local_ref: localRef,
                            local_source: "pm",
                            ...localBinding,
                            prepared_by: bound,
                            local_progress: null,
                            local_action_evidence: desiredEvidence,
                        };
                        const desiredJson = JSON.stringify(desired);
                        const currentWindow = windowClaimId();
                        const claimCurrent = claimedPmKey(projectDir, key) === key && watch.key === key && currentWindow === window;
                        const currentExecutor = certificates?.readTrustedExecutor(localRef);
                        const sharedHistoryCurrent = readSharedBytes() === sharedBytesBefore;
                        const recoveryPermitted = strictLocalRecoveryPermitted({
                            persisted,
                            desired,
                            boundPm: bound,
                            key,
                            windowId: window,
                            fallbackExecutor: binding.restricted_executor,
                            currentExecutor,
                            claimCurrent,
                            sourceCurrent,
                            sharedHistoryCurrent,
                            rawDuplicate: sidecarDuplicateMembers,
                            readRecords,
                        });
                        if (readSharedBytes() !== sharedBytesBefore)
                            return refuse("shared-followup-history-changed");
                        if (recoveryPermitted && JSON.stringify(persisted) !== desiredJson) {
                            const temporary = `${intentPath}.${process.pid}.${Date.now()}.recover.tmp`;
                            try {
                                fs.writeFileSync(temporary, desiredJson, { flag: "wx", mode: 0o600 });
                                fs.renameSync(temporary, intentPath);
                            }
                            finally {
                                try {
                                    fs.unlinkSync(temporary);
                                }
                                catch {
                                    // The atomic rename consumed the temporary file.
                                }
                            }
                        }
                    }
                    finally {
                        createUnlock();
                    }
                    const hostVerifier = localHost?.host?.adapterHooks().verifyExecution;
                    const readCurrentOwner = () => {
                        const currentProjection = localHost?.submitHandle?.hostExpectedFor(localRef);
                        if (currentProjection === undefined)
                            return undefined; // missing interface -> fail closed
                        const trustedOffer = certificates?.readCurrentOffer(localRef);
                        const parentDecisionId = trustedOffer?.parent_decision_id ?? currentProjection.parent_decision_id;
                        if (parentDecisionId === undefined)
                            return undefined; // no inferred/fallback parent id
                        return {
                            owner_key: key,
                            claim_id: window,
                            window_id: window,
                            unique_active: claimedPmKey(projectDir, key) === key,
                            material_digest: currentProjection.material_digest,
                            basis_digest: currentProjection.basis_digest,
                            parent_decision_id: parentDecisionId,
                        };
                    };
                    const outcome = await verifyLocalFollowupEvidence({
                        intent_path: intentPath,
                        lock_path: sharedLockPath,
                        expected: localBinding,
                        bound_pm: bound,
                        source: "pm",
                        local_ref: localRef,
                        readRecords,
                        readCurrentOwner,
                        readCurrentSource,
                        readTrustedExecutor: () => certificates?.readTrustedExecutor(localRef),
                        readCurrentOffer: () => certificates?.readCurrentOffer(localRef),
                        verifyExecution: async (execution) => {
                            if (hostVerifier === undefined)
                                return undefined; // missing interface -> fail closed
                            let proof;
                            try {
                                proof = await hostVerifier({
                                    key,
                                    source: "pm",
                                    local_ref: localRef,
                                    action_ref: execution.action_ref,
                                    result_ref: execution.result_ref,
                                    executor: execution.executor,
                                    observed_effect: execution.observed_effect,
                                    binding: execution.host_binding,
                                });
                            }
                            catch {
                                return undefined;
                            }
                            if (proof === undefined)
                                return undefined;
                            return {
                                verifier_ref: proof.verifier_ref,
                                target_digest: proof.target_digest,
                                observed_effect: proof.observed_effect,
                                confirmed: proof.effect_state === "known",
                            };
                        },
                    });
                    return reply({ ...outcome, gate_id: params.gate_id, target, source: "local" });
                }
                const unlock = await acquireLock(`${file}.lock`);
                try {
                    if (!fs.existsSync(file)) {
                        if (params.action_event)
                            return refuse("intent-missing");
                        const intent = {
                            schema_version: 1,
                            ...binding,
                            prepared_by: bound,
                            status: "prepared",
                            request_ref: null,
                            answer: null,
                            failure_reason: null,
                        };
                        fs.writeFileSync(file, `${JSON.stringify(intent)}\n`, { flag: "wx", mode: 0o600 });
                    }
                    if (!controlledPath(doc, file))
                        return refuse("intent-path-unbound");
                }
                finally {
                    unlock();
                }
                const common = {
                    intent_path: file,
                    expected: binding,
                    bound_pm: bound,
                    lifecycle: {
                        projectDir,
                        parentEvidence: {
                            pmNote: parent.pmNote,
                            modelBasis: parent.modelBasis,
                            ...(parent.stageNoteEvent ? { stageNoteEvent: parent.stageNoteEvent } : {}),
                        },
                    },
                };
                const stillCurrent = sourceStillCurrent;
                if (params.action_event && params.request_ref) {
                    if (!stillCurrent())
                        return refuse("gate-or-authority-changed");
                    const action = await markDecisionFollowupExecuted({
                        ...common,
                        request_ref: params.request_ref,
                        action_evidence: params.action_event,
                    });
                    return reply({ ...action, gate_id: params.gate_id, target });
                }
                let taskBefore;
                let requestOutcome;
                const outcome = await resumeDecisionFollowup({
                    ...common,
                    observe_task: () => {
                        if (!stillCurrent())
                            return "unknown";
                        if (!taskKey)
                            return "not-queued";
                        taskBefore = captureDecisionTaskState(workers, key, taskKey);
                        return taskBefore.status;
                    },
                    request: async () => {
                        if (!stillCurrent())
                            return { available: false, reason: "unauthorized" };
                        const outcome = await decide({
                            projectDir,
                            key,
                            taskKey,
                            dp: target,
                            initiatorRole: "pm",
                            trigger: params.gate_id,
                            parentDecisionRef: parentRef,
                            material,
                            preparation,
                            taskBefore,
                            signal,
                        });
                        requestOutcome = outcome;
                        if (!stillCurrent())
                            return { available: false, reason: "unauthorized" };
                        if (!outcome.payload.available) {
                            // F2: retain ONLY the frozen native effect facts of this real
                            // reply (never the model text). Missing facts stay unknown.
                            const observed = outcome.observation?.raw;
                            const rawFacts = typeof observed === "object" && observed !== null && !Array.isArray(observed)
                                ? observed
                                : undefined;
                            return {
                                available: false,
                                reason: outcome.payload.unavailable,
                                effect_facts: {
                                    attempts: rawFacts?.attempts,
                                    transport_attempts: rawFacts?.transport_attempts,
                                    business_decisions: rawFacts?.business_decisions,
                                    replayed: rawFacts?.replayed,
                                },
                            };
                        }
                        const answer = outcome.payload.selection?.id;
                        return answer
                            ? { available: true, request_ref: outcome.payload.decision_id, answer }
                            : { available: false, reason: "bad-response" };
                    },
                });
                if (!stillCurrent())
                    return refuse("gate-or-authority-changed");
                // No model task/run/claim is promoted here. source_card is an exact
                // locator into the host's dispatch observations, independently from
                // the DP envelope's deliberately task-less meta.task_key.
                let submitOffer;
                // F2/P1-02: a FRESH failure and a later duplicate ingress must share ONE
                // conservative effect verdict. Missing/effect-bearing/unknown facts are
                // never recovery evidence — on the first reply exactly as on a re-read of
                // the retained row — and `disabled` keeps its own separate semantics. The
                // verdict comes from our own real reply or the retained+corroborated
                // facts, never from the reason string.
                const failureEffect = outcome.state === "failed" && outcome.reason !== "disabled" ? outcome.failure_effect : undefined;
                if (outcome.state === "failed" &&
                    !params.action_event &&
                    sourcePath &&
                    localHost?.host &&
                    localHost.submitHandle?.runtimeHost === localHost.host &&
                    (requestOutcome !== undefined ||
                        (outcome.duplicate &&
                            (outcome.reason === "disabled" ||
                                failureEffect === "known-no-effect" ||
                                failureEffect === "unknown")))) {
                    const host = localHost.host;
                    const sourceInput = { key, claimId: window, cardPath: `tasks/${params.source_card}.md` };
                    const source = host.readPmDispatchSource(sourceInput);
                    if (source.ok && source.value.identity !== undefined) {
                        const identity = source.value.identity;
                        const parentGateBytes = fs.readFileSync(gatePath, "utf8");
                        const configSignature = () => canonicalStateJson({
                            autopilot: readConfig(projectDir),
                            decide: readRealDecideConfigFacts(target, projectDir),
                        });
                        const revalidate = () => {
                            try {
                                const current = host.readPmDispatchSource(sourceInput);
                                return {
                                    identity,
                                    configSignature: configSignature(),
                                    hostSignature: current.ok ? current.value.signature : "unavailable",
                                    trustedStop: !current.ok ||
                                        !sourceStillCurrent() ||
                                        fs.readFileSync(gatePath, "utf8") !== parentGateBytes ||
                                        !decisionFollowupParentCurrent(common.lifecycle, binding, bound),
                                };
                            }
                            catch {
                                return {
                                    identity,
                                    configSignature: "unavailable",
                                    hostSignature: "unavailable",
                                    trustedStop: true,
                                };
                            }
                        };
                        submitOffer = localHost.submitHandle.prepareOffer({
                            dp: target,
                            identity,
                            matterRef: source.value.matterRef,
                            material,
                            preparation,
                            parentDecisionId: parentRef,
                            parentJoin: {
                                decision_id: parentRef,
                                logical_id: binding.parent_logical_id,
                                matter_ref: parent.matterRef,
                                matter_version: parent.substantiveVersion,
                            },
                            feedbackEffectUnknown: requestOutcome?.decision_feedback?.effect_state === "unknown" || failureEffect === "unknown",
                            revalidate,
                        }).metadata;
                        // F2 negative: an unknown/missing effect fact is NOT recovery
                        // evidence — on the first reply as on a re-read. The same matter's offer
                        // keeps the sticky unknown marker above, so its commit stays refused;
                        // this ingress reports a refusal (with BOTH the host's own gap and the
                        // effect gap) instead of a fabricated submittable offer.
                        if (failureEffect === "unknown" && submitOffer !== undefined) {
                            const gaps = [...(submitOffer.gaps ?? [])];
                            if (!gaps.includes("effect-unknown-no-replay"))
                                gaps.push("effect-unknown-no-replay");
                            submitOffer = { ...submitOffer, submittable: false, gaps };
                        }
                    }
                    else
                        submitOffer = {
                            submittable: false,
                            submit_tool: "submit_decision_handoff",
                            gaps: source.ok ? ["host.identity"] : source.gaps,
                        };
                }
                const branch = outcome.answer;
                const choiceBasis = preparation.basis_catalog.find((item) => item.id === outcome.basis_id)?.text;
                const next = target === "dp-pm-steer" && branch && Object.hasOwn(STEER_NEXT, branch)
                    ? STEER_NEXT[branch]
                    : undefined;
                return reply({
                    ...outcome,
                    gate_id: params.gate_id,
                    target,
                    pm_note: parent.pmNote,
                    parent_model_basis: parent.modelBasis,
                    ...(submitOffer === undefined ? {} : { submit_offer: submitOffer }),
                    ...(outcome.state === "answered" && choiceBasis ? { selected_basis: choiceBasis } : {}),
                    ...(next ? { next } : {}),
                });
            }
            catch {
                return refuse("gate-evidence-unavailable");
            }
        },
    });
}
export function pmActivate(pi, projectDir = process.cwd(), host, submitHandle) {
    const agenticdocRoot = resolveAgenticdocRoot(projectDir);
    const workerStore = new WorkerStore(agenticdocRoot);
    const ackStore = new AckStore(agenticdocRoot);
    const indexStore = new IndexStore(agenticdocRoot);
    // Per-window watch state: the key THIS window explicitly executes (set via
    // /mw-watch or /pm-key switch|new). Worker summaries and the bottom progress
    // widget are scoped to it — replacing the old global active-keys matching
    // that made every window notify about every active key.
    const watch = { key: undefined };
    // Every successful PM-window write is journaled for the key's change set.
    // Registration is PM-only: worker windows keep their own trace.log records.
    registerPmWriteJournal(pi, projectDir, () => watch.key);
    const ui = { ctx: undefined };
    const refreshWatch = (ctx) => {
        if (!watch.key) {
            setWatchWidget(ctx, undefined);
            return;
        }
        setWatchWidget(ctx, renderWatchLines(indexStore, workerStore, ackStore, agenticdocRoot, watch.key, watch.dispatchedTaskKeys));
    };
    // Register commands and tools during loading (safe — not action methods)
    registerPmKeyCommands(pi, indexStore, watch, refreshWatch, agenticdocRoot);
    registerPmSaveCommand(pi, indexStore, workerStore, watch, agenticdocRoot);
    registerMwCommands(pi, projectDir, workerStore, ackStore, watch, agenticdocRoot, undefined, indexStore);
    registerMwTools(pi, projectDir);
    registerAdvancePhaseTool(pi, projectDir, indexStore);
    registerWorkerTools(pi, workerStore, ackStore, indexStore, agenticdocRoot, watch, projectDir, undefined, undefined, undefined, host);
    registerPmGateFollowup(pi, projectDir, workerStore, watch, undefined, { submitHandle, host });
    registerSwitchKeyTool(pi, indexStore, watch, refreshWatch, agenticdocRoot);
    registerWorkerCommands(pi, workerStore, indexStore, agenticdocRoot, watch, projectDir);
    // RAG tool surface (D-002): registration is structural — an empty enabled
    // set registers nothing and probes nothing. A broken config must not take
    // the whole PM window down (dispatch is gated separately in ui-bridge).
    try {
        registerRagTools(pi, projectDir);
    }
    catch (err) {
        console.error(`[mw] rag tools disabled: ${err instanceof Error ? err.message : String(err)}`);
    }
    // run-detached surface (D-005): registered in BOTH activate paths (the
    // registerRagTools precedent) so PM and worker windows can dispatch
    // background commands; the worker allowlist gate decides visibility.
    try {
        registerRunDetachedTool(pi, projectDir);
    }
    catch (err) {
        console.error(`[mw] run-detached disabled: ${err instanceof Error ? err.message : String(err)}`);
    }
    registerWatchCommand(pi, watch, refreshWatch, indexStore);
    // Autopilot console (T-15): /autopilot status|gates|gate|timeline|enable|
    // disable|pause|resume|roadmap — stateless, file-derived (D-005).
    registerAutopilotCommands(pi, projectDir);
    // Dispatch model chain, main-window side (mw-dispatch-models): record this
    // window's model for worker inheritance and apply a configured `main` role.
    registerMainWindowModel(pi);
    // Hard gate: pm-state.md's '- Phase:' / '- Claim-Id:' interface lines are
    // script-owned (advance_phase.py / update_index.py). Hand-editing them is
    // how phase gates get bypassed (mw-worker-timeout-convergence: pm-state
    // hand-set to EXECUTE while _index.parallel stayed at SPEC), so the edit is
    // blocked at the tool layer and the agent is pointed at the script.
    registerPmStateGuard(pi, projectDir, agenticdocRoot);
    registerRollingGuard(pi, {
        projectDir,
        agenticdocRoot,
        workerStore,
        getWatchKey: () => watch.key,
    });
    let pendingCompactReanchor = false;
    pi.on("session_compact", () => {
        pendingCompactReanchor = true;
    });
    // Parallel-first protocol (mw-parallel-protocol) vs Rolling protocol:
    // rolling keys inject ROLLING_PROTOCOL (suppressing PARALLEL_PROTOCOL);
    // upfront/unbound keys keep PARALLEL_PROTOCOL. Appending preserves what
    // other extensions chained in before us.
    pi.on("before_agent_start", (event) => {
        const base = typeof event.systemPrompt === "string" ? event.systemPrompt : "";
        const key = watch.key ? claimedPmKey(projectDir, watch.key) : undefined;
        const systemPrompt = buildPmRolePrompt(base, agenticdocRoot, key);
        let message;
        if (pendingCompactReanchor) {
            pendingCompactReanchor = false;
            const anchor = formatKeyGoalReanchor(agenticdocRoot, key);
            if (anchor) {
                message = { customType: GOAL_REANCHOR_ENTRY_TYPE, content: anchor, display: false };
            }
        }
        if (systemPrompt !== base || message) {
            return {
                ...(systemPrompt !== base ? { systemPrompt } : {}),
                ...(message ? { message } : {}),
            };
        }
    });
    // Start worker status poll loop (setInterval is safe; displaySummary inside fires later)
    const pollHandle = startWorkerPollLoop(pi, workerStore, ackStore, indexStore, agenticdocRoot, watch, ui, POLL_INTERVAL_MS, (key, taskKey) => host?.consumeTerminalLocalReview(key, taskKey));
    // Session teardown stops the loop (review m3): a fresh runtime re-runs
    // pmActivate and starts a new one, so this only removes the zombie that
    // would keep ticking against a disposed context after /reload or session
    // replacement. It also stops the autopilot monitor panel (AC-018/VC-023):
    // the next session_start re-arms it via autoStartMonitor, so the panel is
    // never left pointing at a disposed ctx (and no interval leaks). stopMonitor
    // is a no-op when no panel is active — it never clears non-active state.
    pi.on("session_shutdown", () => {
        clearInterval(pollHandle);
        stopMonitor();
    });
    // After each agent turn, scan for new task.md files and dispatch them (AC-030).
    // Undocumented keys are skipped and reported once per session (docs gate).
    // Gate broadcast is scoped to this window's watched key (AC-011). The SCAN
    // is global and read-only (T-19): the write right covers this window's key,
    // `_scratch`, and ORPHANED keys (claim-free repair).
    const docGateWarned = new Set();
    // Dispatch alarms are once per kind per session for the REFUSAL kinds: a
    // queue that stays broken must not append a ledger row or wake the PM on
    // every settled turn. `orphaned-keys` is deduped per KEY inside the scan
    // (`orphanedWarned`), so a newly orphaned key is still reported immediately
    // while a key that stays orphaned is not re-reported every turn.
    const dispatchAlarmsSeen = new Set();
    const deliveredRefusals = new Set();
    const orphanedWarned = new Set();
    // T-22: `out-of-scope` notice dedup is per KEY (not per kind): a key left
    // unregistered with undispatched work must be reported once per session, not
    // on every settled turn, while a DIFFERENT key can still surface later.
    const unregisteredWarned = new Set();
    pi.on("agent_settled", () => {
        dispatchNewTasks(workerStore, agenticdocRoot, {
            warnedKeys: docGateWarned,
            onDocGate: makeScopedDocGateNotifier(pi, watch),
            scope: "pm",
            watchedKey: watch.key,
            orphanedWarned,
            // Per-task write-face refusals are recorded by the scan itself (one
            // ledger row each, never deduped); this only delivers the human alert.
            onRefusal: (text) => {
                if (deliveredRefusals.has(text))
                    return;
                deliveredRefusals.add(text);
                deliverPmAlert(pi, text);
            },
            onDispatchObserved: (facts) => {
                host?.registerPmDispatch(facts);
            },
            unregisteredWarned,
            // AC-022 (T-20): the product decides. A candidate whose own run.json
            // already ended (or is still live) is refused before any queue write;
            // `supersedes:` in task.md is the only way to replace a finished run, and
            // the replaced directory is never touched. Every read is best-effort
            // ("no information" ⇒ pre-T-20 behaviour, zero backfill).
            runVerdict: (task) => evaluateRunIdentity({
                taskDir: task.taskDir,
                readTaskContent: task.readTaskContent,
                resolveTaskDir: (key) => {
                    const dir = path.join(path.dirname(task.taskDir), key);
                    return fs.existsSync(dir) ? dir : undefined;
                },
            }),
            onAlarm: (alarm) => {
                // The per-kind gate is for refusals only; a notice (`orphaned-keys`)
                // is already deduped per key by the scan and must still reach the PM
                // when a DIFFERENT key becomes orphaned later in the session.
                if (!isNoticeDispatchAlarm(alarm.kind)) {
                    if (dispatchAlarmsSeen.has(alarm.kind))
                        return;
                    dispatchAlarmsSeen.add(alarm.kind);
                }
                recordDispatchAlarm(agenticdocRoot, alarm);
                deliverPmAlert(pi, formatDispatchAlarm(alarm));
            },
        }).catch(() => {
            // Dispatch errors are non-fatal — PM loop continues
        });
    });
    // Spec-write auto-takeover: tool_execution_end carries no args, so correlate
    // them with the args captured on tool_execution_start via toolCallId. Only
    // write/edit calls are tracked; the map entry is consumed on end.
    const pendingToolArgs = new Map();
    pi.on("tool_execution_start", (event) => {
        if (event.toolName === "write" || event.toolName === "edit") {
            pendingToolArgs.set(event.toolCallId, { toolName: event.toolName, args: event.args });
        }
    });
    // Evidence-review notices fire once per (key, phase) per session.
    const evidenceReviewNotified = new Set();
    pi.on("tool_execution_end", (event, ctx) => {
        const pending = pendingToolArgs.get(event.toolCallId);
        pendingToolArgs.delete(event.toolCallId);
        if (!pending || event.isError)
            return;
        const target = docWriteTarget(pending.toolName, pending.args, projectDir, agenticdocRoot);
        if (target) {
            autoTakeOverFromDoc(pi, indexStore, watch, refreshWatch, target.key, target.doc, agenticdocRoot, ctx).catch(() => {
                // Takeover failures (e.g. lock contention) must never disturb the turn
            });
            // Phase-doc write with its evidence already present → notice that the
            // doc's claims can be re-reviewed against the notes (plan has no
            // evidence phase). A notice, never an injected instruction.
            if (target.doc !== "plan.md") {
                evidenceReviewNotice(ctx, target.key, target.doc === "spec.md" ? "spec" : "design", agenticdocRoot, evidenceReviewNotified);
            }
            return;
        }
        // Research-note write: not a claim signal, but it may complete the
        // evidence set for an already-written phase doc → review notice.
        const ev = evidencePhaseFromWrite(pending.toolName, pending.args, projectDir, agenticdocRoot);
        if (ev) {
            evidenceReviewNotice(ctx, ev.key, ev.phase, agenticdocRoot, evidenceReviewNotified);
        }
    });
    // Defer action method calls to after runner.initialize() (session_start fires post-init)
    pi.on("session_start", async (_event, ctx) => {
        if (host !== undefined && submitHandle?.runtimeHost !== host)
            console.error("[mw] PM submit handle is not bound to this window's runtime host; controlled writes fail closed");
        // Capture the UI context so the poll loop can render the bottom widget.
        ui.ctx = ctx;
        // Autopilot progress panel: auto-show for enabled projects so a stalled
        // key is visible without anyone running a command (mw-autopilot-stall-feedback
        // AC-008). An explicit /autopilot monitor off suppresses it for this session.
        autoStartMonitor(ctx, projectDir);
        // Resume the watched key this session had before restart/resume.
        await restoreWatch(pi, watch, indexStore, workerStore, ackStore, agenticdocRoot, ctx);
        // Auto-init project if it hasn't been initialized yet. Gate on .agenticdoc
        // (the project marker mw init creates), NOT on a project-local bundle copy:
        // the extension is now installed GLOBALLY (mw setup), so no project-local
        // bundle exists and checking for one would re-run init on every session.
        const initialized = fs.existsSync(path.join(projectDir, ".agenticdoc"));
        if (!initialized) {
            const result = initMw(projectDir);
            if (result.ok) {
                displaySummary(pi, "[mw] Project initialized — .agenticdoc/ .mw/ .pi/extensions/ created.");
            }
            else {
                displaySummary(pi, `[mw] Init failed: ${result.error}`);
                return;
            }
        }
        const gate = inspectPlanGate(projectDir);
        if (!gate.ok)
            ctx.ui.notify(gate.output, "warning");
        // Auto-start mw background service if not already running.
        // After spawning, poll for the PID file so the agent's first turn doesn't
        // race against Python startup and falsely report mw as not running.
        // Stability window: the PID must stay alive for 3s — mw serve can die
        // right after startup (route precheck failure) and the old check would
        // report a false "started" in that window (mw-dispatch-reliability AC-005).
        const mwStatus = getMwStatus(projectDir);
        if (!mwStatus.running) {
            const started = startMw(projectDir);
            if (started) {
                const confirmed = await waitForMwStart(projectDir, 8000);
                displaySummary(pi, confirmed
                    ? "[mw] Background service started."
                    : "[mw] Background service 启动未确认（可能预检失败或仍在启动）——运行 /mw doctor 诊断。");
            }
            else {
                displaySummary(pi, "[mw] Could not find mw.py — run `mw start --project=.` manually.");
            }
        }
        else {
            // Stale-serve detection: a serve started before the current mw code
            // silently misses features (e.g. conductor supervision) — surface it
            // instead of letting /autopilot enable promise a conductor that never
            // spawns.
            const stale = serveStaleness(projectDir);
            if (stale?.stale) {
                displaySummary(pi, `[mw] serve (PID ${mwStatus.pid}) is running stale code — ${stale.detail}. Run /mw restart.`);
            }
        }
        // The project goal is the north-star every key/spec derives from.
        // Do NOT fabricate a placeholder — if it isn't established yet, softly
        // guide the user into the goal brainstorm workflow (/goal). An
        // established goal (or a legacy goal.md with content) is left untouched.
        // Headless sessions skip the goal nudge (see nudgeGoalUnestablished).
        nudgeGoalUnestablished(pi, agenticdocRoot, ctx.hasUI);
    });
}
//# sourceMappingURL=pm-orchestrator.js.map