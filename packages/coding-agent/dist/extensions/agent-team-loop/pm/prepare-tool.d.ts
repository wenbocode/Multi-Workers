import type { ExtensionAPI } from "../../../core/extensions/types.ts";
export declare const PREPARE_PROFILE = "bounded-v1";
export declare function restrictedPrepareEnvelope(taskPath: string): string | undefined;
export declare function registerRestrictedPrepareWorker(pi: ExtensionAPI, projectDir: string, taskPath: string, envelope: string): void;
export declare function registerAbsorbDecisionPreparation(pi: ExtensionAPI, projectDir: string): void;
//# sourceMappingURL=prepare-tool.d.ts.map