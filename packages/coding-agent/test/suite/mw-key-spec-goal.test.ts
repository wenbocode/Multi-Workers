import * as fs from "node:fs";
import { tmpdir } from "node:os";
import * as path from "node:path";
import { fauxAssistantMessage, fauxToolCall } from "@earendil-works/pi-ai";
import { afterEach, expect, it, vi } from "vitest";
import { emitSessionShutdownEvent } from "../../src/core/extensions/runner.ts";
import {
	GOAL_REANCHOR_ENTRY_TYPE,
	PARALLEL_PLAN_PROTOCOL,
	pmActivate,
} from "../../src/extensions/agent-team-loop/pm/pm-orchestrator.ts";
import { registerReplanTool } from "../../src/extensions/agent-team-loop/pm/replan.ts";
import { WATCH_ENTRY_TYPE, windowClaimId } from "../../src/extensions/agent-team-loop/pm/ui-bridge.ts";
import { IndexStore } from "../../src/extensions/agent-team-loop/shared/index-store.ts";
import {
	appendKeyGoal,
	formatKeyGoalReanchor,
	isKeySpecGoalEnabled,
	KEY_GOAL_REANCHOR_HEADING,
	SPEC_GOAL_CONFIG_FILE,
	writeKeySpecGoalEnabled,
} from "../../src/extensions/agent-team-loop/shared/key-goal.ts";
import { readRunState } from "../../src/extensions/agent-team-loop/shared/run-store.ts";
import {
	GOAL_PRUNING_PROTOCOL,
	GOAL_REANCHOR_PROMPT,
} from "../../src/extensions/agent-team-loop/shared/spec-goal-prompt.ts";
import { WorkerStore } from "../../src/extensions/agent-team-loop/shared/worker-store.ts";
import { workerModeActivate } from "../../src/extensions/agent-team-loop/worker/worker-mode.ts";
import { createHarness, getMessageText, type Harness } from "./harness.ts";

const goalA = "Deliver Alpha. The project gains a verified Alpha path.";
const goalB = "Deliver Beta. The project gains a verified Beta path.";
const marker = "## [mw] Current key goal";
const harnesses: Harness[] = [];
const roots: string[] = [];

function write(file: string, text: string): void {
	fs.mkdirSync(path.dirname(file), { recursive: true });
	fs.writeFileSync(file, text);
}

function project(): string {
	const root = fs.mkdtempSync(path.join(tmpdir(), "mw-key-spec-goal-"));
	roots.push(root);
	// A live process in the isolated fixture keeps PM startup from launching a service.
	write(path.join(root, ".mw", "mw.pid"), String(process.pid));
	return root;
}

function spec(goal: string): string {
	return `# Specification\n\n## §0 Goal Alignment\n\n### spec_goal\n\n${goal}\n\n### Constraints\n\nInternal details.\n`;
}

async function closeHarness(harness: Harness): Promise<void> {
	await emitSessionShutdownEvent(harness.session.extensionRunner, { type: "session_shutdown", reason: "quit" });
	harness.cleanup();
}

afterEach(async () => {
	for (const harness of harnesses.splice(0)) await closeHarness(harness);
	for (const root of roots.splice(0)) fs.rmSync(root, { recursive: true, force: true });
	vi.unstubAllEnvs();
	vi.restoreAllMocks();
});

async function capturePrompt(harness: Harness): Promise<string> {
	let systemPrompt: string | undefined;
	harness.setResponses([
		(context) => {
			systemPrompt = context.systemPrompt;
			return fauxAssistantMessage("Done.");
		},
	]);
	await harness.session.prompt("Continue the current work.");
	expect(systemPrompt).toBeDefined();
	return systemPrompt ?? "";
}

