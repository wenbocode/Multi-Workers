import type { Model } from "@earendil-works/pi-ai";
import type { ExtensionAPI, ExtensionContext } from "../../../core/extensions/types.ts";
import type { ModelRegistry } from "../../../core/model-registry.ts";
/** pi provider id -> user-facing prefix (mirror of the Python-side map). */
export declare const PROVIDER_ID_TO_PREFIX: Record<string, string>;
/** User-facing prefix -> pi provider id (inverse of PROVIDER_ID_TO_PREFIX). */
export declare const PREFIX_TO_PROVIDER_ID: Record<string, string>;
/** (prefix, modelId) of a "prefix/model-id" value; ("", value) when bare. */
export declare function parseModelValue(value: string): {
    prefix: string;
    modelId: string;
};
export declare function windowModelPath(cwd: string): string;
/** Task type -> dispatch role (mirror of mw_common.TASK_TYPE_TO_ROLE). An
 * unknown type falls back to `coding`, matching resolve_dispatch_model's
 * `.get(task_type, "coding")`. The Python side owns the actual resolution;
 * this map only selects which configured role a dispatch must compare
 * against and justify itself for (keep both sides in sync). */
export declare const DISPATCH_ROLE_BY_TYPE: Record<string, string>;
/** The role-level types the PM dispatch surface accepts (`type:` in task.md).
 * Every entry has a tool allowlist entry in worker-mode.ts. `rag-research` is
 * PM-dispatched here; the conductor refuses it on the Python side
 * (`conductor_dispatchable=False` in autopilot/dispatch.py). */
export declare const DISPATCHABLE_TYPES: readonly ["coding", "review", "research", "rag-research", "vision", "decide_prepare", "ue-verify"];
/** Role for a declared task type (unknown -> coding, same as the Python chain). */
export declare function roleForTaskType(taskType: string): string;
/** Whether the model can be applied without changing the worker's CLI. */
export declare function modelValueCompatible(cli: string, value: string): boolean;
export declare const GLOBAL_DISPATCH_ENV = "MW_GLOBAL_DISPATCH_YML";
/** Built-in fallback dispatch defaults (mirror of packages/multi-workers/templates/dispatch.example.yml).
 * Kept in sync with Python via automated parity tests. */
export declare const BUILTIN_DISPATCH_MODELS: Readonly<Record<string, string>>;
export declare const BUILTIN_DISPATCH_STRICT = false;
export declare function globalDispatchYmlPath(homeDir?: string): string;
/** Record the current window model for the launcher's inheritance chain
 * (.mw/window-model, "prefix/model-id", last writer wins). No-op outside
 * framework projects or for providers outside the mapped namespace (an
 * unmapped provider would be an inert value on the Python side anyway). */
export declare function recordWindowModel(cwd: string, model: Model<any> | undefined): void;
/** Parse one dispatch.yml file (fail-soft: missing or broken -> valid=false). */
export declare function readDispatchModelConfigFile(filePath: string): {
    models: Record<string, string>;
    strict?: boolean;
    valid: boolean;
};
/** Read effective worker model settings across project > global (~/.mw/dispatch.yml) > builtin. */
export declare function readDispatchModelConfig(cwd: string): {
    models: Record<string, string>;
    strict: boolean;
};
/** One configured role's model, or null when unset. */
export declare function readRoleModel(cwd: string, role: string): string | null;
/** Last model recorded by a non-worker pi window (.mw/window-model,
 * "prefix/model-id", last writer wins). "" when absent/unreadable. */
export declare function readWindowModel(cwd: string): string;
/** Resolve the dispatch alias `main`: current PM window model (.mw/window-model)
 * first, then dispatch.yml `models.main` fallback. When `skipWindowModel` is
 * set (e.g. Codex PM / non-pi-window dispatch), only `models.main` is consulted
 * so a stale pi `.mw/window-model` is never inherited. Only values compatible
 * with `cli` qualify; returns empty value/source when neither applies. */
export declare function resolveMainModelAlias(cwd: string, cli: string, models?: Record<string, string>, options?: {
    skipWindowModel?: boolean;
}): {
    value: string;
    source: "window" | "config" | "";
};
/** The configured `main` role from .mw/dispatch.yml, or null. */
export declare function readMainModelConfig(cwd: string): string | null;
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
export declare function validateModelValue(registry: ModelRegistry | undefined, cli: string, taskProvider: string, value: string): ModelValidation;
/**
 * Three-state image capability of a model value. `"unknown"` is NOT `"no"`:
 * the caller must fail open (allow) whenever the registry cannot decide.
 */
export type ImageCapability = "yes" | "no" | "unknown";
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
export declare function modelImageCapability(registry: ModelRegistry | undefined, cli: string, provider: string, value: string): ImageCapability;
/**
 * Whether a task description references an existing image file: at least one
 * whitespace-separated token ends in an image extension, carries no glob
 * metacharacters (`*?[]`), is not a URL, and exists relative to `cwd`. The
 * caller owns the `images: no` override (it short-circuits before this).
 */
export declare function detectImageNeed(cwd: string, description: string): boolean;
/** pi's settings.json defaultModel, when the user pinned one (agent dir
 * resolution mirrors core getAgentDir(); the bundle must stay self-contained
 * and not import core config). */
export declare function settingsDefaultModel(): string | null;
/** Did the user launch pi with an explicit --model flag? */
export declare function hasCliModelFlag(): boolean;
/** Apply the configured `main` model to this window. Explicit user choices
 * always win: a --model flag or a settings.json defaultModel skips the
 * application entirely. */
export declare function applyMainModelConfig(pi: ExtensionAPI, ctx: ExtensionContext): Promise<void>;
/** Register the main-window model hooks: record the window model on
 * session_start / model_select, and apply a configured main role once per
 * session. Only the non-worker (PM/interactive) branch calls this — worker
 * windows get their model from the launcher's --model flag and must not
 * poison the inheritance file. */
export declare function registerMainWindowModel(pi: ExtensionAPI): void;
//# sourceMappingURL=dispatch-models.d.ts.map