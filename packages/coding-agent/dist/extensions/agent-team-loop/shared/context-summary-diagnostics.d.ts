export type SummaryFailureCategory = "quota" | "rate_limit" | "auth" | "context" | "network" | "parameter" | "model" | "request_format" | "bad_request" | "unknown";
export interface SummaryFailure {
    category: SummaryFailureCategory;
    httpStatus?: number;
    errorType?: (typeof ERROR_TYPES)[number][0];
}
declare const ERROR_TYPES: readonly [readonly ["insufficient_quota", "quota"], readonly ["quota_exceeded", "quota"], readonly ["rate_limit_exceeded", "rate_limit"], readonly ["invalid_api_key", "auth"], readonly ["authentication_error", "auth"], readonly ["permission_denied", "auth"], readonly ["context_length_exceeded", "context"], readonly ["unsupported_parameter", "parameter"], readonly ["invalid_parameter", "parameter"], readonly ["missing_required_parameter", "parameter"], readonly ["unsupported_value", "parameter"], readonly ["invalid_value", "parameter"], readonly ["model_not_found", "model"], readonly ["invalid_model", "model"], readonly ["unsupported_model", "model"], readonly ["invalid_json", "request_format"], readonly ["invalid_message", "request_format"], readonly ["ECONNRESET", "network"], readonly ["ECONNREFUSED", "network"], readonly ["ETIMEDOUT", "network"], readonly ["ENOTFOUND", "network"]];
/** Fixed fields, bounded scanning, and enum-only output: never serialize upstream objects. */
export declare function projectSummaryFailure(value: unknown): SummaryFailure;
export {};
//# sourceMappingURL=context-summary-diagnostics.d.ts.map