it("reads only the goal of the selected workflow when enabled and preserves it across a replan", () => {
	const docRoot = path.join(project(), ".agenticdoc");
	const keyDir = path.join(docRoot, "alpha");
	const specFile = path.join(keyDir, "spec.md");
	write(specFile, `# Example\n\n~~~markdown\n${spec("Example goal.")}\n~~~\n\n${spec(goalA)}`.replace(/\n/g, "\r\n"));
	// Default ON: no spec-goal.json -> system prompt and re-anchor are injected automatically.
	expect(isKeySpecGoalEnabled(docRoot, "alpha")).toBe(true);
	const before = appendKeyGoal("Base", docRoot, "alpha");
	expect(before).toBe(`Base\n\n${marker} (alpha)\n\n${goalA}`);
	expect(appendKeyGoal(before, docRoot, "alpha")).toBe(before);
	expect(formatKeyGoalReanchor(docRoot, "alpha")).toContain(goalA);

	writeKeySpecGoalEnabled(docRoot, "alpha", true);
	expect(isKeySpecGoalEnabled(docRoot, "alpha")).toBe(true);

	fs.mkdirSync(path.join(keyDir, "evidence", "replan"), { recursive: true });
	fs.renameSync(specFile, path.join(keyDir, "evidence", "replan", "spec.md"));
	write(specFile, spec(goalA).replace("Internal details.", "Revised design reference."));
	write(path.join(keyDir, "plan.md"), "Reorder implementation.");
	expect(appendKeyGoal("Base", docRoot, "alpha")).toBe(before);

	write(
		path.join(keyDir, "codex_doc.md"),
		`# Record\n\n- Workflow: codex-lite\n\n## 目标\n\n<!-- template -->\n\n${goalB}\n\n## 接续须知\n\nPM data.\n`,
	);
	expect(appendKeyGoal("Base", docRoot, "alpha")).toBe(`Base\n\n${marker} (alpha)\n\n${goalB}`);

	// Turning off immediately disables injection without touching spec.md.
	writeKeySpecGoalEnabled(docRoot, "alpha", false);
	expect(appendKeyGoal("Base", docRoot, "alpha")).toBe("Base");
	expect(formatKeyGoalReanchor(docRoot, "alpha")).toBe("");
	write(path.join(keyDir, SPEC_GOAL_CONFIG_FILE), "{not-json");
	expect(isKeySpecGoalEnabled(docRoot, "alpha")).toBe(false);
});

it("omits the goal on a legacy, unrelated, disabled, or unbound key", () => {
	const docRoot = path.join(project(), ".agenticdoc");
	write(path.join(docRoot, "legacy", "spec.md"), "## §0 Goal Alignment\n\nExisting scope.\n");
	write(path.join(docRoot, "other", "spec.md"), "## Details\n\n### spec_goal\n\nWrong section.\n");
	write(path.join(docRoot, "_scratch", "spec.md"), spec(goalA));
	write(path.join(docRoot, "blank", "spec.md"), spec("<!-- Write a goal. -->"));
	write(path.join(docRoot, "disabled", "spec.md"), spec(goalA));
	writeKeySpecGoalEnabled(docRoot, "disabled", false);
	for (const key of ["legacy", "other", "blank"]) writeKeySpecGoalEnabled(docRoot, key, true);
	for (const key of ["legacy", "other", "_scratch", "blank", "disabled", "missing", undefined]) {
		expect(appendKeyGoal("Base", docRoot, key)).toBe("Base");
	}
});

