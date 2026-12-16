import * as childProcess from "node:child_process";
import * as path from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
	ExtensionAPI,
	ExtensionCommandContext,
	ExtensionUIDialogOptions,
} from "../../src/core/extensions/types.ts";
import {
	MW_COMMAND_DESCRIPTION,
	registerMwCommands,
	runMwTargetCommand,
	runMwUeDeployCommand,
} from "../../src/extensions/agent-team-loop/pm/ui-bridge.ts";
import type { AckStore } from "../../src/extensions/agent-team-loop/shared/ack-store.ts";
import { type MwCliResult, PYTHON_EXE, ueDeployMw } from "../../src/extensions/agent-team-loop/shared/mw-runner.ts";
import { WorkerStore } from "../../src/extensions/agent-team-loop/shared/worker-store.ts";

// Replace only the process boundary: no test can launch Python, P4, UE or a model.
vi.mock("node:child_process", async (importOriginal) => {
	const original = await importOriginal<typeof childProcess>();
	return { ...original, spawnSync: vi.fn() };
});

const CONTROL_DIR = path.join(path.sep, "tmp", "mw ue-deploy", "control");
// Existing module path satisfies findMwPy; the process boundary remains mocked.
const MW_PY = fileURLToPath(import.meta.url);
const ACTIONS = ["diff", "plan", "history", "execute"] as const;

function recordingRunner(result: MwCliResult = { ok: true, output: "CLI stdout\nCLI warning" }) {
	const calls: { projectDir: string; args: string[] }[] = [];
	const runner = (projectDir: string, args: string[]): MwCliResult => {
		calls.push({ projectDir, args: [...args] });
		return result;
	};
	return { calls, runner };
}

function fakeCtx(options: { confirm?: unknown; confirmThrow?: Error; hasUI?: boolean } = {}) {
	const notifications: { message: string; type?: "info" | "warning" | "error" }[] = [];
	const confirmations: { title: string; message: string; options?: ExtensionUIDialogOptions }[] = [];
	const confirm = vi.fn(async (title: string, message: string, dialogOptions?: ExtensionUIDialogOptions) => {
		confirmations.push({ title, message, options: dialogOptions });
		if (options.confirmThrow) throw options.confirmThrow;
		return options.confirm;
	});
	const ctx = {
		mode: "tui",
		hasUI: options.hasUI ?? true,
		ui: {
			confirm,
			notify: (message: string, type?: "info" | "warning" | "error") => notifications.push({ message, type }),
		},
	} as unknown as ExtensionCommandContext;
	return { ctx, confirm, confirmations, notifications };
}

beforeEach(() => {
	vi.mocked(childProcess.spawnSync)
		.mockReset()
		.mockImplementation(() => {
			throw new Error("Unexpected spawnSync in hermetic unit test");
		});
});

afterEach(() => {
	vi.restoreAllMocks();
	vi.unstubAllEnvs();
	vi.useRealTimers();
});

describe("AC-003 / VC-012: closed argv forwarding", () => {
	it.each(ACTIONS)("forwards %s argv and control root without shell quoting", async (action) => {
		const args = action === "execute" ? [action, "--plan", "plan-123", "--json"] : [action, "--json"];
		const { calls, runner } = recordingRunner();
		const { ctx, confirmations, notifications } = fakeCtx({ confirmThrow: new Error("must not confirm") });
		await runMwUeDeployCommand(ctx, CONTROL_DIR, args.join(" "), runner);
		expect(calls).toEqual([{ projectDir: CONTROL_DIR, args }]);
		expect(confirmations).toHaveLength(0);
		expect(notifications).toEqual([{ message: "CLI stdout\nCLI warning", type: "info" }]);
	});

	it("preserves every allowed flag and value in the original order", async () => {
		const { calls, runner } = recordingRunner();
		const { ctx } = fakeCtx({ confirm: true });
		await runMwUeDeployCommand(
			ctx,
			CONTROL_DIR,
			'execute --json --cl 123 --cl-desc "new feature" --branch main --stage --toolchain "build editor" --plan "plan id" --reconcile-from "history id" --limit 5 --json',
			runner,
		);
		expect(calls).toEqual([
			{
				projectDir: CONTROL_DIR,
				args: [
					"execute",
					"--json",
					"--cl",
					"123",
					"--cl-desc",
					"new feature",
					"--branch",
					"main",
					"--stage",
					"--toolchain",
					"build editor",
					"--plan",
					"plan id",
					"--reconcile-from",
					"history id",
					"--limit",
					"5",
					"--json",
				],
			},
		]);
		process.stdout.write("[VERIFY] VC-012: actions=4 argv_order=pass control_root=pass\n");
	});

	it.each([
		"",
		"bogus",
		"DIFF",
		"diff extra",
		"diff --unknown value",
		"diff --vcs git",
		"diff --project other-root",
		"diff --json extra",
		"diff --json=true",
		"diff --stage=true",
		"execute",
		"execute --json",
		"execute --plan p extra",
		"execute --plan p --unknown",
		...["--cl", "--cl-desc", "--branch", "--toolchain", "--plan", "--reconcile-from", "--limit"].flatMap((flag) => [
			`diff ${flag}`,
			`diff ${flag} --json`,
			`diff ${flag} ""`,
			`diff ${flag} "   "`,
		]),
	])("rejects invalid input with zero runner calls and zero confirms: %s", async (text) => {
		const { calls, runner } = recordingRunner();
		const { ctx, confirmations, notifications } = fakeCtx({ confirm: true });
		await runMwUeDeployCommand(ctx, CONTROL_DIR, text, runner);
		expect(calls).toEqual([]);
		expect(confirmations).toEqual([]);
		expect(notifications).toHaveLength(1);
		expect(notifications[0]?.type).toBe("warning");
		expect(notifications[0]?.message).toContain("Usage: /mw ue-deploy");
	});
});

