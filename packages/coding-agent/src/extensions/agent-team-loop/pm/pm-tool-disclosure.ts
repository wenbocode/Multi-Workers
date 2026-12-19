import * as fs from "node:fs";
import * as path from "node:path";
import { Type } from "typebox";
import type { ExtensionAPI } from "../../../core/extensions/types.ts";
import { gatesDir, parseGateFile, readGateReminders } from "../autopilot/status-model.ts";
import { readTaskProgress } from "../shared/heartbeat.ts";
import { keyNameRefusal, normalizeKey } from "../shared/index-store.ts";
import { type WorkerStore, workerOwnerKey } from "../shared/worker-store.ts";

export const ENABLE_MW_TOOLS_NAME = "enable_mw_tools";

export const PM_DISCLOSED_GROUPS = {
	recovery: ["replan_tasks", "read_worker_progress", "extend_worker_deadline"],
	gate: ["pm_gate_followup"],
} as const;

export const PM_EPHEMERAL_TOOLS = {
	trim: "trim_progress",
	compactSummary: "submit_pm_state_summary",
} as const;

export type PmDisclosedGroup = keyof typeof PM_DISCLOSED_GROUPS;

export interface PmToolDisclosureDeps {
	agenticdocRoot: string;
	workerStore: WorkerStore;
	getActiveKey: () => string | undefined;
	hasPendingTrim?: () => boolean;
	hasPendingPmStateCompaction?: () => boolean;
}

export interface PmToolDisclosureHandle {
	unlockGroup: (group: PmDisclosedGroup | "all") => string[];
	unlockedGroups: () => PmDisclosedGroup[];
}

const RECOVERY_STATUSES = new Set(["failed", "needs-clarification", "lost"]);

function hasRecoverySignal(agenticdocRoot: string, key: string | undefined, workerStore: WorkerStore): boolean {
	if (!key || keyNameRefusal(key)) return false;
	try {
		const target = normalizeKey(key);
		for (const row of workerStore.readAll()) {
			if (normalizeKey(workerOwnerKey(row) ?? "") !== target) continue;
			if (RECOVERY_STATUSES.has(row.status)) return true;
			if (row.status === "running") {
				const risk = readTaskProgress(path.dirname(row.taskPath))?.checkpoint?.risk;
				if (risk === "mid" || risk === "high") return true;
			}
		}
	} catch {
		// Ignore transient store read errors.
	}
	const replanDir = path.join(agenticdocRoot, key, "evidence", "replan");
	try {
		for (const name of fs.readdirSync(replanDir)) {
			if (!name.endsWith(".json")) continue;
			const parsed = JSON.parse(fs.readFileSync(path.join(replanDir, name), "utf8")) as {
				state?: unknown;
				plan?: { action?: unknown };
			};
			if (parsed.state !== "applied" || parsed.plan?.action === "escalate") return true;
		}
	} catch {
		// No replan dir or unreadable ticket.
	}
	return false;
}

function hasPendingGateSignal(agenticdocRoot: string): boolean {
	try {
		if (readGateReminders(agenticdocRoot).length > 0) return true;
	} catch {
		// Ignore missing reminder ledger.
	}
	const dir = gatesDir(path.dirname(agenticdocRoot));
	try {
		for (const name of fs.readdirSync(dir)) {
			if (!name.endsWith(".md")) continue;
			const fullPath = path.join(dir, name);
			const text = fs.readFileSync(fullPath, "utf8");
			try {
				const gate = parseGateFile(text, fullPath);
				if (gate.status === "pending") return true;
			} catch {
				// Fall back to lightweight frontmatter status check for partial/manual gate stubs.
				if (/^---\r?\n[\s\S]*?\bstatus:\s*pending\b[\s\S]*?\r?\n---/.test(text)) return true;
			}
		}
	} catch {
		// No autopilot gates directory.
	}
	return false;
}

function sameList(left: readonly string[], right: readonly string[]): boolean {
	return left.length === right.length && left.every((value, index) => value === right[index]);
}

/**
 * Progressive disclosure for low-frequency PM extension tools (orthogonal to
 * `mw-hide-decision-tools-when-off`, which manages the 4 decision tools).
 */
export function registerPmToolDisclosure(pi: ExtensionAPI, deps: PmToolDisclosureDeps): PmToolDisclosureHandle {
	const unlocked = new Set<PmDisclosedGroup>();

	const registeredNames = (): Set<string> => new Set(pi.getAllTools().map((tool) => tool.name));

	const syncActiveTools = (): void => {
		const key = deps.getActiveKey();
		if (!unlocked.has("recovery") && hasRecoverySignal(deps.agenticdocRoot, key, deps.workerStore)) {
			unlocked.add("recovery");
		}
		if (!unlocked.has("gate") && hasPendingGateSignal(deps.agenticdocRoot)) {
			unlocked.add("gate");
		}

		const active = pi.getActiveTools();
		const hidden = new Set<string>();
		if (!unlocked.has("recovery")) {
			for (const name of PM_DISCLOSED_GROUPS.recovery) hidden.add(name);
		}
		if (!unlocked.has("gate")) {
			for (const name of PM_DISCLOSED_GROUPS.gate) hidden.add(name);
		}
		if (!deps.hasPendingTrim?.()) hidden.add(PM_EPHEMERAL_TOOLS.trim);
		if (!deps.hasPendingPmStateCompaction?.()) hidden.add(PM_EPHEMERAL_TOOLS.compactSummary);

		const next = active.filter((name) => !hidden.has(name));
		const known = registeredNames();
		for (const group of unlocked) {
			for (const name of PM_DISCLOSED_GROUPS[group]) {
				if (known.has(name) && !next.includes(name)) next.push(name);
			}
		}
		if (!sameList(active, next)) {
			pi.setActiveTools(next);
		}
	};

	const unlockGroup = (group: PmDisclosedGroup | "all"): string[] => {
		const targets: PmDisclosedGroup[] = group === "all" ? ["recovery", "gate"] : [group];
		for (const target of targets) unlocked.add(target);
		const active = pi.getActiveTools();
		const known = registeredNames();
		const added: string[] = [];
		const next = [...active];
		for (const target of targets) {
			for (const name of PM_DISCLOSED_GROUPS[target]) {
				if (known.has(name) && !next.includes(name)) {
					next.push(name);
					added.push(name);
				}
			}
		}
		if (!sameList(active, next)) pi.setActiveTools(next);
		return targets.flatMap((target) => [...PM_DISCLOSED_GROUPS[target]]).filter((name) => known.has(name));
	};

	pi.registerTool({
		name: ENABLE_MW_TOOLS_NAME,
		label: "Enable MW tool group",
		description:
			"Progressively unlock hidden MW PM tool groups on demand: recovery (replan_tasks, read_worker_progress, extend_worker_deadline), gate (pm_gate_followup), or all.",
		parameters: Type.Object({
			group: Type.Union([Type.Literal("recovery"), Type.Literal("gate"), Type.Literal("all")]),
		}),
		execute: async (_id, params) => {
			const group = (params as { group: PmDisclosedGroup | "all" }).group;
			const tools = unlockGroup(group);
			return {
				content: [
					{
						type: "text",
						text: JSON.stringify({ unlocked: group, tools }),
					},
				],
				details: { unlocked: group, tools },
			};
		},
	});

	pi.on("before_agent_start", () => {
		syncActiveTools();
		return undefined;
	});

	return {
		unlockGroup,
		unlockedGroups: () => [...unlocked],
	};
}
