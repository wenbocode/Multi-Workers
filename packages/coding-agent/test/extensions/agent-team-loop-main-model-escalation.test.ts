import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import type { Model } from "@earendil-works/pi-ai";
import { afterEach, describe, expect, it } from "vitest";
import type { ExtensionAPI, ExtensionCommandContext, ExtensionContext } from "../../src/core/extensions/types.ts";
import type { ModelRegistry } from "../../src/core/model-registry.ts";
import {
	planDispatchFrontmatter,
	registerWorkerCommands,
	registerWorkerTools,
	windowClaimId,
} from "../../src/extensions/agent-team-loop/pm/ui-bridge.ts";
import { AckStore } from "../../src/extensions/agent-team-loop/shared/ack-store.ts";
import { resolveMainModelAlias } from "../../src/extensions/agent-team-loop/shared/dispatch-models.ts";
import { IndexStore } from "../../src/extensions/agent-team-loop/shared/index-store.ts";
import { WorkerStore } from "../../src/extensions/agent-team-loop/shared/worker-store.ts";

const FLASH_MODEL = "timi/deepseek-v4.1-flash";
const WINDOW_STRONG = "zhient/gpt-6.1-sol";
const MAIN_FALLBACK = "toa/hy4-flash";
const OTHER_OVERRIDE = "timi/glm-5.3";

function fakeRegistry(entries: Array<{ provider: string; id: string; input?: string[] }>): ModelRegistry {
	const models = entries.map((e) => e as unknown as Model<any>);
	return {
		getAll: () => models,
		find: (provider: string, modelId: string) => models.find((m) => m.provider === provider && m.id === modelId),
	} as unknown as ModelRegistry;
}

function registry(): ModelRegistry {
	return fakeRegistry([
		{ provider: "timi", id: "deepseek-v4.1-flash", input: ["text"] },
		{ provider: "timi", id: "glm-5.3", input: ["text"] },
		{ provider: "zhient", id: "gpt-6.1-sol", input: ["text"] },
		{ provider: "toa", id: "hy4-flash", input: ["text"] },
	]);
}

const temporaryDirs: string[] = [];

function mkProject(opts: { dispatchYml?: string; windowModel?: string } = {}): string {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "atl-main-escalation-"));
	temporaryDirs.push(dir);
	fs.mkdirSync(path.join(dir, ".mw"), { recursive: true });
	if (opts.dispatchYml !== undefined) {
		fs.writeFileSync(path.join(dir, ".mw", "dispatch.yml"), opts.dispatchYml, "utf8");
	}
	if (opts.windowModel !== undefined) {
		fs.writeFileSync(path.join(dir, ".mw", "window-model"), `${opts.windowModel}\n`, "utf8");
	}
	return dir;
}

function fakePiHarness() {
	const commands = new Map<string, (args: string, ctx: ExtensionCommandContext) => Promise<void>>();
	const tools = new Map<
		string,
		{
			name: string;
			execute: (
				id: string,
				params: unknown,
				signal: undefined,
				onUpdate: undefined,
				ctx: ExtensionContext,
			) => Promise<{ content: Array<{ type: string; text: string }> }>;
		}
	>();
	const pi = {
		registerCommand: (
			name: string,
			opts: { handler: (args: string, ctx: ExtensionCommandContext) => Promise<void> },
		) => {
			commands.set(name, opts.handler);
		},
		registerTool: (tool: {
			name: string;
			execute: (
				id: string,
				params: unknown,
				signal: undefined,
				onUpdate: undefined,
				ctx: ExtensionContext,
			) => Promise<{ content: Array<{ type: string; text: string }> }>;
		}) => {
			tools.set(tool.name, tool);
		},
		appendEntry: () => {},
		sendUserMessage: () => {},
		sendMessage: () => {},
	} as unknown as ExtensionAPI;
	return { pi, commands, tools };
}

