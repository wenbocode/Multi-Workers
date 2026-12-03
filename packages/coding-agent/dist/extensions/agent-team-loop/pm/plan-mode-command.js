import { randomUUID } from "node:crypto";
import * as fs from "node:fs";
import * as path from "node:path";
import { keyNameRefusal } from "../shared/index-store.js";
import { formatRollingBudgetLine, planModeConfigPath, readPlanModeJson, readRollingBudget, } from "../shared/rolling-budget.js";
export const PLAN_MODE_USAGE = "Usage: /mw plan [show] | /mw plan rolling [--next manual|auto] [--max-tasks <N>] [--max-min <M>] | /mw plan upfront";
const PLAN_HEADER_LINE_RE = /^\s*(?:>\s*|-\s*)?(plan[_-]mode|plan[_-]next|rolling[_-]max[_-]tasks|rolling[_-]max[_-]duration[_-]min)\s*[:：]/i;
const H2_OR_DEEPER_RE = /^#{2,6}\s+/;
const H1_RE = /^#\s+\S/;
const FENCE_RE = /^ {0,3}(`{3,}|~{3,})(.*)$/;
function parsePositiveInt(raw, flag) {
    const trimmed = raw.trim();
    const parsed = Number.parseInt(trimmed, 10);
    if (!Number.isInteger(parsed) || parsed < 1 || String(parsed) !== trimmed) {
        return `Invalid ${flag} value '${raw}' (expected integer >= 1).`;
    }
    return parsed;
}
export function parsePlanModeArgs(rawArgs) {
    const tokens = rawArgs.trim().split(/\s+/).filter(Boolean);
    if (tokens.length === 0 || tokens[0].toLowerCase() === "show") {
        if (tokens.length > 1)
            return { ok: false, error: PLAN_MODE_USAGE };
        return { ok: true, action: "show" };
    }
    const sub = tokens[0].toLowerCase();
    if (sub === "upfront") {
        if (tokens.length > 1)
            return { ok: false, error: PLAN_MODE_USAGE };
        return { ok: true, action: "upfront" };
    }
    if (sub !== "rolling") {
        return { ok: false, error: PLAN_MODE_USAGE };
    }
    let planNext;
    let maxTasks;
    let maxDurationMin;
    for (let i = 1; i < tokens.length; i++) {
        const tok = tokens[i];
        let flag = tok;
        let value;
        const eq = tok.indexOf("=");
        if (eq > 0) {
            flag = tok.slice(0, eq);
            value = tok.slice(eq + 1);
        }
        if (flag === "--next") {
            const val = value ?? tokens[++i];
            if (!val)
                return { ok: false, error: "Missing value for --next (manual|auto)." };
            const lower = val.toLowerCase();
            if (lower !== "manual" && lower !== "auto") {
                return { ok: false, error: `Invalid --next value '${val}' (expected manual|auto).` };
            }
            planNext = lower;
        }
        else if (flag === "--max-tasks") {
            const val = value ?? tokens[++i];
            if (!val)
                return { ok: false, error: "Missing value for --max-tasks." };
            const parsed = parsePositiveInt(val, "--max-tasks");
            if (typeof parsed === "string")
                return { ok: false, error: parsed };
            maxTasks = parsed;
        }
        else if (flag === "--max-min") {
            const val = value ?? tokens[++i];
            if (!val)
                return { ok: false, error: "Missing value for --max-min." };
            const parsed = parsePositiveInt(val, "--max-min");
            if (typeof parsed === "string")
                return { ok: false, error: parsed };
            maxDurationMin = parsed;
        }
        else {
            return { ok: false, error: `Unknown flag '${tok}'. ${PLAN_MODE_USAGE}` };
        }
    }
    return {
        ok: true,
        action: "rolling",
        ...(planNext !== undefined ? { planNext } : {}),
        ...(maxTasks !== undefined ? { maxTasks } : {}),
        ...(maxDurationMin !== undefined ? { maxDurationMin } : {}),
    };
}
function splitPlanHeaderAndBody(text) {
    const eol = text.includes("\r\n") ? "\r\n" : "\n";
    const lines = text.split(/\r?\n/);
    let fence = "";
    let splitIdx = lines.length;
    for (let i = 0; i < lines.length; i++) {
        const line = lines[i];
        const marker = FENCE_RE.exec(line);
        if (fence !== "") {
            if (marker?.[1].startsWith(fence) && marker[2].trim() === "") {
                fence = "";
            }
            continue;
        }
        if (marker) {
            fence = marker[1];
            continue;
        }
        if (H2_OR_DEEPER_RE.test(line)) {
            splitIdx = i;
            break;
        }
    }
    return {
        headerLines: lines.slice(0, splitIdx),
        bodyLines: lines.slice(splitIdx),
        eol,
    };
}
function writeAtomic(filePath, content) {
    fs.mkdirSync(path.dirname(filePath), { recursive: true });
    const tmp = `${filePath}.${randomUUID()}.tmp`;
    try {
        fs.writeFileSync(tmp, content, "utf8");
        fs.renameSync(tmp, filePath);
    }
    finally {
        try {
            if (fs.existsSync(tmp))
                fs.unlinkSync(tmp);
        }
        catch {
            // best-effort cleanup
        }
    }
}
export function applyPlanModeToPlanFile(agenticdocRoot, key, cmd) {
    const keyDir = path.join(agenticdocRoot, key);
    const configFile = planModeConfigPath(agenticdocRoot, key);
    const planPath = path.join(keyDir, "plan.md");
    const existingText = fs.existsSync(planPath) ? fs.readFileSync(planPath, "utf8") : null;
    const existingBudget = readRollingBudget(agenticdocRoot, key);
    const existingJson = readPlanModeJson(agenticdocRoot, key);
    if (cmd.action === "rolling") {
        const effectiveNext = cmd.planNext ?? existingBudget?.planNext ?? "manual";
        if (cmd.maxDurationMin !== undefined && effectiveNext !== "auto") {
            throw new Error("--max-min only applies to rolling + auto (pass --next auto).");
        }
        const effectiveMaxTasks = cmd.maxTasks ?? existingBudget?.tasksMax ?? 10;
        const effectiveMaxDur = effectiveNext === "auto" ? (cmd.maxDurationMin ?? existingBudget?.durationMaxMin ?? null) : null;
        const record = {
            plan_mode: "rolling",
            plan_next: effectiveNext,
            rolling_max_tasks: effectiveMaxTasks,
            rolling_max_duration_min: effectiveMaxDur,
            ...(effectiveNext === "auto" && existingJson?.startedAt ? { rolling_started_at: existingJson.startedAt } : {}),
            updated_at: new Date().toISOString(),
        };
        writeAtomic(configFile, `${JSON.stringify(record, null, 2)}\n`);
        let planUpdated = false;
        if (existingText !== null) {
            const metaLines = [
                "> plan_mode: rolling",
                `> plan_next: ${effectiveNext}`,
                `> rolling_max_tasks: ${effectiveMaxTasks}`,
                ...(effectiveMaxDur !== null ? [`> rolling_max_duration_min: ${effectiveMaxDur}`] : []),
            ];
            const { headerLines, bodyLines, eol } = splitPlanHeaderAndBody(existingText);
            const keptHeader = headerLines.filter((line) => !PLAN_HEADER_LINE_RE.test(line));
            while (keptHeader.length > 0 && keptHeader[keptHeader.length - 1].trim() === "") {
                keptHeader.pop();
            }
            const h1Idx = keptHeader.findIndex((line) => H1_RE.test(line));
            let rebuiltHeader;
            if (h1Idx >= 0) {
                const before = keptHeader.slice(0, h1Idx + 1);
                const after = keptHeader.slice(h1Idx + 1);
                while (after.length > 0 && after[0].trim() === "")
                    after.shift();
                rebuiltHeader = [...before, "", ...metaLines, ...(after.length > 0 ? ["", ...after] : [])];
            }
            else {
                rebuiltHeader = [...metaLines, ...(keptHeader.length > 0 ? ["", ...keptHeader] : [])];
            }
            const combined = bodyLines.length > 0 ? [...rebuiltHeader, "", ...bodyLines] : [...rebuiltHeader, ""];
            writeAtomic(planPath, combined.join(eol));
            planUpdated = true;
        }
        return {
            planMode: "rolling",
            planNext: effectiveNext,
            maxTasks: effectiveMaxTasks,
            maxDurationMin: effectiveMaxDur,
            configPath: configFile,
            planPath,
            planUpdated,
        };
    }
    const record = {
        plan_mode: "upfront",
        plan_next: null,
        rolling_max_tasks: null,
        rolling_max_duration_min: null,
        updated_at: new Date().toISOString(),
    };
    writeAtomic(configFile, `${JSON.stringify(record, null, 2)}\n`);
    let planUpdated = false;
    if (existingText !== null) {
        const { headerLines, bodyLines, eol } = splitPlanHeaderAndBody(existingText);
        const keptHeader = headerLines.filter((line) => !PLAN_HEADER_LINE_RE.test(line));
        while (keptHeader.length > 0 && keptHeader[keptHeader.length - 1].trim() === "") {
            keptHeader.pop();
        }
        const h1Idx = keptHeader.findIndex((line) => H1_RE.test(line));
        let rebuiltHeader;
        if (h1Idx >= 0) {
            const before = keptHeader.slice(0, h1Idx + 1);
            const after = keptHeader.slice(h1Idx + 1);
            while (after.length > 0 && after[0].trim() === "")
                after.shift();
            rebuiltHeader = [...before, "", "> plan_mode: upfront", ...(after.length > 0 ? ["", ...after] : [])];
        }
        else {
            rebuiltHeader = ["> plan_mode: upfront", ...(keptHeader.length > 0 ? ["", ...keptHeader] : [])];
        }
        const combined = bodyLines.length > 0 ? [...rebuiltHeader, "", ...bodyLines] : [...rebuiltHeader, ""];
        writeAtomic(planPath, combined.join(eol));
        planUpdated = true;
    }
    return {
        planMode: "upfront",
        planNext: null,
        maxTasks: null,
        maxDurationMin: null,
        configPath: configFile,
        planPath,
        planUpdated,
    };
}
function isLiteKey(agenticdocRoot, key) {
    for (const [doc, workflow] of [
        ["mw_lite.md", "mw-lite"],
        ["codex_doc.md", "codex-lite"],
    ]) {
        const file = path.join(agenticdocRoot, key, doc);
        if (!fs.existsSync(file))
            continue;
        try {
            const head = fs.readFileSync(file, "utf8").split(/^##[ \t]+/m, 1)[0];
            if (new RegExp(`^- Workflow:[ \\t]*${workflow}\\s*$`, "m").test(head)) {
                return workflow;
            }
        }
        catch {
            // ignore unreadable lite doc
        }
    }
    return null;
}
function resolveOwnedKey(indexStore, claimId) {
    const rows = indexStore.readAuthorityRows();
    const owned = rows.filter((row) => row.status === "active" && row.claimId === claimId);
    if (owned.length !== 1 || keyNameRefusal(owned[0].key) || /^done$/i.test(owned[0].phase)) {
        throw new Error("请先在本窗口认领一个进行中的 SDD key。");
    }
    const key = owned[0].key;
    if (rows.filter((row) => row.key.toLowerCase() === key.toLowerCase()).length !== 1) {
        throw new Error("当前 key 的认领记录有重复，请先核对 _index.parallel。");
    }
    return key;
}
export function runPlanModeCommand(ctx, agenticdocRoot, indexStore, claimId, rawArgs, onUpdated) {
    if (!indexStore) {
        ctx.ui.notify("当前窗口没有 MW PM 的 key 索引。", "warning");
        return false;
    }
    const parsed = parsePlanModeArgs(rawArgs);
    if (!parsed.ok) {
        ctx.ui.notify(parsed.error, "warning");
        return false;
    }
    let key;
    try {
        key = resolveOwnedKey(indexStore, claimId);
    }
    catch (err) {
        ctx.ui.notify(err instanceof Error ? err.message : String(err), "warning");
        return false;
    }
    const lite = isLiteKey(agenticdocRoot, key);
    if (lite !== null) {
        ctx.ui.notify(`${key} 为 ${lite} 轻量任务，不使用 plan.md 规划模式。`, "warning");
        return false;
    }
    if (parsed.action === "show") {
        const budget = readRollingBudget(agenticdocRoot, key);
        if (budget === null) {
            ctx.ui.notify(`[${key}] plan_mode: upfront`, "info");
        }
        else {
            ctx.ui.notify(formatRollingBudgetLine(budget, { includeKey: true }), "info");
        }
        return true;
    }
    try {
        const applied = applyPlanModeToPlanFile(agenticdocRoot, key, parsed);
        onUpdated?.(key);
        if (applied.planMode === "upfront") {
            ctx.ui.notify(`[${key}] plan_mode -> upfront (${applied.configPath})`, "info");
        }
        else {
            const budget = readRollingBudget(agenticdocRoot, key);
            const summary = budget
                ? formatRollingBudgetLine(budget, { includeKey: true })
                : `[${key}] rolling(${applied.planNext}) tasks 0/${applied.maxTasks}`;
            ctx.ui.notify(`${summary}\nupdated: ${applied.configPath}`, "info");
        }
        return true;
    }
    catch (err) {
        ctx.ui.notify(err instanceof Error ? err.message : String(err), "warning");
        return false;
    }
}
//# sourceMappingURL=plan-mode-command.js.map