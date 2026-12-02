import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { readMonitorState, renderMonitorLines } from "../src/extensions/agent-team-loop/autopilot/monitor.ts";
import { renderWatchLines } from "../src/extensions/agent-team-loop/pm/ui-bridge.ts";
import { AckStore } from "../src/extensions/agent-team-loop/shared/ack-store.ts";
import { IndexStore } from "../src/extensions/agent-team-loop/shared/index-store.ts";
import { formatRollingBudgetLine, readRollingBudget } from "../src/extensions/agent-team-loop/shared/rolling-budget.ts";
import { WorkerStore } from "../src/extensions/agent-team-loop/shared/worker-store.ts";

const tmpDirs: string[] = [];

function makeProject(): string {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "mw-rolling-budget-"));
	tmpDirs.push(dir);
	fs.mkdirSync(path.join(dir, ".agenticdoc"), { recursive: true });
	return dir;
}

function writeKey(
	projectDir: string,
	key: string,
	options: {
		plan: string;
		pmState?: string;
		cards?: string[];
		active?: boolean;
	},
): void {
	const root = path.join(projectDir, ".agenticdoc");
	const keyDir = path.join(root, key);
	fs.mkdirSync(keyDir, { recursive: true });
	fs.writeFileSync(path.join(keyDir, "plan.md"), options.plan, "utf8");
	if (options.pmState !== undefined) {
		fs.writeFileSync(path.join(keyDir, "pm-state.md"), options.pmState, "utf8");
	}
	if (options.cards && options.cards.length > 0) {
		const tasksDir = path.join(keyDir, "tasks");
		fs.mkdirSync(tasksDir, { recursive: true });
		for (const card of options.cards) {
			fs.writeFileSync(path.join(tasksDir, card), `# ${card}\n`, "utf8");
		}
	}
	if (options.active !== false) {
		const idxPath = path.join(root, "_index.parallel");
		const header =
			"| Key | Status | Phase | ClaimId | Deps | Desc | Updated |\n| --- | --- | --- | --- | --- | --- | --- |\n";
		const row = `| ${key} | active | EXECUTE | HOST:1234 | — | test | 2026-12-02 01:00 |\n`;
		if (!fs.existsSync(idxPath)) {
			fs.writeFileSync(idxPath, header + row, "utf8");
		} else {
			fs.appendFileSync(idxPath, row, "utf8");
		}
	}
}

afterEach(() => {
	for (const dir of tmpDirs.splice(0)) {
		fs.rmSync(dir, { recursive: true, force: true });
	}
});

describe("rolling-budget shared parser + monitor + watch", () => {
	it("returns null for upfront keys even if plan_next is present", () => {
		const dir = makeProject();
		writeKey(dir, "upfront-key", {
			plan: "# Plan\n\n> plan_mode: upfront\n> plan_next: manual\n> rolling_max_tasks: 5\n\n## 保留任务\n| T-01-a | x |\n",
			cards: ["T-01-a.md"],
		});
		const root = path.join(dir, ".agenticdoc");
		expect(readRollingBudget(root, "upfront-key", Date.parse("2026-12-02T02:00:00+08:00"))).toBeNull();

		const snap = readMonitorState(dir, Date.parse("2026-12-02T02:00:00+08:00"));
		expect(snap.rollingBudgets).toBeUndefined();
		const monitorLines = renderMonitorLines(snap);
		expect(monitorLines.some((l) => l.includes("rolling:"))).toBe(false);

		const watchLines = renderWatchLines(
			new IndexStore(root),
			new WorkerStore(root),
			new AckStore(root),
			root,
			"upfront-key",
		);
		expect(watchLines.some((l) => l.includes("rolling("))).toBe(false);
	});

	it("renders rolling(manual) without duration and flags LAST TASK", () => {
		const dir = makeProject();
		writeKey(dir, "roll-manual", {
			plan: "# Plan\n\n> plan_mode: rolling\n> plan_next: manual\n> rolling_max_tasks: 3\n> rolling_max_duration_min: 60\n\n## 保留任务\n| T-01-a | x |\n| T-02-b | y |\n",
			cards: ["T-01-a.md", "T-02-b.md"],
		});
		const root = path.join(dir, ".agenticdoc");
		const budget = readRollingBudget(root, "roll-manual", Date.parse("2026-12-02T02:00:00+08:00"));
		expect(budget).not.toBeNull();
		expect(budget?.planNext).toBe("manual");
		expect(budget?.tasksUsed).toBe(2);
		expect(budget?.tasksMax).toBe(3);
		expect(budget?.tasksLeft).toBe(1);
		expect(budget?.durationMaxMin).toBeNull();
		expect(budget?.lastTask).toBe(true);
		expect(budget?.budgetExceeded).toBe(false);

		const formatted = formatRollingBudgetLine(budget!, { prefix: "rolling: ", includeKey: true });
		expect(formatted).toBe("rolling: [roll-manual] rolling(manual) tasks 2/3 (left 1) LAST TASK");
	});

	it("renders rolling(auto) with duration in both monitor and watch and flags BUDGET EXCEEDED", () => {
		const dir = makeProject();
		writeKey(dir, "roll-auto", {
			plan: "# Plan\n\n> plan_mode: rolling\n> plan_next: auto\n> rolling_max_tasks: 5\n> rolling_max_duration_min: 120\n\n## 保留任务\n| T-01-a | x |\n| T-02-b | y |\n",
			pmState: "# PM State\n- Phase: EXECUTE\n- Rolling-Started: 2026-12-02T01:00:00+08:00\n",
			cards: ["T-01-a.md", "T-02-b.md"],
		});
		const root = path.join(dir, ".agenticdoc");
		const nowOk = Date.parse("2026-12-02T01:42:00+08:00");
		const snap = readMonitorState(dir, nowOk);
		expect(snap.rollingBudgets?.length).toBe(1);
		const monitorLines = renderMonitorLines(snap);
		expect(monitorLines).toContain("rolling: [roll-auto] rolling(auto) tasks 2/5 (left 3) time 42/120m (left 78m)");

		const watchLines = renderWatchLines(
			new IndexStore(root),
			new WorkerStore(root),
			new AckStore(root),
			root,
			"roll-auto",
		);
		expect(watchLines[1]).toContain("rolling(auto) tasks 2/5 (left 3)");

		const nowOver = Date.parse("2026-12-02T03:05:00+08:00");
		const exceeded = readRollingBudget(root, "roll-auto", nowOver);
		expect(exceeded?.budgetExceeded).toBe(true);
		expect(formatRollingBudgetLine(exceeded!)).toContain("BUDGET EXCEEDED");
	});
});
