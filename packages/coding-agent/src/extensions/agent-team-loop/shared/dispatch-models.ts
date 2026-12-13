// Dispatch model config (mw-dispatch-models): the shared model-value
// namespace + the main-window side of the chain.
//
// A model value is "prefix/model-id" (e.g. timi/glm-5.3). The prefix is the
// user-facing serving-channel namespace, deliberately NOT raw pi provider ids:
//
//   timi     -> pi provider "timi"          (direct)
//   claude   -> pi provider "anthropic"     (direct, no mw proxy)
//   codex    -> pi provider "openai-codex"  (codex' own config)
//   openai   -> pi provider "openai"        (direct, API key)
//   deepseek -> pi provider "deepseek"      (direct, no mw proxy)
//   toa      -> pi provider "toa"           (direct to TokenLink)
//   zhient   -> pi provider "zhient"        (direct to zhient.com)
//   zai      -> pi provider "zai-coding-cn" (direct, no mw proxy)
//   codex_cli / claude_cli                  (CLI executors, spawn-side only)
//
// The Python side owns resolution (mw_common.MODEL_PREFIX_TO_PI_PROVIDER +
// launcher._effective_entry). This module reads role defaults for pre-dispatch
// validation and handles the PM window model. The maps mirror mw_common.py.

import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import type { Model } from "@earendil-works/pi-ai";
import { parse } from "yaml";
import type { ExtensionAPI, ExtensionContext } from "../../../core/extensions/types.ts";
import type { ModelRegistry } from "../../../core/model-registry.ts";
import { LOCAL_CODEX_PROVIDER } from "./codex-proxy.ts";
/** pi provider id -> user-facing prefix (mirror of the Python-side map). */
export const PROVIDER_ID_TO_PREFIX: Record<string, string> = {
	timi: "timi",
	anthropic: "claude",
	"openai-codex": "codex",
	openai: "openai",
	deepseek: "deepseek",
	toa: "toa",
	zhient: "zhient",
	"zai-coding-cn": "zai",
};

/** User-facing prefix -> pi provider id (inverse of PROVIDER_ID_TO_PREFIX). */
export const PREFIX_TO_PROVIDER_ID: Record<string, string> = Object.fromEntries(
	Object.entries(PROVIDER_ID_TO_PREFIX).map(([provider, prefix]) => [prefix, provider]),
);

/** (prefix, modelId) of a "prefix/model-id" value; ("", value) when bare. */
export function parseModelValue(value: string): { prefix: string; modelId: string } {
	const idx = value.indexOf("/");
	if (idx < 0) return { prefix: "", modelId: value.trim() };
	return { prefix: value.slice(0, idx).trim(), modelId: value.slice(idx + 1).trim() };
}

export function windowModelPath(cwd: string): string {
	return path.join(cwd, ".mw", "window-model");
}

/** Task type -> dispatch role (mirror of mw_common.TASK_TYPE_TO_ROLE). An
 * unknown type falls back to `coding`, matching resolve_dispatch_model's
 * `.get(task_type, "coding")`. The Python side owns the actual resolution;
 * this map only selects which configured role a dispatch must compare
 * against and justify itself for (keep both sides in sync). */
export const DISPATCH_ROLE_BY_TYPE: Record<string, string> = {
	coding: "coding",
	"phase-writer": "coding",
	repair: "coding",
	"roadmap-writer": "coding",
	review: "review",
	verifier: "review",
	reviewer: "review",
	research: "research",
	"rag-research": "research",
	vision: "vision",
	// mw-decision-substitution W8, renamed W10: the type value is
	// `decide_prepare` (was `decision`; no alias kept).
	decide_prepare: "decide_prepare",
	// mw-dual-ue-verify: dual-only UE verification runner.
	"ue-verify": "review",
};