describe("AC-003 / VC-013: autonomous PM execute without UI confirmation", () => {
	it("runs execute directly against a frozen plan without opening a confirm dialog", async () => {
		const { ctx, confirm, notifications } = fakeCtx({ confirmThrow: new Error("must not confirm") });
		const { calls, runner } = recordingRunner();
		await runMwUeDeployCommand(ctx, CONTROL_DIR, 'execute --plan "plan id"', runner);
		expect(confirm).not.toHaveBeenCalled();
		expect(calls).toEqual([{ projectDir: CONTROL_DIR, args: ["execute", "--plan", "plan id"] }]);
		expect(notifications.at(-1)?.type).toBe("info");
	});

	it("runs execute directly when hasUI is false (headless/non-UI PM window)", async () => {
		const { calls, runner } = recordingRunner();
		const { ctx, confirmations, notifications } = fakeCtx({
			hasUI: false,
			confirmThrow: new Error("must not confirm"),
		});
		await runMwUeDeployCommand(ctx, CONTROL_DIR, "execute --plan p --cl-desc deploy", runner);
		expect(confirmations).toEqual([]);
		expect(calls).toEqual([{ projectDir: CONTROL_DIR, args: ["execute", "--plan", "p", "--cl-desc", "deploy"] }]);
		expect(notifications.at(-1)?.type).toBe("info");
		process.stdout.write("[VERIFY] VC-013: autonomous_execute=pass headless_no_ui=pass confirm_calls=0\n");
	});
});

describe("AC-003 / VC-014: honest output", () => {
	it.each(["diff", "plan", "history"])("%s never opens a dialog, including on failure", async (action) => {
		const { calls, runner } = recordingRunner({
			ok: false,
			error: "exit 7\nstdout detail\nstderr: toolchain failed",
		});
		const { ctx, confirm, notifications } = fakeCtx({ confirmThrow: new Error("must not confirm") });
		await runMwUeDeployCommand(ctx, CONTROL_DIR, action, runner);
		expect(confirm).not.toHaveBeenCalled();
		expect(calls).toEqual([{ projectDir: CONTROL_DIR, args: [action] }]);
		expect(notifications.at(-1)?.type).toBe("error");
		expect(notifications.at(-1)?.message).toContain("non-zero exit or CLI error");
		expect(notifications.at(-1)?.message).toContain("exit 7\nstdout detail\nstderr: toolchain failed");
	});

	it("execute CLI failure stays an error even after confirmation", async () => {
		const { runner } = recordingRunner({ ok: false, error: "stderr: verification failed" });
		const { ctx, notifications } = fakeCtx({ confirm: true });
		await runMwUeDeployCommand(ctx, CONTROL_DIR, "execute --plan p", runner);
		expect(notifications).toEqual([
			{
				message: "mw ue-deploy execute failed (non-zero exit or CLI error): stderr: verification failed",
				type: "error",
			},
		]);
	});

	it("spawn exceptions notify error instead of escaping or claiming success", async () => {
		const { ctx, notifications } = fakeCtx();
		await runMwUeDeployCommand(ctx, CONTROL_DIR, "diff", () => {
			throw new Error("spawn boom");
		});
		expect(notifications).toEqual([{ message: "mw ue-deploy diff failed: spawn boom", type: "error" }]);
		process.stdout.write("[VERIFY] VC-014: read_actions_confirm=0 success_info=pass failure_stderr=pass\n");
	});
});