function seedDispatchProject(opts: { dispatchYml: string; windowModel?: string; key?: string; claimId?: string }): {
	projectDir: string;
	agenticdocRoot: string;
	cardPath: string;
	key: string;
} {
	const projectDir = mkProject({ dispatchYml: opts.dispatchYml, windowModel: opts.windowModel });
	const key = opts.key ?? "k";
	const agenticdocRoot = path.join(projectDir, ".agenticdoc");
	const keyDir = path.join(agenticdocRoot, key);
	fs.mkdirSync(path.join(keyDir, "tasks"), { recursive: true });
	fs.writeFileSync(path.join(agenticdocRoot, "target.yml"), "active: single\n", "utf8");
	const pad = "detail ".repeat(90);
	fs.writeFileSync(path.join(keyDir, "spec.md"), `# Spec\n\n${pad}\n\n## §3 验收标准\n- AC-001: ok\n`, "utf8");
	fs.writeFileSync(path.join(keyDir, "design.md"), `# Design\n\n${pad}\n`, "utf8");
	fs.writeFileSync(path.join(keyDir, "plan.md"), "# Plan\n", "utf8");
	fs.writeFileSync(path.join(keyDir, "pm-state.md"), `# PM State: ${key}\n\n- Phase: EXECUTE\n`, "utf8");
	const cardPath = path.join(keyDir, "tasks", "T-01-align.md");
	fs.writeFileSync(
		cardPath,
		[
			"type: research",
			"timeout: 30",
			"",
			"## 上下文",
			"See .agenticdoc/goal.md and .agenticdoc/k/spec.md:1 for AC-001.",
			"",
			"## 要求",
			"Compare both systems and record findings.",
			"",
			"## 交付格式",
			"Write evidence/matrix.md and report.md.",
			"",
			"## 唯一证据文件",
			`.agenticdoc/${key}/evidence/matrix.md`,
			"",
			"## 写入允许面",
			`- .agenticdoc/${key}/evidence/matrix.md`,
			"",
			"## 写入禁止面",
			"- src/",
			"",
			"## 改动历史",
			"Initial card.",
			"",
		].join("\n"),
		"utf8",
	);
	return { projectDir, agenticdocRoot, cardPath, key };
}

afterEach(() => {
	while (temporaryDirs.length > 0) {
		const dir = temporaryDirs.pop();
		if (dir) fs.rmSync(dir, { recursive: true, force: true });
	}
});

