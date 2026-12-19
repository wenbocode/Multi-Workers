import { spawnSync } from "node:child_process";
import * as fs from "node:fs";
import * as path from "node:path";
import { Type } from "typebox";
import { formatKeyGoalReanchor } from "../shared/key-goal.js";
import { findMwPy, PYTHON_EXE } from "../shared/mw-runner.js";
import { agenticdocRoot } from "../shared/paths.js";
import { parseCardDependsOn } from "./parallel-frontier.js";
export function requestReplan(project, args) {
    const mw = findMwPy();
    if (!mw)
        return { ok: false, reason: "MW Python installation is unavailable" };
    const child = spawnSync(PYTHON_EXE, ["-B", "-X", "utf8", path.join(path.dirname(mw), "replan_tasks.py")], {
        input: JSON.stringify({ ...args, project }),
        encoding: "utf8",
        windowsHide: true,
        timeout: 30000,
        maxBuffer: 8 * 1024 * 1024,
    });
    if (child.status !== 0)
        return { ok: false, reason: child.error?.message ?? child.stderr.trim() };
    try {
        const answer = JSON.parse(child.stdout);
        if (typeof answer === "object" && answer !== null && "ok" in answer)
            return { ...answer };
    }
    catch {
        // Incomplete responses must not admit a managed successor.
    }
    return { ok: false, reason: "invalid replan response" };
}
function cardDeclaresDependsOn(keyDir, card) {
    if (!card || !card.startsWith("tasks/"))
        return false;
    try {
        const text = fs.readFileSync(path.join(keyDir, card), "utf8");
        return parseCardDependsOn(text).length > 0;
    }
    catch {
        return false;
    }
}
export function validateContextRefsViaPython(project, ownerKey, refs) {
    if (refs === undefined || refs.length === 0)
        return { ok: true, refs: [] };
    const result = requestReplan(project, {
        operation: "validate-context-refs",
        key: ownerKey,
        context_refs: refs,
    });
    if (result.ok === true && Array.isArray(result.refs)) {
        return {
            ok: true,
            refs: result.refs.filter((item) => typeof item === "string"),
        };
    }
    return { ok: false, reason: String(result.reason ?? "context-refs-invalid: validation unavailable") };
}
export function replanAdmissionWithEnvelope(project, key, task, card, hash, hasFailure, supersedes) {
    const keyDir = path.join(project, ".agenticdoc", key);
    if (!hasFailure &&
        !cardDeclaresDependsOn(keyDir, card) &&
        !fs.existsSync(path.join(keyDir, "spec.md")) &&
        !fs.existsSync(path.join(keyDir, "scope-review.json")) &&
        !fs.existsSync(path.join(keyDir, "evidence", "replan")))
        return {};
    const result = requestReplan(project, {
        operation: "admission",
        key,
        task,
        card,
        card_hash: hash,
        supersedes,
        include_envelope: true,
    });
    if (result.ok !== true) {
        const reason = String(result.reason ?? "replan admission unavailable");
        const detail = typeof result.detail === "string" && result.detail.trim() ? result.detail : undefined;
        return { reason, detail };
    }
    const rawEnv = result.envelope;
    if (typeof rawEnv !== "object" || rawEnv === null)
        return {};
    const env = rawEnv;
    const upstreamRuns = Array.isArray(env.upstream_runs)
        ? env.upstream_runs.filter((item) => typeof item === "object" &&
            item !== null &&
            typeof item.card === "string" &&
            typeof item.run_id === "string")
        : [];
    const replanSourceRun = typeof env.replan_source_run === "string" && env.replan_source_run.trim()
        ? env.replan_source_run.trim()
        : undefined;
    const rawCorrection = env.in_card_correction;
    const inCardCorrection = typeof rawCorrection === "object" &&
        rawCorrection !== null &&
        typeof rawCorrection.attempt === "number" &&
        typeof rawCorrection.source_task === "string" &&
        typeof rawCorrection.correction === "string"
        ? {
            attempt: rawCorrection.attempt,
            max_attempts: typeof rawCorrection.max_attempts === "number"
                ? rawCorrection.max_attempts
                : 2,
            source_task: rawCorrection.source_task,
            correction: rawCorrection.correction,
        }
        : undefined;
    return { envelope: { upstreamRuns, replanSourceRun, ...(inCardCorrection ? { inCardCorrection } : {}) } };
}
export function replanAdmission(project, key, task, card, hash, hasFailure, supersedes) {
    return replanAdmissionWithEnvelope(project, key, task, card, hash, hasFailure, supersedes).reason;
}
const unit = Type.Object({
    id: Type.String({ description: "Fresh task card stem under this key" }),
    markdown: Type.String({
        description: "Complete original dispatch card with type and positive timeout headers and role-specific sections",
    }),
    depends_on: Type.Array(Type.String()),
    resources: Type.Optional(Type.Array(Type.String(), {
        description: "Exclusive resources; [] explicitly declares none; omitted is unknown",
    })),
    covers: Type.Array(Type.String({ description: "Required AC, FLOW or VC ID carried by this unit" })),
    reuse: Type.String(),
    first_check: Type.String(),
    expected: Type.String(),
});
export function registerReplanTool(pi, project, claim) {
    pi.registerTool({
        name: "replan_tasks",
        label: "Replan remaining tasks",
        description: "Replan when remaining work must change, a retry is refused by replan-required, or the user requests replanning. Inspect the specific task and reuse issue/snapshot until source evidence changes. Routine resume and successful completion follow the existing plan. Key inventory defaults to a bounded issues page and counts. Request section/offset only as needed. Preview the proposed change, then apply the frozen plan. " +
            "Apply split, narrow and direct-exec directly as the PM, with acceptance evidence for completed takeover work. A decision_id is optional for these actions. Escalate requires a matching dp-pm-steer decision_id. When preparing a steering decision, use preview.basis_id and omit DP task_key for an unstarted card. For a started card use facts.task. When applying escalations or decision-backed takeovers, first perform the action and pass its executed decision_receipt event_id as action_evidence. Schedule reorders existing independent work. " +
            "For changed historical deadline evidence, use inspect_deadline_recovery with card and exact parent run, review the observed differences, then authorize_deadline_recovery with the same card, parent, snapshot and recovery_reason. Dispatch an approved ordinary successor with its card timeout. A successor that declares a fixed child budget uses a fresh PM stage allocation. " +
            "Three tiers: L0 normal resume, worker success and existing ready cards follow the current plan without replan_tasks; L1 (in-card execution loop, when plan assumptions still hold): use operation=authorize_in_card_retry (up to 2 bounded local fix attempts per frozen card, excluding infrastructure retries) with a concise correction note to re-dispatch the SAME frozen card under a fresh task key without creating new cards, or use plan.action=amend once to fix card text typos while keeping headers, write face, acceptance command, covers and dependencies unchanged. L2 (plan revision, only when reality invalidates a plan assumption or L1 retries are exhausted): use narrow/split (and a dp-pm-steer decision for escalate), record invalidated_assumption, and split only vertically by distinct AC/FLOW deliverables (never slice one target horizontally into serial prep->review->runtime cards).",
        parameters: Type.Object({
            operation: Type.Union([
                Type.Literal("inspect"),
                Type.Literal("authorize_in_card_retry"),
                Type.Literal("preview"),
                Type.Literal("apply"),
                Type.Literal("inspect_deadline_recovery"),
                Type.Literal("authorize_deadline_recovery"),
            ]),
            key: Type.String(),
            task: Type.Optional(Type.String({
                description: "Queue task key or original card stem; omit for key inventory. Inspect returns status, acceptance, issue/snapshot and project-relative evidence_refs. Use read on those paths only when needed.",
            })),
            section: Type.Optional(Type.Union([Type.Literal("issues"), Type.Literal("cards"), Type.Literal("workers"), Type.Literal("applied_plans")], { description: "Key inventory list to page; default issues. Counts cover all lists." })),
            offset: Type.Optional(Type.Integer({ minimum: 0, description: "Inspect page offset; default 0" })),
            limit: Type.Optional(Type.Integer({ minimum: 1, maximum: 50, description: "Inspect page size; default 20" })),
            issue: Type.Optional(Type.String()),
            snapshot: Type.Optional(Type.String()),
            correction: Type.Optional(Type.String({
                description: "Concise local defect correction note for authorize_in_card_retry (keeps frozen card scope/write_face/AC unchanged)",
            })),
            card: Type.Optional(Type.String({ description: "Frozen tasks/<card>.md for deadline recovery" })),
            parent: Type.Optional(Type.String({ description: "Exact timed-out worker run ID for deadline recovery" })),
            recovery_reason: Type.Optional(Type.String({ description: "Why the reviewed historical recovery is valid" })),
            version: Type.Optional(Type.String()),
            decision_id: Type.Optional(Type.String()),
            action_evidence: Type.Optional(Type.String()),
            plan: Type.Optional(Type.Object({
                action: Type.Union([
                    Type.Literal("split"),
                    Type.Literal("narrow"),
                    Type.Literal("amend"),
                    Type.Literal("direct-exec"),
                    Type.Literal("escalate"),
                    Type.Literal("schedule"),
                ]),
                reason: Type.String(),
                invalidated_assumption: Type.Optional(Type.String({
                    description: "Which original plan assumption was invalidated by new facts, motivating this L2 route change",
                })),
                retained: Type.Optional(Type.Record(Type.String(), Type.String({
                    description: "Existing tasks/<card>.md owning the ID, or evidence/<file>.md recording its PASS",
                }))),
                ready_existing: Type.Optional(Type.Array(Type.String())),
                units: Type.Array(unit),
            })),
        }),
        executionMode: "sequential",
        async execute(_id, params) {
            const result = requestReplan(project, { ...params, claim: claim() });
            const content = [{ type: "text", text: JSON.stringify(result) }];
            if (params.operation === "inspect" || params.operation === "preview") {
                const anchor = formatKeyGoalReanchor(agenticdocRoot(project), params.key);
                if (anchor)
                    content.push({ type: "text", text: anchor });
            }
            return { content, details: result };
        },
    });
}
//# sourceMappingURL=replan.js.map