/** The role-level types the PM dispatch surface accepts (`type:` in task.md).
 * Every entry has a tool allowlist entry in worker-mode.ts. `rag-research` is
 * PM-dispatched here; the conductor refuses it on the Python side
 * (`conductor_dispatchable=False` in autopilot/dispatch.py). */
export const DISPATCHABLE_TYPES = [
	"coding",
	"review",
	"research",
	"rag-research",
	"vision",
	"decide_prepare",
	"ue-verify",
] as const;

/** Role for a declared task type (unknown -> coding, same as the Python chain). */
export function roleForTaskType(taskType: string): string {
	return DISPATCH_ROLE_BY_TYPE[taskType] ?? "coding";
}

/** CLI-executor prefixes: the CLI owns its own model catalog, so dispatch-time
 * registry validation must skip them. */
const CLI_EXECUTOR_PREFIXES: readonly string[] = ["codex_cli", "claude_cli"];

/** Whether the model can be applied without changing the worker's CLI. */
export function modelValueCompatible(cli: string, value: string): boolean {
	const { prefix } = parseModelValue(value);
	if (!prefix) return true;
	const workerCli = cli.toLowerCase();
	if (Object.hasOwn(PREFIX_TO_PROVIDER_ID, prefix)) return workerCli === "pi";
	return CLI_EXECUTOR_PREFIXES.includes(prefix) && prefix === `${workerCli}_cli`;
}

export const GLOBAL_DISPATCH_ENV = "MW_GLOBAL_DISPATCH_YML";

/** Built-in fallback dispatch defaults (mirror of packages/multi-workers/templates/dispatch.example.yml).
 * Kept in sync with Python via automated parity tests. */
export const BUILTIN_DISPATCH_MODELS: Readonly<Record<string, string>> = {
	main: "toa/hy4-flash",
	coding: "toa/hy4-flash",
	research: "toa/hy4-flash",
	review: "zhient/codex-auto-review",
	vision: "toa/hy4",
	decide_prepare: "toa/hy4-flash",
};
export const BUILTIN_DISPATCH_STRICT = false;

function dispatchYmlPath(cwd: string): string {
	return path.join(cwd, ".mw", "dispatch.yml");
}

export function globalDispatchYmlPath(homeDir?: string): string {
	const override = process.env[GLOBAL_DISPATCH_ENV]?.trim();
	if (override) return override;
	return path.join(homeDir ?? os.homedir(), ".mw", "dispatch.yml");
}

function isFrameworkProject(cwd: string): boolean {
	// Gate on the mw init marker: the extension is globally installed, so a
	// bare value must never create .mw/ dirs in unrelated projects.
	return fs.existsSync(path.join(cwd, ".agenticdoc"));
}

/** Record the current window model for the launcher's inheritance chain
 * (.mw/window-model, "prefix/model-id", last writer wins). No-op outside
 * framework projects or for providers outside the mapped namespace (an
 * unmapped provider would be an inert value on the Python side anyway). */
export function recordWindowModel(cwd: string, model: Model<any> | undefined): void {
	if (!model || !isFrameworkProject(cwd)) return;
	const prefix = model.provider === LOCAL_CODEX_PROVIDER ? "codex" : PROVIDER_ID_TO_PREFIX[model.provider];
	if (!prefix) return;
	try {
		fs.mkdirSync(path.join(cwd, ".mw"), { recursive: true });
		fs.writeFileSync(windowModelPath(cwd), `${prefix}/${model.id}\n`, "utf8");
	} catch {
		// Best-effort telemetry: a failed write only means workers fall back
		// to the per-cli default.
	}
}

