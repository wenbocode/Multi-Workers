import { InMemoryCredentialStore } from "@earendil-works/pi-ai";
import { expect, it } from "vitest";
import { ModelRegistry } from "../../src/core/model-registry.ts";
import { ModelRuntime } from "../../src/core/model-runtime.ts";
import { registerZhient } from "../../src/extensions/agent-team-loop/shared/zhient-provider.ts";

it("registers the authenticated Zhient catalog on Responses with session cache affinity", async () => {
	const credentials = new InMemoryCredentialStore();
	await credentials.modify("zhient", async () => ({ type: "api_key", key: "zhient-test" }));
	const runtime = await ModelRuntime.create({ credentials, modelsPath: null });
	const registry = new ModelRegistry(runtime);
	registerZhient({ registerProvider: registry.registerProvider.bind(registry) });
	await runtime.refresh({ allowNetwork: false });
	const expectedIds = [
		"gpt-6.3-astra",
		"gpt-6.2-astra",
		"gpt-6.2-sol",
		"gpt-6.1-sol",
		"gpt-6-sol",
		"gpt-6.1-terra",
		"gpt-6-astra",
		"gpt-5.6-sol",
		"gpt-5.6-terra",
		"codex-auto-review",
	];
	const models = await runtime.getAvailable("zhient");
	expect(models.map((model) => model.id).sort()).toEqual([...expectedIds].sort());
	const sessionId = "zhient-session-cache-test";
	for (const model of models) {
		expect(model.api).toBe("openai-responses");
		expect(model.input).toEqual(model.id === "codex-auto-review" ? ["text"] : ["text", "image"]);
		let request: Request | undefined;
		const result = await runtime.completeSimple(
			model,
			{
				messages: [{ role: "user", content: "ping", timestamp: 1 }],
			},
			{
				sessionId,
				fetch: async (input, init) => {
					request = new Request(input, init);
					return Response.json({ error: { message: "test endpoint" } }, { status: 400 });
				},
				maxRetries: 0,
			},
		);
		expect(result.errorMessage).toContain("test endpoint");
		expect(request?.url).toBe("https://zhient.com/v1/responses");
		expect(request?.headers.get("authorization")).toBe("Bearer zhient-test");
		expect(request?.headers.get("session_id")).toBe(sessionId);
		expect(request?.headers.get("x-client-request-id")).toBe(sessionId);
		const body = (await request?.json()) as Record<string, unknown>;
		expect(body).toMatchObject({
			model: model.id,
			stream: true,
			prompt_cache_key: sessionId,
		});
		if (
			["gpt-6.3-astra", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-sol", "gpt-6-astra", "gpt-6-sol"].includes(model.id)
		) {
			expect(body.reasoning).toBeUndefined();
		} else if (["gpt-6.1-terra", "gpt-5.6-sol", "gpt-5.6-terra"].includes(model.id)) {
			expect(body.reasoning).toEqual({ effort: "none" });
		}
	}
	const byId = new Map(models.map((model) => [model.id, model]));
	expect(byId.get("gpt-6.2-sol")).toMatchObject({
		contextWindow: 1_050_000,
		reasoning: true,
		thinkingLevelMap: { off: null, minimal: null, xhigh: "xhigh", max: "max" },
		cost: {
			input: 2,
			output: 10,
			cacheRead: 0.1,
			cacheWrite: 2.5,
			tiers: [{ inputTokensAbove: 272_000, input: 4, output: 15, cacheRead: 0.2, cacheWrite: 5 }],
		},
	});
	for (const id of ["gpt-6.2-astra", "gpt-6.3-astra"]) {
		expect(byId.get(id)).toMatchObject({
			contextWindow: 1_050_000,
			reasoning: true,
			thinkingLevelMap: { off: null, minimal: null, xhigh: "xhigh", max: "max" },
			cost: {
				input: 8,
				output: 40,
				cacheRead: 0.4,
				cacheWrite: 10,
				tiers: [{ inputTokensAbove: 272_000, input: 16, output: 60, cacheRead: 0.8, cacheWrite: 20 }],
			},
		});
	}
	for (const id of ["gpt-6.1-terra", "gpt-5.6-sol", "gpt-5.6-terra"]) {
		expect(byId.get(id)).toMatchObject({
			reasoning: true,
			thinkingLevelMap: { minimal: null, xhigh: "xhigh", max: "max" },
		});
	}
});
