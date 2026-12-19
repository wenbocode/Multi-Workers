import * as fs from "node:fs";
import * as path from "node:path";
import { type IndexStore, keyNameRefusal, normalizeKey } from "../shared/index-store.ts";
import { formatKeyGoalReanchor } from "../shared/key-goal.ts";
import { extractActiveContextSection, readPmStatePhase } from "../shared/pm-state-guard.ts";
import { type WorkerEntry, type WorkerStore, workerOwnerKey } from "../shared/worker-store.ts";

export const PM_CONTINUITY_HEADING = "[mw 必传区]";

const OBLIGATION_RE = /(?<![\w-])(?:AC|FLOW)-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*/g;
const MAX_OBLIGATIONS = 20;
const MAX_ACTIVE_WORKERS = 6;
const MAX_RECENT_TERMINAL = 3;
const MAX_OPEN_REPLANS = 5;

function readSafe(filePath: string): string {
	try {
		return fs.readFileSync(filePath, "utf8");
	} catch {
		return "";
	}
}

function collectObligationProgress(keyDir: string, pmState: string): { passed: string[]; open: string[] } {
	const declared = new Set<string>();
	for (const doc of ["spec.md", "mw_lite.md", "codex_doc.md", "design.md", "plan.md"]) {
		const text = readSafe(path.join(keyDir, doc));
		if (!text) continue;
		for (const match of text.matchAll(OBLIGATION_RE)) {
			if (declared.size >= MAX_OBLIGATIONS) break;
			declared.add(match[0]);
		}
	}
	if (declared.size === 0) return { passed: [], open: [] };
	const passedSet = new Set<string>();
	for (const line of pmState.split(/\r?\n/)) {
		if (!/\bPASS\b/.test(line) || /\b(?:FAIL|PENDING)\b/.test(line)) continue;
		for (const match of line.matchAll(OBLIGATION_RE)) {
			if (declared.has(match[0])) passedSet.add(match[0]);
		}
	}
	const passed: string[] = [];
	const open: string[] = [];
	for (const id of declared) {
		if (passedSet.has(id)) passed.push(id);
		else open.push(id);
	}
	return { passed, open };
}

function collectOpenReplans(keyDir: string): string[] {
	const replanDir = path.join(keyDir, "evidence", "replan");
	let entries: string[];
	try {
		entries = fs
			.readdirSync(replanDir)
			.filter((name) => name.endsWith(".json"))
			.sort();
	} catch {
		return [];
	}
	const open: string[] = [];
	for (const name of entries) {
		if (open.length >= MAX_OPEN_REPLANS) break;
		try {
			const parsed = JSON.parse(fs.readFileSync(path.join(replanDir, name), "utf8")) as {
				state?: unknown;
				source?: { task?: unknown; category?: unknown; status?: unknown };
				plan?: { action?: unknown };
				in_card_retry?: { attempt?: unknown; max_attempts?: unknown };
			};
			const state = typeof parsed.state === "string" ? parsed.state : "";
			const action = typeof parsed.plan?.action === "string" ? parsed.plan.action : "";
			if (state === "applied" && action !== "escalate") continue;
			const task = typeof parsed.source?.task === "string" ? parsed.source.task : name.replace(/\.json$/, "");
			const category =
				typeof parsed.source?.category === "string"
					? parsed.source.category
					: typeof parsed.source?.status === "string"
						? parsed.source.status
						: "open";
			const retry =
				typeof parsed.in_card_retry?.attempt === "number"
					? ` retry=${parsed.in_card_retry.attempt}/${typeof parsed.in_card_retry.max_attempts === "number" ? parsed.in_card_retry.max_attempts : 2}`
					: "";
			open.push(`${task} (${category}, ${state || "open"}${retry})`);
		} catch {
			// Skip unreadable or partial replan files.
		}
	}
	return open;
}

