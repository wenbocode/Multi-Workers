import type { ExtensionAPI } from "../../../core/extensions/types.ts";
import { type WorkspaceConfig } from "./target-config.ts";
/** Is the already-normalized target inside a generated output directory? */
export declare function isEngineBuildArtifactTarget(engineRoot: string, resolvedTarget: string): boolean;
export declare function engineWriteBlockReason(config: WorkspaceConfig, cwd: string, target: string): string | undefined;
/** Covers explicit copy commands; arbitrary programs still require OS isolation. */
export declare function engineCopyBlockReason(config: WorkspaceConfig, cwd: string, command: string): string | undefined;
/** Applies to PM and workers; current policy is re-read before every write. */
export declare function registerWorkspaceEngineGuard(pi: ExtensionAPI, controlRoot: string): void;
//# sourceMappingURL=workspace-engine-guard.d.ts.map