/** Parse one dispatch.yml file (fail-soft: missing or broken -> valid=false). */
export function readDispatchModelConfigFile(filePath: string): {
	models: Record<string, string>;
	strict?: boolean;
	valid: boolean;
} {
	const invalid = { models: {}, valid: false };
	if (!fs.existsSync(filePath)) return invalid;
	try {
		const raw = fs.readFileSync(filePath, "utf8").replace(/^\uFEFF/, "");
		const config: unknown = parse(raw, { version: "1.1" });
		if (config === null || config === undefined) return { models: {}, valid: true };
		if (typeof config !== "object" || Array.isArray(config)) return invalid;
		const { models = {}, strict } = config as { models?: unknown; strict?: unknown };
		if (!models || typeof models !== "object" || Array.isArray(models)) return invalid;
		const roles = new Set(["main", ...Object.values(DISPATCH_ROLE_BY_TYPE)]);
		const cleaned: Record<string, string> = {};
		for (const [role, value] of Object.entries(models)) {
			if (!roles.has(role) || typeof value !== "string" || !value.trim()) return invalid;
			cleaned[role] = value.trim();
		}
		return {
			models: cleaned,
			strict: typeof strict === "boolean" ? strict : undefined,
			valid: true,
		};
	} catch {
		return invalid;
	}
}

/** Read effective worker model settings across project > global (~/.mw/dispatch.yml) > builtin. */
export function readDispatchModelConfig(cwd: string): { models: Record<string, string>; strict: boolean } {
	const models: Record<string, string> = { ...BUILTIN_DISPATCH_MODELS };
	let strict: boolean = BUILTIN_DISPATCH_STRICT;
	for (const layerPath of [globalDispatchYmlPath(), dispatchYmlPath(cwd)]) {
		const layer = readDispatchModelConfigFile(layerPath);
		if (!layer.valid) continue;
		Object.assign(models, layer.models);
		if (typeof layer.strict === "boolean") strict = layer.strict;
	}
	return { models, strict };
}

/** One configured role's model, or null when unset. */
export function readRoleModel(cwd: string, role: string): string | null {
	const { models } = readDispatchModelConfig(cwd);
	return Object.hasOwn(models, role) ? models[role] : null;
}

/** Last model recorded by a non-worker pi window (.mw/window-model,
 * "prefix/model-id", last writer wins). "" when absent/unreadable. */
export function readWindowModel(cwd: string): string {
	try {
		const first = fs.readFileSync(windowModelPath(cwd), "utf8").split(/\r?\n/)[0];
		return first ? first.trim() : "";
	} catch {
		return "";
	}
}

/** Resolve the dispatch alias `main`: current PM window model (.mw/window-model)
 * first, then dispatch.yml `models.main` fallback. When `skipWindowModel` is
 * set (e.g. Codex PM / non-pi-window dispatch), only `models.main` is consulted
 * so a stale pi `.mw/window-model` is never inherited. Only values compatible
 * with `cli` qualify; returns empty value/source when neither applies. */
export function resolveMainModelAlias(
	cwd: string,
	cli: string,
	models?: Record<string, string>,
	options?: { skipWindowModel?: boolean },
): { value: string; source: "window" | "config" | "" } {
	if (!options?.skipWindowModel) {
		const windowModel = readWindowModel(cwd);
		if (windowModel && modelValueCompatible(cli, windowModel)) {
			return { value: windowModel, source: "window" };
		}
	}
	const resolvedModels = models ?? readDispatchModelConfig(cwd).models;
	const mainCfg = (resolvedModels.main ?? "").trim();
	if (mainCfg && modelValueCompatible(cli, mainCfg)) {
		return { value: mainCfg, source: "config" };
	}
	return { value: "", source: "" };
}

/** The configured `main` role from .mw/dispatch.yml, or null. */
export function readMainModelConfig(cwd: string): string | null {
	return readRoleModel(cwd, "main");
}

/** Result of dispatch-time model-value validation. */
export interface ModelValidation {
	ok: boolean;
	message: string;
}

/** Validate one dispatch model value against pi's model registry (design D-004).
 *
 * Only pi tasks with a known provider prefix (or a bare id) are checked: the
 * CLI executors (codex/claude) and the *_cli prefixes own their catalogs. A
 * missing registry, a provider pi does not know at all, or an empty value are
 * all `ok` — route/credential checks own those failures, and this gate must
 * never invent one. A value that IS resolvable-but-wrong (e.g. timi/gpt-5.6.sol)
 * is refused: pi would otherwise silently treat it as a custom model id
 * (core/model-resolver.ts buildFallbackModel) and issue requests with it. */
