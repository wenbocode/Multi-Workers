import * as fs from "node:fs";
import * as path from "node:path";
import type { IndexStore } from "./index-store.ts";

export type RollingPlanNext = "manual" | "auto";
export type PlanModeValue = "upfront" | "rolling";

export const PLAN_MODE_FILENAME = "plan-mode.json";

export interface PlanModeConfigRecord {
	plan_mode: PlanModeValue;
	plan_next: RollingPlanNext | null;
	rolling_max_tasks: number | null;
	rolling_max_duration_min: number | null;
	rolling_started_at?: string | null;
	updated_at: string;
}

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
	planMode: PlanModeValue;
	planNext: RollingPlanNext;
	maxTasks: number;
	maxDurationMin: number | null;
	startedAt: string | null;
}

function stripHtmlComments(text: string): string {
	return text.replace(/<!--[\s\S]*?(?:-->|$)/g, "");
}

function parsePositiveIntValue(val: unknown): number | null {
	if (typeof val === "number") {
		return Number.isInteger(val) && val >= 1 ? val : null;
	}
	if (typeof val === "string") {
		const trimmed = val.trim();
		const parsed = Number.parseInt(trimmed, 10);
		return Number.isInteger(parsed) && parsed >= 1 && String(parsed) === trimmed ? parsed : null;
	}
	return null;
}

export function planModeConfigPath(agenticdocRoot: string, key: string): string {
	return path.join(agenticdocRoot, key, PLAN_MODE_FILENAME);
}

/** Read authoritative plan-mode.json when present; returns null when file is absent or unreadable. */
export function readPlanModeJson(agenticdocRoot: string, key: string): ParsedRollingHeader | null {
	const file = planModeConfigPath(agenticdocRoot, key);
	let parsed: unknown;
	try {
		parsed = JSON.parse(fs.readFileSync(file, "utf8"));
	} catch {
		return null;
	}
	if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
		return null;
	}
	const rec = parsed as Record<string, unknown>;
	const rawMode = typeof rec.plan_mode === "string" ? rec.plan_mode.trim().toLowerCase() : "";
	if (rawMode === "upfront") {
		return {
			planMode: "upfront",
			planNext: "manual",
			maxTasks: DEFAULT_ROLLING_MAX_TASKS,
			maxDurationMin: null,
			startedAt: null,
		};
	}
	if (rawMode !== "rolling") {
		return null;
	}
	const rawNext = typeof rec.plan_next === "string" ? rec.plan_next.trim().toLowerCase() : "manual";
	const planNext: RollingPlanNext = rawNext === "auto" ? "auto" : "manual";
	const maxTasks = parsePositiveIntValue(rec.rolling_max_tasks) ?? DEFAULT_ROLLING_MAX_TASKS;
	const maxDurationMin = planNext === "auto" ? parsePositiveIntValue(rec.rolling_max_duration_min) : null;
	const startedAt =
		typeof rec.rolling_started_at === "string" && rec.rolling_started_at.trim()
			? rec.rolling_started_at.trim()
			: null;
	return {
		planMode: "rolling",
		planNext,
		maxTasks,
		maxDurationMin,
		startedAt,
	};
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
	const maxTasks = parsePositiveIntValue(raw.get("rolling_max_tasks")) ?? DEFAULT_ROLLING_MAX_TASKS;
	const maxDurationMin = planNext === "auto" ? parsePositiveIntValue(raw.get("rolling_max_duration_min")) : null;

	return {
		planMode: "rolling",
		planNext,
		maxTasks,
		maxDurationMin,
		startedAt: raw.get("rolling_started_at") ?? null,
	};
}

export function extractRetainedTaskIds(planText: string): string[] {
	const cleaned = stripHtmlComments(planText);
	let fence = "";
	let inRetained = false;
	const seen = new Set<string>();
	const ordered: string[] = [];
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
		if (cells.length >= 2 && TASK_ID_RE.test(cells[0]) && cells[1].length > 0 && !seen.has(cells[0])) {
			seen.add(cells[0]);
			ordered.push(cells[0]);
		}
	}
	return ordered;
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
 * Checks plan-mode.json first (immune to plan.md rewrites), falling back to plan.md header.
 * Returns null when the key is upfront (or has neither config). */
export function readRollingBudget(
	agenticdocRoot: string,
	key: string,
	nowMs: number = Date.now(),
): RollingBudgetSnapshot | null {
	const keyDir = path.join(agenticdocRoot, key);
	const planPath = path.join(keyDir, "plan.md");
	let planText: string | null = null;
	try {
		planText = fs.readFileSync(planPath, "utf8");
	} catch {
		planText = null;
	}

	const jsonCfg = readPlanModeJson(agenticdocRoot, key);
	let header: ParsedRollingHeader | null;
	if (jsonCfg !== null) {
		if (jsonCfg.planMode !== "rolling") return null;
		header = jsonCfg;
	} else {
		if (planText === null) return null;
		header = parseRollingHeader(planText);
		if (header === null) return null;
	}

	const retainedCount = planText === null ? 0 : extractRetainedTaskIds(planText).length;
	const tasksUsed = Math.max(countTaskCards(keyDir), retainedCount);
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
