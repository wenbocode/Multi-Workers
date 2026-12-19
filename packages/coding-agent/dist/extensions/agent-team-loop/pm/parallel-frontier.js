import * as fs from "node:fs";
import * as path from "node:path";
import { SCRATCH_WORKERS_KEY } from "../shared/paths.js";
import { readRollingBudget } from "../shared/rolling-budget.js";
import { resolveWorkspaceConfig } from "../shared/target-config.js";
import { readTaskHeaderScalar, readTaskType } from "../shared/task-frontmatter.js";
import { workerOwnerKey } from "../shared/worker-store.js";
import { workspaceWriteFaceOptions } from "../shared/workspace-write-face.js";
import { isWriteFaceOverlap, parseWriteFace, parseWriteFaceEntries, writeFacesOverlap, } from "../shared/write-face.js";
import { isWritelessRole } from "../worker/worker-mode.js";
const CARD_DONE_PATTERNS = [
    /^\s*[-*>]?\s*(?:status|状态)\s*[:：]\s*`?(?:done|已完成|完成)`?\s*$/im,
    /^\s*[-*>]?\s*验证状态\s*[:：]\s*`?验证通过`?\s*$/im,
];
const TASK_ID_PREFIX_RE = /^([a-z]+-\d+)(?:[-_]|$)/i;
const EMPTY_DEP_TOKENS = new Set(["", "[]", "none", "null", "无", "-", "—"]);
function normalizeStem(value) {
    return path.basename(value.trim(), ".md").toLowerCase();
}
function addDoneIdentifiers(target, raw) {
    const stem = normalizeStem(raw);
    if (!stem)
        return;
    target.add(stem);
    const m = TASK_ID_PREFIX_RE.exec(stem);
    if (m?.[1])
        target.add(m[1].toLowerCase());
}
/** Parse `depends_on:` from a task card's frontmatter/header region. */
export function parseCardDependsOn(text) {
    const lines = text.replace(/^\uFEFF/, "").split(/\r?\n/);
    const limit = Math.min(lines.length, 60);
    for (let i = 0; i < limit; i++) {
        const line = lines[i] ?? "";
        if (/^##\s/.test(line))
            break;
        const m = /^\s*depends_on\s*[:：]\s*(.*)$/i.exec(line);
        if (!m)
            continue;
        const rest = (m[1] ?? "").trim();
        if (rest) {
            const unwrapped = rest.startsWith("[") && rest.endsWith("]") ? rest.slice(1, -1).trim() : rest;
            if (EMPTY_DEP_TOKENS.has(unwrapped.toLowerCase()))
                return [];
            return unwrapped
                .split(/[,，]/)
                .map((s) => s.trim().replace(/^['"`]|['"`]$/g, ""))
                .filter((s) => !EMPTY_DEP_TOKENS.has(s.toLowerCase()));
        }
        const items = [];
        for (let j = i + 1; j < limit; j++) {
            const next = lines[j] ?? "";
            const item = /^\s*-\s+(.+?)\s*$/.exec(next);
            if (!item)
                break;
            const val = (item[1] ?? "").trim().replace(/^['"`]|['"`]$/g, "");
            if (!EMPTY_DEP_TOKENS.has(val.toLowerCase()))
                items.push(val);
        }
        return items;
    }
    return [];
}
function extractSectionEntries(text, headingRe) {
    const lines = text.replace(/^\uFEFF/, "").split(/\r?\n/);
    const out = [];
    let inside = false;
    for (const line of lines) {
        if (/^##\s+/.test(line)) {
            inside = headingRe.test(line);
            continue;
        }
        if (!inside)
            continue;
        const trimmed = line.trim();
        if (!trimmed || trimmed.startsWith("<!--"))
            continue;
        const bullet = /^[-*]\s+(.+)$/.exec(trimmed);
        const raw = (bullet ? bullet[1] : trimmed).trim().replace(/^`|`$/g, "");
        if (!raw || EMPTY_DEP_TOKENS.has(raw.toLowerCase()))
            continue;
        // Strip trailing parenthetical notes like "(new file)" after whitespace.
        const token = raw.split(/\s+/)[0]?.replace(/^`|`$/g, "") ?? "";
        if (token && !EMPTY_DEP_TOKENS.has(token.toLowerCase()))
            out.push(token);
    }
    return out;
}
function parseCardWriteFace(text, cardType, opts) {
    const headParsed = parseWriteFace(text, opts);
    if (headParsed.kind === "declared")
        return headParsed.face;
    const allowEntries = extractSectionEntries(text, /^##\s+写入允许面\b/);
    if (allowEntries.length > 0) {
        const parsed = parseWriteFaceEntries(allowEntries, opts);
        if (parsed.kind === "declared")
            return parsed.face;
    }
    if (cardType === "research") {
        const evidenceEntries = extractSectionEntries(text, /^##\s+唯一证据文件\b/);
        if (evidenceEntries.length > 0) {
            const parsed = parseWriteFaceEntries(evidenceEntries, opts);
            if (parsed.kind === "declared")
                return parsed.face;
        }
    }
    return null;
}
function resolveParseOptions(projectDir) {
    try {
        const config = resolveWorkspaceConfig(projectDir);
        return workspaceWriteFaceOptions(projectDir, config);
    }
    catch {
        return { base: projectDir, caseInsensitive: process.platform === "win32" };
    }
}
function workerCardPath(worker) {
    try {
        const text = fs.readFileSync(worker.taskPath, "utf8");
        return readTaskHeaderScalar(text, "card_path") ?? "";
    }
    catch {
        return "";
    }
}
function parseInflightWriteFace(taskPath, opts) {
    if (!taskPath.trim())
        return null;
    try {
        const text = fs.readFileSync(taskPath, "utf8");
        const parsed = parseWriteFace(text, opts);
        return parsed.kind === "declared" ? parsed.face : null;
    }
    catch {
        return null;
    }
}
function readSupersededCardStems(agenticdocRoot, ownerKey) {
    const superseded = new Set();
    const replanDir = path.join(agenticdocRoot, ownerKey, "evidence", "replan");
    let entries;
    try {
        entries = fs.readdirSync(replanDir, { withFileTypes: true });
    }
    catch {
        return superseded;
    }
    for (const entry of entries) {
        if (!entry.isFile() || !entry.name.toLowerCase().endsWith(".json"))
            continue;
        try {
            const raw = JSON.parse(fs.readFileSync(path.join(replanDir, entry.name), "utf8"));
            if (typeof raw !== "object" || raw === null)
                continue;
            const record = raw;
            if ((record.state === "applied" || record.state === "publishing") &&
                record.plan?.action !== "schedule" &&
                typeof record.source?.card === "string" &&
                record.source.card.trim()) {
                superseded.add(normalizeStem(record.source.card));
            }
        }
        catch {
            // Ignore malformed/unrelated json files.
        }
    }
    return superseded;
}
/** Return undispatched task-card stems under `<ownerKey>/tasks/` that are
 * immediately dispatchable in parallel right now (upfront mode only):
 * - not superseded by a publishing/applied non-schedule replan
 * - all `depends_on` entries are already done
 * - no `write_face` overlap with any currently in-flight worker of `ownerKey`
 * - non-writeless cards without a declared `write_face` are treated as
 *   serial-only when another worker is already in flight. */
export function computeReadyParallelCards(input) {
    const { projectDir, agenticdocRoot, ownerKey, workerStore } = input;
    if (!ownerKey || ownerKey === SCRATCH_WORKERS_KEY)
        return [];
    if (readRollingBudget(agenticdocRoot, ownerKey) !== null)
        return [];
    const tasksDir = path.join(agenticdocRoot, ownerKey, "tasks");
    let entries;
    try {
        entries = fs.readdirSync(tasksDir, { withFileTypes: true });
    }
    catch {
        return [];
    }
    const cardFiles = entries
        .filter((e) => e.isFile() && e.name.toLowerCase().endsWith(".md"))
        .map((e) => e.name)
        .sort((a, b) => a.localeCompare(b));
    if (cardFiles.length === 0)
        return [];
    const opts = resolveParseOptions(projectDir);
    const supersededStems = readSupersededCardStems(agenticdocRoot, ownerKey);
    const dispatchedStems = new Set();
    const doneIds = new Set();
    const inFlightFaces = [];
    let inFlightCount = 0;
    let rows;
    try {
        rows = workerStore.readAll();
    }
    catch {
        rows = [];
    }
    for (const row of rows) {
        if (workerOwnerKey(row) !== ownerKey)
            continue;
        const cardPath = workerCardPath(row);
        const isInFlight = row.status === "pending" || row.status === "running";
        if (isInFlight) {
            inFlightCount += 1;
            const face = parseInflightWriteFace(row.taskPath, opts);
            if (face !== null)
                inFlightFaces.push(face);
            if (cardPath)
                dispatchedStems.add(normalizeStem(cardPath));
            dispatchedStems.add(normalizeStem(row.taskKey));
        }
        else if (row.status === "done") {
            if (cardPath) {
                dispatchedStems.add(normalizeStem(cardPath));
                addDoneIdentifiers(doneIds, cardPath);
            }
            dispatchedStems.add(normalizeStem(row.taskKey));
            addDoneIdentifiers(doneIds, row.taskKey);
        }
    }
    const cards = [];
    for (const file of cardFiles) {
        const stem = path.basename(file, path.extname(file));
        let text;
        try {
            text = fs.readFileSync(path.join(tasksDir, file), "utf8");
        }
        catch {
            continue;
        }
        if (CARD_DONE_PATTERNS.some((re) => re.test(text))) {
            dispatchedStems.add(stem.toLowerCase());
            addDoneIdentifiers(doneIds, stem);
            continue;
        }
        cards.push({ stem, text });
    }
    const ready = [];
    for (const card of cards) {
        if (supersededStems.has(card.stem.toLowerCase()))
            continue;
        if (dispatchedStems.has(card.stem.toLowerCase()))
            continue;
        const deps = parseCardDependsOn(card.text);
        if (deps.some((dep) => !doneIds.has(normalizeStem(dep))))
            continue;
        const cardType = (readTaskType(card.text).type ?? "").trim();
        const cardFace = parseCardWriteFace(card.text, cardType, opts);
        if (cardFace === null) {
            if (inFlightCount > 0 && !isWritelessRole(cardType))
                continue;
        }
        else {
            const conflicts = inFlightFaces.some((other) => isWriteFaceOverlap(writeFacesOverlap(cardFace, other)));
            if (conflicts)
                continue;
        }
        ready.push(card.stem);
    }
    return ready;
}
/** Optional one-line receipt suffix appended after a successful upfront
 * `dispatch_worker` call when conflict-free ready cards remain undispatched. */
export function parallelReadyReceiptLine(input) {
    try {
        const ready = computeReadyParallelCards(input);
        if (ready.length === 0)
            return "";
        const shown = ready.slice(0, 6).join(", ") + (ready.length > 6 ? `, +${ready.length - 6} more` : "");
        return `\n[parallel] ${ready.length} ready card(s) still undispatched (${shown}) — dispatch all conflict-free ready cards in this turn before waiting.`;
    }
    catch {
        return "";
    }
}
//# sourceMappingURL=parallel-frontier.js.map