it("sends one stable PM goal through tool continuations, compaction, and watch restoration", async () => {
	const root = project();
	const docRoot = path.join(root, ".agenticdoc");
	write(path.join(docRoot, "alpha", "spec.md"), spec(goalA));
	write(path.join(docRoot, "beta", "spec.md"), spec(goalB));
	writeKeySpecGoalEnabled(docRoot, "alpha", true);
	writeKeySpecGoalEnabled(docRoot, "beta", true);
	const startPm = async () => {
		const harness = await createHarness({
			initialActiveToolNames: ["switch_key"],
			settings: { compaction: { keepRecentTokens: 1 } },
			extensionFactories: [(pi) => pmActivate(pi, root)],
		});
		harnesses.push(harness);
		return harness;
	};
	const harness = await startPm();
	await harness.session.bindExtensions({});
	for (const key of ["alpha", "beta"]) {
		const previous = await capturePrompt(harness);
		const requests: Array<string | undefined> = [];
		harness.setResponses([
			(context) => {
				requests.push(context.systemPrompt);
				return fauxAssistantMessage(fauxToolCall("switch_key", { key }), { stopReason: "toolUse" });
			},
			(context) => {
				requests.push(context.systemPrompt);
				return fauxAssistantMessage("Switched.");
			},
		]);
		await harness.session.prompt(`Switch to ${key}.`);
		expect(requests).toEqual([previous, previous]);
		const current = await capturePrompt(harness);
		expect(current.split(marker)).toHaveLength(2);
		expect(current).toContain(PARALLEL_PLAN_PROTOCOL);
		expect(current).toMatch(key === "alpha" ? /Deliver Alpha/ : /Deliver Beta/);
		expect(current).not.toContain(key === "alpha" ? goalB : goalA);
		if (key === "alpha") {
			write(path.join(docRoot, key, "plan.md"), "New order. Same goal.");
			write(path.join(docRoot, key, "pm-state.md"), "- Phase: spec\n\nProgress changed.");
			harness.setResponses([
				fauxAssistantMessage("Compacted work history."),
				fauxAssistantMessage("Compacted current turn prefix."),
			]);
			await harness.session.compact();
			expect(harness.sessionManager.getEntries().some((entry) => entry.type === "compaction")).toBe(true);
			expect(await capturePrompt(harness)).toBe(current);
		}
	}
	const beforeRestart = await capturePrompt(harness);
	const watch = harness.sessionManager
		.getEntries()
		.filter((entry) => entry.type === "custom" && entry.customType === WATCH_ENTRY_TYPE)
		.at(-1);
	if (watch?.type !== "custom") throw new Error("PM did not persist a watch entry");
	await closeHarness(harness);
	harnesses.splice(harnesses.indexOf(harness), 1);

	const restarted = await startPm();
	restarted.sessionManager.appendCustomEntry(watch.customType, watch.data);
	await restarted.session.bindExtensions({});
	const restored = await capturePrompt(restarted);
	// The harness gives each session its own cwd in the base system prompt.
	expect(restored.split(PARALLEL_PLAN_PROTOCOL)[1]).toBe(beforeRestart.split(PARALLEL_PLAN_PROTOCOL)[1]);
	expect(restored).toContain(goalB);
	expect(restored).not.toContain(goalA);

	const index = new IndexStore(docRoot);
	const row = index.readAll().find((entry) => entry.key === "beta");
	if (!row) throw new Error("PM did not claim beta");
	await index.upsert({ ...row, status: "idle", claimId: "—" });
	const afterRelease = await capturePrompt(restarted);
	expect(afterRelease).toContain(PARALLEL_PLAN_PROTOCOL);
	expect(afterRelease).not.toContain(marker);
});

