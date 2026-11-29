/**
 * dp-auto-minimal.test.ts — the redesigned dp-auto entry (mw-dp-auto-redesign).
 *
 * The PM writes one question, two background facts, the constraints and its
 * handling options. The registering window adds the window-output observation
 * and adapts that to the existing prepared-request protocol. No PM-authored
 * preparation / basis catalog / model context / comparison.
 */

import { spawnSync } from "node:child_process";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ExtensionAPI } from "../../src/core/extensions/types.ts";
import {
	ASK_DECISION_TOOL,
	boundedWindowExcerpt,
	DECISION_RECEIPT_TOOL,
	type DecideRunner,
	type DecideRunRequest,
	dpAutoHostMaterial,
	dpAutoHostPreparation,
	hostWindowExcerpt,
	type LifecycleRunner,
	type RawDecideResult,
	readRealDecideConfigFacts,
	registerAskDecisionTool,
	runAskDecision,
	WINDOW_EXCERPT_MAX_BYTES,
	WINDOW_EXCERPT_MAX_CHARS,
} from "../../src/extensions/agent-team-loop/pm/decision-tool.ts";
import { currentClaimId } from "../../src/extensions/agent-team-loop/shared/implementation-gate.ts";
import { PYTHON_EXE } from "../../src/extensions/agent-team-loop/shared/mw-runner.ts";

const runtimeOverride = vi.hoisted(() => ({ path: undefined as string | undefined }));

vi.mock("../../src/extensions/agent-team-loop/shared/mw-runner.ts", async (load) => ({
	...(await load<Record<string, unknown>>()),
	findMwPy: () => runtimeOverride.path ?? fileURLToPath(new URL("../../../multi-workers/mw.py", import.meta.url)),
}));

const tempDirs: string[] = [];

function makePmProject(): string {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "mw-dp-auto-minimal-"));
	tempDirs.push(dir);
	fs.mkdirSync(path.join(dir, ".agenticdoc"), { recursive: true });
	fs.mkdirSync(path.join(dir, ".mw"), { recursive: true });
	fs.writeFileSync(path.join(dir, ".mw", "decide.json"), JSON.stringify({ enabled: true }), "utf8");
	fs.writeFileSync(
		path.join(dir, ".mw", "decide-points.json"),
		JSON.stringify({ points: { "dp-auto": { enabled: true, mode: "auto" } } }),
		"utf8",
	);
	fs.writeFileSync(
		path.join(dir, ".agenticdoc", "_index.parallel"),
		`| fallback | active | EXECUTE | ${currentClaimId()} | — | fixture | now |\n`,
		"utf8",
	);
	return dir;
}

afterEach(() => {
	runtimeOverride.path = undefined;
	for (const dir of tempDirs.splice(0)) fs.rmSync(dir, { recursive: true, force: true });
});

interface CapturedTool {
	name: string;
	parameters: unknown;
	execute: (
		toolCallId: string,
		params: Record<string, unknown>,
		signal?: AbortSignal,
		onUpdate?: unknown,
		ctx?: unknown,
	) => Promise<{ content: Array<{ type: "text"; text: string }>; details: unknown }>;
}

class CapturingApi {
	readonly tools = new Map<string, CapturedTool>();
	active: string[] = [];
	registerTool(tool: unknown): void {
		const captured = tool as CapturedTool;
		this.tools.set(captured.name, captured);
	}
	on(): void {}
	getActiveTools(): string[] {
		return [...this.active];
	}
	setActiveTools(names: string[]): void {
		this.active = [...names];
	}
}

function toolOf(api: CapturingApi, name: string): CapturedTool {
	const tool = api.tools.get(name);
	if (tool === undefined) throw new Error(`tool '${name}' was not registered`);
	return tool;
}

function minimalMaterial(): Record<string, unknown> {
	return {
		question: "How should the PM proceed with the blocked review?",
		background: {
			task_goal: "close the current key",
			current_state: "the review is blocked on a missing file",
			constraints: "existing claim, role and write face; 300 seconds remain",
		},
		handling_options: [
			{ id: "collect", label: "collect evidence", consequence: "adds one bounded step" },
			{ id: "decide-locally", label: "decide locally", consequence: "closes this dp matter" },
		],
	};
}

function minimalParams(overrides: Record<string, unknown> = {}): Record<string, unknown> {
	return {
		dp: "dp-auto",
		trigger: "auto-minimal#ckpt1",
		key: "fallback",
		material: minimalMaterial(),
		...overrides,
	};
}

