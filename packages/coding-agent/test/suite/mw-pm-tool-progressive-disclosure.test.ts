import * as fs from "node:fs";
import { tmpdir } from "node:os";
import * as path from "node:path";
import { fauxAssistantMessage, fauxToolCall } from "@earendil-works/pi-ai";
import { afterEach, expect, it } from "vitest";
import { emitSessionShutdownEvent } from "../../src/core/extensions/runner.ts";
import { pmActivate } from "../../src/extensions/agent-team-loop/pm/pm-orchestrator.ts";
import {
	ENABLE_MW_TOOLS_NAME,
	PM_DISCLOSED_GROUPS,
	PM_EPHEMERAL_TOOLS,
} from "../../src/extensions/agent-team-loop/pm/pm-tool-disclosure.ts";
import { WorkerStore } from "../../src/extensions/agent-team-loop/shared/worker-store.ts";
import { createHarness, type Harness } from "./harness.ts";

const roots: string[] = [];
const harnesses: Harness[] = [];

function write(file: string, content: string): void {
	fs.mkdirSync(path.dirname(file), { recursive: true });
	fs.writeFileSync(file, content, "utf8");
}

function makeProject(): string {
	const root = fs.mkdtempSync(path.join(tmpdir(), "mw-tool-disclosure-"));
	roots.push(root);
	write(path.join(root, ".mw", "mw.pid"), String(process.pid));
	fs.mkdirSync(path.join(root, ".agenticdoc"), { recursive: true });
	return root;
}

async function closeHarness(harness: Harness): Promise<void> {
	await emitSessionShutdownEvent(harness.session.extensionRunner, { type: "session_shutdown", reason: "quit" });
	harness.cleanup();
}

afterEach(async () => {
	for (const harness of harnesses.splice(0)) await closeHarness(harness);
	for (const root of roots.splice(0)) fs.rmSync(root, { recursive: true, force: true });
});

it("hides recovery, gate, and ephemeral tools by default and unlocks on demand via enable_mw_tools", async () => {
	const root = makeProject();
	const harness = await createHarness({
		extensionFactories: [(pi) => pmActivate(pi, root, undefined, undefined, { progressiveDisclosure: true })],
	});
	harnesses.push(harness);
	await harness.session.bindExtensions({});

	let seenTools: string[] = [];
	harness.setResponses([
		(context) => {
			seenTools = (context.tools ?? []).map((t) => t.name);
			return fauxAssistantMessage("Baseline turn.");
		},
	]);
	await harness.session.prompt("Check baseline tools.");

	// Core tools + enable_mw_tools stay visible.
	expect(seenTools).toContain("dispatch_worker");
	expect(seenTools).toContain("switch_key");
	expect(seenTools).toContain(ENABLE_MW_TOOLS_NAME);
	// Low-frequency & ephemeral tools stay hidden initially.
	for (const name of [
		...PM_DISCLOSED_GROUPS.recovery,
		...PM_DISCLOSED_GROUPS.gate,
		PM_EPHEMERAL_TOOLS.trim,
		PM_EPHEMERAL_TOOLS.compactSummary,
	]) {
		expect(seenTools).not.toContain(name);
	}

	// PM explicitly unlocks recovery group via enable_mw_tools.
	let afterUnlockTools: string[] = [];
	harness.setResponses([
		() => fauxAssistantMessage(fauxToolCall(ENABLE_MW_TOOLS_NAME, { group: "recovery" }), { stopReason: "toolUse" }),
		(context) => {
			afterUnlockTools = (context.tools ?? []).map((t) => t.name);
			return fauxAssistantMessage("Unlocked recovery.");
		},
	]);
	await harness.session.prompt("Unlock recovery tools.");
	for (const name of PM_DISCLOSED_GROUPS.recovery) {
		expect(afterUnlockTools).toContain(name);
	}
	expect(afterUnlockTools).not.toContain("pm_gate_followup");

	// Monotonic: stays unlocked on subsequent turns without re-calling enable_mw_tools.
	let nextTurnTools: string[] = [];
	harness.setResponses([
		(context) => {
			nextTurnTools = (context.tools ?? []).map((t) => t.name);
			return fauxAssistantMessage("Next turn.");
		},
	]);
	await harness.session.prompt("Next turn.");
	for (const name of PM_DISCLOSED_GROUPS.recovery) {
		expect(nextTurnTools).toContain(name);
	}
});

