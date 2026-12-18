/**
 * decide-default-off.test.ts — every decision entry is off until its
 * `.mw/decide-points.json` row says `enabled: true`, and the PM prompt for
 * `ask_decision` only describes the entries that are on (mw-decide-default-off).
 */

import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import type {
	BeforeAgentStartEvent,
	BeforeAgentStartEventResult,
	ExtensionAPI,
} from "../../src/core/extensions/types.ts";
import {
	ASK_DECISION_DP_IDS,
	ASK_DECISION_TOOL,
	askDecisionGuidelines,
	DECISION_MATERIAL_PROMPTS,
	DECISION_RECEIPT_TOOL,
	enabledDecisionPoints,
	registerAskDecisionTool,
} from "../../src/extensions/agent-team-loop/pm/decision-tool.ts";
import {
	registerSubmitDecisionHandoffTool,
	SUBMIT_DECISION_HANDOFF_TOOL,
} from "../../src/extensions/agent-team-loop/pm/host-submit.ts";
import {
	ABSORB_TOOL,
	registerAbsorbDecisionPreparation,
} from "../../src/extensions/agent-team-loop/pm/prepare-tool.ts";
import {
	enabledPointRows,
	readDecideConfigFacts,
	resolveDecidePolicy,
} from "../../src/extensions/agent-team-loop/shared/decide-policy.ts";
import { currentClaimId } from "../../src/extensions/agent-team-loop/shared/implementation-gate.ts";

const tempDirs: string[] = [];

function project(): string {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "mw-decide-default-off-"));
	tempDirs.push(dir);
	return dir;
}

function writeConfig(dir: string, files: Record<string, unknown>): string {
	fs.mkdirSync(path.join(dir, ".mw"), { recursive: true });
	for (const [name, value] of Object.entries(files))
		fs.writeFileSync(path.join(dir, ".mw", name), JSON.stringify(value), "utf8");
	return dir;
}

const ON = { enabled: true };

afterEach(() => {
	for (const dir of tempDirs.splice(0)) fs.rmSync(dir, { recursive: true, force: true });
});

interface CapturedTool {
	name: string;
	promptGuidelines?: string[];
	execute?: (
		toolCallId: string,
		params: Record<string, unknown>,
	) => Promise<{ content: Array<{ type: "text"; text: string }>; details: unknown }>;
}

class CapturingApi {
	readonly tools = new Map<string, CapturedTool>();
	active: string[] = [];

	registerTool(tool: CapturedTool): void {
		this.tools.set(tool.name, tool);
	}

	beforeAgentStartHandlers: Array<(event: BeforeAgentStartEvent) => BeforeAgentStartEventResult | undefined> = [];

	on(event: string, handler: (event: BeforeAgentStartEvent) => BeforeAgentStartEventResult | undefined): void {
		if (event === "before_agent_start") this.beforeAgentStartHandlers.push(handler);
	}

	fireBeforeAgentStart(event: BeforeAgentStartEvent): string | undefined {
		let prompt: string | undefined;
		for (const handler of this.beforeAgentStartHandlers) {
			const result = handler({ ...event, systemPrompt: prompt ?? event.systemPrompt });
			if (result?.systemPrompt !== undefined) prompt = result.systemPrompt;
		}
		return prompt;
	}

	getActiveTools(): string[] {
		return [...this.active];
	}

	setActiveTools(names: string[]): void {
		this.active = [...names];
	}
}

function guidelinesOf(options: Record<string, unknown>): string[] {
	const capture = new CapturingApi();
	registerAskDecisionTool(capture as unknown as ExtensionAPI, options);
	const tool = capture.tools.get(ASK_DECISION_TOOL);
	if (tool === undefined) throw new Error("ask_decision was not registered");
	return tool.promptGuidelines ?? [];
}

