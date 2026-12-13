import { createHash } from "node:crypto";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { resolveWorkspaceConfig } from "../shared/target-config.ts";

export const ENV_UE_BUILD_DIR = "MW_UE_BUILD_DIR";
export const UE_BUILD_PROMPT_MARKER = "[mw ue-build] 合并构建队列";

export interface UeBuildReceipt {
	batch_id: string;
	target_id: string;
	toolchain: string;
	keys: string[];
	ok: boolean;
	exit_code: number;
	error_line_count: number;
	errors_file: string | null;
	run_dir: string;
	reason: string | null;
	started_at: string;
	finished_at: string;
	seconds: number;
}

function normTargetPath(raw: string | null | undefined): string {
	if (!raw) return "";
	let resolved: string;
	try {
		resolved = fs.realpathSync.native(raw);
	} catch {
		resolved = path.resolve(raw);
	}
	resolved = resolved.replace(/\\/g, "/").replace(/\/+$/, "");
	if (process.platform === "win32" || (resolved.length >= 2 && resolved[1] === ":")) {
		resolved = resolved.toLowerCase();
	}
	return resolved;
}

/** Deterministic 16-hex target id matching Python `ue_build.compute_target_id`. */
export function computeUeBuildTargetId(
	gameRoot: string,
	engineRoot: string | null | undefined,
	toolchain: string,
): string {
	const payload = `${normTargetPath(gameRoot)}|${normTargetPath(engineRoot)}|${toolchain.trim()}`;
	return createHash("sha256").update(payload, "utf8").digest("hex").slice(0, 16);
}

export function ueBuildBaseDir(): string {
	const override = process.env[ENV_UE_BUILD_DIR]?.trim();
	if (override) return override;
	const localApp = process.env.LOCALAPPDATA?.trim();
	if (localApp) return path.join(localApp, "mw", "ue-build");
	return path.join(os.homedir(), ".mw", "ue-build");
}

function ackFilePath(controlRoot: string): string {
	return path.join(controlRoot, ".mw", "ue-build-notified.json");
}

function receiptKey(receipt: UeBuildReceipt): string {
	return `${receipt.target_id}:${receipt.batch_id}`;
}

function parseReceipt(filePath: string): UeBuildReceipt | null {
	try {
		const raw = JSON.parse(fs.readFileSync(filePath, "utf8")) as Record<string, unknown>;
		if (
			typeof raw.batch_id !== "string" ||
			typeof raw.target_id !== "string" ||
			typeof raw.toolchain !== "string" ||
			!Array.isArray(raw.keys) ||
			typeof raw.ok !== "boolean"
		) {
			return null;
		}
		return {
			batch_id: raw.batch_id,
			target_id: raw.target_id,
			toolchain: raw.toolchain,
			keys: raw.keys.filter((k): k is string => typeof k === "string"),
			ok: raw.ok,
			exit_code: typeof raw.exit_code === "number" ? raw.exit_code : raw.ok ? 0 : 1,
			error_line_count: typeof raw.error_line_count === "number" ? raw.error_line_count : 0,
			errors_file: typeof raw.errors_file === "string" ? raw.errors_file : null,
			run_dir: typeof raw.run_dir === "string" ? raw.run_dir : "",
			reason: typeof raw.reason === "string" ? raw.reason : null,
			started_at: typeof raw.started_at === "string" ? raw.started_at : "",
			finished_at: typeof raw.finished_at === "string" ? raw.finished_at : "",
			seconds: typeof raw.seconds === "number" ? raw.seconds : 0,
		};
	} catch {
		return null;
	}
}

function listReceiptsForControl(controlRoot: string): UeBuildReceipt[] {
	let config: ReturnType<typeof resolveWorkspaceConfig>;
	try {
		config = resolveWorkspaceConfig(controlRoot);
	} catch {
		return [];
	}
	if (config.mode !== "dual" || !config.gameRoot) return [];
	const toolchains = Object.keys(config.toolchain ?? {});
	if (toolchains.length === 0) return [];
	const base = ueBuildBaseDir();
	const out: UeBuildReceipt[] = [];
	for (const tc of toolchains) {
		const tid = computeUeBuildTargetId(config.gameRoot, config.engineRoot, tc);
		const doneDir = path.join(base, tid, "done");
		let files: string[];
		try {
			files = fs.readdirSync(doneDir);
		} catch {
			continue;
		}
		for (const file of files) {
			if (!file.endsWith(".json")) continue;
			const parsed = parseReceipt(path.join(doneDir, file));
			if (parsed) out.push(parsed);
		}
	}
	out.sort((a, b) => {
		const cmp = a.finished_at.localeCompare(b.finished_at);
		return cmp !== 0 ? cmp : a.batch_id.localeCompare(b.batch_id);
	});
	return out;
}

export interface UeBuildNotifyState {
	initialized: boolean;
	seen: Set<string>;
}