describe("main model escalation alias", () => {
	it("resolveMainModelAlias prefers .mw/window-model over dispatch.yml models.main and skips window-model when requested", () => {
		const cwd = mkProject({
			dispatchYml: `models:\n  research: ${FLASH_MODEL}\n  main: ${MAIN_FALLBACK}\n`,
			windowModel: WINDOW_STRONG,
		});
		expect(resolveMainModelAlias(cwd, "pi")).toEqual({ value: WINDOW_STRONG, source: "window" });
		expect(resolveMainModelAlias(cwd, "pi", undefined, { skipWindowModel: true })).toEqual({
			value: MAIN_FALLBACK,
			source: "config",
		});

		fs.unlinkSync(path.join(cwd, ".mw", "window-model"));
		expect(resolveMainModelAlias(cwd, "pi")).toEqual({ value: MAIN_FALLBACK, source: "config" });
	});

	it("planDispatchFrontmatter pins the resolved concrete model with main-alias provenance even in strict mode", () => {
		const cwd = mkProject({
			dispatchYml: `strict: true\nmodels:\n  research: ${FLASH_MODEL}\n  main: ${MAIN_FALLBACK}\n`,
			windowModel: WINDOW_STRONG,
		});

		const escalated = planDispatchFrontmatter({
			cwd,
			cli: "pi",
			provider: "timi",
			taskType: "research",
			model: "main",
			modelReason: "cross-engine architecture alignment",
			registry: registry(),
		});
		expect(escalated.ok).toBe(true);
		if (!escalated.ok) throw new Error(escalated.message);
		expect(escalated.frontmatter).toBe(
			`type: research\nmodel: ${WINDOW_STRONG}\nmodel-reason: cross-engine architecture alignment; main-alias: window\n`,
		);
		expect(escalated.resolvedModel).toBe(WINDOW_STRONG);
		expect(escalated.echo).toContain(`${FLASH_MODEL} -> ${WINDOW_STRONG} (via main:window`);

		const arbitrary = planDispatchFrontmatter({
			cwd,
			cli: "pi",
			provider: "timi",
			taskType: "research",
			model: OTHER_OVERRIDE,
			modelReason: "want another model",
			registry: registry(),
		});
		expect(arbitrary.ok).toBe(true);
		if (!arbitrary.ok) throw new Error(arbitrary.message);
		expect(arbitrary.strictModel).toBe(FLASH_MODEL);
		expect(arbitrary.frontmatter).toBe("type: research\n");
	});

	it("requires model_reason when main resolves differently from role default, and skips pinning when equal", () => {
		const cwd = mkProject({
			dispatchYml: `models:\n  research: ${FLASH_MODEL}\n  main: ${MAIN_FALLBACK}\n`,
			windowModel: WINDOW_STRONG,
		});
		const missingReason = planDispatchFrontmatter({
			cwd,
			cli: "pi",
			provider: "timi",
			taskType: "research",
			model: "main",
			modelReason: "",
			registry: registry(),
		});
		expect(missingReason.ok).toBe(false);
		if (missingReason.ok) throw new Error("expected refusal");
		expect(missingReason.message).toContain("model_reason");
		expect(missingReason.message).toContain(`main (${WINDOW_STRONG})`);

		const sameCwd = mkProject({
			dispatchYml: `models:\n  research: ${WINDOW_STRONG}\n`,
			windowModel: WINDOW_STRONG,
		});
		const equalPlan = planDispatchFrontmatter({
			cwd: sameCwd,
			cli: "pi",
			provider: "timi",
			taskType: "research",
			model: "main",
			modelReason: "",
			registry: registry(),
		});
		expect(equalPlan.ok).toBe(true);
		if (!equalPlan.ok) throw new Error(equalPlan.message);
		expect(equalPlan.frontmatter).toBe("type: research\n");
		expect(equalPlan.resolvedModel).toBe(WINDOW_STRONG);
	});

	it("validates the resolved concrete model and enforces image capability on it", () => {
		const badCwd = mkProject({
			dispatchYml: `models:\n  research: ${FLASH_MODEL}\n  main: zhient/no-such-model\n`,
		});
		const badPlan = planDispatchFrontmatter({
			cwd: badCwd,
			cli: "pi",
			provider: "timi",
			taskType: "research",
			model: "main",
			modelReason: "complex synthesis",
			registry: registry(),
		});
		expect(badPlan.ok).toBe(false);
		if (badPlan.ok) throw new Error("expected invalid model refusal");
		expect(badPlan.message).toContain("zhient/no-such-model");

		const imgCwd = mkProject({
			dispatchYml: `models:\n  research: ${FLASH_MODEL}\n  main: ${MAIN_FALLBACK}\n`,
			windowModel: WINDOW_STRONG,
		});
		const imgPlan = planDispatchFrontmatter({
			cwd: imgCwd,
			cli: "pi",
			provider: "timi",
			taskType: "research",
			images: "yes",
			model: "main",
			modelReason: "complex visual alignment",
			registry: registry(),
		});
		expect(imgPlan.ok).toBe(false);
		if (imgPlan.ok) throw new Error("expected image capability refusal");
		expect(imgPlan.message).toContain(WINDOW_STRONG);
	});

	it("falls back cleanly to configured role default when neither window-model nor compatible models.main is set", () => {
		const cwd = mkProject({
			dispatchYml: `models:\n  research: ${FLASH_MODEL}\n  main: codex_cli/gpt-5.6-sol\n`,
		});
		const plan = planDispatchFrontmatter({
			cwd,
			cli: "pi",
			provider: "timi",
			taskType: "research",
			model: "main",
			modelReason: "complex synthesis",
			registry: registry(),
		});
		expect(plan.ok).toBe(true);
		if (!plan.ok) throw new Error(plan.message);
		expect(plan.frontmatter).toBe("type: research\n");
		expect(plan.resolvedModel).toBe("");
		expect(plan.echo).toContain("main alias unset");
	});

	it("dispatch_worker end-to-end pins window-model in task.md and queue row for pi PM, and uses models.main for Codex PM", async () => {
		// 1. pi PM window (no dispatchAdapter): uses .mw/window-model even under strict: true
		const piFx = seedDispatchProject({
			dispatchYml: `strict: true\nmodels:\n  research: ${FLASH_MODEL}\n  main: ${MAIN_FALLBACK}\n`,
			windowModel: WINDOW_STRONG,
		});
		const piIndex = new IndexStore(piFx.agenticdocRoot);
		await piIndex.upsert({
			key: piFx.key,
			status: "active",
			phase: "EXECUTE",
			claimId: windowClaimId(),
			deps: "",
			desc: "",
			updated: new Date().toISOString(),
		});
		const piWorkers = new WorkerStore(piFx.agenticdocRoot);
		const piHarness = fakePiHarness();
		registerWorkerTools(
			piHarness.pi,
			piWorkers,
			new AckStore(piFx.agenticdocRoot),
			piIndex,
			piFx.agenticdocRoot,
			{ key: piFx.key },
			piFx.projectDir,
		);
		const piTool = piHarness.tools.get("dispatch_worker");
		if (!piTool) throw new Error("dispatch_worker not registered");
		const piCtx = {
			hasUI: true,
			ui: { notify: () => {}, setWidget: () => {} },
			modelRegistry: registry(),
		} as unknown as ExtensionContext;
		const piReply = await piTool.execute(
			"id",
			{
				task_key: "t-pi-main",
				type: "research",
				model: "main",
				model_reason: "cross-engine synthesis",
				card_path: piFx.cardPath,
				description: "Align architecture.",
			},
			undefined,
			undefined,
			piCtx,
		);
		expect(piReply.content[0]?.text).toContain("Dispatched worker 't-pi-main'");
		const piTaskMd = fs.readFileSync(
			path.join(piFx.agenticdocRoot, piFx.key, "workers", "t-pi-main", "task.md"),
			"utf8",
		);
		expect(piTaskMd).toContain(`model: ${WINDOW_STRONG}\n`);
		expect(piTaskMd).toContain("model-reason: cross-engine synthesis; main-alias: window\n");
		const piRow = piWorkers.readAll().find((r) => r.taskKey === "t-pi-main");
		expect(piRow?.model).toBe(WINDOW_STRONG);

		// 2. Codex PM (dispatchAdapter provided): skips stale .mw/window-model and uses models.main
		const codexFx = seedDispatchProject({
			dispatchYml: `strict: true\nmodels:\n  research: ${FLASH_MODEL}\n  main: ${MAIN_FALLBACK}\n`,
			windowModel: WINDOW_STRONG,
		});
		const codexIndex = new IndexStore(codexFx.agenticdocRoot);
		await codexIndex.upsert({
			key: codexFx.key,
			status: "active",
			phase: "EXECUTE",
			claimId: "codex",
			deps: "",
			desc: "",
			updated: new Date().toISOString(),
		});
		const codexWorkers = new WorkerStore(codexFx.agenticdocRoot);
		const codexHarness = fakePiHarness();
		registerWorkerTools(
			codexHarness.pi,
			codexWorkers,
			new AckStore(codexFx.agenticdocRoot),
			codexIndex,
			codexFx.agenticdocRoot,
			{ key: codexFx.key },
			codexFx.projectDir,
			undefined,
			undefined,
			() => ({ ok: true, phase: "EXECUTE" }),
		);
		const codexTool = codexHarness.tools.get("dispatch_worker");
		if (!codexTool) throw new Error("dispatch_worker not registered");
		const codexReply = await codexTool.execute(
			"id",
			{
				key: codexFx.key,
				task_key: "t-codex-main",
				type: "research",
				model: "main",
				model_reason: "cross-engine synthesis",
				card_path: codexFx.cardPath,
				description: "Align architecture.",
			},
			undefined,
			undefined,
			piCtx,
		);
		expect(codexReply.content[0]?.text).toContain("Dispatched worker 't-codex-main'");
		const codexTaskMd = fs.readFileSync(
			path.join(codexFx.agenticdocRoot, codexFx.key, "workers", "t-codex-main", "task.md"),
			"utf8",
		);
		expect(codexTaskMd).toContain(`model: ${MAIN_FALLBACK}\n`);
		expect(codexTaskMd).toContain("model-reason: cross-engine synthesis; main-alias: config\n");
		const codexRow = codexWorkers.readAll().find((r) => r.taskKey === "t-codex-main");
		expect(codexRow?.model).toBe(MAIN_FALLBACK);
	});

	it("/worker end-to-end pins resolved main model in task.md and queue row", async () => {
		const fx = seedDispatchProject({
			dispatchYml: `strict: true\nmodels:\n  research: ${FLASH_MODEL}\n  main: ${MAIN_FALLBACK}\n`,
			windowModel: WINDOW_STRONG,
		});
		const indexStore = new IndexStore(fx.agenticdocRoot);
		await indexStore.upsert({
			key: fx.key,
			status: "active",
			phase: "EXECUTE",
			claimId: windowClaimId(),
			deps: "",
			desc: "",
			updated: new Date().toISOString(),
		});
		const workerStore = new WorkerStore(fx.agenticdocRoot);
		const harness = fakePiHarness();
		registerWorkerCommands(harness.pi, workerStore, indexStore, fx.agenticdocRoot, { key: fx.key }, fx.projectDir);
		const handler = harness.commands.get("worker");
		if (!handler) throw new Error("/worker not registered");
		const notifications: string[] = [];
		const ctx = {
			hasUI: true,
			ui: {
				notify: (msg: string) => notifications.push(msg),
				setWidget: () => {},
			},
			modelRegistry: registry(),
		} as unknown as ExtensionCommandContext;
		await handler(
			`pi --card .agenticdoc/${fx.key}/tasks/T-01-align.md --type research --model main --reason architecture-judgment Align architecture`,
			ctx,
		);
		const rows = workerStore.readAll();
		expect(rows.length, notifications.join(" | ")).toBe(1);
		const row = rows[0];
		expect(row?.model).toBe(WINDOW_STRONG);
		const taskMd = fs.readFileSync(row!.taskPath, "utf8");
		expect(taskMd).toContain(`model: ${WINDOW_STRONG}\n`);
		expect(taskMd).toContain("model-reason: architecture-judgment; main-alias: window\n");
	});
});
