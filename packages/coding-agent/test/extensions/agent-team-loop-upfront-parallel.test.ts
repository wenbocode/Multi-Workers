import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import type { ExtensionAPI, ExtensionContext } from "../../src/core/extensions/types.ts";
import {
	computeReadyParallelCards,
	parallelReadyReceiptLine,
	parseCardDependsOn,
} from "../../src/extensions/agent-team-loop/pm/parallel-frontier.ts";
import { PARALLEL_PLAN_PROTOCOL } from "../../src/extensions/agent-team-loop/pm/pm-orchestrator.ts";
import { replanAdmissionWithEnvelope } from "../../src/extensions/agent-team-loop/pm/replan.ts";
import {
	registerWorkerTools,
	validateContextRefs,
	windowClaimId,
} from "../../src/extensions/agent-team-loop/pm/ui-bridge.ts";
import { AckStore } from "../../src/extensions/agent-team-loop/shared/ack-store.ts";
import { IndexStore } from "../../src/extensions/agent-team-loop/shared/index-store.ts";
import { WorkerStore } from "../../src/extensions/agent-team-loop/shared/worker-store.ts";

const temporaryDirs: string[] = [];

function mkdtemp(): string {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "atl-upfront-parallel-"));
	temporaryDirs.push(dir);
	return dir;
}

afterEach(() => {
	while (temporaryDirs.length > 0) {
		const dir = temporaryDirs.pop();
		if (dir) fs.rmSync(dir, { recursive: true, force: true });
	}
});

function fakePi() {
	const tools = new Map<
		string,
		{
			name: string;
			execute: (
				id: string,
				params: unknown,
				signal: undefined,
				onUpdate: undefined,
				ctx: ExtensionContext,
			) => Promise<{ content: Array<{ type: string; text: string }> }>;
		}
	>();
	const pi = {
		registerCommand: () => {},
		registerTool: (tool: {
			name: string;
			execute: (
				id: string,
				params: unknown,
				signal: undefined,
				onUpdate: undefined,
				ctx: ExtensionContext,
			) => Promise<{ content: Array<{ type: string; text: string }> }>;
		}) => {
			tools.set(tool.name, tool);
		},
		appendEntry: () => {},
		sendUserMessage: () => {},
		sendMessage: () => {},
	} as unknown as ExtensionAPI;
	return { pi, tools };
}

function writeResearchCard(cardPath: string, opts: { key: string; evidence: string; dependsOn?: string }): void {
	const depLine = opts.dependsOn !== undefined ? `depends_on: ${opts.dependsOn}\n` : "";
	fs.writeFileSync(
		cardPath,
		[
			"type: research",
			"timeout: 30",
			...(depLine ? [depLine.trimEnd()] : []),
			`write_face: .agenticdoc/${opts.key}/${opts.evidence}`,
			"",
			"## 上下文",
			`See .agenticdoc/goal.md and .agenticdoc/${opts.key}/spec.md:1 for AC-001.`,
			"",
			"## 要求",
			"Collect independent evidence.",
			"",
			"## 交付格式",
			`Write ${opts.evidence} and report.md.`,
			"",
			"## 唯一证据文件",
			`.agenticdoc/${opts.key}/${opts.evidence}`,
			"",
			"## 写入允许面",
			`- .agenticdoc/${opts.key}/${opts.evidence}`,
			"",
			"## 写入禁止面",
			"- src/",
			"",
			"## 改动历史",
			"Initial card.",
			"",
		].join("\n"),
		"utf8",
	);
}