it("binds a Worker and its continuation to their owning lite key and preserves the card's write boundary", async () => {
	const root = project();
	const docRoot = path.join(root, ".agenticdoc");
	write(path.join(docRoot, "alpha", "spec.md"), spec(goalA));
	write(path.join(docRoot, "disabled", "spec.md"), spec(goalA));
	writeKeySpecGoalEnabled(docRoot, "disabled", false);
	writeKeySpecGoalEnabled(docRoot, "alpha", true);
	write(
		path.join(docRoot, "beta", "codex_doc.md"),
		`# Record\n\n- Workflow: codex-lite\n\n## 目标\n\n${goalB}\n\n## 接续须知\n\nPM data.\n`,
	);
	writeKeySpecGoalEnabled(docRoot, "beta", true);
	const exitListeners = new Set(process.listeners("exit"));
	const initialExitCode = process.exitCode;
	vi.spyOn(process, "exit").mockImplementation(() => undefined as never);
	const forbidden = path.join(root, "outside-card.txt");
	const requests: Array<string | undefined> = [];
	let parentRun: string | undefined;
	try {
		for (const task of ["original", "continuation"]) {
			const file = path.join(docRoot, "beta", "workers", task, "task.md");
			write(
				file,
				"type: coding\nwrite_face: allowed.txt\nwrite_scope: allowed.txt\n" +
					(parentRun ? `parent_worker_run: ${parentRun}\n` : "") +
					"\nCarry out the card.\n",
			);
			vi.stubEnv("PI_WORKER_TASK", file);
			const harness = await createHarness({
				initialActiveToolNames: ["write"],
				extensionFactories: [(pi) => workerModeActivate(pi)],
			});
			harnesses.push(harness);
			await harness.session.bindExtensions({});
			harness.setResponses([
				(context) => {
					requests.push(context.systemPrompt);
					return fauxAssistantMessage(fauxToolCall("write", { path: forbidden, content: "outside" }), {
						stopReason: "toolUse",
					});
				},
				(context) => {
					requests.push(context.systemPrompt);
					return fauxAssistantMessage("The card leaves this path out of scope.");
				},
			]);
			await harness.session.prompt("Proceed with the card.");
			const result = harness.session.messages.find((message) => message.role === "toolResult");
			expect(getMessageText(result)).toMatch(/write.?scope|write.?face|outside.*allowed|outside.*scope/i);
			expect(fs.existsSync(forbidden)).toBe(false);
			const run = readRunState(path.dirname(file));
			expect(run?.parent_worker_run).toBe(parentRun);
			expect(run?.run_id).toBeDefined();
			parentRun = run?.run_id;
		}
	} finally {
		for (const listener of process.listeners("exit")) {
			if (!exitListeners.has(listener)) process.off("exit", listener);
		}
		process.exitCode = initialExitCode;
	}
	expect(requests).toHaveLength(4);
	for (const request of requests) {
		expect(request?.split(marker)).toHaveLength(2);
		expect(request).toContain(goalB);
		expect(request).not.toContain(goalA);
		expect(request).not.toContain("PM data.");
	}
	expect(requests[1]).toBe(requests[0]);
	expect(requests[3]).toBe(requests[2]);
});

it("includes anti-divergence and pruning discipline in PARALLEL_PLAN_PROTOCOL and tail re-anchors without busting system prompt cache", async () => {
	expect(PARALLEL_PLAN_PROTOCOL).toContain(GOAL_PRUNING_PROTOCOL);
	expect(PARALLEL_PLAN_PROTOCOL).toContain("禁止过程发散");
	expect(PARALLEL_PLAN_PROTOCOL).toContain("是不是就不能正确跑通");

	const root = project();
	const docRoot = path.join(root, ".agenticdoc");
	write(path.join(docRoot, "alpha", "spec.md"), spec(goalA));
	writeKeySpecGoalEnabled(docRoot, "alpha", true);
	expect(formatKeyGoalReanchor(docRoot, "alpha")).toBe(
		`${KEY_GOAL_REANCHOR_HEADING} (alpha)\n${goalA}\n${GOAL_REANCHOR_PROMPT}`,
	);
	expect(formatKeyGoalReanchor(docRoot, "missing")).toBe("");

	const harness = await createHarness({
		initialActiveToolNames: ["switch_key"],
		settings: { compaction: { keepRecentTokens: 1 } },
		extensionFactories: [(pi) => pmActivate(pi, root)],
	});
	harnesses.push(harness);
	await harness.session.bindExtensions({});

	// 1) switch_key inflection point: tail tool_result includes goal re-anchor
	harness.setResponses([
		() => fauxAssistantMessage(fauxToolCall("switch_key", { key: "alpha" }), { stopReason: "toolUse" }),
		() => fauxAssistantMessage("Switched."),
	]);
	await harness.session.prompt("Take over alpha.");
	const switchResult = harness.session.messages.find((m) => m.role === "toolResult");
	expect(getMessageText(switchResult)).toContain(`${KEY_GOAL_REANCHOR_HEADING} (alpha)`);
	expect(getMessageText(switchResult)).toContain(goalA);
	expect(getMessageText(switchResult)).toContain(GOAL_REANCHOR_PROMPT);

	const beforeCompactPrompt = await capturePrompt(harness);

	// 2) session_compact inflection point: one-shot tail custom message, byte-identical systemPrompt
	harness.setResponses([fauxAssistantMessage("Compacted history."), fauxAssistantMessage("Compacted prefix.")]);
	await harness.session.compact();

	let afterCompactPrompt: string | undefined;
	let sawReanchorAfterCompact = false;
	harness.setResponses([
		(context) => {
			afterCompactPrompt = context.systemPrompt;
			sawReanchorAfterCompact = context.messages.some((m) =>
				getMessageText(m).includes(`${KEY_GOAL_REANCHOR_HEADING} (alpha)`),
			);
			return fauxAssistantMessage("Continuing after compact.");
		},
	]);
	await harness.session.prompt("Continue after compaction.");
	expect(afterCompactPrompt).toBe(beforeCompactPrompt);
	expect(sawReanchorAfterCompact).toBe(true);
	expect(
		harness.session.messages.filter((m) => m.role === "custom" && m.customType === GOAL_REANCHOR_ENTRY_TYPE),
	).toHaveLength(1);

	// Next turn after the post-compact turn must NOT duplicate the re-anchor message
	const nextPrompt = await capturePrompt(harness);
	expect(nextPrompt).toBe(beforeCompactPrompt);
	expect(
		harness.session.messages.filter((m) => m.role === "custom" && m.customType === GOAL_REANCHOR_ENTRY_TYPE),
	).toHaveLength(1);
});