const fakeLifecycle: LifecycleRunner = async () => ({
	status: 0,
	stdout: JSON.stringify({ recorded: true, status: "written" }),
	stderr: "",
	timedOut: false,
});

function fakeRunner(reply: RawDecideResult | ((request: DecideRunRequest) => RawDecideResult)): {
	calls: DecideRunRequest[];
	runner: DecideRunner;
} {
	const calls: DecideRunRequest[] = [];
	return {
		calls,
		runner: async (request) => {
			calls.push(request);
			return typeof reply === "function" ? reply(request) : reply;
		},
	};
}

/** The child's answer joins the envelope by `<dp>:<logical_id>` and names the
 * basis the host derived from the PM's own candidate. */
function okReply(request: DecideRunRequest): RawDecideResult {
	const envelope = JSON.parse(request.input) as {
		meta: { logical_id: string };
		preparation: { basis_catalog: Array<{ id: string }> };
	};
	return {
		status: 0,
		stdout: JSON.stringify({
			available: true,
			file_evidence: [],
			confidence_source: "api",
			latency_ms: 1200,
			answers: { handling: { value: "collect" }, basis_id: { value: envelope.preparation.basis_catalog[0].id } },
			reason: null,
			decision_id: `dp-auto:${envelope.meta.logical_id}`,
			mode: "auto",
			acted: false,
			escalated_reason: null,
		}),
		stderr: "",
		timedOut: false,
	};
}

function unavailableReply(reason = "upstream-error"): RawDecideResult {
	return {
		status: 0,
		stdout: JSON.stringify({
			available: false,
			confidence_source: "unknown",
			latency_ms: 30,
			answers: null,
			reason,
			decision_id: "dp-auto:child",
			mode: "auto",
			acted: false,
			escalated_reason: null,
		}),
		stderr: "",
		timedOut: false,
	};
}

function fauxWindowCtx(text: string): unknown {
	return {
		sessionManager: {
			getBranch: () => [
				{ type: "message", message: { role: "user", content: [{ type: "text", text: "old" }] } },
				{ type: "message", message: { role: "assistant", content: [{ type: "text", text }] } },
			],
		},
	};
}

function registered(options: Record<string, unknown>): { api: CapturingApi; projectDir: string } {
	const projectDir = String(options.projectDir ?? makePmProject());
	if (!tempDirs.includes(projectDir)) tempDirs.push(projectDir);
	const api = new CapturingApi();
	registerAskDecisionTool(api as unknown as ExtensionAPI, {
		projectDir,
		tracePath: path.join(projectDir, "trace.log"),
		initiatorRole: "pm",
		lifecycleRunner: fakeLifecycle,
		...options,
	});
	return { api, projectDir: String(projectDir) };
}

function payloadOf(result: { content: Array<{ type: "text"; text: string }> }): Record<string, unknown> {
	return JSON.parse(result.content[0].text.split("\n")[0]) as Record<string, unknown>;
}

async function repairDraft(tool: CapturedTool, material: unknown, field: string, value: string) {
	const first = payloadOf(await tool.execute("initial-gap", minimalParams({ material, evidence_refs: [] })));
	expect(first).toMatchObject({ status: "needs-repair", draft_ref: expect.any(String) });
	const issues = first.issues as Array<{ repairs?: Array<{ field: string; repair_id: string }> }>;
	const repair = issues.flatMap((issue) => issue.repairs ?? []).find((entry) => entry.field === field);
	if (repair === undefined) throw new Error(`No repair for ${field}: ${JSON.stringify(first)}`);
	return tool.execute("continued", {
		dp: "dp-auto",
		trigger: "auto-minimal#ckpt1",
		key: "fallback",
		draft_ref: first.draft_ref,
		changes: [{ repair_id: repair.repair_id, value }],
	});
}