describe("enabled rows (default off)", () => {
	it("enables nothing without a table, with a transport switch only, or with illegal rows", () => {
		expect([...enabledPointRows(project())]).toEqual([]);
		const transportOnly = writeConfig(project(), { "decide.json": ON });
		expect([...enabledDecisionPoints(transportOnly)]).toEqual([]);

		const illegal = writeConfig(project(), {
			"decide-points.json": {
				points: {
					"dp-auto": { enabled: "true" },
					"dp-QG": { enabled: 1 },
					"dp-route": true,
					"dp-w-type": { enabled: true, mode: "shadow" },
					"dp-sign-key": { enabled: true, note: 7 },
					"dp-pm-steer": { enabled: true, tier: 3 },
					dp1: { enabled: true },
				},
			},
		});
		expect([...enabledPointRows(illegal)]).toEqual([]);
	});

	it("enables exactly the entries with a valid explicit enabled:true row, only while the transport is on", () => {
		const points = {
			points: {
				"dp-auto": { enabled: true },
				"dp-QG": { tier: "P1", enabled: true, mode: "auto" },
				"dp-w-type": { enabled: false },
				"dp-route": {},
			},
		};
		const configured = writeConfig(project(), { "decide.json": ON, "decide-points.json": points });
		expect([...enabledPointRows(configured)].sort()).toEqual(["dp-QG", "dp-auto"]);
		expect([...enabledDecisionPoints(configured)].sort()).toEqual(["dp-QG", "dp-auto"]);

		const transportOff = writeConfig(project(), { "decide.json": { enabled: false }, "decide-points.json": points });
		expect([...enabledPointRows(transportOff)].sort()).toEqual(["dp-QG", "dp-auto"]);
		expect([...enabledDecisionPoints(transportOff)]).toEqual([]);
	});

	it("uses the last normalized row for enablement, mode and policy", () => {
		const dir = writeConfig(project(), {
			"decide-points.json": {
				points: {
					"dp-QG": { enabled: false },
					" dp-QG ": { enabled: true, mode: "suggest", timeout_s: 9 },
					"\u0085dp-auto\u0085": { enabled: true },
					"\uFEFFdp-route": { enabled: true },
				},
			},
		});
		expect([...enabledPointRows(dir)]).toEqual(["dp-QG", "dp-auto"]);
		expect(readDecideConfigFacts("dp-QG", dir)).toMatchObject({ dpDisabled: false, mode: "suggest" });
		expect(resolveDecidePolicy("dp-QG", dir)).toMatchObject({ timeoutS: 9 });
	});
});

