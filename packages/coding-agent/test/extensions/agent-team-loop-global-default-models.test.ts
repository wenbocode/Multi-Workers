import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ExtensionAPI, ExtensionCommandContext, ExtensionContext } from "../../src/core/extensions/types.ts";
import { runMwThinkingCommand } from "../../src/extensions/agent-team-loop/pm/thinking-command.ts";
import { runMwModelCommand, runMwSettingsCommand } from "../../src/extensions/agent-team-loop/pm/ui-bridge.ts";
import {
	applyMainModelConfig,
	BUILTIN_DISPATCH_MODELS,
	GLOBAL_DISPATCH_ENV,
	readDispatchModelConfig,
	readMainModelConfig,
	readRoleModel,
} from "../../src/extensions/agent-team-loop/shared/dispatch-models.ts";

describe("agent-team-loop global & builtin dispatch model defaults", () => {
	let tmpDir: string;
	let globalPath: string;
	let prevGlobalEnv: string | undefined;

	beforeEach(() => {
		tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "mw-global-models-"));
		globalPath = path.join(tmpDir, "home", ".mw", "dispatch.yml");
		prevGlobalEnv = process.env[GLOBAL_DISPATCH_ENV];
		process.env[GLOBAL_DISPATCH_ENV] = globalPath;
	});

	afterEach(() => {
		if (prevGlobalEnv === undefined) {
			delete process.env[GLOBAL_DISPATCH_ENV];
		} else {
			process.env[GLOBAL_DISPATCH_ENV] = prevGlobalEnv;
		}
		fs.rmSync(tmpDir, { recursive: true, force: true });
	});

	it("merges project > global > builtin and fails soft on broken global file", () => {
		const proj = path.join(tmpDir, "proj");
		fs.mkdirSync(proj, { recursive: true });

		// Builtin only
		const builtin = readDispatchModelConfig(proj);
		expect(builtin.models).toEqual(BUILTIN_DISPATCH_MODELS);
		expect(builtin.strict).toBe(false);
		expect(readMainModelConfig(proj)).toBe(BUILTIN_DISPATCH_MODELS.main);

		// Global overrides coding + strict; other roles stay builtin
		fs.mkdirSync(path.dirname(globalPath), { recursive: true });
		fs.writeFileSync(globalPath, "strict: true\nmodels:\n  coding: timi/glm-5.3\n", "utf8");
		const withGlobal = readDispatchModelConfig(proj);
		expect(withGlobal.models.coding).toBe("timi/glm-5.3");
		expect(withGlobal.models.review).toBe(BUILTIN_DISPATCH_MODELS.review);
		expect(withGlobal.strict).toBe(true);

		// Project overrides review + strict; global coding & builtin vision stay intact
		fs.mkdirSync(path.join(proj, ".mw"), { recursive: true });
		fs.writeFileSync(
			path.join(proj, ".mw", "dispatch.yml"),
			"strict: false\nmodels:\n  review: openai/gpt-6.1-sol\n",
			"utf8",
		);
		const withProject = readDispatchModelConfig(proj);
		expect(withProject.models.review).toBe("openai/gpt-6.1-sol");
		expect(withProject.models.coding).toBe("timi/glm-5.3");
		expect(withProject.models.vision).toBe(BUILTIN_DISPATCH_MODELS.vision);
		expect(withProject.strict).toBe(false);
		expect(readRoleModel(proj, "coding")).toBe("timi/glm-5.3");

		// Broken global file fails soft without blocking project or builtin
		fs.writeFileSync(globalPath, "models: [broken\n", "utf8");
		const brokenGlobal = readDispatchModelConfig(proj);
		expect(brokenGlobal.models.review).toBe("openai/gpt-6.1-sol");
		expect(brokenGlobal.models.coding).toBe(BUILTIN_DISPATCH_MODELS.coding);
	});

	it("applyMainModelConfig applies global main model when project has no dispatch.yml", async () => {
		const proj = path.join(tmpDir, "proj-main");
		fs.mkdirSync(proj, { recursive: true });
		fs.mkdirSync(path.dirname(globalPath), { recursive: true });
		fs.writeFileSync(globalPath, "models:\n  main: openai/gpt-6.1-sol\n", "utf8");

		const setModel = vi.fn(async () => true);
		const notify = vi.fn();
		const fakeModel = { provider: "openai", id: "gpt-6.1-sol" };
		const prevAgentDir = process.env.PI_CODING_AGENT_DIR;
		process.env.PI_CODING_AGENT_DIR = path.join(tmpDir, "empty-agent-dir");
		try {
			await applyMainModelConfig(
				{ setModel } as unknown as ExtensionAPI,
				{
					cwd: proj,
					modelRegistry: {
						find: (provider: string, id: string) =>
							provider === "openai" && id === "gpt-6.1-sol" ? fakeModel : undefined,
						getAll: () => [fakeModel],
					},
					ui: { notify },
				} as unknown as ExtensionContext,
			);
		} finally {
			if (prevAgentDir === undefined) delete process.env.PI_CODING_AGENT_DIR;
			else process.env.PI_CODING_AGENT_DIR = prevAgentDir;
		}
		expect(setModel).toHaveBeenCalledWith(fakeModel);
	});

	it("/mw model forwards --global for show/set/clear/strict/set-fallback/clear-fallback", async () => {
		const calls: string[][] = [];
		const runner = (_dir: string, args: string[]) => {
			calls.push(args);
			return { ok: true as const, output: "ok" };
		};
		const ctx = {
			modelRegistry: undefined,
			ui: { notify: vi.fn() },
		} as unknown as ExtensionCommandContext;

		await runMwModelCommand(ctx, tmpDir, "show --global", runner);
		await runMwModelCommand(ctx, tmpDir, "set coding timi/glm-5.3 --global", runner);
		await runMwModelCommand(ctx, tmpDir, "clear coding --global", runner);
		await runMwModelCommand(ctx, tmpDir, "strict on --global", runner);
		await runMwModelCommand(ctx, tmpDir, "set-fallback coding zai/glm-5.3 --global", runner);
		await runMwModelCommand(ctx, tmpDir, "clear-fallback coding --global", runner);

		expect(calls).toEqual([
			["show", "--global"],
			["set", "coding", "timi/glm-5.3", "--global"],
			["clear", "coding", "--global"],
			["strict", "on", "--global"],
			["set-fallback", "coding", "zai/glm-5.3", "--global"],
			["clear-fallback", "coding", "--global"],
		]);
	});

	it("/mw thinking forwards --global and rejects duplicate or unknown flags", async () => {
		const calls: string[][] = [];
		const runner = (_dir: string, args: string[]) => {
			calls.push(args);
			return { ok: true as const, output: "ok" };
		};
		const notify = vi.fn();
		const ctx = { ui: { notify } } as unknown as ExtensionCommandContext;

		await runMwThinkingCommand(ctx, tmpDir, "--global", runner);
		await runMwThinkingCommand(ctx, tmpDir, "show --global", runner);
		await runMwThinkingCommand(ctx, tmpDir, "set default low --global", runner);
		await runMwThinkingCommand(ctx, tmpDir, "clear all --global", runner);
		await runMwThinkingCommand(ctx, tmpDir, "show --global --global", runner);
		await runMwThinkingCommand(ctx, tmpDir, "show --other", runner);

		expect(calls).toEqual([
			["show", "--global"],
			["show", "--global"],
			["set", "default", "low", "--global"],
			["clear", "all", "--global"],
		]);
	});

	it("/mw settings forwards scope/port/no-open flags and rejects unknown arguments", async () => {
		const calls: string[][] = [];
		const runner = (_dir: string, args: string[]) => {
			calls.push(args);
			return { ok: true as const, output: "started" };
		};
		const notify = vi.fn();
		const ctx = { ui: { notify } } as unknown as ExtensionCommandContext;

		await runMwSettingsCommand(ctx, tmpDir, "", runner);
		await runMwSettingsCommand(ctx, tmpDir, "--project --port 8765 --no-open", runner);
		await runMwSettingsCommand(ctx, tmpDir, "--bogus", runner);

		expect(calls).toEqual([[], ["--scope", "project", "--port", "8765", "--no-open"]]);
	});
});
