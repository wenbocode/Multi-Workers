import type { ExtensionAPI, ProviderModelConfig } from "../../../core/extensions/types.ts";

export function registerZhient(pi: Pick<ExtensionAPI, "registerProvider">): void {
	const noOffOrMinimal = { off: null, minimal: null, xhigh: "xhigh", max: "max" } as const;
	const noMinimal = { minimal: null, xhigh: "xhigh", max: "max" } as const;
	// Base USD per million tokens from the gateway's rate card, before account group multipliers.
	// Route all Zhient models through /v1/responses: the gateway's /v1/chat/completions path drops
	// prompt_cache_key / session affinity and yields erratic cache hits, whereas /v1/responses keeps
	// sticky prompt caching across turns for all catalog models.
	const models: ProviderModelConfig[] = [
		{
			id: "gpt-6.3-astra",
			inputRate: 8,
			outputRate: 40,
			cachedRate: 0.4,
			tiered272k: true,
			contextWindow: 1_050_000,
			thinkingLevelMap: noOffOrMinimal,
		},
		{
			id: "gpt-6.2-astra",
			inputRate: 8,
			outputRate: 40,
			cachedRate: 0.4,
			tiered272k: true,
			contextWindow: 1_050_000,
			thinkingLevelMap: noOffOrMinimal,
		},
		{
			id: "gpt-6.2-sol",
			inputRate: 2,
			outputRate: 10,
			cachedRate: 0.1,
			tiered272k: true,
			contextWindow: 1_050_000,
			thinkingLevelMap: noOffOrMinimal,
		},
		{
			id: "gpt-6.1-sol",
			inputRate: 2,
			outputRate: 10,
			cachedRate: 0.1,
			tiered272k: true,
			contextWindow: 1_050_000,
			thinkingLevelMap: noOffOrMinimal,
		},
		{
			id: "gpt-6-sol",
			inputRate: 2,
			outputRate: 10,
			cachedRate: 0.2,
			contextWindow: 1_050_000,
			thinkingLevelMap: { off: null },
		},
		{ id: "gpt-6.1-terra", inputRate: 1, outputRate: 5, cachedRate: 0.05, thinkingLevelMap: noMinimal },
		{ id: "gpt-6-astra", inputRate: 10, outputRate: 50, cachedRate: 1, thinkingLevelMap: noOffOrMinimal },
		{ id: "gpt-5.6-sol", inputRate: 4, outputRate: 20, cachedRate: 0.4, thinkingLevelMap: noMinimal },
		{ id: "gpt-5.6-terra", inputRate: 2, outputRate: 12, cachedRate: 0.2, thinkingLevelMap: noMinimal },
		{ id: "codex-auto-review", inputRate: 4, outputRate: 20, cachedRate: 0.4 },
	].map<ProviderModelConfig>(
		({ id, inputRate, outputRate, cachedRate, tiered272k, contextWindow, thinkingLevelMap }) => {
			const reviewAlias = id === "codex-auto-review";
			return {
				id,
				name: id,
				api: "openai-responses",
				input: reviewAlias ? ["text"] : ["text", "image"],
				reasoning: !reviewAlias,
				...(thinkingLevelMap ? { thinkingLevelMap } : {}),
				// Conservative client caps where the gateway publishes no exact limits.
				contextWindow: contextWindow ?? (reviewAlias ? 32_768 : 1_000_000),
				maxTokens: reviewAlias ? 4096 : 128_000,
				cost: {
					input: inputRate,
					output: outputRate,
					cacheRead: cachedRate,
					cacheWrite: inputRate * 1.25,
					...(tiered272k && {
						tiers: [
							{
								inputTokensAbove: 272_000,
								input: inputRate * 2,
								output: outputRate * 1.5,
								cacheRead: cachedRate * 2,
								cacheWrite: inputRate * 2.5,
							},
						],
					}),
				},
			};
		},
	);
	pi.registerProvider("zhient", {
		name: "Zhient",
		baseUrl: "https://zhient.com/v1",
		apiKey: "$ZHIENT_API_KEY",
		api: "openai-responses",
		models,
	});
}
