import { randomUUID } from "node:crypto";
import * as fs from "node:fs";
import * as path from "node:path";
import { extractRetainedTaskIds, formatRollingBudgetLine, PLAN_MODE_FILENAME, planModeConfigPath, readPlanModeJson, readRollingBudget, } from "../shared/rolling-budget.js";
import { readTaskHeaderScalar } from "../shared/task-frontmatter.js";
import { workerOwnerKey } from "../shared/worker-store.js";
import { bashWriteTargets } from "../shared/write-journal.js";
export const ROLLING_PLAN_PROTOCOL_MARKER = "[mw] 渐进式规划协议（Rolling Plan）";
const CARD_DONE_PATTERNS = [
    /^\s*[-*>]?\s*(?:status|状态)\s*[:：]\s*`?(?:done|已完成|完成)`?\s*$/im,
    /^\s*[-*>]?\s*验证状态\s*[:：]\s*`?验证通过`?\s*$/im,
];
const ROLLING_STARTED_RE = /^- Rolling-Started:\s*.+$/m;
function normalizeForCompare(p) {
    const resolved = path.resolve(p);
    return process.platform === "win32" ? resolved.toLowerCase() : resolved;
}
function resolveKeyTarget(projectDir, agenticdocRoot, rawPath) {
    if (typeof rawPath !== "string" || !rawPath.trim())
        return null;
    const absPath = path.resolve(projectDir, rawPath);
    const rootResolved = path.resolve(agenticdocRoot);
    const rootNorm = normalizeForCompare(rootResolved);
    const absNorm = normalizeForCompare(absPath);
    const prefix = rootNorm.endsWith(path.sep) ? rootNorm : `${rootNorm}${path.sep}`;
    if (!absNorm.startsWith(prefix))
        return null;
    const rel = path.relative(rootResolved, absPath);
    const parts = rel.split(/[\\/]+/).filter(Boolean);
    if (parts.length < 2)
        return null;
    const [key, ...rest] = parts;
    if (!key || key.startsWith("_") || key.startsWith("."))
        return null;
    return {
        key,
        relInsideKey: rest.join("/"),
        absPath,
    };
}
function normalizeCardStem(value) {
    const base = path.basename(value).replace(/\.md$/i, "");
    return base.toLowerCase();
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
function doneCardStemsForKey(agenticdocRoot, key, workerStore) {
    const done = new Set();
    let rows;
    try {
        rows = workerStore.readAll();
    }
    catch {
        rows = [];
    }
    for (const row of rows) {
        if (row.status !== "done")
            continue;
        if (workerOwnerKey(row) !== key)
            continue;
        done.add(normalizeCardStem(row.taskKey));
        const cardPath = workerCardPath(row);
        if (cardPath) {
            done.add(normalizeCardStem(cardPath));
        }
    }
    const tasksDir = path.join(agenticdocRoot, key, "tasks");
    try {
        for (const entry of fs.readdirSync(tasksDir, { withFileTypes: true })) {
            if (!entry.isFile() || !entry.name.endsWith(".md"))
                continue;
            const stem = normalizeCardStem(entry.name);
            if (done.has(stem))
                continue;
            try {
                const text = fs.readFileSync(path.join(tasksDir, entry.name), "utf8");
                if (CARD_DONE_PATTERNS.some((re) => re.test(text))) {
                    done.add(stem);
                }
            }
            catch {
                // ignore unreadable card
            }
        }
    }
    catch {
        // no tasks dir yet
    }
    return done;
}
function stemMatchesDone(stem, doneStems) {
    const norm = normalizeCardStem(stem);
    if (doneStems.has(norm))
        return true;
    const withoutT = norm.replace(/^t-/, "");
    for (const d of doneStems) {
        if (d === withoutT || d.endsWith(`-${norm}`) || d.endsWith(`-${withoutT}`)) {
            return true;
        }
    }
    return false;
}
function unfinishedCardsInDir(agenticdocRoot, key, workerStore) {
    const tasksDir = path.join(agenticdocRoot, key, "tasks");
    let files;
    try {
        files = fs
            .readdirSync(tasksDir, { withFileTypes: true })
            .filter((e) => e.isFile() && e.name.endsWith(".md"))
            .map((e) => e.name)
            .sort();
    }
    catch {
        return [];
    }
    if (files.length === 0)
        return [];
    const doneStems = doneCardStemsForKey(agenticdocRoot, key, workerStore);
    return files.filter((file) => !stemMatchesDone(file, doneStems));
}
function inFlightWorkersForKey(key, workerStore) {
    try {
        return workerStore
            .readAll()
            .filter((row) => (row.status === "pending" || row.status === "running") && workerOwnerKey(row) === key);
    }
    catch {
        return [];
    }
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
/** Ensure rolling+auto has a durable start timestamp (idempotent; never resets an existing stamp). */
export function ensureRollingStartedAt(agenticdocRoot, key, nowIso) {
    const keyDir = path.join(agenticdocRoot, key);
    const pmPath = path.join(keyDir, "pm-state.md");
    if (fs.existsSync(pmPath)) {
        try {
            const text = fs.readFileSync(pmPath, "utf8");
            if (ROLLING_STARTED_RE.test(text))
                return false;
            if (/^- Updated:.*$/m.test(text)) {
                const updated = text.replace(/^(- Updated:.*)$/m, `$1\n- Rolling-Started: ${nowIso}`);
                writeAtomic(pmPath, updated);
                return true;
            }
        }
        catch {
            // fall through to plan-mode.json
        }
    }
    const cfgPath = planModeConfigPath(agenticdocRoot, key);
    const existing = readPlanModeJson(agenticdocRoot, key);
    if (existing && existing.planMode === "rolling" && existing.planNext === "auto" && !existing.startedAt) {
        try {
            const raw = JSON.parse(fs.readFileSync(cfgPath, "utf8"));
            raw.rolling_started_at = nowIso;
            writeAtomic(cfgPath, `${JSON.stringify(raw, null, 2)}\n`);
            return true;
        }
        catch {
            return false;
        }
    }
    return false;
}
function timeExceededMessage(budget) {
    if (budget.planNext === "auto" &&
        budget.durationMaxMin !== null &&
        budget.durationElapsedMin !== null &&
        budget.durationElapsedMin >= budget.durationMaxMin) {
        return `rolling(auto) 时长预算已耗尽（${budget.durationElapsedMin}/${budget.durationMaxMin}m），已阻断继续推进，请向用户汇报现状并等待决定。`;
    }
    return null;
}
export function formatRollingPlanSection(budget) {
    const statusLine = formatRollingBudgetLine(budget, { includeKey: true });
    const lines = [
        `- 当前渐进规划预算：${statusLine}`,
        "- 渐进拆卡铁律（替代一次全量拆卡）：`plan.md` 写「## 计划裁剪」与「## 保留任务」，但「保留任务」中只能保留最多 1 个未完成任务，且 `tasks/` 中同时只能存在 1 张未完成任务卡；试图一次拆多张卡会被工具层直接阻断。全量 AC/FLOW「## 闭环覆盖」后移到 `execute → verify` 门禁验收。",
        "- 单任务串行铁律（替代同轮并行派发）：禁止并行 `dispatch_worker`；必须等当前卡完成并验收后再执行 Plan-Next。",
        `- Plan-Next 配额感知：当前剩余可派次数 left=${budget.tasksLeft}。` +
            (budget.tasksLeft <= 0
                ? "配额已用尽，禁止规划新卡；若 AC/FLOW 已全覆盖则转 verify，否则立刻停机升级人工。"
                : budget.tasksLeft === 1
                    ? "这是最后 1 张卡机会，必须收口剩余必达 AC/FLOW 或直接报 BLOCKED 建议拆 key/增额，禁止再拆半截铺垫卡。"
                    : "按「解除阻塞/修红 > 关键路径骨架 > 高风险验证 > 剩余 AC」选唯一最紧急最重要的任务。"),
        budget.planNext === "manual"
            ? "- manual 人工确认：新建任务卡会触发弹窗确认，务必先向用户说明新卡目标、优先级理由与剩余配额。"
            : "- auto 自主推进：按三态输出（NEXT_TASK / READY_FOR_VERIFY / BLOCKED）自动推进，直至全量闭环进 verify、遇阻/无进展熔断、或达到任务数/时长上限。",
    ];
    return lines.join("\n");
}
function checkPlanContentForRolling(content, budget, agenticdocRoot, key, workerStore) {
    const retained = extractRetainedTaskIds(content);
    if (retained.length > budget.tasksMax) {
        return {
            block: true,
            reason: `rolling 模式硬拦截：plan.md「保留任务」共 ${retained.length} 项，超过 rolling_max_tasks 上限 ${budget.tasksMax}。`,
        };
    }
    const doneStems = doneCardStemsForKey(agenticdocRoot, key, workerStore);
    const unfinished = retained.filter((id) => !stemMatchesDone(id, doneStems));
    if (unfinished.length > 1) {
        return {
            block: true,
            reason: `rolling 模式硬拦截：plan.md「保留任务」中只能包含最多 1 个未完成任务（当前拟写入 ${unfinished.length} 个：${unfinished.join(", ")}）；每次只规划当前最紧急最重要的 1 张卡。`,
        };
    }
    return undefined;
}
export async function evaluateRollingToolCall(event, ctx, deps) {
    const now = deps.nowMs ? deps.nowMs() : Date.now();
    const tool = event.toolName;
    if (tool === "write" || tool === "edit") {
        const target = resolveKeyTarget(deps.projectDir, deps.agenticdocRoot, event.input.path);
        if (!target)
            return undefined;
        if (target.relInsideKey.toLowerCase() === PLAN_MODE_FILENAME) {
            return {
                block: true,
                reason: `${PLAN_MODE_FILENAME} 由 /mw plan 命令独占管理，禁止模型直接写入或修改。`,
            };
        }
        const budget = readRollingBudget(deps.agenticdocRoot, target.key, now);
        if (budget === null)
            return undefined;
        if (target.relInsideKey.toLowerCase() === "plan.md") {
            if (tool === "write" && typeof event.input.content === "string") {
                return checkPlanContentForRolling(event.input.content, budget, deps.agenticdocRoot, target.key, deps.workerStore);
            }
            if (tool === "edit" && fs.existsSync(target.absPath)) {
                const rawInput = event.input;
                const edits = [];
                if (Array.isArray(rawInput.edits)) {
                    for (const item of rawInput.edits) {
                        if (typeof item !== "object" || item === null)
                            continue;
                        const rec = item;
                        if (typeof rec.oldText === "string" && typeof rec.newText === "string") {
                            edits.push({ oldText: rec.oldText, newText: rec.newText });
                        }
                    }
                }
                else if (typeof rawInput.oldText === "string" && typeof rawInput.newText === "string") {
                    edits.push({ oldText: rawInput.oldText, newText: rawInput.newText });
                }
                if (edits.length > 0) {
                    try {
                        let simulated = fs.readFileSync(target.absPath, "utf8");
                        let changed = false;
                        for (const item of edits) {
                            if (simulated.includes(item.oldText)) {
                                simulated = simulated.replace(item.oldText, item.newText);
                                changed = true;
                            }
                        }
                        if (changed) {
                            return checkPlanContentForRolling(simulated, budget, deps.agenticdocRoot, target.key, deps.workerStore);
                        }
                    }
                    catch {
                        // ignore read failure; edit tool itself will report it
                    }
                }
            }
            return undefined;
        }
        if (tool === "write" && /^tasks\/[^/]+\.md$/i.test(target.relInsideKey)) {
            // In-place update of an existing card is allowed (e.g., fixing write_face or acceptance).
            if (fs.existsSync(target.absPath)) {
                return undefined;
            }
            const timeErr = timeExceededMessage(budget);
            if (timeErr)
                return { block: true, reason: timeErr };
            if (budget.tasksUsed >= budget.tasksMax) {
                return {
                    block: true,
                    reason: `rolling 模式硬拦截：已用任务配额 ${budget.tasksUsed}/${budget.tasksMax}（剩余 0），禁止新建任务卡；请检查是否可推进 verify 或停机向用户申请增额/拆 key。`,
                };
            }
            const unfinished = unfinishedCardsInDir(deps.agenticdocRoot, target.key, deps.workerStore);
            if (unfinished.length > 0) {
                return {
                    block: true,
                    reason: `rolling 模式硬拦截：当前仍有未完成任务卡（${unfinished.join(", ")}），每次只允许规划 1 张未完成任务卡；请先完成并验收当前卡再执行 Plan-Next（若当前卡失败需修订请原地编辑该卡，或执行 /mw plan upfront 退出 rolling 模式）。`,
                };
            }
            if (budget.planNext === "manual") {
                if (!ctx.hasUI) {
                    return {
                        block: true,
                        reason: "rolling(manual) 需要人工弹窗确认新任务卡，当前无交互 UI，已拒绝自动新建。",
                    };
                }
                const cardName = path.basename(target.absPath);
                const leftAfter = Math.max(0, budget.tasksMax - budget.tasksUsed - 1);
                const preview = typeof event.input.content === "string" ? event.input.content.trim().slice(0, 360) : "(empty)";
                const confirmBody = [
                    `Key: ${target.key}`,
                    `新任务卡: ${cardName}`,
                    `配额: ${budget.tasksUsed + 1}/${budget.tasksMax} (建完后剩余 ${leftAfter}${leftAfter === 0 ? " · 最后一张" : ""})`,
                    "",
                    preview,
                ].join("\n");
                const approved = await ctx.ui.confirm(`Rolling Plan-Next 确认 (${target.key})`, confirmBody);
                if (!approved) {
                    return {
                        block: true,
                        reason: "用户拒绝了 rolling(manual) 新任务卡的创建，请等待用户指示或调整任务方案。",
                    };
                }
            }
            return undefined;
        }
        return undefined;
    }
    if (tool === "bash" && typeof event.input.command === "string") {
        const targets = bashWriteTargets(event.input.command);
        for (const rawTarget of targets.resolved) {
            const target = resolveKeyTarget(deps.projectDir, deps.agenticdocRoot, rawTarget);
            if (!target)
                continue;
            const relLower = target.relInsideKey.toLowerCase();
            if (relLower === PLAN_MODE_FILENAME) {
                return {
                    block: true,
                    reason: `${PLAN_MODE_FILENAME} 由 /mw plan 命令独占管理，禁止通过 bash 修改。`,
                };
            }
            if (relLower === "plan.md" || /^tasks\/[^/]+\.md$/i.test(target.relInsideKey)) {
                const budget = readRollingBudget(deps.agenticdocRoot, target.key, now);
                if (budget !== null) {
                    return {
                        block: true,
                        reason: `rolling 模式硬拦截：禁止通过 bash 写入 ${target.relInsideKey}，请使用 write/edit 工具以接受 rolling 门禁校验。`,
                    };
                }
            }
        }
        return undefined;
    }
    if (tool === "dispatch_worker") {
        const cardTarget = resolveKeyTarget(deps.projectDir, deps.agenticdocRoot, event.input.card_path);
        const key = cardTarget?.key ?? deps.getWatchKey();
        if (!key)
            return undefined;
        const budget = readRollingBudget(deps.agenticdocRoot, key, now);
        if (budget === null)
            return undefined;
        const timeErr = timeExceededMessage(budget);
        if (timeErr)
            return { block: true, reason: timeErr };
        const inflight = inFlightWorkersForKey(key, deps.workerStore);
        if (inflight.length > 0) {
            return {
                block: true,
                reason: `rolling 模式硬拦截：当前 key 已有在飞任务（${inflight.map((w) => w.taskKey).join(", ")}），rolling 模式下强制单任务串行，禁止并行派发。`,
            };
        }
        if (budget.planNext === "auto") {
            ensureRollingStartedAt(deps.agenticdocRoot, key, new Date(now).toISOString());
        }
        return undefined;
    }
    return undefined;
}
export function registerRollingGuard(pi, deps) {
    pi.on("tool_call", async (event, ctx) => evaluateRollingToolCall(event, ctx, deps));
}
//# sourceMappingURL=rolling-guard.js.map