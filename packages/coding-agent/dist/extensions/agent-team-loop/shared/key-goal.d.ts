export declare const KEY_GOAL_REANCHOR_HEADING = "[mw \u4E3B\u7EBF\u56DE\u951A]";
export declare const SPEC_GOAL_CONFIG_FILE = "spec-goal.json";
/** Add a confirmed goal while retaining the existing spec's bytes and line endings. */
export declare function insertKeySpecGoal(spec: string, goal: string): string | undefined;
export declare function isKeySpecGoalEnabled(docRoot: string, key: string | undefined): boolean;
export declare function writeKeySpecGoalEnabled(docRoot: string, key: string, enabled: boolean): void;
export declare function readKeyGoal(docRoot: string, key: string | undefined): string;
export declare function appendKeyGoal(systemPrompt: string, docRoot: string, key: string | undefined): string;
export declare function formatKeyGoalReanchor(docRoot: string, key: string | undefined): string;
//# sourceMappingURL=key-goal.d.ts.map