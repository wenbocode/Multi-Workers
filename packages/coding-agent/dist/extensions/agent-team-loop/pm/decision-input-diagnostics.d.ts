declare const messages: {
    readonly "invalid-evidence-reference": "Use an existing field, a literal path and an optional ordered line range.";
    readonly "evidence-file-unresolved": "Check the file path relative to the control workspace.";
    readonly "evidence-range-out-of-bounds": "Choose lines within the file.";
    readonly "evidence-preparation-failed": "Verify the cited evidence and its read scope.";
    readonly "evidence-read-denied": "Select evidence within the configured read scope.";
    readonly "evidence-file-unreadable": "Select a readable UTF-8 evidence file.";
    readonly "evidence-budget-exceeded": "Use a narrower line range or a smaller evidence file.";
    readonly "evidence-protocol-unsupported": "Reload using a release with a compatible MW Python CLI.";
    readonly "missing-candidates": "Add prepared criteria for every missing candidate.";
    readonly "criterion-reference-unresolved": "Check the current criterion and its definition in the bound contract.";
    readonly "criterion-reference-other-object": "Use the current key's own contract and evidence for this review.";
    readonly "undefined-term": "Define the term in preparation.model_context.terminology or omit irrelevant prose.";
};
type IssueCode = keyof typeof messages;
interface InputIssue {
    field: string;
    code: IssueCode;
    path?: string;
    requested_lines?: {
        start: number;
        end: number;
    };
    file_line_count?: number;
    source_field?: string;
    source_line?: number;
    choices?: string[];
}
export interface DecisionInputDiagnostics {
    stage: "evidence-preparation";
    transport: "not-sent";
    issues: InputIssue[];
    truncated: boolean;
    allowed_fields?: string[];
    allowed_fields_truncated?: boolean;
}
export declare function readInputDiagnostics(value: unknown): DecisionInputDiagnostics | undefined;
export declare function formatInputDiagnostics(value: DecisionInputDiagnostics): string;
export {};
//# sourceMappingURL=decision-input-diagnostics.d.ts.map