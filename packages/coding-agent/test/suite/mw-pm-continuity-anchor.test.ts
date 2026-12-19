import * as fs from "node:fs";
import { tmpdir } from "node:os";
import * as path from "node:path";
import { fauxAssistantMessage, fauxToolCall } from "@earendil-works/pi-ai";
import { afterEach, expect, it } from "vitest";
import { emitSessionShutdownEvent } from "../../src/core/extensions/runner.ts";
import {
	buildPmContinuityAnchor,
	PM_CONTINUITY_HEADING,
} from "../../src/extensions/agent-team-loop/pm/pm-continuity.ts";
import { GOAL_REANCHOR_ENTRY_TYPE, pmActivate } from "../../src/extensions/agent-team-loop/pm/pm-orchestrator.ts";
import { WATCH_ENTRY_TYPE } from "../../src/extensions/agent-team-loop/pm/ui-bridge.ts";
import { IndexStore } from "../../src/extensions/agent-team-loop/shared/index-store.ts";
import { KEY_GOAL_REANCHOR_HEADING } from "../../src/extensions/agent-team-loop/shared/key-goal.ts";
import {
	extractActiveContextSection,
	PM_STATE_ACTIVE_CONTEXT_MAX_BYTES,
	PM_STATE_HARD_LIMIT_BYTES,
	PM_STATE_SOFT_LIMIT_BYTES,
	pmStateSizeViolation,
} from "../../src/extensions/agent-team-loop/shared/pm-state-guard.ts";
import { WorkerStore } from "../../src/extensions/agent-team-loop/shared/worker-store.ts";
import { createHarness, getMessageText, type Harness } from "./harness.ts";

const roots: string[] = [];
const harnesses: Harness[] = [];

async function closeHarness(harness: Harness): Promise<void> {
	await emitSessionShutdownEvent(harness.session.extensionRunner, { type: "session_shutdown", reason: "quit" });
	harness.cleanup();
}

function write(file: string, content: string): void {
	fs.mkdirSync(path.dirname(file), { recursive: true });
	fs.writeFileSync(file, content, "utf8");
}

function makeProject(): string {
	const root = fs.mkdtempSync(path.join(tmpdir(), "mw-pm-continuity-"));
	roots.push(root);
	write(path.join(root, ".mw", "mw.pid"), String(process.pid));
	fs.mkdirSync(path.join(root, ".agenticdoc"), { recursive: true });
	return root;
}

afterEach(async () => {
	while (harnesses.length) {
		const harness = harnesses.pop();
		if (harness) await closeHarness(harness);
	}
	while (roots.length) {
		const root = roots.pop();
		if (root) fs.rmSync(root, { recursive: true, force: true });
	}
});

