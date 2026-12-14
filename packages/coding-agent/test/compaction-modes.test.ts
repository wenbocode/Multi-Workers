import type { StreamFn } from "@earendil-works/pi-agent-core";
import {
	type AssistantMessage,
	type Context,
	createAssistantMessageEventStream,
	type Message,
	type Model,
	type SimpleStreamOptions,
	type Tool,
	Type,
} from "@earendil-works/pi-ai";
import { describe, expect, it } from "vitest";
import { streamSimple as streamAnthropicSimple } from "../../ai/src/api/anthropic-messages.ts";
import {
	compactOpenAIResponses,
	streamSimple as streamOpenAIResponsesSimple,
} from "../../ai/src/api/openai-responses.ts";
import { convertResponsesMessages } from "../../ai/src/api/openai-responses-shared.ts";
import {
	type CompactionDetails,
	compact,
	DEFAULT_COMPACTION_SETTINGS,
	prepareCompaction,
} from "../src/core/compaction/compaction.ts";
import {
	type CompactionContextPrefix,
	hasIncompleteToolBatch,
	planCompactionStrategies,
} from "../src/core/compaction/compaction-modes.ts";
import { convertToLlm } from "../src/core/messages.ts";
import { type CompactionEntry, type SessionEntry, sessionEntryToContextMessages } from "../src/core/session-manager.ts";

const cacheModel: Model<"anthropic-messages"> = {
	id: "claude-sonnet-4-5",
	name: "Claude Sonnet",
	provider: "anthropic",
	api: "anthropic-messages",
	baseUrl: "https://api.anthropic.com",
	reasoning: true,
	input: ["text"],
	contextWindow: 200_000,
	maxTokens: 16_384,
	cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
};

const openAIResponsesModel: Model<"openai-responses"> = {
	id: "gpt-5.4",
	name: "GPT 5.4",
	provider: "openai",
	api: "openai-responses",
	baseUrl: "https://api.openai.com/v1",
	reasoning: true,
	input: ["text"],
	contextWindow: 400_000,
	maxTokens: 32_768,
	cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
};

const codexLocalModel: Model<"openai-codex-responses"> = {
	id: "gpt-6.3-astra",
	name: "Codex Local",
	provider: "openai-codex-local",
	api: "openai-codex-responses",
	baseUrl: "http://127.0.0.1:1",
	reasoning: true,
	input: ["text"],
	contextWindow: 256_000,
	maxTokens: 32_768,
	cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
};

const sampleTool: Tool = {
	name: "read",
	description: "Read a file",
	parameters: Type.Object({ path: Type.String() }),
};

function makeAssistantMessage(text: string, overrides: Partial<AssistantMessage> = {}): AssistantMessage {
	return {
		role: "assistant",
		api: cacheModel.api,
		provider: cacheModel.provider,
		model: cacheModel.id,
		content: text ? [{ type: "text", text }] : [],
		stopReason: "stop",
		timestamp: Date.now(),
		usage: {
			input: 100,
			output: 40,
			cacheRead: 8000,
			cacheWrite: 0,
			totalTokens: 8140,
			cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 },
		},
		...overrides,
	};
}

function makeStream(response: AssistantMessage) {
	const stream = createAssistantMessageEventStream();
	if (response.stopReason === "error" || response.stopReason === "aborted") {
		stream.push({ type: "error", reason: response.stopReason, error: response });
	} else {
		stream.push({
			type: "done",
			reason: response.stopReason === "toolUse" ? "toolUse" : response.stopReason === "length" ? "length" : "stop",
			message: response,
		});
	}
	stream.end(response);
	return stream;
}

function makePreparation() {
	const entries: SessionEntry[] = [
		{
			type: "message",
			id: "m1",
			parentId: null,
			timestamp: "2026-12-14T00:00:01.000Z",
			message: { role: "user", content: "Inspect compaction pipeline", timestamp: 1 },
		},
		{
			type: "message",
			id: "m2",
			parentId: "m1",
			timestamp: "2026-12-14T00:00:02.000Z",
			message: makeAssistantMessage("A".repeat(4000)),
		},
		{
			type: "message",
			id: "m3",
			parentId: "m2",
			timestamp: "2026-12-14T00:00:03.000Z",
			message: { role: "user", content: "Continue work", timestamp: 3 },
		},
	];
	const prep = prepareCompaction(entries, { ...DEFAULT_COMPACTION_SETTINGS, keepRecentTokens: 10 });
	if (!prep) throw new Error("expected compaction preparation");
	return prep;
}