export function validateModelValue(
	registry: ModelRegistry | undefined,
	cli: string,
	taskProvider: string,
	value: string,
): ModelValidation {
	const trimmed = value.trim();
	if (!trimmed || !registry || cli.toLowerCase() !== "pi") return { ok: true, message: "" };
	const { prefix, modelId } = parseModelValue(trimmed);
	if (!modelId) return { ok: false, message: `Model value '${trimmed}' carries no model id.` };
	if (CLI_EXECUTOR_PREFIXES.includes(prefix)) return { ok: true, message: "" };
	const provider = prefix ? PREFIX_TO_PROVIDER_ID[prefix] : taskProvider.trim();
	if (prefix && !provider) {
		const known = [...Object.keys(PREFIX_TO_PROVIDER_ID), ...CLI_EXECUTOR_PREFIXES].sort().join(", ");
		return { ok: false, message: `Model value '${trimmed}' has unknown prefix '${prefix}' (valid: ${known}).` };
	}
	if (!provider) return { ok: true, message: "" };
	const local = provider === "openai-codex" && registry.getAll().some((m) => m.provider === LOCAL_CODEX_PROVIDER);
	const resolvedProvider = local ? LOCAL_CODEX_PROVIDER : provider;
	const ids = registry
		.getAll()
		.filter((m) => m.provider === resolvedProvider)
		.map((m) => m.id);
	if (ids.length === 0) return { ok: true, message: "" };
	if (registry.find(resolvedProvider, modelId)) return { ok: true, message: "" };
	const candidates = [...new Set(ids)].sort().slice(0, 5).join(", ");
	return {
		ok: false,
		message:
			`Model '${trimmed}' not found for provider '${provider}' (known ids include: ${candidates}). ` +
			`Use /mw model set <role> ${trimmed} with a valid id, or omit the model to inherit the configured role default.`,
	};
}

/**
 * Three-state image capability of a model value. `"unknown"` is NOT `"no"`:
 * the caller must fail open (allow) whenever the registry cannot decide.
 */
export type ImageCapability = "yes" | "no" | "unknown";

/** Image extensions accepted by the read tool (`core/tools/read.ts:212`). */
const IMAGE_EXTENSIONS: readonly string[] = [".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"];

/**
 * Whether one dispatch model value can take image input, using the same
 * fail-open contract (and the same early-return order) as
 * {@link validateModelValue}: only a registry hit is decidable, everything
 * else is `"unknown"` so the dispatch gate never invents a failure. The
 * undecidable branches are, in order:
 *
 * 1. empty value
 * 2. `registry === undefined`
 * 3. non-pi cli
 * 4. value carries no model id
 * 5. CLI-executor prefix (codex_cli / claude_cli)
 * 6. prefix is not in {@link PREFIX_TO_PROVIDER_ID}
 * 7. no provider (bare value without a task provider)
 * 8. the provider has no id at all in the registry
 * 9. `registry.find(provider, modelId)` misses
 */
export function modelImageCapability(
	registry: ModelRegistry | undefined,
	cli: string,
	provider: string,
	value: string,
): ImageCapability {
	try {
		const trimmed = value.trim();
		if (!trimmed || !registry || cli.toLowerCase() !== "pi") return "unknown";
		const { prefix, modelId } = parseModelValue(trimmed);
		if (!modelId) return "unknown";
		if (CLI_EXECUTOR_PREFIXES.includes(prefix)) return "unknown";
		const resolved = prefix ? PREFIX_TO_PROVIDER_ID[prefix] : provider.trim();
		if (prefix && !resolved) return "unknown";
		if (!resolved) return "unknown";
		const ids = registry.getAll().filter((m) => m.provider === resolved);
		if (ids.length === 0) return "unknown";
		const model =
			(resolved === "openai-codex" ? registry.find(LOCAL_CODEX_PROVIDER, modelId) : undefined) ??
			registry.find(resolved, modelId);
		if (!model) return "unknown";
		return model.input?.includes("image") ? "yes" : "no";
	} catch {
		return "unknown";
	}
}