describe("ask_decision prompt lines follow the switches", () => {
	const all = new Set(ASK_DECISION_DP_IDS);
	const none = new Set<string>();
	const line = (lines: string[], prefix: string): string => {
		const found = lines.find((entry) => entry.startsWith(prefix));
		if (found === undefined) throw new Error(`no prompt line starts with ${prefix}`);
		return found;
	};

	it("keeps every line byte-for-byte when every entry is on", () => {
		const lines = askDecisionGuidelines(all);
		// 17 protocol lines + the 8 material prompts.
		expect(lines).toHaveLength(25);
		for (const prompt of Object.values(DECISION_MATERIAL_PROMPTS)) expect(lines).toContain(prompt);
		expect(lines.some((entry) => entry.startsWith("No decision entry is enabled"))).toBe(false);
		expect(line(lines, "Prepare material,")).toContain(
			"For dp-QG and dp-sign-key, list the current AC/VC results in review.",
		);
		expect(line(lines, "Prepare material,")).toContain(
			"For dp-auto, write only question, background.task_goal, background.current_state",
		);
		expect(line(lines, "Prepare material,")).toContain(
			"For dp-QG use e.g. review_evidence or review_findings. Put file locations",
		);
		expect(line(lines, "Use replan_tasks apply directly")).toContain("Ask dp-pm-steer");
	});

	it("drops every entry-specific line and ends in the local rule when no entry is on", () => {
		const lines = askDecisionGuidelines(none);
		expect(lines).toHaveLength(15);
		for (const prompt of Object.values(DECISION_MATERIAL_PROMPTS)) expect(lines).not.toContain(prompt);
		expect(lines.at(-1)?.startsWith("No decision entry is enabled in this project")).toBe(true);
		const prepare = line(lines, "Prepare material,");
		expect(prepare).not.toContain("For dp-QG");
		expect(prepare).not.toContain("For dp-auto");
		expect(prepare).toContain("not repository file path:line. Put file locations in the evidence field values.");
		const replan = line(lines, "Use replan_tasks apply directly");
		expect(replan).not.toContain("Ask dp-pm-steer");
		expect(replan).toContain("For escalate, ask the user a concrete risk or authority question.");
		// The generic protocol and the local boundaries stay.
		expect(lines.some((entry) => entry.startsWith("Follow the single next action when present."))).toBe(true);
		expect(lines.some((entry) => entry.startsWith("Generated roleScope governs the entry."))).toBe(true);
	});

	it("describes only the enabled entry", () => {
		const auto = askDecisionGuidelines(new Set(["dp-auto"]));
		expect(auto).toContain(DECISION_MATERIAL_PROMPTS["dp-auto"]);
		expect(auto).not.toContain(DECISION_MATERIAL_PROMPTS["dp-QG"]);
		expect(auto.some((entry) => entry.startsWith("For dp-QG prepare"))).toBe(false);
		expect(auto.some((entry) => entry.startsWith("dp-sign-key branches"))).toBe(false);
		const prepare = line(auto, "For dp-auto,");
		expect(prepare).toContain("Omit preparation, basis_catalog, model_context, auto_comparison and window_excerpt");
		expect(prepare).toContain("returns decide-locally");
		expect(prepare).not.toContain("For dp-QG");
		expect(prepare).not.toContain("Each item's material_refs");

		const qg = askDecisionGuidelines(new Set(["dp-QG"]));
		expect(qg.some((entry) => entry.startsWith("For dp-QG prepare"))).toBe(true);
		const qgPrepare = line(qg, "Prepare material,");
		expect(qgPrepare).toContain("For dp-QG and dp-sign-key, list the current AC/VC results in review.");
		expect(qgPrepare).not.toContain("For dp-auto");
		expect(qgPrepare).toContain(
			"file path:line. For dp-QG use e.g. review_evidence or review_findings. Put file locations",
		);

		const steer = askDecisionGuidelines(new Set(["dp-pm-steer"]));
		expect(line(steer, "Use replan_tasks apply directly")).toContain("Ask dp-pm-steer");
	});

	it("hides decision tools and guidelines in production PM while off, and restores them when enabled", () => {
		const projectDir = project();
		const capture = new CapturingApi();
		const pi = capture as unknown as ExtensionAPI;
		registerSubmitDecisionHandoffTool(pi, { projectDir, pmLiveSwitch: true });
		registerAskDecisionTool(pi, { initiatorRole: "pm", projectDir });
		registerAbsorbDecisionPreparation(pi, projectDir, { pmLiveSwitch: true });
		capture.active = [
			"read",
			"bash",
			ASK_DECISION_TOOL,
			DECISION_RECEIPT_TOOL,
			SUBMIT_DECISION_HANDOFF_TOOL,
			ABSORB_TOOL,
		];
		const start = () =>
			capture.fireBeforeAgentStart({
				type: "before_agent_start",
				prompt: "fixture",
				systemPrompt: "Existing prompt",
				systemPromptOptions: { cwd: projectDir },
			});
		expect(capture.tools.get(ASK_DECISION_TOOL)?.promptGuidelines).toBeUndefined();
		expect(start()).toBeUndefined();
		expect(capture.active).toEqual(["read", "bash"]);

		writeConfig(projectDir, {
			"decide.json": ON,
			"decide-points.json": { points: { "dp-sign-key": { enabled: true } } },
		});
		const enabledPrompt = start();
		expect(enabledPrompt).toContain(DECISION_MATERIAL_PROMPTS["dp-sign-key"]);
		expect(enabledPrompt).not.toContain("No decision entry is enabled");
		expect(capture.active).toEqual([
			"read",
			"bash",
			SUBMIT_DECISION_HANDOFF_TOOL,
			ASK_DECISION_TOOL,
			DECISION_RECEIPT_TOOL,
			ABSORB_TOOL,
		]);

		writeConfig(projectDir, { "decide.json": { enabled: false } });
		expect(start()).toBeUndefined();
		expect(capture.active).toEqual(["read", "bash"]);

		const named = guidelinesOf({
			initiatorRole: "pm",
			projectDir,
			tracePath: path.join(projectDir, "trace.log"),
			enabledDps: ["dp-auto"],
		});
		expect(named).toEqual(askDecisionGuidelines(new Set(["dp-auto"])));

		// An isolated run that injects a runner keeps the closed registry.
		const unusedRunner = async (): Promise<never> => {
			throw new Error("the runner is not called by this test");
		};
		const isolated = guidelinesOf({
			initiatorRole: "pm",
			projectDir,
			tracePath: path.join(projectDir, "trace.log"),
			runner: unusedRunner,
		});
		expect(isolated).toEqual(askDecisionGuidelines(all));
	});
});