function formatWorkerLists(
	key: string,
	workerStore: WorkerStore,
): { liveOrAbnormal: string[]; recentTerminal: string[] } {
	let rows: WorkerEntry[];
	try {
		rows = workerStore.readAll().filter((row) => normalizeKey(workerOwnerKey(row) ?? "") === normalizeKey(key));
	} catch {
		return { liveOrAbnormal: [], recentTerminal: [] };
	}
	const liveOrAbnormal = rows
		.filter((row) => row.status !== "done")
		.slice(-MAX_ACTIVE_WORKERS)
		.map((row) => `${row.taskKey}: ${row.status}`);
	const recentTerminal = rows
		.filter(
			(row) =>
				row.status === "done" ||
				row.status === "failed" ||
				row.status === "needs-clarification" ||
				row.status === "lost",
		)
		.slice(-MAX_RECENT_TERMINAL)
		.map((row) => `${row.taskKey} (${row.status}) -> .agenticdoc/${key}/workers/${row.taskKey}/output.md`);
	return { liveOrAbnormal, recentTerminal };
}

/**
 * Build the compact PM continuity anchor injected after compaction or watch restore.
 * 80% deterministic on-site facts + 20% 3-slot Active Context from pm-state.md (never full pm-state.md).
 */
export function buildPmContinuityAnchor(
	agenticdocRoot: string,
	key: string | undefined,
	workerStore: WorkerStore,
	indexStore: IndexStore,
): string {
	if (!key || keyNameRefusal(key)) return "";
	const keyDir = path.join(agenticdocRoot, key);
	if (!fs.existsSync(keyDir)) return "";

	const pmState = readSafe(path.join(keyDir, "pm-state.md"));
	const row = indexStore.readAuthorityRows().find((entry) => normalizeKey(entry.key) === normalizeKey(key));
	const phase = row?.phase?.toUpperCase() || readPmStatePhase(agenticdocRoot, key)?.toUpperCase() || "UNKNOWN";
	const progress = collectObligationProgress(keyDir, pmState);
	const { liveOrAbnormal, recentTerminal } = formatWorkerLists(key, workerStore);
	const openReplans = collectOpenReplans(keyDir);
	const activeContext = extractActiveContextSection(pmState);
	const goalReanchor = formatKeyGoalReanchor(agenticdocRoot, key);

	const lines: string[] = [`${PM_CONTINUITY_HEADING} (key=${key}, phase=${phase})`];
	if (progress.passed.length > 0 || progress.open.length > 0) {
		lines.push(`进度: PASS(${progress.passed.join(", ") || "无"}) | OPEN(${progress.open.join(", ") || "无"})`);
	}
	lines.push(`在途/异常 Worker: ${liveOrAbnormal.length > 0 ? liveOrAbnormal.join("; ") : "无"}`);
	if (openReplans.length > 0) {
		lines.push(`未闭环 Replan: ${openReplans.join("; ")}`);
	}
	if (recentTerminal.length > 0) {
		lines.push(`近期终态: ${recentTerminal.join(" | ")}`);
	}
	const pointers = [`.agenticdoc/${key}/pm-state.md`];
	if (fs.existsSync(path.join(keyDir, "dev-summary.md"))) {
		pointers.push(`.agenticdoc/${key}/dev-summary.md`);
	}
	lines.push(`现场指针: ${pointers.join(" | ")}`);

	if (activeContext) {
		lines.push(
			"[Active Context]",
			`- Next: ${activeContext.next}`,
			`- Open: ${activeContext.open}`,
			`- Do-Not-Repeat: ${activeContext.doNotRepeat}`,
		);
	} else {
		lines.push(
			"[Active Context] 无（建议在 pm-state.md 顶部维护 ## Active Context：Next / Open / Do-Not-Repeat，≤ 1 KiB）",
		);
	}

	if (goalReanchor) {
		lines.push("", goalReanchor);
	}
	return lines.join("\n");
}