it("appends goal re-anchor as a second text block on replan_tasks inspect/preview while keeping content[0] valid JSON", async () => {
	const root = project();
	const docRoot = path.join(root, ".agenticdoc");
	write(path.join(docRoot, "alpha", "spec.md"), spec(goalA));
	write(path.join(docRoot, "disabled", "spec.md"), spec(goalA));
	writeKeySpecGoalEnabled(docRoot, "disabled", false);
	writeKeySpecGoalEnabled(docRoot, "alpha", true);

	const tools = new Map<
		string,
		{
			execute: (
				id: string,
				params: Record<string, unknown>,
			) => Promise<{ content: Array<{ type: string; text: string }> }>;
		}
	>();
	const fakePi = {
		registerTool: (tool: {
			name: string;
			execute: (
				id: string,
				params: Record<string, unknown>,
			) => Promise<{ content: Array<{ type: string; text: string }> }>;
		}) => {
			tools.set(tool.name, tool);
		},
	};
	registerReplanTool(fakePi as never, root, windowClaimId);
	const replan = tools.get("replan_tasks");
	if (!replan) throw new Error("replan_tasks not registered");

	const withGoal = await replan.execute("id-1", { operation: "inspect", key: "alpha" });
	expect(() => JSON.parse(withGoal.content[0].text)).not.toThrow();
	expect(withGoal.content).toHaveLength(2);
	expect(withGoal.content[1].text).toContain(`${KEY_GOAL_REANCHOR_HEADING} (alpha)`);
	expect(withGoal.content[1].text).toContain(goalA);
	expect(withGoal.content[1].text).toContain(GOAL_REANCHOR_PROMPT);

	const withoutGoal = await replan.execute("id-2", { operation: "inspect", key: "no-goal-key" });
	expect(() => JSON.parse(withoutGoal.content[0].text)).not.toThrow();
	expect(withoutGoal.content).toHaveLength(1);

	const disabledGoal = await replan.execute("id-3", { operation: "inspect", key: "disabled" });
	expect(() => JSON.parse(disabledGoal.content[0].text)).not.toThrow();
	expect(disabledGoal.content).toHaveLength(1);
});

