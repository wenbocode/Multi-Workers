import type { ExtensionAPI } from "../../../core/extensions/types.ts";
export interface UserEnvGuardVerdict {
    prohibited: boolean;
    reason?: string;
}
/** Check whether a bash command attempts to persistently modify Windows
 * User/Machine environment variables. Pure and platform-independent so unit
 * tests run identically on Windows and POSIX. */
export declare function checkUserEnvBashCommand(command: string): UserEnvGuardVerdict;
/** Worker-mode visibility: append one [USER_ENV_GUARD] line to trace.log.
 * Best-effort: never breaks the block itself. */
export declare function recordUserEnvBlockTrace(toolName: string, detail: string, taskPathEnv?: string | undefined): void;
/** Register the persistent user-env hard guard and disable dotnet first-run
 * PATH mutation for child processes spawned by this session. Runs in every
 * mode (PM, worker, interactive). */
export declare function registerUserEnvGuard(pi: ExtensionAPI, env?: NodeJS.ProcessEnv): void;
//# sourceMappingURL=user-env-guard.d.ts.map