import type { WorkspaceConfig } from "./target-config.ts";
/** Generated outputs relative to a canonical Engine repository root.
 * The anchors are literal concatenations — the helper never realpaths them, so
 * a junctioned artifact directory cannot migrate the exception to another
 * tree (design D-003). Mirrored by `mw_common.engine_build_artifact_roots`. */
export declare function engineBuildArtifactRoots(engineRoot: string): string[];
/** Mirrored by mw_common.dual_engine_policy_lines; parity is regression tested. */
export declare function dualEnginePolicyLines(config: WorkspaceConfig): string[];
//# sourceMappingURL=engine-policy.d.ts.map