it("appends goal re-anchor on worker terminal readback for a key with spec_goal", async () => {
	vi.useFakeTimers();
	try {
		const root = project();
		const docRoot = path.join(root, ".agenticdoc");
		write(path.join(docRoot, "alpha", "spec.md"), spec(goalA));
		writeKeySpecGoalEnabled(docRoot, "alpha", true);
		const index = new IndexStore(docRoot);
		await index.upsert({
			key: "alpha",
			status: "active",
			phase: "EXECUTE",
			claimId: windowClaimId(),
			deps: "",
			desc: "",
			updated: "",
		});
		const taskDir = path.join(docRoot, "alpha", "workers", "t-1");
		const taskPath = path.join(taskDir, "task.md");
		write(taskPath, "type: coding\n\nDo work.\n");
		write(path.join(taskDir, "output.md"), "## 结果\nDone.\n");
		const workers = new WorkerStore(docRoot);
		const now = new Date().toISOString();
		await workers.upsert({
			taskKey: "t-1",
			status: "running",
			cli: "pi",
			provider: "mock",
			taskPath,
			dispatchedAt: now,
			updatedAt: now,
			model: "mock",
		});

		const sent: string[] = [];
		const harness = await createHarness({
			extensionFactories: [
				(pi) => {
					const origSend = pi.sendMessage.bind(pi);
					pi.sendMessage = ((msg: { content?: unknown }, opts?: unknown) => {
						if (typeof msg?.content === "string") sent.push(msg.content);
						return origSend(msg as never, opts as never);
					}) as typeof pi.sendMessage;
					pmActivate(pi, root);
				},
			],
		});
		harnesses.push(harness);
		harness.sessionManager.appendCustomEntry(WATCH_ENTRY_TYPE, { key: "alpha", claimed: true });
		await harness.session.bindExtensions({});
		harness.setResponses([fauxAssistantMessage("Reviewed.")]);
		await workers.upsert({
			taskKey: "t-1",
			status: "done",
			cli: "pi",
			provider: "mock",
			taskPath,
			dispatchedAt: now,
			updatedAt: new Date().toISOString(),
			model: "mock",
		});
		await vi.advanceTimersByTimeAsync(6000);
		const wakeup = sent.find((text) => text.includes("[t-1] done"));
		expect(wakeup).toBeDefined();
		expect(wakeup).toContain(`${KEY_GOAL_REANCHOR_HEADING} (alpha)`);
		expect(wakeup).toContain(goalA);
		expect(wakeup).toContain(GOAL_REANCHOR_PROMPT);
	} finally {
		vi.useRealTimers();
	}
});

it("appends goal re-anchor to worker checkpoint steer when the owning key has spec_goal", async () => {
	vi.useFakeTimers();
	const exitListeners = new Set(process.listeners("exit"));
	const initialExitCode = process.exitCode;
	vi.spyOn(process, "exit").mockImplementation(() => undefined as never);
	try {
		const root = project();
		const docRoot = path.join(root, ".agenticdoc");
		write(path.join(docRoot, "alpha", "spec.md"), spec(goalA));
		writeKeySpecGoalEnabled(docRoot, "alpha", true);
		const taskFile = path.join(docRoot, "alpha", "workers", "t-ckpt", "task.md");
		write(taskFile, "type: coding\ntimeout: 2\nwrite_face: allowed.txt\nwrite_scope: allowed.txt\n\nWork.\n");
		vi.stubEnv("PI_WORKER_TASK", taskFile);

		const sent: Array<{ text: string; deliverAs?: string }> = [];
		const harness = await createHarness({
			extensionFactories: [
				(pi) => {
					const orig = pi.sendUserMessage.bind(pi);
					pi.sendUserMessage = ((content: unknown, opts?: { deliverAs?: string }) => {
						if (typeof content === "string") sent.push({ text: content, deliverAs: opts?.deliverAs });
						return orig(content as never, opts as never);
					}) as typeof pi.sendUserMessage;
					workerModeActivate(pi);
				},
			],
		});
		harnesses.push(harness);
		await harness.session.bindExtensions({});
		await vi.advanceTimersByTimeAsync(65_000);
		const steer = sent.find((m) => m.text.includes("[mw checkpoint]"));
		expect(steer).toBeDefined();
		expect(steer?.deliverAs).toBe("followUp");
		expect(steer?.text).toContain(`${KEY_GOAL_REANCHOR_HEADING} (alpha)`);
		expect(steer?.text).toContain(goalA);
		expect(steer?.text).toContain(GOAL_REANCHOR_PROMPT);
	} finally {
		for (const listener of process.listeners("exit")) {
			if (!exitListeners.has(listener)) process.off("exit", listener);
		}
		process.exitCode = initialExitCode;
		vi.useRealTimers();
	}
});