it("mechanically collects on-site facts and 3-slot Active Context without injecting full pm-state body", async () => {
	const root = makeProject();
	const docRoot = path.join(root, ".agenticdoc");
	const keyDir = path.join(docRoot, "alpha");
	write(
		path.join(keyDir, "spec.md"),
		"# Spec\n\n## §0 Goal Alignment\n\n### spec_goal\n\nGoal ID: alpha/GOAL-01\n目标: Keep PM anchored.\n\n- AC-001: First\n- AC-002: Second\n",
	);
	write(
		path.join(keyDir, "pm-state.md"),
		[
			"# PM State: alpha",
			"- Key: alpha",
			"- Phase: EXECUTE",
			"",
			"## Active Context",
			"- Next: Verify T-02 output",
			"- Open: Waiting on T-02",
			"- Do-Not-Repeat: Do not touch legacy API",
			"",
			"## Evidence Ledger",
			"- PASS: AC-001 verified",
			"BULKY_LEDGER_BODY_NOT_FOR_CONTEXT",
		].join("\n"),
	);
	write(
		path.join(keyDir, "evidence", "replan", "ticket-1.json"),
		JSON.stringify({
			id: "ticket-1",
			state: "open",
			source: { task: "t-01", category: "wall-timeout", status: "failed" },
			in_card_retry: { attempt: 1, max_attempts: 2 },
		}),
	);
	write(path.join(keyDir, "dev-summary.md"), "# Summary\n");

	const indexStore = new IndexStore(docRoot);
	await indexStore.upsert({
		key: "alpha",
		status: "active",
		phase: "EXECUTE",
		claimId: "local:1",
		deps: "",
		desc: "",
		updated: "",
	});
	const workerStore = new WorkerStore(docRoot);
	const now = new Date().toISOString();
	await workerStore.upsert({
		taskKey: "t-01",
		status: "failed",
		cli: "pi",
		provider: "mock",
		taskPath: path.join(keyDir, "workers", "t-01", "task.md"),
		dispatchedAt: now,
		updatedAt: now,
		model: "mock",
	});
	await workerStore.upsert({
		taskKey: "t-02",
		status: "running",
		cli: "pi",
		provider: "mock",
		taskPath: path.join(keyDir, "workers", "t-02", "task.md"),
		dispatchedAt: now,
		updatedAt: now,
		model: "mock",
	});

	const anchor = buildPmContinuityAnchor(docRoot, "alpha", workerStore, indexStore);
	expect(anchor).toContain(`${PM_CONTINUITY_HEADING} (key=alpha, phase=EXECUTE)`);
	expect(anchor).toContain("进度: PASS(AC-001) | OPEN(AC-002)");
	expect(anchor).toContain("t-01: failed");
	expect(anchor).toContain("t-02: running");
	expect(anchor).toContain("未闭环 Replan: t-01 (wall-timeout, open retry=1/2)");
	expect(anchor).toContain(".agenticdoc/alpha/dev-summary.md");
	expect(anchor).toContain("- Next: Verify T-02 output");
	expect(anchor).toContain("- Open: Waiting on T-02");
	expect(anchor).toContain("- Do-Not-Repeat: Do not touch legacy API");
	expect(anchor).toContain(`${KEY_GOAL_REANCHOR_HEADING} (alpha)`);
	expect(anchor).not.toContain("BULKY_LEDGER_BODY_NOT_FOR_CONTEXT");

	const slots = extractActiveContextSection(fs.readFileSync(path.join(keyDir, "pm-state.md"), "utf8"));
	expect(slots?.next).toBe("Verify T-02 output");
});

it("blocks Active Context > 1 KiB and growing pm-state.md > 16 KiB while allowing shrinking edits", () => {
	const root = makeProject();
	const docRoot = path.join(root, ".agenticdoc");
	const statePath = path.join(docRoot, "alpha", "pm-state.md");
	write(statePath, `- Phase: EXECUTE\n\n## Notes\n${"a".repeat(PM_STATE_HARD_LIMIT_BYTES + 200)}\n`);

	const activeTooLarge = pmStateSizeViolation(
		"write",
		{
			path: statePath,
			content: `- Phase: EXECUTE\n\n## Active Context\n- Next: ${"x".repeat(PM_STATE_ACTIVE_CONTEXT_MAX_BYTES + 20)}\n`,
		},
		root,
		docRoot,
	);
	expect(activeTooLarge).toContain("1024");

	const growingOverHard = pmStateSizeViolation(
		"write",
		{ path: statePath, content: `- Phase: EXECUTE\n\n## Notes\n${"a".repeat(PM_STATE_HARD_LIMIT_BYTES + 500)}\n` },
		root,
		docRoot,
	);
	expect(growingOverHard).toContain("16 KiB");

	// Shrinking an already oversized file is allowed so PM can trim in place.
	const shrinkingOverHard = pmStateSizeViolation(
		"write",
		{ path: statePath, content: `- Phase: EXECUTE\n\n## Notes\n${"a".repeat(PM_STATE_HARD_LIMIT_BYTES + 50)}\n` },
		root,
		docRoot,
	);
	expect(shrinkingOverHard).toBeUndefined();
});