export function createUeBuildNotifyState(): UeBuildNotifyState {
	return { initialized: false, seen: new Set<string>() };
}

function loadAcked(controlRoot: string): Set<string> | null {
	try {
		const raw = JSON.parse(fs.readFileSync(ackFilePath(controlRoot), "utf8")) as unknown;
		if (!Array.isArray(raw)) return null;
		return new Set(raw.filter((v): v is string => typeof v === "string"));
	} catch {
		return null;
	}
}

function saveAcked(controlRoot: string, seen: Set<string>): void {
	const target = ackFilePath(controlRoot);
	fs.mkdirSync(path.dirname(target), { recursive: true });
	const tmp = `${target}.tmp.${process.pid}`;
	fs.writeFileSync(tmp, `${JSON.stringify([...seen].sort(), null, 2)}\n`, "utf8");
	fs.renameSync(tmp, target);
}

/**
 * Scan dual UE build `done/` receipts for `watchKey` and return any new
 * receipts not yet delivered. First call without a persisted ack file records
 * existing history as baseline (no replay); subsequent calls return only newly
 * completed batches and persist their ids.
 */
export function takeNewUeBuildReceipts(
	controlRoot: string,
	watchKey: string | null | undefined,
	state: UeBuildNotifyState,
): UeBuildReceipt[] {
	if (!state.initialized) {
		state.initialized = true;
		const persisted = loadAcked(controlRoot);
		if (persisted) {
			for (const id of persisted) state.seen.add(id);
		} else {
			for (const r of listReceiptsForControl(controlRoot)) {
				state.seen.add(receiptKey(r));
			}
			if (state.seen.size > 0) {
				try {
					saveAcked(controlRoot, state.seen);
				} catch {
					// Transient write failure — keep process-local baseline.
				}
			}
		}
	}
	if (!watchKey) return [];
	const all = listReceiptsForControl(controlRoot);
	const fresh: UeBuildReceipt[] = [];
	for (const r of all) {
		if (!r.keys.includes(watchKey)) continue;
		const id = receiptKey(r);
		if (state.seen.has(id)) continue;
		state.seen.add(id);
		fresh.push(r);
	}
	if (fresh.length > 0) {
		try {
			saveAcked(controlRoot, state.seen);
		} catch {
			// Best-effort persistence; process-local `seen` still prevents duplicates.
		}
	}
	return fresh;
}

export function formatUeBuildAlert(receipt: UeBuildReceipt): string {
	const verdict = receipt.ok ? "PASS" : "FAIL";
	const keys = receipt.keys.join(",");
	const detailParts = [`exit=${receipt.exit_code}`, `errors=${receipt.error_line_count}`, `${receipt.seconds}s`];
	if (receipt.reason) detailParts.push(`reason=${receipt.reason}`);
	const loc = receipt.run_dir ? ` — run_dir: ${receipt.run_dir}` : "";
	const errHint = !receipt.ok && receipt.errors_file ? `（errors: ${receipt.errors_file}）` : "";
	return `[mw ue-build] 批次 ${receipt.batch_id}（toolchain=${receipt.toolchain}，keys=${keys}）${verdict}（${detailParts.join("，")}）${loc}${errHint}`;
}

/**
 * Dual-mode PM prompt section teaching the PM to submit UE builds through the
 * coalescing `mw ue-build` queue instead of manually waiting or running UBT
 * concurrently. Returns null outside dual mode.
 */
export function buildUeBuildPromptSection(controlRoot: string): string | null {
	let config: ReturnType<typeof resolveWorkspaceConfig>;
	try {
		config = resolveWorkspaceConfig(controlRoot);
	} catch {
		return null;
	}
	if (config.mode !== "dual" || !config.gameRoot) return null;
	const toolchains = Object.keys(config.toolchain ?? {});
	const tcHint = toolchains.length > 0 ? toolchains.join(", ") : "<toolchain>";
	const exampleTc = toolchains[0] ?? "<toolchain>";
	return [
		UE_BUILD_PROMPT_MARKER,
		`当前为 dual 模式（多 key 共享同一物理游戏/引擎根）。需要触发 UE 编译/构建时，不要人工干等共享 Engine 释放，也不要并发直跑 UBT 或派发构建 worker；统一通过合并构建队列异步提交：`,
		`- 异步入队（立刻返回，自动合并进 active/next 双槽，起跑前自动检测 UnrealEditor.exe）：\`mw ue-build submit --project "${config.controlRoot}" --key <key> --toolchain ${exampleTc} --json\``,
		`- 查看排队与完成状态：\`mw ue-build status --project "${config.controlRoot}" --toolchain ${exampleTc} --json\`（已配置 toolchain：${tcHint}）`,
		`- 完成通知：构建结束后，本 PM 窗口的后台巡检会自动推送 \`[mw ue-build]\` 终态回执（含 PASS/FAIL、run_dir 与 errors.txt）唤醒会话，无需轮询。`,
	].join("\n");
}
