import { normalizeForCompare } from "../worker/read-scope.js";
import { engineBuildArtifactRoots } from "./engine-policy.js";
import { resolveWorkspaceConfig } from "./target-config.js";
import { isEngineProjectOutput, ueExternalWriteRoot } from "./ue-runtime-paths.js";
/** Declarations remain control-relative; separated roots use absolute identities
 * so dispatch and worker cwd cannot give the same entry different meanings. */
export function workspaceWriteFaceOptions(controlRoot, config = resolveWorkspaceConfig(controlRoot)) {
    const options = { base: config.controlRoot, caseInsensitive: process.platform === "win32" };
    if (config.mode === "single")
        return options;
    const roots = config.mode === "dual"
        ? [
            config.controlRoot,
            config.gameRoot,
            config.engineRoot,
            // Declared dual additional roots (mw-dual-additional-write-roots
            // D-001/D-002): separate absolute roots appended after the three
            // fixed ones; an undeclared or empty list contributes nothing.
            ...(config.additionalWriteRoots ?? []),
        ]
        : [config.controlRoot, config.partitionRoot, config.parentRoot, ...Object.values(config.roots ?? {})];
    const readOnly = config.mode === "dual" && config.engineRoot !== null && config.engineWritable !== true
        ? {
            readOnlyRoots: [config.engineRoot],
            readOnlyAllowedRoots: engineBuildArtifactRoots(config.engineRoot),
            readOnlyAllows: isEngineProjectOutput,
        }
        : { readOnlyRoots: [], readOnlyAllowedRoots: [] };
    return {
        ...options,
        ...readOnly,
        roots: [...new Set(roots.filter((root) => root !== null))],
        ...(process.platform === "win32" && config.mode === "dual" && config.engineRoot !== null
            ? { externalRoot: ueExternalWriteRoot }
            : {}),
        // Generated output anchors use the configured Engine root without
        // following junctions in its descendants.
        canonicalize: (absolutePath) => normalizeForCompare(config.controlRoot, absolutePath),
    };
}
//# sourceMappingURL=workspace-write-face.js.map