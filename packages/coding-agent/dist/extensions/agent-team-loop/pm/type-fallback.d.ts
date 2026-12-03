import { type DecisionPreparation } from "../shared/decide-policy.ts";
/** Classification failure transfers judgment to the owning PM, never to a worker.
 * This does not authorize any other decision point or replace dispatch guards. */
export declare function canPmSelectType(input: {
    projectDir: string;
    dp: string;
    key: string | undefined;
    role: string | undefined;
    reason: string;
    material: unknown;
    preparation: DecisionPreparation | undefined;
    context?: Record<string, unknown>;
}): boolean;
export declare const PM_TYPE_FALLBACK_DIRECTIVE: string;
//# sourceMappingURL=type-fallback.d.ts.map