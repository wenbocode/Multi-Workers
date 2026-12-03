export declare const FIXED_PARENT_FIELD: RegExp;
export declare function allocationFile(taskDir: string): string;
export declare function deadlineAllocationFile(taskDir: string, pin: string): string;
/** Read the PM allocation once. Missing evidence for a declared child leaves zero allowance. */
export declare function openFixedAllocation(taskDir: string, envelope: string): {
    steps: number;
    deadline: number;
    alreadyStarted?: true;
} | undefined;
//# sourceMappingURL=fixed-child-budget.d.ts.map