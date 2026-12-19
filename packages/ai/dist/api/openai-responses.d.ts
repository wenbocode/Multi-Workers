import type { ResponseCreateParamsStreaming } from "openai/resources/responses/responses.js";
import type { Context, Model, OpenAIResponsesCompactionState, SimpleStreamOptions, StreamFunction, StreamOptions, Usage } from "../types.ts";
export interface OpenAIResponsesOptions extends StreamOptions {
    reasoningEffort?: "minimal" | "low" | "medium" | "high" | "xhigh" | "max";
    reasoningSummary?: "auto" | "detailed" | "concise" | null;
    serviceTier?: ResponseCreateParamsStreaming["service_tier"];
    toolChoice?: ResponseCreateParamsStreaming["tool_choice"];
}
/**
 * Generate function for OpenAI Responses API
 */
export declare const stream: StreamFunction<"openai-responses", OpenAIResponsesOptions>;
export declare const streamSimple: StreamFunction<"openai-responses", SimpleStreamOptions>;
export interface OpenAIResponsesCompactionResult extends OpenAIResponsesCompactionState {
    usage: Usage;
}
/**
 * Call OpenAI Responses native `/responses/compact` endpoint to obtain a server-compacted
 * encrypted checkpoint item for same-endpoint replay.
 */
export declare function compactOpenAIResponses(model: Model<"openai-responses">, context: Context, options?: OpenAIResponsesOptions): Promise<OpenAIResponsesCompactionResult>;
//# sourceMappingURL=openai-responses.d.ts.map