it("auto-unlocks recovery on worker failure and gate on pending autopilot gate", async () => {
	const root = makeProject();
	const docRoot = path.join(root, ".agenticdoc");
	write(path.join(docRoot, "alpha", "spec.md"), "# Spec\n");
	const harness = await createHarness({
		extensionFactories: [(pi) => pmActivate(pi, root, undefined, undefined, { progressiveDisclosure: true })],
	});
	harnesses.push(harness);
	await harness.session.bindExtensions({});

	// Claim alpha first.
	harness.setResponses([
		() => fauxAssistantMessage(fauxToolCall("switch_key", { key: "alpha" }), { stopReason: "toolUse" }),
		() => fauxAssistantMessage("Switched."),
	]);
	await harness.session.prompt("Switch to alpha.");

	// Record a failed worker for alpha -> recovery auto-unlocks on next turn.
	const workers = new WorkerStore(docRoot);
	const now = new Date().toISOString();
	await workers.upsert({
		taskKey: "t-fail",
		status: "failed",
		cli: "pi",
		provider: "mock",
		taskPath: path.join(docRoot, "alpha", "workers", "t-fail", "task.md"),
		dispatchedAt: now,
		updatedAt: now,
		model: "mock",
	});

	let toolsAfterFailure: string[] = [];
	harness.setResponses([
		(context) => {
			toolsAfterFailure = (context.tools ?? []).map((t) => t.name);
			return fauxAssistantMessage("Saw failure.");
		},
	]);
	await harness.session.prompt("Inspect failure.");
	for (const name of PM_DISCLOSED_GROUPS.recovery) {
		expect(toolsAfterFailure).toContain(name);
	}
	expect(toolsAfterFailure).not.toContain("pm_gate_followup");

	// Add a pending autopilot gate -> gate group auto-unlocks on next turn.
	write(
		path.join(docRoot, "_autopilot", "gates", "gate-0001.md"),
		"---\nid: gate-0001\nstatus: pending\nkind: manual\n---\nNeed ruling.\n",
	);
	let toolsAfterGate: string[] = [];
	harness.setResponses([
		(context) => {
			toolsAfterGate = (context.tools ?? []).map((t) => t.name);
			return fauxAssistantMessage("Saw gate.");
		},
	]);
	await harness.session.prompt("Inspect gate.");
	expect(toolsAfterGate).toContain("pm_gate_followup");
});

it("auto-unlocks recovery when a running worker hits a mid/high convergence checkpoint", async () => {
	const root = makeProject();
	const docRoot = path.join(root, ".agenticdoc");
	write(path.join(docRoot, "beta", "spec.md"), "# Spec\n");
	const harness = await createHarness({
		extensionFactories: [(pi) => pmActivate(pi, root, undefined, undefined, { progressiveDisclosure: true })],
	});
	harnesses.push(harness);
	await harness.session.bindExtensions({});

	harness.setResponses([
		() => fauxAssistantMessage(fauxToolCall("switch_key", { key: "beta" }), { stopReason: "toolUse" }),
		() => fauxAssistantMessage("Switched to beta."),
	]);
	await harness.session.prompt("Switch to beta.");

	const taskDir = path.join(docRoot, "beta", "workers", "t-slow");
	write(
		path.join(taskDir, "trace.log"),
		"[CHECKPOINT] 2026-12-19T08:00:00Z elapsed=2400s reads=40 writes=0 phases=- uniq_targets=0 repeat_top=6 risk=high\n",
	);
	const workers = new WorkerStore(docRoot);
	const now = new Date().toISOString();
	await workers.upsert({
		taskKey: "t-slow",
		status: "running",
		cli: "pi",
		provider: "mock",
		taskPath: path.join(taskDir, "task.md"),
		dispatchedAt: now,
		updatedAt: now,
		model: "mock",
	});

	let seenTools: string[] = [];
	harness.setResponses([
		(context) => {
			seenTools = (context.tools ?? []).map((t) => t.name);
			return fauxAssistantMessage("Saw high checkpoint.");
		},
	]);
	await harness.session.prompt("Inspect running checkpoint.");
	for (const name of PM_DISCLOSED_GROUPS.recovery) {
		expect(seenTools).toContain(name);
	}
});
