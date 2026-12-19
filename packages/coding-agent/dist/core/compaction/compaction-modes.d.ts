import { type Api, type AssistantMessage, type Context, type Message, type Model, type Tool } from "@earendil-works/pi-ai";
import type { OpenAIResponsesCompactionResult, OpenAIResponsesOptions } from "@earendil-works/pi-ai/api/openai-responses";
export type CompactionStrategy = "openai_responses_compact" | "in_context_cache" | "standalone";
export type OpenAIResponsesCompactFn = (model: Model<"openai-responses">, context: Context, options?: OpenAIResponsesOptions) => Promise<OpenAIResponsesCompactionResult>;
export interface CompactionContextPrefix {
    systemPrompt?: string;
    tools?: Tool[];
    /** Exact LLM messages from the active session prefix (for cache reuse). */
    messages: Message[];
    sessionId?: string;
    reason?: "manual" | "threshold" | "overflow";
    /** True when compaction routes to a different provider/model than the active task model. */
    heterogeneousCompactModel?: boolean;
    /** Request timeout in ms forwarded to native compaction endpoints (e.g. OpenAI /responses/compact). */
    timeoutMs?: number;
    /** Force-skip OpenAI `/responses/compact` (e.g. during 409 compaction_context_unavailable recovery). */
    disableOpenAIResponsesCompact?: boolean;
    /** Optional override for OpenAI `/responses/compact` execution (primarily for testing). */
    compactOpenAIResponsesFn?: OpenAIResponsesCompactFn;
}
/**
 * Returns true when `baseUrl` targets the official direct OpenAI API host.
 * Multi-upstream proxy/aggregator gateways can rotate or lose the original upstream
 * that sealed an opaque `/responses/compact` checkpoint, causing 409 deadlocks.
 */
export declare function isOpenAIDirectBaseUrl(baseUrl: string | undefined): boolean;
export declare function supportsInContextCacheCompaction(model: Pick<Model<Api>, "api" | "provider">): boolean;
export declare function supportsOpenAIResponsesCompact(model: Pick<Model<Api>, "api" | "provider" | "baseUrl">): boolean;
/**
 * Returns true if the trailing assistant message contains tool calls that have not all
 * been answered by subsequent toolResult messages. Appending a user message directly
 * after an incomplete tool batch would violate provider message ordering rules.
 */
export declare function hasIncompleteToolBatch(messages: readonly Message[]): boolean;
export interface PlanCompactionStrategiesOptions {
    enableOpenAIResponsesCompact?: boolean;
}
/**
 * Determine ordered compaction strategies for a request.
 * Priority: B2 (OpenAI /responses/compact) -> A (in-context cache reuse) -> standalone fallback.
 */
export declare function planCompactionStrategies(model: Pick<Model<Api>, "api" | "provider" | "baseUrl">, prefix?: CompactionContextPrefix, options?: PlanCompactionStrategiesOptions): CompactionStrategy[];
export declare function buildInContextCompactionContext(prefix: CompactionContextPrefix, customInstructions?: string): Context;
export declare function isValidInContextSummaryResponse(response: AssistantMessage): {
    ok: true;
    text: string;
} | {
    ok: false;
    reason: string;
};
//# sourceMappingURL=compaction-modes.d.ts.map