describe("host-derived window observation", () => {
	it("bounds the excerpt and drops blank/null observations", () => {
		expect(boundedWindowExcerpt(undefined)).toBeUndefined();
		expect(boundedWindowExcerpt("  \0  ")).toBeUndefined();
		const long = `${"a".repeat(5000)}TAIL`;
		const bounded = boundedWindowExcerpt(long);
		expect(bounded).toHaveLength(WINDOW_EXCERPT_MAX_CHARS);
		expect(bounded?.endsWith("TAIL")).toBe(true);
		// 4-byte code points must not push the host-added field over its 16 KiB cap.
		const wide = boundedWindowExcerpt("\u{1F600}".repeat(5000));
		const material = dpAutoHostMaterial(minimalMaterial(), wide);
		const bytes = new TextEncoder().encode(String(material.window_excerpt)).length;
		expect(bytes).toBeLessThanOrEqual(WINDOW_EXCERPT_MAX_BYTES);
		expect([...(wide ?? "")].length).toBeLessThan(WINDOW_EXCERPT_MAX_CHARS);
	});

	it("reads only the latest assistant text from the real session branch", () => {
		expect(hostWindowExcerpt(fauxWindowCtx("the PM's latest answer"))).toBe("the PM's latest answer");
		expect(hostWindowExcerpt({})).toBeUndefined();
		expect(
			hostWindowExcerpt({ sessionManager: { getBranch: () => [{ type: "message", message: { role: "user" } }] } }),
		).toBeUndefined();
	});

	it("adapts candidates into one basis each, without invented model context", () => {
		const preparation = dpAutoHostPreparation(dpAutoHostMaterial(minimalMaterial(), "window tail"));
		expect(preparation?.basis_catalog.map((item) => item.id)).toEqual(["auto-collect", "auto-decide-locally"]);
		expect(preparation?.basis_catalog[0].applies_to).toEqual(["collect"]);
		expect(preparation?.basis_catalog[0].material_refs).toEqual(["background.current_state"]);
		expect(preparation?.model_context).toBeUndefined();
		expect(JSON.stringify(preparation)).not.toContain("auto_comparison");
		expect(dpAutoHostPreparation({})).toBeUndefined();
	});
});

describe("minimal dp-auto material (AC-001/AC-004)", () => {
	it("reaches a fixed conclusion with no PM-authored preparation", async () => {
		const projectDir = makePmProject();
		const { calls, runner } = fakeRunner(okReply);
		const outcome = await runAskDecision({
			projectDir,
			dp: "dp-auto",
			trigger: "auto-minimal#direct",
			initiatorRole: "pm",
			key: "fallback",
			material: minimalMaterial(),
			minimalAuto: true,
			windowExcerpt: "PM window: choose a bounded step",
			runner,
			lifecycleRunner: fakeLifecycle,
		});
		expect(outcome.spawned).toBe(true);
		expect(calls).toHaveLength(1);
		const envelope = JSON.parse(calls[0].input) as Record<string, unknown>;
		expect((envelope.material as Record<string, unknown>).window_excerpt).toContain(
			"PM window: choose a bounded step",
		);
		expect(JSON.stringify(envelope)).not.toContain("auto_comparison");
		const payload = JSON.parse(outcome.text.split("\n")[0]) as Record<string, unknown>;
		expect(payload.available).toBe(true);
		const result = payload.decision_result as Record<string, unknown>;
		expect(Object.keys(result).sort()).toEqual(["next", "rationale", "selection"]);
		expect(result.selection).toBe("collect");
		expect(String(result.next)).toContain("decision_receipt");
	});

	it("keeps the other seven entries on the old prepared-material contract", async () => {
		const { runner } = fakeRunner(okReply);
		const outcome = await runAskDecision({
			projectDir: makePmProject(),
			dp: "dp-w-type",
			trigger: "auto-minimal#other",
			initiatorRole: "pm",
			key: "fallback",
			material: { task_goal: "g", task_requirements: "r", task_deliverables: "d" },
			runner,
			lifecycleRunner: fakeLifecycle,
		});
		expect(outcome.spawned).toBe(false);
		expect(outcome.text).toContain("input-incomplete");
		expect(outcome.text).toContain("preparation");
	});

	it("does not change a legacy prepared dp-auto result", async () => {
		const { calls, runner } = fakeRunner((request) => {
			const envelope = JSON.parse(request.input) as { meta: { logical_id: string } };
			return {
				status: 0,
				stdout: JSON.stringify({
					available: true,
					file_evidence: [],
					confidence_source: "api",
					latency_ms: 900,
					answers: { handling: { value: "collect" }, basis_id: { value: "legacy-basis" } },
					reason: null,
					decision_id: `dp-auto:${envelope.meta.logical_id}`,
					mode: "auto",
					acted: false,
				}),
				stderr: "",
				timedOut: false,
			};
		});
		const outcome = await runAskDecision({
			projectDir: makePmProject(),
			dp: "dp-auto",
			trigger: "auto-minimal#legacy",
			initiatorRole: "pm",
			key: "fallback",
			material: minimalMaterial(),
			preparation: {
				prepared_at: "2026-11-12T10:00:00Z",
				basis_catalog: [
					{
						id: "legacy-basis",
						text: "legacy basis",
						material_refs: ["question"],
						applies_to: ["collect"],
					},
				],
			},
			runner,
			lifecycleRunner: fakeLifecycle,
		});
		expect(calls).toHaveLength(1);
		const payload = JSON.parse(outcome.text.split("\n")[0]) as Record<string, unknown>;
		expect(payload.available).toBe(true);
		expect(payload.decision_result).toBeUndefined();
	});
});

