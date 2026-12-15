import {
	type Api,
	type AssistantMessage,
	type Context,
	contentText,
	type Message,
	type Model,
	type Tool,
} from "@earendil-works/pi-ai";
import type {
	OpenAIResponsesCompactionResult,
	OpenAIResponsesOptions,
} from "@earendil-works/pi-ai/api/openai-responses";

export type CompactionStrategy = "openai_responses_compact" | "in_context_cache" | "standalone";

export type OpenAIResponsesCompactFn = (
	model: Model<"openai-responses">,
	context: Context,
	options?: OpenAIResponsesOptions,
) => Promise<OpenAIResponsesCompactionResult>;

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

const IN_CONTEXT_CACHE_APIS = new Set<string>([
	"anthropic-messages",
	"openai-responses",
	"openai-completions",
	"google-generative-ai",
	"google-vertex",
	"bedrock-converse-stream",
]);

const OPENAI_DIRECT_HOSTS = new Set<string>(["api.openai.com"]);

/**
 * Returns true when `baseUrl` targets the official direct OpenAI API host.
 * Multi-upstream proxy/aggregator gateways can rotate or lose the original upstream
 * that sealed an opaque `/responses/compact` checkpoint, causing 409 deadlocks.
 */
export function isOpenAIDirectBaseUrl(baseUrl: string | undefined): boolean {
	if (!baseUrl) return false;
	try {
		return OPENAI_DIRECT_HOSTS.has(new URL(baseUrl).hostname.toLowerCase());
	} catch {
		return false;
	}
}

export function supportsInContextCacheCompaction(model: Pick<Model<Api>, "api" | "provider">): boolean {
	return IN_CONTEXT_CACHE_APIS.has(model.api);
}

export function supportsOpenAIResponsesCompact(model: Pick<Model<Api>, "api" | "provider" | "baseUrl">): boolean {
	return model.api === "openai-responses" && isOpenAIDirectBaseUrl(model.baseUrl);
}

/**
 * Returns true if the trailing assistant message contains tool calls that have not all
 * been answered by subsequent toolResult messages. Appending a user message directly
 * after an incomplete tool batch would violate provider message ordering rules.
 */
export function hasIncompleteToolBatch(messages: readonly Message[]): boolean {
	const answered = new Set<string>();
	for (let i = messages.length - 1; i >= 0; i--) {
		const msg = messages[i];
		if (msg.role === "toolResult") {
			answered.add(msg.toolCallId);
			continue;
		}
		if (msg.role === "assistant") {
			const toolCalls = msg.content.filter((block) => block.type === "toolCall");
			if (toolCalls.length === 0) return false;
			return toolCalls.some((call) => !answered.has(call.id));
		}
		return false;
	}
	return false;
}

export interface PlanCompactionStrategiesOptions {
	enableOpenAIResponsesCompact?: boolean;
}

/**
 * Determine ordered compaction strategies for a request.
 * Priority: B2 (OpenAI /responses/compact) -> A (in-context cache reuse) -> standalone fallback.
 */
export function planCompactionStrategies(
	model: Pick<Model<Api>, "api" | "provider" | "baseUrl">,
	prefix?: CompactionContextPrefix,
	options: PlanCompactionStrategiesOptions = {},
): CompactionStrategy[] {
	const strategies: CompactionStrategy[] = [];
	const hasValidPrefix =
		prefix !== undefined &&
		prefix.messages.length > 0 &&
		!prefix.heterogeneousCompactModel &&
		!hasIncompleteToolBatch(prefix.messages);

	if (
		hasValidPrefix &&
		options.enableOpenAIResponsesCompact &&
		!prefix.disableOpenAIResponsesCompact &&
		supportsOpenAIResponsesCompact(model)
	) {
		strategies.push("openai_responses_compact");
	}
	if (hasValidPrefix && prefix.reason !== "overflow" && supportsInContextCacheCompaction(model)) {
		strategies.push("in_context_cache");
	}
	strategies.push("standalone");
	return strategies;
}

const IN_CONTEXT_COMPACTION_PROMPT = `CONTEXT COMPACTION REQUEST: Do NOT continue the conversation, do NOT answer earlier user questions, and do NOT call any tools.

Summarize our conversation above into a structured context checkpoint so work can continue cleanly from this point.

Use this EXACT format:

## Goal
[What is the user trying to accomplish? Can be multiple items if the session covers different tasks.]

## Constraints & Preferences
- [Any constraints, preferences, or requirements mentioned by user]
- [Or "(none)" if none were mentioned]

## Progress
### Done
- [x] [Completed tasks/changes]

### In Progress
- [ ] [Current work]

### Blocked
- [Issues preventing progress, if any]

## Key Decisions
- **[Decision]**: [Brief rationale]

## Next Steps
1. [Ordered list of what should happen next]

## Critical Context
- [Any data, examples, or references needed to continue]
- [Or "(none)" if not applicable]

Keep each section concise. Preserve exact file paths, function names, and error messages. Output ONLY the structured summary.`;

export function buildInContextCompactionContext(prefix: CompactionContextPrefix, customInstructions?: string): Context {
	const promptText = customInstructions
		? `${IN_CONTEXT_COMPACTION_PROMPT}\n\nAdditional focus: ${customInstructions}`
		: IN_CONTEXT_COMPACTION_PROMPT;
	return {
		systemPrompt: prefix.systemPrompt,
		tools: prefix.tools,
		messages: [
			...prefix.messages,
			{
				role: "user",
				content: [{ type: "text", text: promptText }],
				timestamp: Date.now(),
			},
		],
	};
}

export function isValidInContextSummaryResponse(
	response: AssistantMessage,
): { ok: true; text: string } | { ok: false; reason: string } {
	if (response.stopReason !== "stop") {
		return { ok: false, reason: `stopReason=${response.stopReason}` };
	}
	if (response.content.some((block) => block.type === "toolCall")) {
		return { ok: false, reason: "unexpected toolCall block" };
	}
	const text = contentText(response.content);
	if (!text.trim()) {
		return { ok: false, reason: "empty summary text" };
	}
	return { ok: true, text };
}
