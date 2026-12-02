import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import type { ToolCallEvent } from "../src/core/extensions/types.ts";
import { applyPlanModeToPlanFile } from "../src/extensions/agent-team-loop/pm/plan-mode-command.ts";
import { buildPmRolePrompt, PARALLEL_PROTOCOL_MARKER } from "../src/extensions/agent-team-loop/pm/pm-orchestrator.ts";
import {
	evaluateRollingToolCall,
	ROLLING_PROTOCOL_MARKER,
} from "../src/extensions/agent-team-loop/pm/rolling-guard.ts";
import { WorkerStore } from "../src/extensions/agent-team-loop/shared/worker-store.ts";

const tmpDirs: string[] = [];

function makeProject(): { projectDir: string; root: string; workerStore: WorkerStore } {
	const projectDir = fs.mkdtempSync(path.join(os.tmpdir(), "mw-rolling-guard-"));
	tmpDirs.push(projectDir);
	const root = path.join(projectDir, ".agenticdoc");
	fs.mkdirSync(root, { recursive: true });
	return { projectDir, root, workerStore: new WorkerStore(root) };
}

function writeWorkersTable(root: string, rows: string[]): void {
	fs.writeFileSync(path.join(root, "_workers.parallel"), `# mw-queue:v2\n${rows.join("\n")}\n`, "utf8");
}

function makeCtx(options: { hasUI?: boolean; confirmResult?: boolean } = {}) {
	const prompts: Array<{ title: string; body: string }> = [];
	const ctx = {
		hasUI: options.hasUI ?? true,
		ui: {
			async confirm(title: string, body: string) {
				prompts.push({ title, body });
				return options.confirmResult ?? true;
			},
		},
	};
	return { ctx: ctx as unknown as Parameters<typeof evaluateRollingToolCall>[1], prompts };
}

function toolEvent(toolName: string, input: Record<string, unknown>): ToolCallEvent {
	return { type: "tool_call", toolCallId: "tc-1", toolName, input } as unknown as ToolCallEvent;
}

afterEach(() => {
	for (const dir of tmpDirs.splice(0)) {
		fs.rmSync(dir, { recursive: true, force: true });
	}
});