it("injects continuity anchor after compaction and watch restore, and auto-triggers compaction past 12 KiB soft limit", async () => {
	const root = makeProject();
	const docRoot = path.join(root, ".agenticdoc");
	const keyDir = path.join(docRoot, "alpha");
	const statePath = path.join(keyDir, "pm-state.md");
	write(
		path.join(keyDir, "spec.md"),
		"# Spec\n\n## §0 Goal Alignment\n\n### spec_goal\n\nGoal ID: alpha/GOAL-01\n目标: Keep continuity across compact.\n\n- AC-001: Anchor works\n",
	);
	write(
		statePath,
		"# PM State: alpha\n- Key: alpha\n- Phase: EXECUTE\n\n## Active Context\n- Next: Continue\n- Open: 无\n- Do-Not-Repeat: 无\n",
	);

	const harness = await createHarness({
		initialActiveToolNames: ["switch_key", "write"],
		settings: { compaction: { keepRecentTokens: 1 } },
		extensionFactories: [(pi) => pmActivate(pi, root)],
	});
	harnesses.push(harness);
	await harness.session.bindExtensions({});

	// Claim alpha via switch_key
	harness.setResponses([
		() => fauxAssistantMessage(fauxToolCall("switch_key", { key: "alpha" }), { stopReason: "toolUse" }),
		() => fauxAssistantMessage("Claimed alpha."),
	]);
	await harness.session.prompt("Claim alpha.");

	// Compact and verify continuity anchor is injected once without touching systemPrompt
	harness.setResponses([fauxAssistantMessage("Compacted history."), fauxAssistantMessage("Compacted prefix.")]);
	await harness.session.compact();

	let sawAnchor = false;
	harness.setResponses([
		(context) => {
			sawAnchor = context.messages.some(
				(m) => getMessageText(m).includes(PM_CONTINUITY_HEADING) && getMessageText(m).includes("- Next: Continue"),
			);
			return fauxAssistantMessage("After compact.");
		},
	]);
	await harness.session.prompt("Resume.");
	expect(sawAnchor).toBe(true);
	expect(
		harness.session.messages.filter((m) => m.role === "custom" && m.customType === GOAL_REANCHOR_ENTRY_TYPE),
	).toHaveLength(1);

	// Verify restored watch also triggers continuity anchor on first turn of a new window
	const watchEntry = harness.sessionManager
		.getEntries()
		.filter((entry) => entry.type === "custom" && entry.customType === WATCH_ENTRY_TYPE)
		.at(-1);
	if (watchEntry?.type !== "custom") throw new Error("missing watch entry");
	const restarted = await createHarness({
		initialActiveToolNames: ["switch_key", "write"],
		extensionFactories: [(pi) => pmActivate(pi, root)],
	});
	harnesses.push(restarted);
	restarted.sessionManager.appendCustomEntry(watchEntry.customType, watchEntry.data);
	await restarted.session.bindExtensions({});
	let sawRestoredAnchor = false;
	restarted.setResponses([
		(context) => {
			sawRestoredAnchor = context.messages.some((m) => getMessageText(m).includes(PM_CONTINUITY_HEADING));
			return fauxAssistantMessage("Restored.");
		},
	]);
	await restarted.session.prompt("Check restored state.");
	expect(sawRestoredAnchor).toBe(true);

	// Verify writing > 12 KiB (<= 16 KiB) triggers automatic pm-state compact prompt on idle
	const currentState = fs.readFileSync(statePath, "utf8");
	const softBloated = `${currentState}\n## Notes\n${"b".repeat(PM_STATE_SOFT_LIMIT_BYTES + 200)}\n`;
	let sawAutoCompactPrompt = false;
	restarted.setResponses([
		() =>
			fauxAssistantMessage(fauxToolCall("write", { path: statePath, content: softBloated }), {
				stopReason: "toolUse",
			}),
		() => fauxAssistantMessage("Updated pm-state."),
		(context) => {
			sawAutoCompactPrompt = context.messages.some((m) => getMessageText(m).includes("[mw auto-compact]"));
			return fauxAssistantMessage("Acknowledged auto compact.");
		},
	]);
	await restarted.session.prompt("Update pm-state.");
	expect(sawAutoCompactPrompt).toBe(true);
});