describe("compaction strategy router", () => {
	const validPrefix: CompactionContextPrefix = {
		systemPrompt: "Main coding system prompt",
		tools: [sampleTool],
		messages: [{ role: "user", content: "Inspect compaction", timestamp: 1 }, makeAssistantMessage("Checked files.")],
		sessionId: "session-main-123",
		reason: "manual",
	};

	it("orders B2 -> A -> standalone when B2 is enabled for openai-responses", () => {
		expect(
			planCompactionStrategies(openAIResponsesModel, validPrefix, { enableOpenAIResponsesCompact: true }),
		).toEqual(["openai_responses_compact", "in_context_cache", "standalone"]);
	});

	it("orders A -> standalone for cache-capable models when B2 is not enabled", () => {
		expect(planCompactionStrategies(cacheModel, validPrefix)).toEqual(["in_context_cache", "standalone"]);
		expect(planCompactionStrategies(openAIResponsesModel, validPrefix)).toEqual(["in_context_cache", "standalone"]);
	});

	it("skips A on overflow, heterogeneous compact-model, unsupported API, or incomplete tool batch", () => {
		expect(planCompactionStrategies(cacheModel, { ...validPrefix, reason: "overflow" })).toEqual(["standalone"]);
		expect(planCompactionStrategies(cacheModel, { ...validPrefix, heterogeneousCompactModel: true })).toEqual([
			"standalone",
		]);
		expect(planCompactionStrategies(codexLocalModel, validPrefix)).toEqual(["standalone"]);

		const incompleteMessages: Message[] = [
			{ role: "user", content: "Run tool", timestamp: 1 },
			makeAssistantMessage("", {
				stopReason: "toolUse",
				content: [{ type: "toolCall", id: "call-1", name: "read", arguments: { path: "a.ts" } }],
			}),
		];
		expect(hasIncompleteToolBatch(incompleteMessages)).toBe(true);
		expect(planCompactionStrategies(cacheModel, { ...validPrefix, messages: incompleteMessages })).toEqual([
			"standalone",
		]);
	});
});

describe("Mode A in-context cache compaction and automatic fallback", () => {
	const prefix: CompactionContextPrefix = {
		systemPrompt: "Main coding system prompt",
		tools: [sampleTool],
		messages: [{ role: "user", content: "Inspect compaction", timestamp: 1 }, makeAssistantMessage("Checked files.")],
		sessionId: "session-main-123",
		reason: "manual",
	};

	it("preserves systemPrompt, tools, messages prefix, sessionId, and sets toolChoice=none without cacheRetention=none", async () => {
		const calls: Array<{ context: Context; options?: SimpleStreamOptions }> = [];
		const streamFn: StreamFn = (_model, context, options) => {
			calls.push({ context, options });
			return makeStream(makeAssistantMessage("## Goal\nCompacted via cache"));
		};

		const result = await compact(
			makePreparation(),
			cacheModel,
			"test-key",
			undefined,
			"Focus on errors",
			undefined,
			"off",
			streamFn,
			undefined,
			undefined,
			undefined,
			prefix,
		);

		expect(calls).toHaveLength(1);
		expect(calls[0].context.systemPrompt).toBe("Main coding system prompt");
		expect(calls[0].context.tools).toEqual([sampleTool]);
		expect(calls[0].context.messages.slice(0, 2)).toEqual(prefix.messages);
		expect(calls[0].context.messages).toHaveLength(3);
		expect(calls[0].options?.sessionId).toBe("session-main-123");
		expect(calls[0].options?.cacheRetention).toBeUndefined();
		expect(Reflect.get(calls[0].options ?? {}, "toolChoice")).toBe("none");
		expect(result.summary).toContain("Compacted via cache");
		expect((result.details as CompactionDetails).strategy).toBe("in_context_cache");
	});

	it.each([
		[
			"provider error",
			makeAssistantMessage("", { stopReason: "error", errorMessage: "400 tool_choice none unsupported" }),
		],
		[
			"unexpected toolCall",
			makeAssistantMessage("", {
				stopReason: "toolUse",
				content: [{ type: "toolCall", id: "call-1", name: "read", arguments: { path: "x.ts" } }],
			}),
		],
		["empty text", makeAssistantMessage("   \n  ")],
	])("falls back automatically to standalone when Mode A returns %s", async (_label, modeAResponse) => {
		const calls: Array<{ context: Context; options?: SimpleStreamOptions }> = [];
		const streamFn: StreamFn = (_model, context, options) => {
			calls.push({ context, options });
			if (calls.length === 1) return makeStream(modeAResponse);
			return makeStream(makeAssistantMessage("## Goal\nStandalone fallback summary"));
		};

		const result = await compact(
			makePreparation(),
			cacheModel,
			"test-key",
			undefined,
			undefined,
			undefined,
			"off",
			streamFn,
			undefined,
			undefined,
			undefined,
			prefix,
		);

		expect(calls).toHaveLength(2);
		expect(calls[0].context.systemPrompt).toBe("Main coding system prompt");
		expect(calls[1].context.tools).toBeUndefined();
		expect(calls[1].options?.cacheRetention).toBe("none");
		expect(calls[1].options?.sessionId).not.toBe("session-main-123");
		expect(result.summary).toContain("Standalone fallback summary");
		expect((result.details as CompactionDetails).strategy).toBe("standalone");
	});

	it("does not fall back when cancelled by user abort signal", async () => {
		const controller = new AbortController();
		let calls = 0;
		const streamFn: StreamFn = () => {
			calls++;
			controller.abort();
			return makeStream(makeAssistantMessage("", { stopReason: "aborted" }));
		};

		await expect(
			compact(
				makePreparation(),
				cacheModel,
				"test-key",
				undefined,
				undefined,
				controller.signal,
				"off",
				streamFn,
				undefined,
				undefined,
				undefined,
				prefix,
			),
		).rejects.toThrow(/cancel|abort/i);
		expect(calls).toBe(1);
	});
});