describe("rolling-guard runtime hard blocks", () => {
	it("blocks direct model writes to plan-mode.json", async () => {
		const { projectDir, root, workerStore } = makeProject();
		const { ctx } = makeCtx();
		const res = await evaluateRollingToolCall(
			toolEvent("write", { path: ".agenticdoc/demo/plan-mode.json", content: '{"plan_mode":"upfront"}' }),
			ctx,
			{ projectDir, agenticdocRoot: root, workerStore, getWatchKey: () => "demo" },
		);
		expect(res?.block).toBe(true);
		expect(res?.reason).toContain("plan-mode.json");
	});

	it("enforces single-unfinished-card lock on tasks/ and plan.md, allowing in-place fix and next card after done", async () => {
		const { projectDir, root, workerStore } = makeProject();
		applyPlanModeToPlanFile(root, "demo", { ok: true, action: "rolling", planNext: "auto", maxTasks: 3 });
		const { ctx } = makeCtx();
		const deps = { projectDir, agenticdocRoot: root, workerStore, getWatchKey: () => "demo" };

		// Writing plan.md with 2 unfinished tasks is blocked
		const badPlan = "# Plan\n\n## 保留任务\n| T-01-a | one |\n| T-02-b | two |\n";
		const planBlock = await evaluateRollingToolCall(
			toolEvent("write", { path: ".agenticdoc/demo/plan.md", content: badPlan }),
			ctx,
			deps,
		);
		expect(planBlock?.block).toBe(true);
		expect(planBlock?.reason).toContain("最多 1 个未完成任务");

		// Writing plan.md with 1 unfinished task is allowed
		const okPlan = "# Plan\n\n## 保留任务\n| T-01-a | one |\n";
		expect(
			await evaluateRollingToolCall(
				toolEvent("write", { path: ".agenticdoc/demo/plan.md", content: okPlan }),
				ctx,
				deps,
			),
		).toBeUndefined();

		// Creating 1st task card is allowed
		const card1Rel = ".agenticdoc/demo/tasks/T-01-a.md";
		expect(
			await evaluateRollingToolCall(toolEvent("write", { path: card1Rel, content: "# T-01-a\n" }), ctx, deps),
		).toBeUndefined();
		fs.mkdirSync(path.join(root, "demo", "tasks"), { recursive: true });
		fs.writeFileSync(path.join(projectDir, card1Rel), "# T-01-a\n", "utf8");

		// In-place update of existing 1st card is allowed
		expect(
			await evaluateRollingToolCall(toolEvent("write", { path: card1Rel, content: "# T-01-a fixed\n" }), ctx, deps),
		).toBeUndefined();

		// Creating 2nd card while 1st is unfinished is blocked
		const card2Rel = ".agenticdoc/demo/tasks/T-02-b.md";
		const block2 = await evaluateRollingToolCall(
			toolEvent("write", { path: card2Rel, content: "# T-02-b\n" }),
			ctx,
			deps,
		);
		expect(block2?.block).toBe(true);
		expect(block2?.reason).toContain("T-01-a.md");

		// Once 1st card is done in _workers.parallel, creating 2nd card is allowed
		const wDir = path.join(root, "demo", "workers", "demo-t01");
		fs.mkdirSync(wDir, { recursive: true });
		const taskFile = path.join(wDir, "task.md");
		fs.writeFileSync(taskFile, "card_path: tasks/T-01-a.md\n", "utf8");
		writeWorkersTable(root, [
			`demo-t01 | done | pi | timi | ${taskFile} | 2026-12-02T17:00:00Z | 2026-12-02T17:05:00Z | m | manual`,
		]);

		expect(
			await evaluateRollingToolCall(toolEvent("write", { path: card2Rel, content: "# T-02-b\n" }), ctx, deps),
		).toBeUndefined();
	});

	it("requires ctx.ui.confirm in rolling(manual) mode and blocks when rejected or headless", async () => {
		const { projectDir, root, workerStore } = makeProject();
		applyPlanModeToPlanFile(root, "demo", { ok: true, action: "rolling", planNext: "manual", maxTasks: 3 });
		const deps = { projectDir, agenticdocRoot: root, workerStore, getWatchKey: () => "demo" };
		const ev = toolEvent("write", { path: ".agenticdoc/demo/tasks/T-01-a.md", content: "# T-01-a\nGoal: test" });

		// Rejected by user -> blocked
		const rejected = makeCtx({ hasUI: true, confirmResult: false });
		const r1 = await evaluateRollingToolCall(ev, rejected.ctx, deps);
		expect(r1?.block).toBe(true);
		expect(rejected.prompts.length).toBe(1);
		expect(rejected.prompts[0].body).toContain("1/3");

		// Headless -> blocked
		const headless = makeCtx({ hasUI: false });
		const r2 = await evaluateRollingToolCall(ev, headless.ctx, deps);
		expect(r2?.block).toBe(true);

		// Approved -> allowed
		const approved = makeCtx({ hasUI: true, confirmResult: true });
		expect(await evaluateRollingToolCall(ev, approved.ctx, deps)).toBeUndefined();
	});

	it("blocks parallel dispatch_worker, records Rolling-Started on auto dispatch, and blocks on budget exhaustion", async () => {
		const { projectDir, root, workerStore } = makeProject();
		applyPlanModeToPlanFile(root, "demo", {
			ok: true,
			action: "rolling",
			planNext: "auto",
			maxTasks: 2,
			maxDurationMin: 30,
		});
		const pmPath = path.join(root, "demo", "pm-state.md");
		fs.writeFileSync(pmPath, "# PM State: demo\n- Phase: EXECUTE\n- Updated: 2026-12-02 17:00\n", "utf8");
		const { ctx } = makeCtx();
		const startMs = Date.parse("2026-12-02T17:00:00Z");

		// First dispatch allowed & writes Rolling-Started
		const dispatchEv = toolEvent("dispatch_worker", {
			task_key: "demo-t01",
			card_path: ".agenticdoc/demo/tasks/T-01-a.md",
		});
		expect(
			await evaluateRollingToolCall(dispatchEv, ctx, {
				projectDir,
				agenticdocRoot: root,
				workerStore,
				getWatchKey: () => "demo",
				nowMs: () => startMs,
			}),
		).toBeUndefined();
		expect(fs.readFileSync(pmPath, "utf8")).toContain("- Rolling-Started: 2026-12-02T17:00:00.000Z");

		// In-flight worker blocks parallel dispatch
		const wDir = path.join(root, "demo", "workers", "demo-t01");
		fs.mkdirSync(wDir, { recursive: true });
		const taskFile = path.join(wDir, "task.md");
		fs.writeFileSync(taskFile, "card_path: tasks/T-01-a.md\n", "utf8");
		writeWorkersTable(root, [
			`demo-t01 | running | pi | timi | ${taskFile} | 2026-12-02T17:00:00Z | 2026-12-02T17:01:00Z | m | manual`,
		]);
		const parBlock = await evaluateRollingToolCall(dispatchEv, ctx, {
			projectDir,
			agenticdocRoot: root,
			workerStore,
			getWatchKey: () => "demo",
			nowMs: () => startMs + 5 * 60_000,
		});
		expect(parBlock?.block).toBe(true);
		expect(parBlock?.reason).toContain("禁止并行派发");

		// Mark worker done, then advance clock past 30m duration budget -> blocks dispatch & new card
		writeWorkersTable(root, [
			`demo-t01 | done | pi | timi | ${taskFile} | 2026-12-02T17:00:00Z | 2026-12-02T17:10:00Z | m | manual`,
		]);
		const timeBlock = await evaluateRollingToolCall(dispatchEv, ctx, {
			projectDir,
			agenticdocRoot: root,
			workerStore,
			getWatchKey: () => "demo",
			nowMs: () => startMs + 31 * 60_000,
		});
		expect(timeBlock?.block).toBe(true);
		expect(timeBlock?.reason).toContain("时长预算已耗尽");
	});

	it("injects ROLLING_PROTOCOL (suppressing PARALLEL_PROTOCOL) for rolling keys and preserves PARALLEL_PROTOCOL for upfront", () => {
		const { root } = makeProject();
		applyPlanModeToPlanFile(root, "roll-k", {
			ok: true,
			action: "rolling",
			planNext: "manual",
			maxTasks: 4,
		});
		const rollingPrompt = buildPmRolePrompt("BASE", root, "roll-k");
		expect(rollingPrompt).toContain(ROLLING_PROTOCOL_MARKER);
		expect(rollingPrompt).toContain("left=4");
		expect(rollingPrompt).not.toContain(PARALLEL_PROTOCOL_MARKER);

		const upfrontPrompt = buildPmRolePrompt("BASE", root, "upfront-k");
		expect(upfrontPrompt).toContain(PARALLEL_PROTOCOL_MARKER);
		expect(upfrontPrompt).not.toContain(ROLLING_PROTOCOL_MARKER);
	});
});