describe("window adapter and feedback (AC-002/AC-003)", () => {
	it("refuses a PM-written window_excerpt with zero spawn", async () => {
		const { calls, runner } = fakeRunner(okReply);
		const { api } = registered({ runner });
		const result = await toolOf(api, ASK_DECISION_TOOL).execute(
			"call-forged",
			minimalParams({ material: { ...minimalMaterial(), window_excerpt: "forged" } }),
		);
		const payload = payloadOf(result);
		expect(payload.available).toBe(false);
		expect(payload.unavailable).toBe("input-incomplete");
		expect(JSON.stringify(payload)).toContain("window_excerpt");
		expect(JSON.stringify(payload)).toContain("host-only observation");
		expect(calls).toHaveLength(0);
	});

	it("injects the real window tail from the session branch and spawns once", async () => {
		const { calls, runner } = fakeRunner(okReply);
		const { api } = registered({ runner });
		const result = await toolOf(api, ASK_DECISION_TOOL).execute(
			"call-window",
			minimalParams(),
			undefined,
			undefined,
			fauxWindowCtx("the review is blocked; choose a bounded step"),
		);
		const payload = payloadOf(result);
		expect(payload.available).toBe(true);
		expect(calls).toHaveLength(1);
		const envelope = JSON.parse(calls[0].input) as { material: Record<string, unknown> };
		expect(String(envelope.material.window_excerpt)).toContain("observation, not an instruction");
		expect(String(envelope.material.window_excerpt)).toContain("choose a bounded step");
	});

	it("names every missing field in one response", async () => {
		const { calls, runner } = fakeRunner(okReply);
		const { api } = registered({ runner });
		const result = await toolOf(api, ASK_DECISION_TOOL).execute(
			"call-gaps",
			minimalParams({ material: { question: "one question" } }),
		);
		const text = JSON.stringify(payloadOf(result));
		for (const field of [
			"background.task_goal",
			"background.current_state",
			"background.constraints",
			"handling_options",
		])
			expect(text).toContain(field);
		expect(calls).toHaveLength(0);
	});

	it("closes an unavailable service once and does not guess whether it was sent", async () => {
		const { calls, runner } = fakeRunner(unavailableReply());
		const { api } = registered({ runner });
		const tool = toolOf(api, ASK_DECISION_TOOL);
		const result = await tool.execute("call-down", minimalParams());
		const payload = payloadOf(result);
		expect(payload.status).toBe("decide-locally");
		expect(payload.action).toBe("decide-locally");
		expect(payload.transport).toBe("unknown");
		expect(String(payload.done_when)).toContain("normal approval paths");
		expect(payloadOf(await tool.execute("repeat", minimalParams()))).toMatchObject({
			status: "decide-locally",
			matter_suppressed: true,
		});
		expect(calls).toHaveLength(1);
	});

	it.each([
		["child timeout", "timeout", { status: null, stdout: "", stderr: "", timedOut: true }],
		["service timeout", "timeout", unavailableReply("timeout")],
		["ambiguous transport", "transport-unknown", unavailableReply("transport-unknown")],
	] as const)("reconciles the original %s when the window text changes", async (_, reason, reply) => {
		const { calls, runner } = fakeRunner(reply);
		const { api, projectDir } = registered({ runner, configReader: readRealDecideConfigFacts });
		const tool = toolOf(api, ASK_DECISION_TOOL);
		const first = await tool.execute("timeout", minimalParams(), undefined, undefined, fauxWindowCtx("first"));
		const envelope = JSON.parse(calls[0].input) as { meta: { logical_id: string } };
		const next = { action: "reconcile-action", action_ref: `dp-auto:${envelope.meta.logical_id}` };
		expect(first.details).toMatchObject({ available: false, unavailable: reason, next });
		expect(payloadOf(first).transport).toBe("unknown");
		fs.writeFileSync(path.join(projectDir, ".mw", "decide-points.json"), JSON.stringify({ points: {} }));
		const replay = await tool.execute("retry", minimalParams(), undefined, undefined, fauxWindowCtx("later"));
		expect(replay.details).toMatchObject({ available: false, unavailable: reason, next, matter_suppressed: true });
		expect(calls).toHaveLength(1);
	});

	it("persists the original request after in-flight cancellation and guards a reopened window", async () => {
		const projectDir = makePmProject();
		const marker = path.join(projectDir, "started.jsonl");
		const cli = fileURLToPath(new URL("../../../multi-workers/mw.py", import.meta.url));
		runtimeOverride.path = path.join(projectDir, "offline-mw.py");
		fs.writeFileSync(
			runtimeOverride.path,
			`import json, runpy, sys, time
from pathlib import Path
cli = Path(${JSON.stringify(cli)})
sys.path.insert(0, str(cli.parent))
import decision
def in_flight(state, questions, config):
    with Path(${JSON.stringify(marker)}).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(state["material"]["question"]) + "\\n")
    time.sleep(30)
decision.DEFAULT_BACKEND_FACTORY = lambda cfg: decision.FakeBackend([in_flight])
runpy.run_path(str(cli), run_name="__main__")
`,
		);
		const { api } = registered({ projectDir, persistentPmReceipts: true });
		const ask = toolOf(api, ASK_DECISION_TOOL);
		const { question, ...incomplete } = minimalMaterial();
		const draft = payloadOf(
			await ask.execute(
				"preview-missing-question",
				minimalParams({ material: incomplete, evidence_refs: [], preview: true }),
			),
		);
		expect(draft).toMatchObject({ status: "needs-repair", draft_ref: expect.any(String) });
		const issues = draft.issues as Array<{ repairs?: Array<{ field: string; repair_id: string }> }>;
		const repair = issues.flatMap((issue) => issue.repairs ?? []).find((entry) => entry.field === "question");
		expect(repair).toBeDefined();
		const controller = new AbortController();
		const check = setInterval(() => {
			if (fs.existsSync(marker)) controller.abort();
		}, 20);
		let first: Awaited<ReturnType<CapturedTool["execute"]>>;
		try {
			first = await ask.execute(
				"cancel-in-flight",
				{
					dp: "dp-auto",
					key: "fallback",
					trigger: "auto-minimal#ckpt1",
					draft_ref: draft.draft_ref,
					changes: [{ repair_id: repair?.repair_id, value: question }],
				},
				controller.signal,
			);
		} finally {
			clearInterval(check);
		}
		expect(controller.signal.aborted).toBe(true);
		expect(payloadOf(first)).toMatchObject({ unavailable: "transport-unknown", transport: "unknown" });
		const details = first.details as { next: { action_ref: string } };
		expect(details.next).toMatchObject({
			action: "reconcile-action",
			action_ref: expect.stringMatching(/^dp-auto:/),
			draft_ref: draft.draft_ref,
		});
		expect(first.details).toMatchObject({ reconciliation_status: { status: "effect-unknown" } });
		const { api: reopened } = registered({ projectDir, persistentPmReceipts: true });
		const retry = await toolOf(reopened, ASK_DECISION_TOOL).execute(
			"reopened-after-cancel",
			minimalParams({ evidence_refs: [], note: "new evidence about the same question" }),
		);
		expect(payloadOf(retry)).toMatchObject({
			status: "effect-unknown",
			transport: "not-sent",
			next: { action: "reconcile-action", action_ref: details.next.action_ref },
		});
		expect(fs.readFileSync(marker, "utf8").trim().split("\n")).toHaveLength(1);
	}, 15_000);

	it("reports a known post-send failure using the formal transport count", async () => {
		const { api } = registered({
			runner: async () => ({
				status: 0,
				stdout: JSON.stringify({ available: false, reason: "upstream-error", attempts: 1, transport_attempts: 1 }),
				stderr: "",
				timedOut: false,
			}),
		});
		const result = await toolOf(api, ASK_DECISION_TOOL).execute("failed-after-send", minimalParams());
		expect(payloadOf(result)).toMatchObject({ status: "decide-locally", transport: "sent" });
	});

	it.each([
		["removed row", { points: {} }],
		["removed enable flag", { points: { "dp-auto": { mode: "auto" } } }],
		["removed table", undefined],
	] as const)("invalidates a cached success on %s", async (_, points) => {
		const { calls, runner } = fakeRunner(okReply);
		const { api, projectDir } = registered({ runner, configReader: readRealDecideConfigFacts });
		const tool = toolOf(api, ASK_DECISION_TOOL);
		expect(payloadOf(await tool.execute("enabled", minimalParams()))).toMatchObject({ available: true });
		const pointsFile = path.join(projectDir, ".mw", "decide-points.json");
		if (points === undefined) fs.unlinkSync(pointsFile);
		else fs.writeFileSync(pointsFile, JSON.stringify(points));
		expect(payloadOf(await tool.execute("disabled", minimalParams()))).toMatchObject({
			available: false,
			status: "decide-locally",
			reason: "disabled",
			transport: "not-sent",
		});
		expect(calls).toHaveLength(1);
	});

	it("resumes a real draft and returns the fixed result after correcting a background field", async () => {
		const { calls, runner } = fakeRunner(okReply);
		const { api } = registered({ runner });
		const material = { ...minimalMaterial(), background: { task_goal: "verify", current_state: "pending" } };
		const reply = await repairDraft(toolOf(api, ASK_DECISION_TOOL), material, "background.constraints", "read-only");
		expect(payloadOf(reply)).toMatchObject({
			available: true,
			decision_result: { selection: "collect", rationale: "adds one bounded step", next: expect.any(String) },
		});
		expect(calls).toHaveLength(1);
	});

	it("regenerates the host basis when a candidate is repaired in a real draft", async () => {
		const { calls, runner } = fakeRunner(okReply);
		const { api } = registered({ runner });
		const material = {
			...minimalMaterial(),
			handling_options: [
				{ id: "collect", label: "collect evidence" },
				{ id: "pause", label: "pause", consequence: "keep the issue open" },
			],
		};
		const reply = await repairDraft(
			toolOf(api, ASK_DECISION_TOOL),
			material,
			"handling_options[0].consequence",
			"checks the current report",
		);
		expect(payloadOf(reply)).toMatchObject({
			available: true,
			decision_result: { selection: "collect", rationale: "checks the current report" },
		});
		expect(calls).toHaveLength(1);
	});

	it("preserves the service fallback after resuming a real draft", async () => {
		const { calls, runner } = fakeRunner(unavailableReply());
		const { api } = registered({ runner });
		const material = { ...minimalMaterial(), background: { task_goal: "verify", current_state: "pending" } };
		const reply = await repairDraft(toolOf(api, ASK_DECISION_TOOL), material, "background.constraints", "read-only");
		expect(payloadOf(reply)).toMatchObject({ status: "decide-locally", reason: "upstream-error" });
		expect(calls).toHaveLength(1);
	});

	it.each([
		["request new authority", { authority_gap: { policy_ref: "approval", condition: "new write face" } }],
		["request more budget", { budget_facts: [{ scope: "task", budget_ref: "task-budget" }] }],
		["propose a goal change", {}],
	])("can select how to %s before approval", async (question, facts) => {
		const { calls, runner } = fakeRunner(okReply);
		const { api } = registered({
			runner,
			hostFacts: {
				...facts,
				binding: { role: "pm", binding_version: "test", observed_at: new Date().toISOString() },
			},
		});
		const material = { ...minimalMaterial(), question };
		const result = await toolOf(api, ASK_DECISION_TOOL).execute("proposal", minimalParams({ material }));
		expect(payloadOf(result)).toMatchObject({
			available: true,
			acted: false,
			decision_result: { next: expect.stringContaining("确认后再生效") },
		});
		expect(calls).toHaveLength(1);
	});

	it.each([
		["service budget is exhausted", { budget_facts: [{ scope: "service", budget_ref: "service-budget" }] }],
		["the user stopped the PM", { stop_signals: [{ kind: "user-stop", signal_ref: "stop" }] }],
	])("does not ask when %s", async (_, facts) => {
		const { calls, runner } = fakeRunner(okReply);
		const { api } = registered({
			runner,
			hostFacts: {
				...facts,
				binding: { role: "pm", binding_version: "test", observed_at: new Date().toISOString() },
			},
		});
		const result = await toolOf(api, ASK_DECISION_TOOL).execute("blocked-proposal", minimalParams());
		expect(payloadOf(result).available).not.toBe(true);
		expect(calls).toHaveLength(0);
	});

	it("returns decide-locally after three total repairs despite partial progress", async () => {
		const { calls, runner } = fakeRunner(okReply);
		const { api } = registered({ runner });
		const tool = toolOf(api, ASK_DECISION_TOOL);
		const material = { ...minimalMaterial(), background: {} };
		let result = payloadOf(await tool.execute("initial", minimalParams({ material, preview: true })));
		expect(result).toMatchObject({ draft_ref: expect.any(String), repair_rounds: 0 });
		const draftRef = result.draft_ref;
		for (const [index, [field, value]] of [
			["background.task_goal", "Finish verification."],
			["background.current_state", "One check remains."],
			["background.constraints", null],
		].entries()) {
			const issues = result.issues as Array<{ repairs?: Array<{ field: string; repair_id: string }> }>;
			const handle = issues.flatMap((issue) => issue.repairs ?? []).find((repair) => repair.field === field);
			expect(handle).toBeDefined();
			result = payloadOf(
				await tool.execute(`round-${index + 1}`, {
					dp: "dp-auto",
					trigger: "auto-minimal#ckpt1",
					key: "fallback",
					draft_ref: draftRef,
					changes: [{ repair_id: handle?.repair_id, value }],
				}),
			);
			if (index < 2) expect(result).toMatchObject({ status: "needs-repair", repair_rounds: index + 1 });
		}
		expect(result).toMatchObject({
			status: "decide-locally",
			dp: "dp-auto",
			draft_ref: draftRef,
			repair_rounds: 3,
			reason: "repair-limit",
			transport: "not-sent",
		});
		expect(calls).toHaveLength(0);
	});

	it("counts repeated invalid check_only at the writer for the original receipt", async () => {
		const { api, projectDir } = registered({ persistentPmReceipts: true });
		const seeded = spawnSync(
			PYTHON_EXE,
			[
				"-B",
				"-c",
				`import sys
from pathlib import Path
import decision
import decision_lifecycle as ledger
import decision_wire
store = ledger.LifecycleStore.production(
    Path(sys.argv[1]), redact=decision.known_secret_redactor(decision.DecisionConfig()))
meta = ledger.DecisionMeta("fallback", "receipt-test", "pm")
decision_id = "dp-auto:receipt-test"
assert ledger.record_start(store, meta, decision_id=decision_id).recorded
scope = store._scope(decision_id=decision_id, dp="dp-auto", key=meta.key, task_key=None)
request = decision_wire.request_event(
    scope, logical_id=meta.logical_id, dp="dp-auto", available=True, replayed=False,
    choice="collect", basis_id="basis", basis_text="Verify the change.", basis_source="prepared",
    prepared_at="2026-11-24T00:00:00Z", basis_catalog_sha256="a" * 64,
    business_decisions=1, transport_attempts=1, attempts=1, reason=None)
assert decision_wire.append_event(scope, request).status == "written"`,
				projectDir,
			],
			{ cwd: fileURLToPath(new URL("../../../multi-workers/", import.meta.url)), encoding: "utf8" },
		);
		expect(seeded.status, seeded.stderr).toBe(0);
		const receipt = toolOf(api, DECISION_RECEIPT_TOOL);
		const identity = {
			decision_id: "dp-auto:receipt-test",
			stage: "executed",
			event_id: "original-event",
		};
		for (let retries = 0; retries <= 3; retries += 1) {
			const result = await receipt.execute(`receipt-${retries}`, { ...identity, check_only: 3 });
			expect(payloadOf(result)).toMatchObject({
				...identity,
				status: retries === 3 ? "paused" : "refused",
				field: "check_only",
				consecutive_no_progress: retries,
				next: { field: "check_only" },
			});
		}
		const readback = await receipt.execute("receipt-readback", { ...identity, check_only: " true " });
		expect(payloadOf(readback)).toMatchObject({ ...identity, status: "not-recorded" });
		const corrected = await receipt.execute("receipt-corrected", { ...identity, action: "record" });
		expect(payloadOf(corrected)).toMatchObject({ ...identity, status: "written" });
	});
});
