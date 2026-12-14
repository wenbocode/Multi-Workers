import { spawnSync } from "node:child_process";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { buildPmRolePrompt } from "../../src/extensions/agent-team-loop/pm/pm-orchestrator.ts";
import {
	buildUeBuildPromptSection,
	computeUeBuildTargetId,
	createUeBuildNotifyState,
	ENV_UE_BUILD_DIR,
	formatUeBuildAlert,
	formatUeBuildAlerts,
	takeNewUeBuildReceipts,
	UE_BUILD_PROMPT_MARKER,
	type UeBuildReceipt,
} from "../../src/extensions/agent-team-loop/pm/ue-build-notify.ts";

describe("ue-build-notify", () => {
	let tmpDir: string;
	let brokerDir: string;
	let ctrlDir: string;
	let gameDir: string;
	let engineDir: string;
	let prevEnv: string | undefined;

	beforeEach(() => {
		tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "mw-ue-build-notify-"));
		brokerDir = path.join(tmpDir, "broker");
		ctrlDir = path.join(tmpDir, "ctrl");
		gameDir = path.join(tmpDir, "Game");
		engineDir = path.join(tmpDir, "Engine");
		fs.mkdirSync(path.join(ctrlDir, ".agenticdoc"), { recursive: true });
		fs.mkdirSync(gameDir, { recursive: true });
		fs.mkdirSync(engineDir, { recursive: true });
		fs.writeFileSync(
			path.join(ctrlDir, ".agenticdoc", "target.yml"),
			[
				"active: dual",
				"dual:",
				`  game: '${gameDir}'`,
				`  engine: '${engineDir}'`,
				"  toolchain:",
				"    build_editor: 'echo ok'",
				"",
			].join("\n"),
			"utf8",
		);
		prevEnv = process.env[ENV_UE_BUILD_DIR];
		process.env[ENV_UE_BUILD_DIR] = brokerDir;
	});

	afterEach(() => {
		if (prevEnv === undefined) delete process.env[ENV_UE_BUILD_DIR];
		else process.env[ENV_UE_BUILD_DIR] = prevEnv;
		fs.rmSync(tmpDir, { recursive: true, force: true });
	});

	function writeReceipt(receipt: UeBuildReceipt): void {
		const doneDir = path.join(brokerDir, receipt.target_id, "done");
		fs.mkdirSync(doneDir, { recursive: true });
		fs.writeFileSync(path.join(doneDir, `${receipt.batch_id}.json`), `${JSON.stringify(receipt, null, 2)}\n`, "utf8");
	}

	it("matches Python ue_build.compute_target_id byte-for-byte", () => {
		const tsId = computeUeBuildTargetId(gameDir, engineDir, "build_editor");
		const mwDir = path.resolve(import.meta.dirname, "../../../multi-workers");
		const script = [
			"import sys",
			`sys.path.insert(0, ${JSON.stringify(mwDir)})`,
			"import ue_build",
			`print(ue_build.compute_target_id(${JSON.stringify(gameDir)}, ${JSON.stringify(engineDir)}, 'build_editor'))`,
		].join("\n");
		const res = spawnSync("python", ["-c", script], { encoding: "utf8" });
		expect(res.status).toBe(0);
		expect(tsId).toBe(res.stdout.trim());
	});

	it("delivers only new receipts for watched key and persists dedup across restarts", () => {
		const targetId = computeUeBuildTargetId(gameDir, engineDir, "build_editor");
		// Pre-existing receipt before window opens should be baselined, not replayed.
		writeReceipt({
			batch_id: "b-old",
			target_id: targetId,
			toolchain: "build_editor",
			keys: ["key-a"],
			ok: true,
			exit_code: 0,
			error_line_count: 0,
			errors_file: null,
			run_dir: "/tmp/old",
			reason: null,
			started_at: "2026-12-12T00:00:00Z",
			finished_at: "2026-12-12T00:01:00Z",
			seconds: 10,
		});

		const state = createUeBuildNotifyState();
		expect(takeNewUeBuildReceipts(ctrlDir, "key-a", state)).toEqual([]);

		// New receipts: one for another key (ignored), one for key-a (delivered).
		writeReceipt({
			batch_id: "b-other",
			target_id: targetId,
			toolchain: "build_editor",
			keys: ["key-b"],
			ok: true,
			exit_code: 0,
			error_line_count: 0,
			errors_file: null,
			run_dir: "/tmp/other",
			reason: null,
			started_at: "2026-12-12T00:02:00Z",
			finished_at: "2026-12-12T00:03:00Z",
			seconds: 12,
		});
		writeReceipt({
			batch_id: "b-new",
			target_id: targetId,
			toolchain: "build_editor",
			keys: ["key-a", "key-c"],
			ok: false,
			exit_code: 6,
			error_line_count: 2,
			errors_file: "/tmp/new/errors.txt",
			run_dir: "/tmp/new",
			reason: "toolchain-failed",
			started_at: "2026-12-12T00:04:00Z",
			finished_at: "2026-12-12T00:05:00Z",
			seconds: 25,
		});

		const delivered = takeNewUeBuildReceipts(ctrlDir, "key-a", state);
		expect(delivered.map((r) => r.batch_id)).toEqual(["b-new"]);
		const msg = formatUeBuildAlert(delivered[0]);
		expect(msg).toContain("b-new");
		expect(msg).toContain("FAIL");
		expect(msg).toContain("/tmp/new");
		expect(msg).toContain("errors.txt");

		// Second poll in same session does not duplicate.
		expect(takeNewUeBuildReceipts(ctrlDir, "key-a", state)).toEqual([]);

		// Simulated restart loads persisted ack file and still does not replay b-new,
		// while a batch completed while the window was closed IS delivered.
		writeReceipt({
			batch_id: "b-after-restart",
			target_id: targetId,
			toolchain: "build_editor",
			keys: ["key-a"],
			ok: true,
			exit_code: 0,
			error_line_count: 0,
			errors_file: null,
			run_dir: "/tmp/after",
			reason: null,
			started_at: "2026-12-12T00:06:00Z",
			finished_at: "2026-12-12T00:07:00Z",
			seconds: 8,
		});
		const restarted = createUeBuildNotifyState();
		const afterRestart = takeNewUeBuildReceipts(ctrlDir, "key-a", restarted);
		expect(afterRestart.map((r) => r.batch_id)).toEqual(["b-after-restart"]);
	});

	it("injects dual ue-build prompt section idempotently and skips non-dual projects", () => {
		const section = buildUeBuildPromptSection(ctrlDir);
		expect(section).not.toBeNull();
		expect(section).toContain(UE_BUILD_PROMPT_MARKER);
		expect(section).toContain("mw ue-build submit");
		expect(section).toContain("build_editor");

		const agenticdocRoot = path.join(ctrlDir, ".agenticdoc");
		const once = buildPmRolePrompt("BASE", agenticdocRoot, "key-a");
		expect(once).toContain(UE_BUILD_PROMPT_MARKER);
		expect(once.split(UE_BUILD_PROMPT_MARKER).length).toBe(2);

		// Idempotent when called again on the already-injected prompt.
		const twice = buildPmRolePrompt(once, agenticdocRoot, "key-a");
		expect(twice.split(UE_BUILD_PROMPT_MARKER).length).toBe(2);

		// Non-dual (single) workspace receives no ue-build prompt block.
		const singleDir = path.join(tmpDir, "single");
		fs.mkdirSync(path.join(singleDir, ".agenticdoc"), { recursive: true });
		expect(buildUeBuildPromptSection(singleDir)).toBeNull();
		const singlePrompt = buildPmRolePrompt("BASE", path.join(singleDir, ".agenticdoc"), "key-a");
		expect(singlePrompt).not.toContain(UE_BUILD_PROMPT_MARKER);
	});

	it("isolates baselines and coalesced batch notifications per key and joins alerts into one message", () => {
		const targetId = computeUeBuildTargetId(gameDir, engineDir, "build_editor");
		// Historical receipt for key-b exists before either window initializes.
		writeReceipt({
			batch_id: "b-hist-b",
			target_id: targetId,
			toolchain: "build_editor",
			keys: ["key-b"],
			ok: true,
			exit_code: 0,
			error_line_count: 0,
			errors_file: null,
			run_dir: "/tmp/hist-b",
			reason: null,
			started_at: "2026-12-13T00:00:00Z",
			finished_at: "2026-12-13T00:01:00Z",
			seconds: 5,
		});

		// Window A initializes first and creates its own per-key ack file.
		const stateA = createUeBuildNotifyState();
		expect(takeNewUeBuildReceipts(ctrlDir, "key-a", stateA)).toEqual([]);

		// Window B opens/reloads later: must NOT replay b-hist-b just because Window A wrote an ack file.
		const stateB = createUeBuildNotifyState();
		expect(takeNewUeBuildReceipts(ctrlDir, "key-b", stateB)).toEqual([]);

		// A new coalesced batch covering both key-a and key-b arrives: BOTH windows receive it independently.
		writeReceipt({
			batch_id: "b-shared",
			target_id: targetId,
			toolchain: "build_editor",
			keys: ["key-a", "key-b"],
			ok: true,
			exit_code: 0,
			error_line_count: 0,
			errors_file: null,
			run_dir: "/tmp/shared",
			reason: null,
			started_at: "2026-12-14T00:00:00Z",
			finished_at: "2026-12-14T00:01:00Z",
			seconds: 9,
		});
		writeReceipt({
			batch_id: "b-only-b",
			target_id: targetId,
			toolchain: "build_editor",
			keys: ["key-b"],
			ok: true,
			exit_code: 0,
			error_line_count: 0,
			errors_file: null,
			run_dir: "/tmp/only-b",
			reason: null,
			started_at: "2026-12-14T00:02:00Z",
			finished_at: "2026-12-14T00:03:00Z",
			seconds: 7,
		});

		const gotA = takeNewUeBuildReceipts(ctrlDir, "key-a", stateA);
		expect(gotA.map((r) => r.batch_id)).toEqual(["b-shared"]);

		const gotB = takeNewUeBuildReceipts(ctrlDir, "key-b", stateB);
		expect(gotB.map((r) => r.batch_id)).toEqual(["b-shared", "b-only-b"]);
		const combined = formatUeBuildAlerts(gotB);
		expect(combined.split("\n")).toHaveLength(2);
		expect(combined).toContain("b-shared");
		expect(combined).toContain("b-only-b");
	});
});
