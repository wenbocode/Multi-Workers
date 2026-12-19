import * as path from "node:path";
import { isSameOrUnder, normalizeForCompare } from "../worker/read-scope.js";
import { extractBashWriteCandidates, tokenizeShellCommand } from "../worker/worker-mode.js";
import { dualEnginePolicyLines, engineBuildArtifactRoots } from "./engine-policy.js";
import { resolveWorkspaceConfig } from "./target-config.js";
import { isEngineProjectOutput, isUnattendedBugReportOptOut } from "./ue-runtime-paths.js";
/** Engine-root containment WITHOUT the build-artifact exception. The artifact
 * anchors are literal concatenations of the canonical Engine root (never
 * realpath-migrated), so a junctioned artifact directory cannot move the
 * exception to another tree (design D-003). */
function engineRootIdentity(config) {
    return config.engineRoot === null ? null : normalizeForCompare(config.controlRoot, config.engineRoot);
}
function isUnderEngineRoot(config, cwd, target) {
    const root = engineRootIdentity(config);
    return root !== null && isSameOrUnder(root, normalizeForCompare(cwd, target));
}
/** Is the already-normalized target inside a generated output directory? */
export function isEngineBuildArtifactTarget(engineRoot, resolvedTarget) {
    return engineBuildArtifactRoots(engineRoot).some((root) => isSameOrUnder(root, resolvedTarget));
}
export function engineWriteBlockReason(config, cwd, target) {
    if (config.mode !== "dual" || config.engineRoot === null || config.engineWritable === true)
        return undefined;
    const resolved = normalizeForCompare(cwd, target);
    const root = engineRootIdentity(config);
    if (root === null || !isSameOrUnder(root, resolved))
        return undefined;
    // The worker still requires a matching task declaration for these outputs.
    if (isEngineBuildArtifactTarget(config.engineRoot, resolved))
        return undefined;
    if (isEngineProjectOutput(root, resolved))
        return undefined;
    return `engine-read-only: ${target}; Engine writes require engine_writable: true in target.yml. Keep extensions in Game and reference original Engine code; never copy it to another tree.`;
}
/** Covers explicit copy commands; arbitrary programs still require OS isolation. */
export function engineCopyBlockReason(config, cwd, command) {
    if (config.mode !== "dual" || config.engineRoot === null || config.engineWritable === true)
        return undefined;
    const tokens = tokenizeShellCommand(command);
    const copyCommands = new Set(["cp", "copy", "xcopy", "robocopy", "rsync", "copy-item"]);
    let copying = false;
    let commandPosition = true;
    for (const token of tokens) {
        if (token.operator) {
            copying = false;
            commandPosition = [";", "|", "||", "&&", "&", "{", "("].includes(token.text);
            continue;
        }
        if (commandPosition) {
            copying = copyCommands.has(path
                .basename(token.text.replaceAll("\\", "/"))
                .toLowerCase()
                .replace(/\.exe$/, ""));
            commandPosition = false;
            continue;
        }
        const extension = path.extname(token.text).toLowerCase();
        const source = token.verbatim ? token.text : /[$`~]/.test(token.text) ? undefined : token.text.split(/[*?[{]/)[0];
        if (copying &&
            source &&
            (extension === "" ||
                [".h", ".hpp", ".hh", ".cpp", ".c", ".cc", ".cxx", ".inl", ".ipp", ".cs", ".ixx", ".ush", ".usf"].includes(extension)) &&
            // Copying generated artifacts does not need an exemption, so this rule
            // stays strict (whole Engine root): the artifact exception can never be
            // used to move generated code either.
            isUnderEngineRoot(config, cwd, source)) {
            return "engine-copy-forbidden: reference original Engine code from a Game wrapper; do not copy Engine source to modify it.";
        }
    }
    return undefined;
}
/** Applies to PM and workers; current policy is re-read before every write. */
export function registerWorkspaceEngineGuard(pi, controlRoot) {
    pi.on("before_agent_start", (event) => {
        const lines = dualEnginePolicyLines(resolveWorkspaceConfig(controlRoot));
        return lines.length === 0
            ? undefined
            : { systemPrompt: `${event.systemPrompt}\n\n[mw dual policy]\n${lines.join("\n")}` };
    });
    pi.on("tool_call", (event, ctx) => {
        const input = event.input;
        const detached = event.toolName === "mw_run_detached";
        if (!["write", "edit", "bash"].includes(event.toolName) && !detached)
            return undefined;
        let config;
        try {
            config = resolveWorkspaceConfig(controlRoot);
        }
        catch (error) {
            return { block: true, reason: `target-config-unusable: ${String(error)}` };
        }
        if (config.mode !== "dual")
            return undefined;
        const cwd = detached
            ? typeof input.cwd === "string"
                ? path.resolve(ctx.cwd, input.cwd)
                : config.controlRoot
            : ctx.cwd;
        const targets = [];
        let command;
        if (detached) {
            targets.push(typeof input.run_dir === "string" ? path.resolve(ctx.cwd, input.run_dir) : path.join(cwd, ".mw", "runs"));
            if (Array.isArray(input.cmd)) {
                const argv = input.cmd;
                if (argv.every((item) => typeof item === "string")) {
                    command = argv.map((item) => `'${item.replaceAll("'", "'\\''")}'`).join(" ");
                }
            }
        }
        else if (event.toolName === "bash") {
            if (typeof input.command === "string")
                command = input.command;
        }
        else if (typeof input.path === "string")
            targets.push(input.path);
        if (command !== undefined) {
            const copyReason = engineCopyBlockReason(config, cwd, command);
            if (copyReason)
                return { block: true, reason: copyReason };
            for (const candidate of extractBashWriteCandidates(command)) {
                if (candidate.verbatim)
                    targets.push(candidate.target);
            }
        }
        for (const target of targets) {
            if (process.platform === "win32" && isUnattendedBugReportOptOut(normalizeForCompare(cwd, target))) {
                return { block: true, reason: "UE's unattended bug report opt-out marker is managed by the Editor." };
            }
            const reason = engineWriteBlockReason(config, cwd, target);
            if (reason)
                return { block: true, reason };
        }
        return undefined;
    });
}
//# sourceMappingURL=workspace-engine-guard.js.map