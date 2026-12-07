/**
 * Tests for the persistent host user/machine environment guard (mw-user-path-guard).
 */

import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { describe, expect, it } from "vitest";
import type { ExtensionAPI } from "../../src/core/extensions/types.ts";
import {
	checkUserEnvBashCommand,
	recordUserEnvBlockTrace,
	registerUserEnvGuard,
} from "../../src/extensions/agent-team-loop/shared/user-env-guard.ts";

describe("user-env-guard: checkUserEnvBashCommand", () => {
	it("blocks persistent Windows user/machine environment mutations", () => {
		const blocked = [
			"setx PATH '%PATH%;C:\\tmp\\bin'",
			"setx /M FOO bar",
			"echo ok && setx.exe DOTNET_CLI_HOME C:\\tmp",
			"C:\\Windows\\System32\\setx.exe FOO bar",
			"[Environment]::SetEnvironmentVariable('Path', $newPath, 'User')",
			'[System.Environment]::SetEnvironmentVariable("Path", $p, "Machine")',
			"[Environment]::SetEnvironmentVariable('FOO', 'bar', [System.EnvironmentVariableTarget]::User)",
			"[Environment]::SetEnvironmentVariable('FOO', 'bar', 1)",
			'reg add "HKCU\\Environment" /v Path /t REG_EXPAND_SZ /d "C:\\x" /f',
			"reg.exe delete HKCU\\Environment /v FOO /f",
			"reg add HKLM\\SYSTEM\\CurrentControlSet\\Control\\Session Manager\\Environment /v FOO /d bar",
			"Set-ItemProperty -Path 'HKCU:\\Environment' -Name Path -Value 'C:\\x'",
			"Remove-ItemProperty -Path HKCU:\\Environment -Name FOO",
			"python -c \"import winreg; k=winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment'); winreg.SetValueEx(k, 'Path', 0, 1, 'x')\"",
		];
		for (const cmd of blocked) {
			const verdict = checkUserEnvBashCommand(cmd);
			expect(verdict.prohibited, cmd).toBe(true);
			expect(verdict.reason, cmd).toContain("user-env-guard:");
		}
	});

	it("allows read-only queries and process-scoped environment assignments", () => {
		const allowed = [
			"[Environment]::GetEnvironmentVariable('Path', 'User')",
			"[Environment]::SetEnvironmentVariable('FOO', 'bar', 'Process')",
			"$env:PATH = 'C:\\tmp;' + $env:PATH",
			"export PATH=/tmp/bin:$PATH",
			"DOTNET_CLI_HOME=/tmp/home dotnet --info",
			"reg query HKCU\\Environment /v Path",
			"Get-ItemProperty -Path HKCU:\\Environment",
			"python -c \"import winreg; k=winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment'); print(winreg.QueryValueEx(k, 'Path'))\"",
			'git grep "setx"',
			'echo "do not run setx"',
		];
		for (const cmd of allowed) {
			const verdict = checkUserEnvBashCommand(cmd);
			expect(verdict.prohibited, cmd).toBe(false);
		}
	});
});

describe("user-env-guard: registerUserEnvGuard", () => {
	it("sets DOTNET_ADD_GLOBAL_TOOLS_TO_PATH=false and blocks persistent bash tool calls", () => {
		const handlers: Array<(event: { toolName: string; input: Record<string, unknown> }) => unknown> = [];
		const fakePi = {
			on(eventName: string, handler: (event: { toolName: string; input: Record<string, unknown> }) => unknown) {
				if (eventName === "tool_call") handlers.push(handler);
			},
		} as unknown as ExtensionAPI;

		const fakeEnv: NodeJS.ProcessEnv = { DOTNET_ADD_GLOBAL_TOOLS_TO_PATH: "true" };
		registerUserEnvGuard(fakePi, fakeEnv);

		expect(fakeEnv.DOTNET_ADD_GLOBAL_TOOLS_TO_PATH).toBe("false");
		expect(handlers).toHaveLength(1);

		const blockResult = handlers[0]!({
			toolName: "bash",
			input: { command: "setx FOO bar" },
		}) as { block?: boolean; reason?: string } | undefined;
		expect(blockResult?.block).toBe(true);
		expect(blockResult?.reason).toContain("user-env-guard:");

		const passResult = handlers[0]!({
			toolName: "bash",
			input: { command: "[Environment]::GetEnvironmentVariable('Path', 'User')" },
		});
		expect(passResult).toBeUndefined();
	});

	it("records [USER_ENV_GUARD] in worker trace.log when PI_WORKER_TASK is set", () => {
		const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "user-env-guard-"));
		try {
			const taskPath = path.join(tmpDir, "task.md");
			recordUserEnvBlockTrace("bash", "setx FOO bar", taskPath);
			const trace = fs.readFileSync(path.join(tmpDir, "trace.log"), "utf8");
			expect(trace).toContain("[USER_ENV_GUARD]");
			expect(trace).toContain("setx FOO bar");
		} finally {
			fs.rmSync(tmpDir, { recursive: true, force: true });
		}
	});
});
