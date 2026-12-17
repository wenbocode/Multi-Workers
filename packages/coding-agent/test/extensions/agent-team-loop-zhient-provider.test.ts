import { InMemoryCredentialStore } from "@earendil-works/pi-ai";
import { expect, it } from "vitest";
import { ModelRegistry } from "../../src/core/model-registry.ts";
import { ModelRuntime } from "../../src/core/model-runtime.ts";
import { registerZhient } from "../../src/extensions/agent-team-loop/shared/zhient-provider.ts";

it("registers the authenticated Zhient catalog and sends each model to its advertised endpoint", async () => {
	const credentials = new InMemoryCredentialStore();
	await credentials.modify("zhient", async () => ({ type: "api_key", key: "zhient-test" }));
	const runtime = await ModelRuntime.create({ credentials, modelsPath: null });
	const registry = new ModelRegistry(runtime);
	registerZhient({ registerProvider: registry.registerProvider.bind(registry) });
	await runtime.refresh({ allowNetwork: false });
	const paths = new Map([
		["gpt-6.3-astra", "chat/completions"],
		["gpt-6.2-astra", "chat/completions"],
		["gpt-6.2-sol", "chat/completions"],
		["gpt-6.1-sol", "responses"],
		["gpt-6-sol", "responses"],
		["gpt-6.1-terra", "chat/completions"],
		["gpt-6-astra", "chat/completions"],
		["gpt-5.6-sol", "chat/completions"],
		["gpt-5.6-terra", "chat/completions"],
		["codex-auto-review", "chat/completions"],
	]);
	const models = await runtime.getAvailable("zhient");
	expect(models.map((model) => model.id).sort()).toEqual([...paths.keys()].sort());
	for (const model of models) {
		expect(model.input).toEqual(model.id === "codex-auto-review" ? ["text"] : ["text", "image"]);
		let request: Request | undefined;
		const result = await runtime.completeSimple(
			model,
			{
				messages: [{ role: "user", content: "ping", timestamp: 1 }],
			},
			{
				fetch: async (input, init) => {
					request = new Request(input, init);
					return Response.json({ error: { message: "test endpoint" } }, { status: 400 });
				},
				maxRetries: 0,
			},
		);
		expect(result.errorMessage).toContain("test endpoint");
		expect(request?.url).toBe(`https://zhient.com/v1/${paths.get(model.id)}`);
		expect(request?.headers.get("authorization")).toBe("Bearer zhient-test");
		expect(await request?.json()).toMatchObject({ model: model.id, stream: true });
	}
	const byId = new Map(models.map((model) => [model.id, model]));
	expect(byId.get("gpt-6.2-sol")).toMatchObject({
		contextWindow: 1_050_000,
		reasoning: true,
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
			cost: {
				input: 8,
				output: 40,
				cacheRead: 0.4,
				cacheWrite: 10,
				tiers: [{ inputTokensAbove: 272_000, input: 16, output: 60, cacheRead: 0.8, cacheWrite: 20 }],
			},
		});
	}
});