describe("disabled entries never enter draft repair", () => {
	function makeClaimedPmProject(configFiles?: Record<string, unknown>): string {
		const dir = project();
		fs.mkdirSync(path.join(dir, ".agenticdoc"), { recursive: true });
		fs.writeFileSync(
			path.join(dir, ".agenticdoc", "_index.parallel"),
			`| demo-key | active | VERIFY | ${currentClaimId()} | — | fixture | now |\n`,
			"utf8",
		);
		if (configFiles) writeConfig(dir, configFiles);
		return dir;
	}

	function pmAskTool(projectDir: string) {
		const capture = new CapturingApi();
		registerAskDecisionTool(capture as unknown as ExtensionAPI, {
			initiatorRole: "pm",
			projectDir,
			tracePath: path.join(projectDir, "trace.log"),
		});
		const tool = capture.tools.get(ASK_DECISION_TOOL);
		if (!tool?.execute) throw new Error("ask_decision execute was not registered");
		return tool.execute;
	}

	it("blocks preview, draft_ref, and stale-draft calls without creating or mutating drafts", async () => {
		const projectDir = makeClaimedPmProject();
		const execute = pmAskTool(projectDir);

		const previewRes = await execute("call-1", {
			dp: "dp-QG",
			trigger: "demo-key-final-qg",
			preview: true,
			material: { review_requirements: "check AC-001" },
		});
		expect(previewRes.details).toMatchObject({ available: false, unavailable: "disabled" });
		expect(fs.existsSync(path.join(projectDir, ".mw", "decision-drafts"))).toBe(false);

		// Even if a stale draft already sits on disk, neither draft_ref nor normal calls enter inspectDraft.
		const draftDir = path.join(projectDir, ".mw", "decision-drafts");
		fs.mkdirSync(draftDir, { recursive: true });
		const staleFile = path.join(draftDir, "stale-draft.json");
		const staleContent = JSON.stringify({ id: "stale-draft", repair_loop: { result: { status: "needs-repair" } } });
		fs.writeFileSync(staleFile, staleContent, "utf8");

		const refRes1 = await execute("call-2", {
			dp: "dp-QG",
			trigger: "demo-key-final-qg",
			draft_ref: "stale-draft",
			changes: [{ repair_id: "r1", value: "v1" }],
		});
		expect(refRes1.details).toMatchObject({ available: false, unavailable: "disabled" });

		// Repeating the disabled draft_ref call replays the disabled verdict instead of input-incomplete.
		const refRes2 = await execute("call-3", {
			dp: "dp-QG",
			trigger: "demo-key-final-qg",
			draft_ref: "stale-draft",
			changes: [{ repair_id: "r1", value: "v1" }],
		});
		expect(refRes2.details).toMatchObject({
			available: false,
			unavailable: "disabled",
			matter_suppressed: true,
		});

		const normalRes = await execute("call-4", {
			dp: "dp-QG",
			trigger: "demo-key-final-qg",
			material: { review_requirements: "check AC-001" },
		});
		expect(normalRes.details).toMatchObject({ available: false, unavailable: "disabled" });
		expect(fs.readFileSync(staleFile, "utf8")).toBe(staleContent);
	});

	it("returns unconfigured when a point is enabled but transport decide.json is absent", async () => {
		const projectDir = makeClaimedPmProject({
			"decide-points.json": { points: { "dp-QG": { enabled: true } } },
		});
		const execute = pmAskTool(projectDir);

		const res = await execute("call-1", {
			dp: "dp-QG",
			trigger: "demo-key-final-qg",
			preview: true,
			material: { review_requirements: "check AC-001" },
		});
		expect(res.details).toMatchObject({ available: false, unavailable: "unconfigured" });
		expect(fs.existsSync(path.join(projectDir, ".mw", "decision-drafts"))).toBe(false);
	});

	it("preserves dp-auto decide-locally and PM dp-gate-approve routing when disabled", async () => {
		const projectDir = makeClaimedPmProject();
		const execute = pmAskTool(projectDir);

		const autoRes = await execute("call-1", {
			dp: "dp-auto",
			trigger: "demo-key-auto",
			preview: true,
			material: {
				question: "Next step?",
				background: { task_goal: "goal", current_state: "state" },
				constraints: ["c1"],
				handling_options: [
					{ id: "opt-a", label: "A", consequence: "a" },
					{ id: "opt-b", label: "B", consequence: "b" },
				],
			},
		});
		expect(autoRes.details).toMatchObject({
			available: false,
			unavailable: "disabled",
			status: "decide-locally",
			action: "decide-locally",
		});
		expect(fs.existsSync(path.join(projectDir, ".mw", "decision-drafts"))).toBe(false);

		const gateRes = await execute("call-2", {
			dp: "dp-gate-approve",
			trigger: "gate-0001",
		});
		expect(gateRes.details).toMatchObject({
			available: false,
			gate_route: expect.objectContaining({ status: "not-applicable" }),
		});
	});
});
