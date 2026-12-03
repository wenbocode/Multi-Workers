import type { ExtensionAPI } from "../../../core/extensions/types.ts";
export declare function requestReplan(project: string, args: Record<string, unknown>): Record<string, unknown>;
export declare function replanAdmission(project: string, key: string, task: string, card: string, hash: string, hasFailure: boolean, supersedes?: string): string | undefined;
export declare function registerReplanTool(pi: ExtensionAPI, project: string, claim: () => string): void;
//# sourceMappingURL=replan.d.ts.map