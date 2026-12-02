import * as fs from "node:fs";
import * as path from "node:path";
import type { IndexStore } from "./index-store.ts";

export type RollingPlanNext = "manual" | "auto";

export interface RollingBudgetSnapshot {
	key: string;
	planNext: RollingPlanNext;
	tasksUsed: number;
	tasksMax: number;
	tasksLeft: number;
	durationElapsedMin: number | null;
	durationMaxMin: number | null;
	durationLeftMin: number | null;
	lastTask: boolean;
	budgetExceeded: boolean;
}

const DEFAULT_ROLLING_MAX_TASKS = 10;
const FENCE_RE = /^ {0,3}(`{3,}|~{3,})(.*)$/;
const H2_OR_DEEPER_RE = /^#{2,6}\s+/;
const HEADER_FIELD_RE =
	/^\s*(?:>\s*|-\s*)?(plan[_-]mode|plan[_-]next|rolling[_-]max[_-]tasks|rolling[_-]max[_-]duration[_-]min|rolling[_-]started[_-]at)\s*[:：]\s*(.+?)\s*$/i;
const ROLLING_STARTED_RE = /^- Rolling-Started:\s*(.+?)\s*$/m;
const TASK_ID_RE = /^T-\d{2,3}-[A-Za-z0-9][A-Za-z0-9-]*$/;
const HEADING_RE = /^#{1,6}\s+(.+?)\s*#*\s*$/;
const SUBTITLE_RE = /\s*[（(][^）)]*[）)]\s*$/;

interface ParsedRollingHeader {
	planMode: string;
	planNext: RollingPlanNext;
	maxTasks: number;
	maxDurationMin: number | null;
	startedAt: string | null;
}

function stripHtmlComments(text: string): string {
	return text.replace(/<!--[\s\S]*?(?:-->|$)/g, "");
}

function parseRollingHeader(planText: string): ParsedRollingHeader | null {
	const raw = new Map<string, string>();
	const cleaned = stripHtmlComments(planText);
	let fence = "";
	for (const line of cleaned.split(/\r?\n/)) {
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
			break;
		}
		const match = HEADER_FIELD_RE.exec(line);
		if (match) {
			const key = match[1].toLowerCase().replace(/-/g, "_");
			const val = match[2].trim().replace(/^`|`$/g, "");
			raw.set(key, val);
		}
	}

	const mode = (raw.get("plan_mode") ?? "upfront").toLowerCase();
	if (mode !== "rolling") {
		return null;
	}

	const nextRaw = (raw.get("plan_next") ?? "manual").toLowerCase();
	const planNext: RollingPlanNext = nextRaw === "auto" ? "auto" : "manual";

	let maxTasks = DEFAULT_ROLLING_MAX_TASKS;
	const maxTasksRaw = raw.get("rolling_max_tasks");
	if (maxTasksRaw !== undefined) {
		const parsed = Number.parseInt(maxTasksRaw, 10);
		if (Number.isInteger(parsed) && parsed >= 1 && String(parsed) === maxTasksRaw.trim()) {
			maxTasks = parsed;
		}
	}

	let maxDurationMin: number | null = null;
	if (planNext === "auto") {
		const durRaw = raw.get("rolling_max_duration_min");
		if (durRaw !== undefined) {
			const parsed = Number.parseInt(durRaw, 10);
			if (Number.isInteger(parsed) && parsed >= 1 && String(parsed) === durRaw.trim()) {
				maxDurationMin = parsed;
			}
		}
	}

	return {
		planMode: mode,
		planNext,
		maxTasks,
		maxDurationMin,
		startedAt: raw.get("rolling_started_at") ?? null,
	};
}

function countRetainedTasks(planText: string): number {
	const cleaned = stripHtmlComments(planText);
	let fence = "";
	let inRetained = false;
	const seen = new Set<string>();
	for (const line of cleaned.split(/\r?\n/)) {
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
		const heading = HEADING_RE.exec(line);
		if (heading) {
			const title = heading[1].replace(SUBTITLE_RE, "").trim();
			inRetained = title === "保留任务";
			continue;
		}
		if (!inRetained) continue;
		const trimmed = line.trim();
		if (!trimmed.startsWith("|")) continue;
		const cells = trimmed
			.replace(/^\|/, "")
			.replace(/\|$/, "")
			.split("|")
			.map((c) => c.trim().replace(/^`|`$/g, "").trim());
		if (cells.length >= 2 && TASK_ID_RE.test(cells[0]) && cells[1].length > 0) {
			seen.add(cells[0]);
		}
	}
	return seen.size;
}

function countTaskCards(keyDir: string): number {
	const tasksDir = path.join(keyDir, "tasks");
	try {
		return fs.readdirSync(tasksDir, { withFileTypes: true }).filter((e) => e.isFile() && e.name.endsWith(".md"))
			.length;
	} catch {
		return 0;
	}
}

function readRollingStartedMs(keyDir: string, fallback: string | null): number | null {
	const pmPath = path.join(keyDir, "pm-state.md");
	let raw: string | null = null;
	try {
		const text = fs.readFileSync(pmPath, "utf8");
		const match = ROLLING_STARTED_RE.exec(text);
		if (match) raw = match[1].trim();
	} catch {
		// ignore missing/unreadable pm-state.md
	}
	const candidate = raw ?? fallback;
	if (!candidate) return null;
	const parsed = Date.parse(candidate);
	return Number.isNaN(parsed) ? null : parsed;
}

/** Pure read-only derivation of one key's rolling budget snapshot.
 * Returns null when the key is upfront (or has no plan.md). */
export function readRollingBudget(
	agenticdocRoot: string,
	key: string,
	nowMs: number = Date.now(),
): RollingBudgetSnapshot | null {
	const keyDir = path.join(agenticdocRoot, key);
	const planPath = path.join(keyDir, "plan.md");
	let planText: string;
	try {
		planText = fs.readFileSync(planPath, "utf8");
	} catch {
		return null;
	}

	const header = parseRollingHeader(planText);
	if (header === null) {
		return null;
	}

	const tasksUsed = Math.max(countTaskCards(keyDir), countRetainedTasks(planText));
	const tasksMax = header.maxTasks;
	const tasksLeft = Math.max(0, tasksMax - tasksUsed);

	let durationElapsedMin: number | null = null;
	const durationMaxMin = header.planNext === "auto" ? header.maxDurationMin : null;
	let durationLeftMin: number | null = null;
	if (header.planNext === "auto") {
		const startedMs = readRollingStartedMs(keyDir, header.startedAt);
		if (startedMs !== null) {
			durationElapsedMin = Math.max(0, Math.floor((nowMs - startedMs) / 60_000));
			if (durationMaxMin !== null) {
				durationLeftMin = Math.max(0, durationMaxMin - durationElapsedMin);
			}
		}
	}

	const timeExceeded = durationMaxMin !== null && durationElapsedMin !== null && durationElapsedMin >= durationMaxMin;
	const budgetExceeded = tasksUsed >= tasksMax || timeExceeded;
	const lastTask = !budgetExceeded && tasksLeft === 1;

	return {
		key,
		planNext: header.planNext,
		tasksUsed,
		tasksMax,
		tasksLeft,
		durationElapsedMin,
		durationMaxMin,
		durationLeftMin,
		lastTask,
		budgetExceeded,
	};
}

/** Read rolling budget snapshots for all active keys in _index.parallel. */
export function readActiveRollingBudgets(
	agenticdocRoot: string,
	indexStore: IndexStore,
	nowMs: number = Date.now(),
): RollingBudgetSnapshot[] {
	const results: RollingBudgetSnapshot[] = [];
	let rows: ReturnType<IndexStore["readAll"]>;
	try {
		rows = indexStore.readAll();
	} catch {
		return results;
	}
	for (const row of rows) {
		if (row.status !== "active") continue;
		const snap = readRollingBudget(agenticdocRoot, row.key, nowMs);
		if (snap !== null) results.push(snap);
	}
	results.sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
	return results;
}

export function formatRollingBudgetLine(
	b: RollingBudgetSnapshot,
	options?: { prefix?: string; includeKey?: boolean },
): string {
	const prefix = options?.prefix ?? "";
	const keyPart = options?.includeKey ? `[${b.key}] ` : "";
	let line = `${prefix}${keyPart}rolling(${b.planNext}) tasks ${b.tasksUsed}/${b.tasksMax} (left ${b.tasksLeft})`;
	if (b.planNext === "auto" && b.durationMaxMin !== null) {
		if (b.durationElapsedMin !== null && b.durationLeftMin !== null) {
			line += ` time ${b.durationElapsedMin}/${b.durationMaxMin}m (left ${b.durationLeftMin}m)`;
		} else {
			line += ` time -/${b.durationMaxMin}m`;
		}
	}
	if (b.budgetExceeded) {
		line += " BUDGET EXCEEDED";
	} else if (b.lastTask) {
		line += " LAST TASK";
	}
	return line;
}