describe("ueDeployMw and actual /mw registration (mock process boundary)", () => {
	beforeEach(() => {
		vi.stubEnv("MW_PY", MW_PY);
		vi.mocked(childProcess.spawnSync).mockReturnValue({
			pid: 1,
			output: ["", "stdout", "stderr warning"],
			stdout: "stdout",
			stderr: "stderr warning",
			status: 0,
			signal: null,
		});
	});

	it.each(ACTIONS)("%s uses ue-deploy prefix, one project tail and bounded timeout", (action) => {
		const args = action === "execute" ? [action, "--plan", "p"] : [action, "--json"];
		expect(ueDeployMw(CONTROL_DIR, args)).toEqual({ ok: true, output: "stdoutstderr warning" });
		expect(childProcess.spawnSync).toHaveBeenCalledExactlyOnceWith(
			PYTHON_EXE,
			[MW_PY, "ue-deploy", ...args, `--project=${CONTROL_DIR}`],
			{ encoding: "utf8", timeout: action === "execute" ? 1_200_000 : 30_000 },
		);
	});

	it("keeps stdout and stderr when the real runner boundary reports non-zero exit", () => {
		vi.mocked(childProcess.spawnSync).mockReturnValue({
			pid: 1,
			output: ["", "exit 7\n", "stderr: fail"],
			stdout: "exit 7\n",
			stderr: "stderr: fail",
			status: 7,
			signal: null,
		});
		expect(ueDeployMw(CONTROL_DIR, ["diff"])).toEqual({ ok: false, error: "exit 7\nstderr: fail" });
	});

	it("registered handler routes all four actions and documents the command in usage", async () => {
		const commands = new Map<string, (args: string, ctx: ExtensionCommandContext) => Promise<void>>();
		const pi = {
			registerCommand: (
				name: string,
				definition: { handler: (args: string, ctx: ExtensionCommandContext) => Promise<void> },
			) => {
				commands.set(name, definition.handler);
			},
		} as unknown as ExtensionAPI;
		registerMwCommands(
			pi,
			CONTROL_DIR,
			new WorkerStore(CONTROL_DIR),
			{} as AckStore,
			{ key: undefined },
			CONTROL_DIR,
		);
		const handler = commands.get("mw");
		if (!handler) throw new Error("/mw not registered");
		for (const action of ACTIONS) {
			vi.mocked(childProcess.spawnSync).mockClear();
			const { ctx, confirmations } = fakeCtx({ confirmThrow: new Error("must not confirm") });
			const tail = action === "execute" ? 'execute  --plan "plan id"  --json' : `${action} --json`;
			await handler(`ue-deploy ${tail}`, ctx);
			const args = action === "execute" ? [action, "--plan", "plan id", "--json"] : [action, "--json"];
			expect(childProcess.spawnSync).toHaveBeenCalledExactlyOnceWith(
				PYTHON_EXE,
				[MW_PY, "ue-deploy", ...args, `--project=${CONTROL_DIR}`],
				expect.objectContaining({ encoding: "utf8" }),
			);
			expect(confirmations).toHaveLength(0);
		}
		vi.mocked(childProcess.spawnSync).mockClear();
		const headless = fakeCtx({ hasUI: false, confirmThrow: new Error("must not confirm") });
		await handler("ue-deploy execute --plan p", headless.ctx);
		expect(childProcess.spawnSync).toHaveBeenCalledExactlyOnceWith(
			PYTHON_EXE,
			[MW_PY, "ue-deploy", "execute", "--plan", "p", `--project=${CONTROL_DIR}`],
			expect.objectContaining({ encoding: "utf8" }),
		);
		const { ctx, notifications } = fakeCtx();
		await handler("help", ctx);
		expect(notifications.at(-1)?.message).toContain(
			"ue-deploy diff|plan|history|execute [flags] (execute requires --plan <id>)",
		);
		expect(notifications.at(-1)?.message).not.toContain("+ confirmation");
		expect(MW_COMMAND_DESCRIPTION).toContain("ue-deploy");
		process.stdout.write("[VERIFY] /mw ue-deploy registered: four_actions=pass headless_execute=pass\n");
	});

	it("/mw target vcs queries or updates VCS in current project without re-entering paths", async () => {
		const { calls, runner } = recordingRunner({ ok: true, output: "[mw target vcs] vcs: none" });
		const { ctx, notifications } = fakeCtx();
		await runMwTargetCommand(ctx, CONTROL_DIR, "vcs", runner);
		await runMwTargetCommand(ctx, CONTROL_DIR, "vcs none", runner);
		await runMwTargetCommand(ctx, CONTROL_DIR, "vcs local", runner);
		await runMwTargetCommand(ctx, CONTROL_DIR, "vcs git", runner);
		await runMwTargetCommand(ctx, CONTROL_DIR, "vcs p4", runner);
		expect(calls).toEqual([
			{ projectDir: CONTROL_DIR, args: ["vcs"] },
			{ projectDir: CONTROL_DIR, args: ["vcs", "none"] },
			{ projectDir: CONTROL_DIR, args: ["vcs", "local"] },
			{ projectDir: CONTROL_DIR, args: ["vcs", "git"] },
			{ projectDir: CONTROL_DIR, args: ["vcs", "p4"] },
		]);
		expect(notifications.every((n) => n.type === "info")).toBe(true);

		const bad = recordingRunner();
		const badCtx = fakeCtx();
		await runMwTargetCommand(badCtx.ctx, CONTROL_DIR, "vcs svn", bad.runner);
		await runMwTargetCommand(badCtx.ctx, CONTROL_DIR, "vcs git extra", bad.runner);
		expect(bad.calls).toEqual([]);
		expect(badCtx.notifications.every((n) => n.type === "warning")).toBe(true);
	});
});