describe("Mode B2 OpenAI /responses/compact and fallback chain", () => {
	const prefix: CompactionContextPrefix = {
		systemPrompt: "Main coding system prompt",
		tools: [sampleTool],
		messages: [
			{ role: "user", content: "Inspect compaction", timestamp: 1 },
			makeAssistantMessage("Checked files.", { api: "openai-responses", provider: "openai", model: "gpt-5.4" }),
		],
		sessionId: "session-main-123",
		reason: "manual",
	};

	it("calls /responses/compact via compactOpenAIResponses and replays encrypted_content only on same provider + baseUrl", async () => {
		const requests: Array<{ url: string; body: Record<string, unknown> }> = [];
		const compacted = await compactOpenAIResponses(
			openAIResponsesModel,
			{ systemPrompt: "Main coding system prompt", messages: prefix.messages },
			{
				apiKey: "test-key",
				fetch: async (input, init) => {
					requests.push({
						url: String(input),
						body: JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>,
					});
					return new Response(
						JSON.stringify({
							id: "cmp_123",
							object: "response.compaction",
							created_at: 1700000000,
							output: [{ id: "ci_1", type: "compaction", encrypted_content: "enc_blob_v1" }],
							usage: {
								input_tokens: 1200,
								input_tokens_details: { cached_tokens: 900 },
								output_tokens: 150,
								output_tokens_details: { reasoning_tokens: 0 },
								total_tokens: 1350,
							},
						}),
						{ status: 200, headers: { "content-type": "application/json" } },
					);
				},
			},
		);

		expect(requests).toHaveLength(1);
		expect(requests[0].url).toContain("/responses/compact");
		expect(requests[0].body).toMatchObject({
			model: "gpt-5.4",
			instructions: "Main coding system prompt",
		});
		expect(compacted).toMatchObject({
			provider: "openai",
			baseUrl: "https://api.openai.com/v1",
			id: "ci_1",
			encryptedContent: "enc_blob_v1",
			usage: { input: 300, output: 150, cacheRead: 900, totalTokens: 1350 },
		});

		const entry: CompactionEntry = {
			type: "compaction",
			id: "c1",
			parentId: null,
			timestamp: "2026-12-14T00:00:10.000Z",
			summary: "[OpenAI Responses native compaction checkpoint]",
			firstKeptEntryId: "m3",
			tokensBefore: 1200,
			details: {
				readFiles: [],
				modifiedFiles: [],
				strategy: "openai_responses_compact",
				openaiCompaction: {
					provider: compacted.provider,
					baseUrl: compacted.baseUrl,
					id: compacted.id,
					encryptedContent: compacted.encryptedContent,
				},
			} satisfies CompactionDetails,
		};
		const restoredLlmMessages = convertToLlm(sessionEntryToContextMessages(entry));
		expect(restoredLlmMessages).toHaveLength(1);

		const sameEndpointInput = convertResponsesMessages(
			openAIResponsesModel,
			{ messages: restoredLlmMessages },
			new Set(["openai"]),
			{ includeSystemPrompt: false },
		);
		expect(sameEndpointInput).toEqual([{ type: "compaction", encrypted_content: "enc_blob_v1", id: "ci_1" }]);

		const differentBaseUrlModel: Model<"openai-responses"> = {
			...openAIResponsesModel,
			provider: "zhient",
			baseUrl: "https://zhient.com/v1",
		};
		const foreignEndpointInput = convertResponsesMessages(
			differentBaseUrlModel,
			{ messages: restoredLlmMessages },
			new Set(["openai"]),
			{ includeSystemPrompt: false },
		);
		expect(foreignEndpointInput[0]).toMatchObject({ role: "user" });
		expect(JSON.stringify(foreignEndpointInput)).not.toContain("enc_blob_v1");
	});

	it("persists openaiCompaction and strategy=openai_responses_compact when B2 succeeds", async () => {
		let streamCalls = 0;
		const streamFn: StreamFn = () => {
			streamCalls++;
			return makeStream(makeAssistantMessage("should not be called"));
		};

		const result = await compact(
			makePreparation(),
			openAIResponsesModel,
			"test-key",
			undefined,
			undefined,
			undefined,
			"off",
			streamFn,
			undefined,
			undefined,
			undefined,
			{
				...prefix,
				compactOpenAIResponsesFn: async () => ({
					provider: "openai",
					baseUrl: "https://api.openai.com/v1",
					id: "ci_native",
					encryptedContent: "enc_native_payload",
					usage: {
						input: 200,
						output: 50,
						cacheRead: 800,
						cacheWrite: 0,
						totalTokens: 1050,
						cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 },
					},
				}),
			},
		);

		expect(streamCalls).toBe(0);
		expect(result.details).toMatchObject({
			strategy: "openai_responses_compact",
			openaiCompaction: {
				provider: "openai",
				baseUrl: "https://api.openai.com/v1",
				id: "ci_native",
				encryptedContent: "enc_native_payload",
			},
		});
	});

	it("falls back B2 -> A when /responses/compact returns 404, and B2 -> A -> standalone when both fail", async () => {
		const callsToModeA: Context[] = [];
		const resultA = await compact(
			makePreparation(),
			openAIResponsesModel,
			"test-key",
			undefined,
			undefined,
			undefined,
			"off",
			(_model, context) => {
				callsToModeA.push(context);
				return makeStream(makeAssistantMessage("## Goal\nRecovered via Mode A"));
			},
			undefined,
			undefined,
			undefined,
			{
				...prefix,
				compactOpenAIResponsesFn: async () => {
					throw new Error("404 Not Found: /responses/compact unsupported");
				},
			},
		);

		expect(callsToModeA).toHaveLength(1);
		expect(callsToModeA[0].systemPrompt).toBe("Main coding system prompt");
		expect((resultA.details as CompactionDetails).strategy).toBe("in_context_cache");

		const callsToAll: Context[] = [];
		const resultStandalone = await compact(
			makePreparation(),
			openAIResponsesModel,
			"test-key",
			undefined,
			undefined,
			undefined,
			"off",
			(_model, context) => {
				callsToAll.push(context);
				if (callsToAll.length === 1) {
					return makeStream(
						makeAssistantMessage("", { stopReason: "error", errorMessage: "400 mode A rejected" }),
					);
				}
				return makeStream(makeAssistantMessage("## Goal\nRecovered via standalone"));
			},
			undefined,
			undefined,
			undefined,
			{
				...prefix,
				compactOpenAIResponsesFn: async () => {
					throw new Error("404 Not Found: /responses/compact unsupported");
				},
			},
		);

		expect(callsToAll).toHaveLength(2);
		expect(callsToAll[1].tools).toBeUndefined();
		expect((resultStandalone.details as CompactionDetails).strategy).toBe("standalone");
		expect(resultStandalone.summary).toContain("Recovered via standalone");
	});

	it("sends only messagesToSummarize (excluding kept recent messages) and forwards timeoutMs to B2", async () => {
		const captured: Array<{ messages: Message[]; timeoutMs?: number }> = [];
		const prep = makePreparation();
		const prefixWithKept: CompactionContextPrefix = {
			...prefix,
			timeoutMs: 123_456,
			messages: [
				{ role: "user", content: "Inspect compaction pipeline", timestamp: 1 },
				makeAssistantMessage("A".repeat(4000)),
				{ role: "user", content: "KEPT_RECENT_MESSAGE_SHOULD_NOT_BE_IN_B2", timestamp: 3 },
			],
			compactOpenAIResponsesFn: async (_model, context, options) => {
				captured.push({ messages: context.messages, timeoutMs: options?.timeoutMs });
				return {
					provider: "openai",
					baseUrl: "https://api.openai.com/v1",
					id: "ci_scoped",
					encryptedContent: "enc_scoped",
					usage: {
						input: 100,
						output: 20,
						cacheRead: 0,
						cacheWrite: 0,
						totalTokens: 120,
						cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 },
					},
				};
			},
		};

		await compact(
			prep,
			openAIResponsesModel,
			"test-key",
			undefined,
			undefined,
			undefined,
			"off",
			() => makeStream(makeAssistantMessage("unused")),
			undefined,
			undefined,
			undefined,
			prefixWithKept,
		);

		expect(captured).toHaveLength(1);
		expect(captured[0].timeoutMs).toBe(123_456);
		expect(JSON.stringify(captured[0].messages)).not.toContain("KEPT_RECENT_MESSAGE_SHOULD_NOT_BE_IN_B2");
	});

	it("fails fast on Mode A (1 attempt) even when outer retry policy is enabled", async () => {
		let modeACalls = 0;
		let standaloneCalls = 0;
		const result = await compact(
			makePreparation(),
			cacheModel,
			"test-key",
			undefined,
			undefined,
			undefined,
			"off",
			(_model, context) => {
				if (context.systemPrompt === "Main coding system prompt") {
					modeACalls++;
					return makeStream(makeAssistantMessage("", { stopReason: "error", errorMessage: "Request timed out." }));
				}
				standaloneCalls++;
				return makeStream(makeAssistantMessage("## Goal\nStandalone succeeded"));
			},
			undefined,
			{ enabled: true, maxRetries: 3, baseDelayMs: 1 },
			undefined,
			prefix,
		);

		expect(modeACalls).toBe(1);
		expect(standaloneCalls).toBe(1);
		expect((result.details as CompactionDetails).strategy).toBe("standalone");
	});

	it("forwards toolChoice=none in both anthropic-messages and openai-responses streamSimple", async () => {
		const anthropicPayloads: Record<string, unknown>[] = [];
		const anthropicOpts: SimpleStreamOptions = {
			apiKey: "test-key",
			fetch: async (_input, init) => {
				anthropicPayloads.push(JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>);
				return new Response("event: error\ndata: {}\n\n", { status: 400 });
			},
		};
		Reflect.set(anthropicOpts, "toolChoice", "none");
		await streamAnthropicSimple(
			cacheModel,
			{
				systemPrompt: "sys",
				tools: [sampleTool],
				messages: [{ role: "user", content: "hi", timestamp: 1 }],
			},
			anthropicOpts,
		).result();
		expect(anthropicPayloads[0]?.tool_choice).toEqual({ type: "none" });

		const openAIPayloads: Record<string, unknown>[] = [];
		const openAIOpts: SimpleStreamOptions = {
			apiKey: "test-key",
			fetch: async (_input, init) => {
				openAIPayloads.push(JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>);
				return new Response("{}", { status: 400 });
			},
		};
		Reflect.set(openAIOpts, "toolChoice", "none");
		await streamOpenAIResponsesSimple(
			openAIResponsesModel,
			{
				systemPrompt: "sys",
				tools: [sampleTool],
				messages: [{ role: "user", content: "hi", timestamp: 1 }],
			},
			openAIOpts,
		).result();
		expect(openAIPayloads[0]?.tool_choice).toBe("none");
	});
});
