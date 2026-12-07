import * as fs from "node:fs";
import * as path from "node:path";
import type { ExtensionAPI } from "../../../core/extensions/types.ts";

/**
 * Persistent host user/machine environment guard (hard block).
 *
 * Why (incident 2026-12-07): repeated ephemeral `DOTNET_CLI_HOME` runs in a
 * managed project appended 46 temporary `\.dotnet\tools` paths into
 * `HKCU\Environment\Path` (6,252 chars). After reboot, Windows dropped the
 * oversized User Path entirely, breaking `pi` and `mw` in every new terminal.
 *
 * Defense:
 * 1. Process-level: `registerUserEnvGuard` sets
 *    `DOTNET_ADD_GLOBAL_TOOLS_TO_PATH=false` in the session process env so any
 *    child `dotnet` invocation (including scripts with custom DOTNET_CLI_HOME)
 *    never mutates `HKCU\Environment\Path`.
 * 2. Tool-layer: blocks `bash` commands that persistently mutate Windows
 *    User/Machine environment variables (`setx`,
 *    `[Environment]::SetEnvironmentVariable(..., 'User'|'Machine')`, or
 *    registry writes to `HKCU\Environment` / `HKLM\...\Session Manager\Environment`).
 *    Process-local env assignments (`$env:PATH = ...`, `export PATH=...`,
 *    `SetEnvironmentVariable(..., 'Process')`) and read-only queries
 *    (`GetEnvironmentVariable`, `reg query`, `Get-ItemProperty`) stay allowed.
 */

const GUARD_EXPLANATION =
	"Agent sessions must not persistently mutate Windows User/Machine environment variables or registry " +
	"Environment keys (mutating HKCU\\Environment\\Path can exceed the Windows Path limit and break global " +
	"CLI tools such as pi/mw after reboot). Use process-scoped environment variables instead " +
	"($env:VAR = ..., export VAR=..., or SetEnvironmentVariable(..., 'Process')). Read-only queries are allowed.";

/** Matches `setx` invoked at command position (start of string or after shell separator). */
const SETX_CMD_RE = /(?:^|[;&|(\n]\s*)(?:call\s+|&\s*)?["']?(?:[a-z]:[\\/][^"'\s]*[\\/])?setx(?:\.exe)?["']?(?=\s|$)/i;

/** Matches .NET SetEnvironmentVariable targeting User or Machine scope (or enum int 1 / 2). */
const DOTNET_SET_PERSISTENT_ENV_RE =
	/\bSetEnvironmentVariable\s*\([^)\n]*,\s*(?:["'](?:User|Machine)["']|\[?(?:System\.)?EnvironmentVariableTarget\]?::(?:User|Machine)\b|[12])\s*\)/i;

/** Matches references to Windows persistent Environment registry keys (shell, PowerShell, or Python winreg). */
const ENV_REG_KEY_RE =
	/(?:(?:HKCU|HKEY_CURRENT_USER):?[\\/]+Environment|(?:HKLM|HKEY_LOCAL_MACHINE):?[\\/]+SYSTEM[\\/]+CurrentControlSet[\\/]+Control[\\/]+Session Manager[\\/]+Environment|HKEY_CURRENT_USER\s*,\s*["']Environment["']|HKEY_LOCAL_MACHINE\s*,\s*["']SYSTEM[\\/]+CurrentControlSet[\\/]+Control[\\/]+Session Manager[\\/]+Environment["'])(?![\w-])/i;

/** Matches registry write verbs (reg.exe, PowerShell registry cmdlets, Python winreg, regedit /s). */
const REG_WRITE_CONSTRUCTS: ReadonlyArray<{ readonly label: string; readonly re: RegExp }> = [
	{ label: "reg write", re: /\breg(?:\.exe)?\s+(?:add|delete|import|restore)\b/i },
	{
		label: "powershell registry write",
		re: /\b(?:set|new|remove|clear)-itemproperty\b|\b(?:new|remove)-item\b/i,
	},
	{
		label: "winreg write",
		re: /\bwinreg\.(?:SetValue(?:Ex)?|DeleteValue|DeleteKey(?:Ex)?|CreateKey(?:Ex)?)\b/i,
	},
	{ label: "regedit import", re: /\bregedit(?:\.exe)?\s+[/-]s\b/i },
];

export interface UserEnvGuardVerdict {
	prohibited: boolean;
	reason?: string;
}

/** Check whether a bash command attempts to persistently modify Windows
 * User/Machine environment variables. Pure and platform-independent so unit
 * tests run identically on Windows and POSIX. */
export function checkUserEnvBashCommand(command: string): UserEnvGuardVerdict {
	if (typeof command !== "string" || command === "") return { prohibited: false };

	const reasons: string[] = [];
	if (SETX_CMD_RE.test(command)) {
		reasons.push("setx");
	}
	if (DOTNET_SET_PERSISTENT_ENV_RE.test(command)) {
		reasons.push("Environment.SetEnvironmentVariable(User/Machine)");
	}
	if (ENV_REG_KEY_RE.test(command)) {
		for (const item of REG_WRITE_CONSTRUCTS) {
			if (item.re.test(command)) {
				reasons.push(`${item.label} targeting Environment registry key`);
			}
		}
	}

	if (reasons.length === 0) return { prohibited: false };
	return {
		prohibited: true,
		reason: `user-env-guard: blocked persistent environment mutation (${reasons.join(", ")}). ${GUARD_EXPLANATION}`,
	};
}

/** Worker-mode visibility: append one [USER_ENV_GUARD] line to trace.log.
 * Best-effort: never breaks the block itself. */
export function recordUserEnvBlockTrace(
	toolName: string,
	detail: string,
	taskPathEnv: string | undefined = process.env.PI_WORKER_TASK,
): void {
	if (!taskPathEnv) return;
	try {
		const dir = path.dirname(path.resolve(taskPathEnv));
		fs.mkdirSync(dir, { recursive: true });
		const first = detail.split("\n")[0] ?? "";
		fs.appendFileSync(
			path.join(dir, "trace.log"),
			`[USER_ENV_GUARD] ${new Date().toISOString()} blocked tool=${toolName} command=${first}\n`,
			"utf8",
		);
	} catch {
		// best-effort diagnostic — the block itself already happened
	}
}

/** Register the persistent user-env hard guard and disable dotnet first-run
 * PATH mutation for child processes spawned by this session. Runs in every
 * mode (PM, worker, interactive). */
export function registerUserEnvGuard(pi: ExtensionAPI, env: NodeJS.ProcessEnv = process.env): void {
	env.DOTNET_ADD_GLOBAL_TOOLS_TO_PATH = "false";
	pi.on("tool_call", (event) => {
		if (event.toolName !== "bash") return undefined;
		const command = event.input.command;
		if (typeof command !== "string" || command === "") return undefined;
		const verdict = checkUserEnvBashCommand(command);
		if (verdict.prohibited) {
			recordUserEnvBlockTrace(event.toolName, command);
			return { block: true, reason: verdict.reason };
		}
		return undefined;
	});
}
