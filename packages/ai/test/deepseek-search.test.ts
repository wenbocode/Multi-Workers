import { describe, expect, it, vi } from "vitest";
import { streamSimple } from "../src/api/openai-completions.ts";
import { getModel } from "../src/compat.ts";
import type { Context, Model } from "../src/types.ts";

function makeSseResponse(chunks: unknown[]): Response {
	const body = `${chunks.map((chunk) => `data: ${JSON.stringify(chunk)}\n\n`).join("")}data: [DONE]\n\n`;
	return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
}

describe("DeepSeek built-in flash model and server-side search", () => {
	it("exposes deepseek-flash natively in the built-in deepseek provider", () => {
		const model = getModel("deepseek", "deepseek-flash");
		expect(model).toMatchObject({
			id: "deepseek-flash",
			name: "DeepSeek Flash",
			provider: "deepseek",
			api: "openai-completions",
			baseUrl: "https://api.deepseek.com",
			reasoning: true,
			input: ["text", "image"],
			contextWindow: 1000000,
			maxTokens: 384000,
			cost: { input: 0.3, output: 1.2, cacheRead: 0.006, cacheWrite: 0 },
			thinkingLevelMap: {
				minimal: "low",
				low: "low",
				medium: "high",
				high: "high",
				xhigh: "high",
				max: "max",
			},
		});
	});

	it("injects deduplicated deepseekServerTools alongside or without local tools", async () => {
		const baseModel = getModel("deepseek", "deepseek-flash");
		const searchModel: Model<"openai-completions"> = {
			...baseModel,
			compat: {
				...baseModel.compat,
				deepseekServerTools: ["deepseek_web_search", "deepseek_read_url", "deepseek_web_search"],
			},
		};
		const bodies: Record<string, unknown>[] = [];
		const fetcher = vi.fn<typeof fetch>(async (_url, init) => {
			bodies.push(JSON.parse(String(init?.body)) as Record<string, unknown>);
			return makeSseResponse([
				{ choices: [{ index: 0, delta: { role: "assistant", content: "answer" }, finish_reason: "stop" }] },
			]);
		});

		const chatOnly: Context = { messages: [{ role: "user", content: "latest news", timestamp: 1 }] };
		const r1 = await streamSimple(searchModel, chatOnly, {
			apiKey: "fake-key",
			fetch: fetcher,
		}).result();
		expect(r1.stopReason).toBe("stop");
		expect(bodies[0].tools).toEqual([{ type: "deepseek_web_search" }, { type: "deepseek_read_url" }]);

		const withLocalTools: Context = {
			messages: [{ role: "user", content: "lookup", timestamp: 2 }],
			tools: [{ name: "read_file", description: "read", parameters: { type: "object", properties: {} } }],
		};
		const r2 = await streamSimple(searchModel, withLocalTools, {
			apiKey: "fake-key",
			fetch: fetcher,
		}).result();
		expect(r2.stopReason).toBe("stop");
		expect(bodies[1].tools).toEqual([
			{
				type: "function",
				function: {
					name: "read_file",
					description: "read",
					parameters: { type: "object", properties: {} },
					strict: false,
				},
			},
			{ type: "deepseek_web_search" },
			{ type: "deepseek_read_url" },
		]);

		const r3 = await streamSimple(baseModel, chatOnly, {
			apiKey: "fake-key",
			fetch: fetcher,
		}).result();
		expect(r3.stopReason).toBe("stop");
		expect(bodies[2].tools).toBeUndefined();
	});

	it("renders streaming web search annotations and ignores server tool call deltas", async () => {
		const baseModel = getModel("deepseek", "deepseek-flash");
		const searchModel: Model<"openai-completions"> = {
			...baseModel,
			compat: { ...baseModel.compat, deepseekServerTools: ["deepseek_web_search"] },
		};
		const fetcher = vi.fn<typeof fetch>(async () =>
			makeSseResponse([
				{
					choices: [
						{
							index: 0,
							delta: {
								role: "assistant",
								tool_calls: [{ index: 0, id: "srv-1", type: "deepseek_web_search" }],
							},
							finish_reason: null,
						},
					],
				},
				{
					choices: [
						{
							index: 0,
							delta: {
								content: "DeepSeek V4.1 Flash updated (see https://already.example/in-text).",
								annotations: [
									{
										type: "web_search_result_location",
										url: "https://already.example/in-text",
										title: "Already Linked",
									},
									{
										type: "web_search_result_location",
										url: "https://api-docs.deepseek.com/updates",
										title: "DeepSeek Updates",
									},
									{
										type: "url_citation",
										url_citation: {
											url: "https://api-docs.deepseek.com/updates",
											title: "DeepSeek Updates",
										},
									},
								],
							},
							finish_reason: "stop",
						},
					],
				},
			]),
		);

		const context: Context = { messages: [{ role: "user", content: "updates?", timestamp: 1 }] };
		const msg = await streamSimple(searchModel, context, {
			apiKey: "fake-key",
			fetch: fetcher,
		}).result();
		expect(msg.stopReason).toBe("stop");
		expect(msg.content.some((block) => block.type === "toolCall")).toBe(false);
		const text = msg.content
			.filter((block) => block.type === "text")
			.map((block) => block.text)
			.join("");
		expect(text).toContain("DeepSeek V4.1 Flash updated");
		expect(text).toContain("Sources:\n- [DeepSeek Updates](https://api-docs.deepseek.com/updates)");
		expect(text).not.toContain("Already Linked");
	});
});