describe("upfront maximum-parallelism protocol and receipt hint", () => {
	it("PARALLEL_PLAN_PROTOCOL promotes the maximum-parallelism rule and stays within length cap", () => {
		const lines = PARALLEL_PLAN_PROTOCOL.split("\n");
		expect(lines[1]).toContain("最大并行铁律");
		expect(lines[1]).toContain("同轮并发调用多个 dispatch_worker");
		expect(PARALLEL_PLAN_PROTOCOL.length).toBeLessThanOrEqual(2500);
	});

	it("parseCardDependsOn handles inline arrays, comma lists, YAML block lists, and empty values", () => {
		expect(parseCardDependsOn("type: research\ndepends_on: []\n")).toEqual([]);
		expect(parseCardDependsOn("type: research\ndepends_on: [T-001, T-002-foo]\n")).toEqual(["T-001", "T-002-foo"]);
		expect(parseCardDependsOn("type: research\ndepends_on: T-001, T-002\n")).toEqual(["T-001", "T-002"]);
		expect(parseCardDependsOn("type: research\ndepends_on:\n  - T-001\n  - T-002\n## 上下文\n")).toEqual([
			"T-001",
			"T-002",
		]);
		expect(parseCardDependsOn("type: research\n## 上下文\n")).toEqual([]);
	});

	it("dispatch_worker receipt lists remaining conflict-free ready cards and clears once the batch is dispatched", async () => {
		const projectDir = mkdtemp();
		const key = "k";
		const agenticdocRoot = path.join(projectDir, ".agenticdoc");
		const keyDir = path.join(agenticdocRoot, key);
		const tasksDir = path.join(keyDir, "tasks");
		fs.mkdirSync(tasksDir, { recursive: true });
		fs.writeFileSync(path.join(agenticdocRoot, "target.yml"), "active: single\n", "utf8");
		const pad = "detail ".repeat(90);
		fs.writeFileSync(path.join(keyDir, "spec.md"), `# Spec\n\n${pad}\n\n## §3 验收标准\n- AC-001: ok\n`, "utf8");
		fs.writeFileSync(path.join(keyDir, "design.md"), `# Design\n\n${pad}\n`, "utf8");
		fs.writeFileSync(path.join(keyDir, "plan.md"), "# Plan\n", "utf8");
		fs.writeFileSync(path.join(keyDir, "pm-state.md"), `# PM State: ${key}\n\n- Phase: EXECUTE\n`, "utf8");

		const cardA = path.join(tasksDir, "T-001-a.md");
		const cardB = path.join(tasksDir, "T-002-b.md");
		const cardC = path.join(tasksDir, "T-003-c.md");
		const cardOverlap = path.join(tasksDir, "T-004-overlap.md");
		writeResearchCard(cardA, { key, evidence: "evidence/a.md", dependsOn: "[]" });
		writeResearchCard(cardB, { key, evidence: "evidence/b.md", dependsOn: "[]" });
		writeResearchCard(cardC, { key, evidence: "evidence/c.md", dependsOn: "[T-001-a]" });
		writeResearchCard(cardOverlap, { key, evidence: "evidence/a.md", dependsOn: "[]" });

		const indexStore = new IndexStore(agenticdocRoot);
		await indexStore.upsert({
			key,
			status: "active",
			phase: "EXECUTE",
			claimId: windowClaimId(),
			deps: "",
			desc: "",
			updated: new Date().toISOString(),
		});
		const workerStore = new WorkerStore(agenticdocRoot);
		const { pi, tools } = fakePi();
		registerWorkerTools(
			pi,
			workerStore,
			new AckStore(agenticdocRoot),
			indexStore,
			agenticdocRoot,
			{ key },
			projectDir,
		);
		const tool = tools.get("dispatch_worker");
		if (!tool) throw new Error("dispatch_worker not registered");
		const ctx = { hasUI: true, ui: { notify: () => {}, setWidget: () => {} } } as unknown as ExtensionContext;

		const r1 = await tool.execute(
			"id1",
			{ task_key: "t-a", type: "research", card_path: cardA, description: "Collect A." },
			undefined,
			undefined,
			ctx,
		);
		expect(computeReadyParallelCards({ projectDir, agenticdocRoot, ownerKey: key, workerStore })).toEqual([
			"T-002-b",
		]);
		const text1 = r1.content[0]?.text ?? "";
		expect(text1).toContain("Dispatched worker 't-a'");
		expect(text1).toContain("[parallel] 1 ready card(s) still undispatched (T-002-b)");
		expect(text1).not.toContain("T-003-c");
		expect(text1).not.toContain("T-004-overlap");

		const r2 = await tool.execute(
			"id2",
			{ task_key: "t-b", type: "research", card_path: cardB, description: "Collect B." },
			undefined,
			undefined,
			ctx,
		);
		const text2 = r2.content[0]?.text ?? "";
		expect(text2).toContain("Dispatched worker 't-b'");
		expect(text2).not.toContain("[parallel]");
	});

	it("stays silent in rolling mode even when multiple independent cards exist", () => {
		const projectDir = mkdtemp();
		const key = "k";
		const agenticdocRoot = path.join(projectDir, ".agenticdoc");
		const keyDir = path.join(agenticdocRoot, key);
		const tasksDir = path.join(keyDir, "tasks");
		fs.mkdirSync(tasksDir, { recursive: true });
		fs.writeFileSync(
			path.join(keyDir, "plan-mode.json"),
			JSON.stringify({ plan_mode: "rolling", plan_next: "manual", rolling_max_tasks: 5 }),
			"utf8",
		);
		writeResearchCard(path.join(tasksDir, "T-001-a.md"), { key, evidence: "evidence/a.md", dependsOn: "[]" });
		writeResearchCard(path.join(tasksDir, "T-002-b.md"), { key, evidence: "evidence/b.md", dependsOn: "[]" });

		const workerStore = new WorkerStore(agenticdocRoot);
		expect(computeReadyParallelCards({ projectDir, agenticdocRoot, ownerKey: key, workerStore })).toEqual([]);
		expect(parallelReadyReceiptLine({ projectDir, agenticdocRoot, ownerKey: key, workerStore })).toBe("");
	});

	it("excludes cards superseded by an applied non-schedule replan from ready frontier", () => {
		const projectDir = mkdtemp();
		const key = "k";
		const agenticdocRoot = path.join(projectDir, ".agenticdoc");
		const keyDir = path.join(agenticdocRoot, key);
		const tasksDir = path.join(keyDir, "tasks");
		const replanDir = path.join(keyDir, "evidence", "replan");
		fs.mkdirSync(tasksDir, { recursive: true });
		fs.mkdirSync(replanDir, { recursive: true });

		writeResearchCard(path.join(tasksDir, "T-002b-old.md"), { key, evidence: "evidence/old.md", dependsOn: "[]" });
		writeResearchCard(path.join(tasksDir, "T-002c-new.md"), { key, evidence: "evidence/new.md", dependsOn: "[]" });
		fs.writeFileSync(
			path.join(replanDir, "issue-1.json"),
			JSON.stringify({
				id: "issue-1",
				state: "applied",
				source: { task: "T-002b-old", status: "unstarted", card: "tasks/t-002b-old.md" },
				plan: { action: "narrow", units: [{ id: "T-002c-new", depends_on: [] }] },
			}),
			"utf8",
		);

		const workerStore = new WorkerStore(agenticdocRoot);
		expect(computeReadyParallelCards({ projectDir, agenticdocRoot, ownerKey: key, workerStore })).toEqual([
			"T-002c-new",
		]);
	});

	it("validates L0 context_refs strictly under .agenticdoc/<key>/evidence/ with cap 5", () => {
		const projectDir = mkdtemp();
		const key = "k";
		const agenticdocRoot = path.join(projectDir, ".agenticdoc");
		const evDir = path.join(agenticdocRoot, key, "evidence", "build");
		fs.mkdirSync(evDir, { recursive: true });
		for (let i = 0; i < 6; i++) {
			fs.writeFileSync(path.join(evDir, `e${i}.md`), `ok ${i}\n`, "utf8");
		}
		fs.writeFileSync(path.join(agenticdocRoot, key, "spec.md"), "spec\n", "utf8");

		const ok = validateContextRefs(agenticdocRoot, key, [
			"evidence/build/e0.md",
			`.agenticdoc/${key}/evidence/build/e0.md`,
			"evidence/build/e1.md",
		]);
		expect(ok).toEqual({
			ok: true,
			refs: [`.agenticdoc/${key}/evidence/build/e0.md`, `.agenticdoc/${key}/evidence/build/e1.md`],
		});

		expect(validateContextRefs(agenticdocRoot, key, ["evidence/build/missing.md"]).ok).toBe(false);
		expect(validateContextRefs(agenticdocRoot, key, ["evidence/../spec.md"]).ok).toBe(false);
		expect(validateContextRefs(agenticdocRoot, key, ["/abs/file.md"]).ok).toBe(false);
		expect(
			validateContextRefs(
				agenticdocRoot,
				key,
				Array.from({ length: 6 }, (_, i) => `evidence/build/e${i}.md`),
			).ok,
		).toBe(false);
	});

	it("resolves upstream_runs for non-SDD keys (without spec.md) when card declares depends_on", async () => {
		const projectDir = mkdtemp();
		const key = "mw-lite-k";
		const agenticdocRoot = path.join(projectDir, ".agenticdoc");
		const keyDir = path.join(agenticdocRoot, key);
		const tasksDir = path.join(keyDir, "tasks");
		const w1Dir = path.join(keyDir, "workers", "t1");
		fs.mkdirSync(tasksDir, { recursive: true });
		fs.mkdirSync(w1Dir, { recursive: true });

		writeResearchCard(path.join(tasksDir, "T-001-prep.md"), { key, evidence: "evidence/a.md", dependsOn: "[]" });
		writeResearchCard(path.join(tasksDir, "T-002-run.md"), {
			key,
			evidence: "evidence/b.md",
			dependsOn: "[T-001-prep]",
		});
		const runId = "t1@2026-12-13T01:00:00Z";
		fs.writeFileSync(path.join(w1Dir, "task.md"), "type: research\ncard_path: tasks/T-001-prep.md\n", "utf8");
		fs.writeFileSync(
			path.join(w1Dir, "run.json"),
			JSON.stringify({ run_id: runId, owner_key: key, task_key: "t1", status: "done" }),
			"utf8",
		);
		const workerStore = new WorkerStore(agenticdocRoot);
		await workerStore.upsert({
			taskKey: "t1",
			status: "done",
			cli: "pi",
			provider: "timi",
			model: "",
			taskPath: path.join(w1Dir, "task.md"),
			dispatchedAt: "2026-12-13T01:00:00Z",
			updatedAt: "2026-12-13T01:01:00Z",
		});

		// No spec.md, no scope-review.json, no evidence/replan, no failed rows.
		const adm = replanAdmissionWithEnvelope(projectDir, key, "t2", "tasks/T-002-run.md", "", false);
		expect(adm.reason).toBeUndefined();
		expect(adm.envelope?.upstreamRuns).toEqual([{ card: "T-001-prep", run_id: runId }]);
	});
});