/**
 * Whether a task description references an existing image file: at least one
 * whitespace-separated token ends in an image extension, carries no glob
 * metacharacters (`*?[]`), is not a URL, and exists relative to `cwd`. The
 * caller owns the `images: no` override (it short-circuits before this).
 */
export function detectImageNeed(cwd: string, description: string): boolean {
	if (!description) return false;
	const extensionPattern = new RegExp(`(${IMAGE_EXTENSIONS.join("|")})(?![A-Za-z0-9])`, "i");
	for (const token of description.split(/\s+/)) {
		if (!extensionPattern.test(token)) continue;
		if (token.includes("://")) continue;
		if (/[*?[\]]/.test(token)) continue;
		try {
			if (fs.existsSync(path.resolve(cwd, token))) return true;
		} catch {
			// Unresolvable token: treat as "no image", never as an error.
		}
	}
	return false;
}

/** pi's settings.json defaultModel, when the user pinned one (agent dir
 * resolution mirrors core getAgentDir(); the bundle must stay self-contained
 * and not import core config). */
export function settingsDefaultModel(): string | null {
	const base = process.env.PI_CODING_AGENT_DIR ?? path.join(os.homedir(), ".pi", "agent");
	try {
		const settings = JSON.parse(fs.readFileSync(path.join(base, "settings.json"), "utf8")) as {
			defaultModel?: unknown;
		};
		return typeof settings.defaultModel === "string" && settings.defaultModel ? settings.defaultModel : null;
	} catch {
		return null;
	}
}

/** Did the user launch pi with an explicit --model flag? */
export function hasCliModelFlag(): boolean {
	return process.argv.some((a) => a === "--model" || a.startsWith("--model="));
}

/** Apply the configured `main` model to this window. Explicit user choices
 * always win: a --model flag or a settings.json defaultModel skips the
 * application entirely. */
export async function applyMainModelConfig(pi: ExtensionAPI, ctx: ExtensionContext): Promise<void> {
	if (hasCliModelFlag() || settingsDefaultModel()) return;
	const value = readMainModelConfig(ctx.cwd);
	if (!value) return;
	const { prefix, modelId } = parseModelValue(value);
	if (!prefix || !modelId) return;
	const provider = PREFIX_TO_PROVIDER_ID[prefix];
	if (!provider) return;
	const model =
		(provider === "openai-codex" ? ctx.modelRegistry.find(LOCAL_CODEX_PROVIDER, modelId) : undefined) ??
		ctx.modelRegistry.find(provider, modelId);
	if (!model) {
		ctx.ui.notify(
			`dispatch.yml main=${value} not found in the model registry — leaving the window model unchanged`,
			"error",
		);
		return;
	}
	if (ctx.model?.provider === model.provider && ctx.model?.id === model.id) return;
	const ok = await pi.setModel(model);
	if (ok) {
		ctx.ui.notify(`model set to ${value} (dispatch.yml main)`, "info");
	}
}

/** Register the main-window model hooks: record the window model on
 * session_start / model_select, and apply a configured main role once per
 * session. Only the non-worker (PM/interactive) branch calls this — worker
 * windows get their model from the launcher's --model flag and must not
 * poison the inheritance file. */
export function registerMainWindowModel(pi: ExtensionAPI): void {
	pi.on("session_start", (_event, ctx) => {
		recordWindowModel(ctx.cwd, ctx.model);
		void applyMainModelConfig(pi, ctx);
	});
	pi.on("model_select", (event) => {
		recordWindowModel(process.cwd(), event.model);
	});
}
