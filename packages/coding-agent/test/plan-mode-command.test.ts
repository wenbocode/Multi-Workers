import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import {
	applyPlanModeToPlanFile,
	parsePlanModeArgs,
	runPlanModeCommand,
} from "../src/extensions/agent-team-loop/pm/plan-mode-command.ts";
import { IndexStore } from "../src/extensions/agent-team-loop/shared/index-store.ts";

const tmpDirs: string[] = [];

function makeRoot(): string {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "mw-plan-cmd-"));
	tmpDirs.push(dir);
	const root = path.join(dir, ".agenticdoc");
	fs.mkdirSync(root, { recursive: true });
	return root;
}

function writeIndex(root: string, rows: string[]): void {
	const header =
		"| Key | Status | Phase | ClaimId | Deps | Desc | Updated |\n| --- | --- | --- | --- | --- | --- | --- |\n";
	fs.writeFileSync(path.join(root, "_index.parallel"), `${header}${rows.join("\n")}\n`, "utf8");
}

afterEach(() => {
	for (const dir of tmpDirs.splice(0)) {
		fs.rmSync(dir, { recursive: true, force: true });
	}
});

describe("parsePlanModeArgs", () => {
	it("parses show, upfront, and rolling flags", () => {
		expect(parsePlanModeArgs("")).toEqual({ ok: true, action: "show" });
		expect(parsePlanModeArgs("show")).toEqual({ ok: true, action: "show" });
		expect(parsePlanModeArgs("upfront")).toEqual({ ok: true, action: "upfront" });
		expect(parsePlanModeArgs("rolling --next auto --max-tasks 6 --max-min 120")).toEqual({
			ok: true,
			action: "rolling",
			planNext: "auto",
			maxTasks: 6,
			maxDurationMin: 120,
		});
		expect(parsePlanModeArgs("rolling --next=manual --max-tasks=4")).toEqual({
			ok: true,
			action: "rolling",
			planNext: "manual",
			maxTasks: 4,
		});
	});

	it("rejects invalid arguments fail-closed", () => {
		expect(parsePlanModeArgs("hybrid").ok).toBe(false);
		expect(parsePlanModeArgs("rolling --next foo").ok).toBe(false);
		expect(parsePlanModeArgs("rolling --max-tasks 0").ok).toBe(false);
		expect(parsePlanModeArgs("rolling --max-min -5").ok).toBe(false);
		expect(parsePlanModeArgs("rolling --unknown 1").ok).toBe(false);
	});
});

describe("applyPlanModeToPlanFile and runPlanModeCommand", () => {
	it("persists plan-mode.json without creating premature plan.md, and syncs existing plan.md preserving body", () => {
		const root = makeRoot();
		const res1 = applyPlanModeToPlanFile(root, "demo", {
			ok: true,
			action: "rolling",
			planNext: "auto",
			maxTasks: 8,
			maxDurationMin: 90,
		});
		expect(res1.planUpdated).toBe(false);
		const planPath = path.join(root, "demo", "plan.md");
		expect(fs.existsSync(planPath)).toBe(false);
		expect(fs.existsSync(res1.configPath)).toBe(true);

		// Once PM creates plan.md without rolling headers, plan-mode.json still stays authoritative
		// and subsequent /mw plan updates sync the existing plan.md header while preserving body.
		fs.writeFileSync(
			planPath,
			"# Plan: demo\n\n## 计划裁剪\n\n- 保留首卡\n\n## 保留任务\n\n| T-01-a | 产出 |\n",
			"utf8",
		);
		const res2 = applyPlanModeToPlanFile(root, "demo", { ok: true, action: "rolling", maxTasks: 5 });
		expect(res2.planUpdated).toBe(true);
		const text2 = fs.readFileSync(planPath, "utf8");
		expect(text2).toContain("> plan_mode: rolling");
		expect(text2).toContain("> plan_next: auto");
		expect(text2).toContain("> rolling_max_tasks: 5");
		expect(text2).toContain("> rolling_max_duration_min: 90");
		expect(text2).toContain("## 计划裁剪");
		expect(text2).toContain("| T-01-a | 产出 |");

		// Switch back to upfront: updates plan-mode.json and strips rolling-only headers, preserves body
		applyPlanModeToPlanFile(root, "demo", { ok: true, action: "upfront" });
		const text3 = fs.readFileSync(planPath, "utf8");
		expect(text3).toContain("> plan_mode: upfront");
		expect(text3).not.toContain("plan_next:");
		expect(text3).not.toContain("rolling_max_tasks:");
		expect(text3).toContain("## 计划裁剪");
	});

	it("rejects --max-min when effective plan_next is manual", () => {
		const root = makeRoot();
		expect(() =>
			applyPlanModeToPlanFile(root, "demo", {
				ok: true,
				action: "rolling",
				planNext: "manual",
				maxDurationMin: 60,
			}),
		).toThrow(/--max-min/);
	});

	it("enforces window ownership and refreshes watch callback on update", () => {
		const root = makeRoot();
		writeIndex(root, ["| demo | active | PLAN | HOST:99 | — | test | 2026-12-02 11:00 |"]);
		const store = new IndexStore(root);
		const notes: Array<{ msg: string; level: string }> = [];
		const ctx = {
			ui: {
				notify(msg: string, level = "info") {
					notes.push({ msg, level });
				},
			},
		} as unknown as Parameters<typeof runPlanModeCommand>[0];

		// Unbound window refused
		expect(runPlanModeCommand(ctx, root, store, "OTHER:1", "rolling")).toBe(false);
		expect(notes.at(-1)?.level).toBe("warning");

		// Bound window switches to rolling+auto and triggers refresh callback
		let refreshedKey = "";
		expect(
			runPlanModeCommand(ctx, root, store, "HOST:99", "rolling --next auto --max-tasks 6 --max-min 120", (k) => {
				refreshedKey = k;
			}),
		).toBe(true);
		expect(refreshedKey).toBe("demo");
		expect(notes.at(-1)?.msg).toContain("rolling(auto) tasks 0/6 (left 6) time -/120m");

		// show reports rolling snapshot
		expect(runPlanModeCommand(ctx, root, store, "HOST:99", "show")).toBe(true);
		expect(notes.at(-1)?.msg).toContain("[demo] rolling(auto) tasks 0/6 (left 6)");

		// switch back to upfront
		expect(runPlanModeCommand(ctx, root, store, "HOST:99", "upfront")).toBe(true);
		expect(runPlanModeCommand(ctx, root, store, "HOST:99", "show")).toBe(true);
		expect(notes.at(-1)?.msg).toContain("[demo] plan_mode: upfront");
	});
});
