import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import type { ToolCallEvent } from "../src/core/extensions/types.ts";
import { applyPlanModeToPlanFile } from "../src/extensions/agent-team-loop/pm/plan-mode-command.ts";
import {
	buildPmRolePrompt,
	PARALLEL_PLAN_PROTOCOL_MARKER,
} from "../src/extensions/agent-team-loop/pm/pm-orchestrator.ts";
import {
	evaluateRollingToolCall,
	ROLLING_PLAN_PROTOCOL_MARKER,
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

	it("keeps PARALLEL_PLAN_PROTOCOL and ROLLING_PLAN_PROTOCOL mutually exclusive while preserving common PM rules", () => {
		const { root } = makeProject();
		applyPlanModeToPlanFile(root, "roll-k", {
			ok: true,
			action: "rolling",
			planNext: "manual",
			maxTasks: 4,
		});
		const rollingPrompt = buildPmRolePrompt("BASE", root, "roll-k");
		expect(rollingPrompt).toContain(ROLLING_PLAN_PROTOCOL_MARKER);
		expect(rollingPrompt).toContain("left=4");
		expect(rollingPrompt).not.toContain(PARALLEL_PLAN_PROTOCOL_MARKER);
		expect(rollingPrompt).not.toContain("在同一轮派出所有同时就绪的卡");
		// Preserves shared common PM rules
		expect(rollingPrompt).toContain("spec_goal");
		expect(rollingPrompt).toContain("必要功能路径");
		expect(rollingPrompt).toContain("write_face");
		expect(rollingPrompt).toContain("extend_worker_deadline");

		const upfrontPrompt = buildPmRolePrompt("BASE", root, "upfront-k");
		expect(upfrontPrompt).toContain(PARALLEL_PLAN_PROTOCOL_MARKER);
		expect(upfrontPrompt).toContain("在同一轮派出所有同时就绪的卡");
		expect(upfrontPrompt).not.toContain(ROLLING_PLAN_PROTOCOL_MARKER);
	});

	it("allows creating the last card after plan.md lists it (no off-by-one, including max-tasks=1)", async () => {
		const { projectDir, root, workerStore } = makeProject();
		applyPlanModeToPlanFile(root, "one-shot", { ok: true, action: "rolling", planNext: "auto", maxTasks: 1 });
		const { ctx } = makeCtx();
		const deps = { projectDir, agenticdocRoot: root, workerStore, getWatchKey: () => "one-shot" };

		// PM writes plan.md listing T-01-only BEFORE creating tasks/T-01-only.md
		fs.writeFileSync(
			path.join(root, "one-shot", "plan.md"),
			"# Plan\n\n## 保留任务\n| T-01-only | single |\n",
			"utf8",
		);
		expect(
			await evaluateRollingToolCall(
				toolEvent("write", { path: ".agenticdoc/one-shot/tasks/T-01-only.md", content: "# T-01-only\n" }),
				ctx,
				deps,
			),
		).toBeUndefined();

		// Once T-01-only.md exists and is done, a 2nd card is blocked by 1/1 quota
		const card1 = path.join(root, "one-shot", "tasks", "T-01-only.md");
		fs.mkdirSync(path.dirname(card1), { recursive: true });
		fs.writeFileSync(card1, "# T-01-only\n- status: done\n", "utf8");
		const overQuota = await evaluateRollingToolCall(
			toolEvent("write", { path: ".agenticdoc/one-shot/tasks/T-02-extra.md", content: "# T-02\n" }),
			ctx,
			deps,
		);
		expect(overQuota?.block).toBe(true);
		expect(overQuota?.reason).toContain("1/1");
	});

	it("blocks bash writes to plan-mode.json, plan.md, and tasks/ while allowing read-only bash", async () => {
		const { projectDir, root, workerStore } = makeProject();
		applyPlanModeToPlanFile(root, "demo", { ok: true, action: "rolling", planNext: "auto", maxTasks: 3 });
		const { ctx } = makeCtx();
		const deps = { projectDir, agenticdocRoot: root, workerStore, getWatchKey: () => "demo" };

		const b1 = await evaluateRollingToolCall(
			toolEvent("bash", { command: 'echo "{}" > .agenticdoc/demo/plan-mode.json' }),
			ctx,
			deps,
		);
		expect(b1?.block).toBe(true);
		expect(b1?.reason).toContain("plan-mode.json");

		const b2 = await evaluateRollingToolCall(
			toolEvent("bash", { command: "echo hi > .agenticdoc/demo/tasks/T-02-sneaky.md" }),
			ctx,
			deps,
		);
		expect(b2?.block).toBe(true);
		expect(b2?.reason).toContain("bash");

		const b3 = await evaluateRollingToolCall(
			toolEvent("bash", { command: "echo hi > .agenticdoc/demo/plan.md" }),
			ctx,
			deps,
		);
		expect(b3?.block).toBe(true);

		// Read-only bash command is allowed
		expect(
			await evaluateRollingToolCall(toolEvent("bash", { command: "cat .agenticdoc/demo/plan.md" }), ctx, deps),
		).toBeUndefined();
	});
});
