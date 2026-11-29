/**
 * dispatch-card-read-paths.test.ts — mw-dispatch-card-read-paths (AC-001..AC-003)
 * and mw-dispatch-read-list-coverage (AC-001, AC-003, AC-004).
 *
 * A read-only role ordered to read a path that does not exist burns its whole
 * run. The fixtures are trimmed copies of the real pair that motivated the
 * first key: the RenderPerformance `m0-analysis-data-contract` review card
 * T-008 (three evidence paths written wrong; the worker ran 38.8 minutes and
 * produced nothing) and its corrected successor T-009 (1.6 minutes). The
 * read-list sentences are the cards' own text.
 *
 * Pinned here:
 * 1. the pure judgement names exactly the two anchored wrong paths of T-008
 *    (the third, a bare name, resolves inside the key directory) and nothing
 *    of T-009;
 * 2. through the real `dispatch_worker` tool: a review card with a missing read
 *    target is refused with `dispatch-card-paths` before any task dir or queue
 *    row exists; the same text as a coding card dispatches and the receipt
 *    carries the advisory line;
 * 3. precision negatives never count as gaps;
 * 4. a capped workspace scan stops disproving abbreviated paths but never an
 *    anchored one (the first key's gate was vacuous on a large workspace);
 * 5. a list written under a line-ending colon is judged like an inline one;
 * 6. declared outputs, `$` placeholders and prose-opened anchors are not
 *    targets; a bare name resolves inside the key directory.
 */

import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import type { ExtensionAPI, ExtensionContext } from "../../src/core/extensions/types.ts";
import {
	type DispatchCardGate,
	readDispatchCard,
	readPathsReceiptLine,
	registerWorkerTools,
} from "../../src/extensions/agent-team-loop/pm/ui-bridge.ts";
import { AckStore } from "../../src/extensions/agent-team-loop/shared/ack-store.ts";
import {
	type ReadPathOptions,
	readPathItem,
	readPathsMissing,
} from "../../src/extensions/agent-team-loop/shared/dispatch-card.ts";
import { IndexStore } from "../../src/extensions/agent-team-loop/shared/index-store.ts";
import { WorkerStore } from "../../src/extensions/agent-team-loop/shared/worker-store.ts";

const KEY = "rp-data-contract";
const temporaryDirs: string[] = [];

afterEach(() => {
	while (temporaryDirs.length > 0) {
		const dir = temporaryDirs.pop();
		if (dir) fs.rmSync(dir, { recursive: true, force: true });
	}
});

/** The files the corrected T-009 card orders the worker to read. */
const T009_INPUTS = [
	"spec.md",
	"design.md",
	"evidence-requirement.md",
	"artifacts/examples/real-ai-provider.json",
	"artifacts/data-contract.md",
	"artifacts/contract-validation.md",
	"artifacts/sources.local.json",
	"artifacts/schemas/analysis.schema.json",
	"artifacts/tools/validate_contract.py",
	"evidence/real-ai-mapping.md",
	"evidence/runs/T-007/05-binding-table.txt",
	"evidence/runs/T-007/10-f001-negative-matrix.txt",
	"evidence/runs/T-007/20-final-cli-matrix.txt",
	"evidence/pm-t007-acceptance-2026-11-26.md",
	"workers/data-contract-acceptance-t004/report.md",
	"workers/data-contract-f001-binding-t007/report.md",
];

/** `<tmp>` is projectDir and `<tmp>/.agenticdoc` is agenticdocRoot (the real
 * layout: the control tree is a subdirectory of the workspace, so the workspace
 * scan — which skips `.agenticdoc` — does not see the key's evidence; the key
 * dir is a scan root of its own, as in production). The key dir carries T-009's
 * evidence tree: 17 files. */
function fixture(): { projectDir: string; agenticdocRoot: string; keyDir: string; options: ReadPathOptions } {
	const projectDir = mkdtemp();
	const agenticdocRoot = path.join(projectDir, ".agenticdoc");
	fs.mkdirSync(agenticdocRoot);
	fs.writeFileSync(path.join(agenticdocRoot, "target.yml"), "active: single\n");
	fs.writeFileSync(path.join(agenticdocRoot, "goal.md"), "# Project Goal\n\nfixture\n");
	fs.mkdirSync(path.join(projectDir, "docs"), { recursive: true });
	fs.writeFileSync(path.join(projectDir, "docs", "task-replanning.md"), "fixture\n");
	const keyDir = path.join(agenticdocRoot, KEY);
	fs.mkdirSync(path.join(keyDir, "tasks"), { recursive: true });
	for (const rel of T009_INPUTS) {
		const file = path.join(keyDir, rel);
		fs.mkdirSync(path.dirname(file), { recursive: true });
		fs.writeFileSync(file, "fixture\n");
	}
	fs.writeFileSync(path.join(keyDir, "workers/data-contract-f001-binding-t007/output.md"), "fixture\n");
	// The key's phase documentation (spec tier): the docs gate runs after the card
	// gate, so a card that passes the card gate reaches it and must clear it too.
	fs.writeFileSync(
		path.join(keyDir, "spec.md"),
		[
			"# spec",
			"",
			"## 0. Goal Alignment",
			"",
			"预期收益：让只读 worker 在派发前就拿到真实存在的证据路径。",
			"| 项目 | 内容 |",
			"| --- | --- |",
			"| 目标 | 派发前点名不存在的读取路径 |",
			"| 相邻工作 | 交付格式校验不属于本 key |",
			"",
			"## 1. Requirements",
			"",
			"- AC-001: review 卡缺读取路径时在写入前被拒绝。",
			"- AC-002: 正确的卡正常派发。",
			"",
			"## 2. Scope",
			"",
			"只校验读取清单；不扫全文；coding 卡只告警。本段仅为满足派发的阶段文档门禁而存在，不是本测试的对象。".repeat(
				6,
			),
			"",
		].join("\n"),
	);
	return {
		projectDir,
		agenticdocRoot,
		keyDir,
		options: { bases: [projectDir, agenticdocRoot, keyDir], scanRoots: [projectDir], keyDir, ownerKey: KEY },
	};
}

function mkdtemp(): string {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "mwd-read-paths-"));
	temporaryDirs.push(dir);
	return dir;
}

/** Options without the key-directory scan root (documents the behaviour the
 * first key had on any uncapped workspace). */
function withoutKeyDir(options: ReadPathOptions): ReadPathOptions {
	const copy = { ...options };
	delete copy.keyDir;
	return copy;
}

function write(projectDir: string, rel: string): void {
	const file = path.join(projectDir, rel);
	fs.mkdirSync(path.dirname(file), { recursive: true });
	fs.writeFileSync(file, "fixture\n");
}

/** `count` source files under the project root, outside `.agenticdoc/`. */
function fillWorkspace(fx: ReturnType<typeof fixture>, count: number): void {
	for (let i = 0; i < count; i++) write(fx.projectDir, path.join("packages", "demo", "src", `mod${i}`, `file${i}.ts`));
}

/** A scan budget above the key directory's 17 files (that scan stays
 * conclusive) and below the workspace's file count once `fillWorkspace` ran. */
const CAPPED_AT = 20;

// ── the real cards' read lists (trimmed, sentences verbatim) ────────────────

const T008_CONTEXT = [
	"- 共同锚点是 `.agenticdoc/goal.md`；本 key 的范围与判据见 `spec.md:58`–`63`、`design.md:114`–`155`、`evidence-requirement.md:34`–`38`。原 4 AC / 6 VC / 6 FLOW 共 16 项冻结不变。",
	"- T-007 已交付 F-001 修复并 done/acked。PM 原位复跑 109 项 unittest OK，结论见 `evidence/pm-t007-acceptance-2026-11-26.md`。",
	"- `achieved.md`、QG 报告、PASS、签收、DONE 目前都不存在，这是**顺序事实**：它们应在本次独立复核之后生成。",
].join("\n");

const T008_READ_LIST =
	"2. 必须亲自 read（不是引用 PM 转述）：`spec.md:58`、`design.md:114`、`evidence-requirement.md:34`、`artifacts/examples/real-ai-provider.json`、`evidence/runs/T-007/05-binding-table.txt`、`evidence/pm-t007-acceptance-2026-11-26.md`、`workers/data-contract-acceptance-t004/report.md`、`workers/data-contract-f001-binding-t007/output.md` 与 `report.md`、`artifacts/README.md`、`evidence/contract-validation.md`、`artifacts/schemas/analysis.schema.json`、`artifacts/tools/validate_contract.py:1995` 附近的绑定实现，以及 `sources.local.json`。明确区分「PM 已读/已跑」与「本次亲自读到」。";

const T009_READ_LIST =
	"4. 必须亲自 read（不是引用 PM 转述）：`spec.md:58`、`design.md:114`、`evidence-requirement.md:34`、`artifacts/examples/real-ai-provider.json`、`artifacts/data-contract.md`、`artifacts/contract-validation.md`、`artifacts/sources.local.json`、`artifacts/schemas/analysis.schema.json`、`artifacts/tools/validate_contract.py`（含 `_verify_statement_bindings` 附近）、`evidence/real-ai-mapping.md`、`evidence/runs/T-007/05-binding-table.txt`、`evidence/runs/T-007/10-f001-negative-matrix.txt`、`evidence/runs/T-007/20-final-cli-matrix.txt`、`evidence/pm-t007-acceptance-2026-11-26.md`、`workers/data-contract-acceptance-t004/report.md`、`workers/data-contract-f001-binding-t007/report.md`。明确区分「PM 已读/已跑」与「本次亲自读到」。";

/** T-009's context describes the three wrong paths it corrected; describing a
 * path that is NOT the right one is legitimate and must not be judged. */
const T009_CONTEXT = `${T008_CONTEXT}\n- 前驱卡片三处路径笔误已更正（见 \`evidence/pm-t008-path-correction-2026-11-26.md\`）：\`artifacts/data-contract.md\`（不是 \`artifacts/README.md\`）、\`artifacts/contract-validation.md\`（不是 \`evidence/contract-validation.md\`）、\`artifacts/sources.local.json\`（不是仓库根的 \`sources.local.json\`）。`;

/** The same wrong paths as a block list: the anchor's colon ends the line and
 * the list items follow (indented under the numbered anchor item, a blank line
 * in between — the layout a PM agent writes). */
const T008_BLOCK_LIST = [
	"2. 必须亲自 read（不是引用 PM 转述）：",
	"",
	"   - `spec.md:58`、`design.md:114`",
	"   - `artifacts/README.md`（含 `_verify_statement_bindings` 附近）",
	"   - `evidence/contract-validation.md:12-20`",
	"   - `artifacts/examples/real-ai-provider.json`",
	"",
	"3. 把结论写入 `evidence/after-list.md`，引用 `artifacts/not-in-the-list.md`。",
].join("\n");

const T008_GAPS = ["card-path:要求:artifacts/readme.md", "card-path:要求:evidence/contract-validation.md"];

const WRITE_FACE = [
	"## 写入允许面",
	"",
	`- \`${KEY}/workers/data-contract-independent-review/**\``,
	"",
	"## 写入禁止面",
	"",
	"- 上述框架终态自动产物以外的一切路径。",
	"",
].join("\n");

function reviewCard(type: "review" | "coding", context: string, readList: string): string {
	return [
		`type: ${type}`,
		"timeout: 1800",
		"",
		"# independent-review",
		"",
		"## 上下文",
		"",
		context,
		"",
		"## 要求",
		"",
		"1. 只用只读工具 read/find/grep/ls。",
		readList,
		"4. 给出独立质量结论 pass / fix / reopen 及理由。",
		"",
		WRITE_FACE,
		"## 验收命令",
		"",
		"- 只读复核，不执行命令。",
		"",
		"## 审计目标",
		"",
		"- 独立判断原 16 项判据是否都有可追溯证据。",
		"",
		"## 未覆盖面声明",
		"",
		"- 不重跑 unittest/CLI。",
		"",
		"## 交付格式",
		"",
		'- 唯一有效交付是 `worker_file` 以 `mode: "write"` 写入的非空 `report.md`。',
		"",
		"## 改动历史",
		"",
		"- 本卡只修复交付缺陷与路径笔误。",
		"",
	].join("\n");
}

const T008 = reviewCard("review", T008_CONTEXT, T008_READ_LIST);
const T009 = reviewCard("review", T009_CONTEXT, T009_READ_LIST);

// ── 1. gold pair: the pure judgement ────────────────────────────────────────

describe("dispatch card read paths (pure judgement)", () => {
	it("gold: names exactly the two anchored wrong paths of T-008", () => {
		const fx = fixture();
		// `sources.local.json` is T-008's third wrong path: a bare name whose file
		// lives in `<key>/artifacts/`. It resolves inside the key directory, so it
		// is not a dead target; the two paths that state a wrong location are.
		expect(readPathsMissing(T008, fx.options).map(readPathItem)).toEqual(T008_GAPS);
	});

	it("gold: the corrected T-009 card has no gap, including the wrong paths it describes", () => {
		const fx = fixture();
		fs.writeFileSync(path.join(fx.keyDir, "evidence/pm-t008-path-correction-2026-11-26.md"), "fixture\n");
		expect(readPathsMissing(T009, fx.options)).toEqual([]);
	});

	it("a card that orders nothing to read yields no gap", () => {
		const fx = fixture();
		expect(readPathsMissing("## 上下文\n\n参考 `artifacts/README.md`。", fx.options)).toEqual([]);
	});
});

// ── 3. precision negatives ──────────────────────────────────────────────────

describe("dispatch card read paths (precision)", () => {
	it("never counts these as gaps", () => {
		const fx = fixture();
		const card = [
			"type: review",
			"",
			"## 上下文",
			"",
			"必须读：`https://example.invalid/a.md`、`has space/a.md`、`artifacts/*.json`、`type_extra_patterns.review`、`gates.pending`、`AC-001..004`、`T-007`、`spec.md:58`、`design.md:114-155`、`artifacts/tools/validate_contract.py:1995`、`shared/file-lock.ts`、`mw.py`、`output.md`、`report.md`。",
			"需要先阅读：`.agenticdoc/goal.md:1`。",
			"read: `docs/task-replanning.md`, `evidence/runs/T-007/05-binding-table.txt` and `spec.md`. Then compare with `artifacts/missing-after-sentence-end.md`.",
			"read-only: `artifacts/not-a-read-list.md` is not an anchor.",
			"",
			"## 交付格式",
			"",
			"- 写入 `evidence/planned-output.md`。",
			"",
			"## 写入允许面",
			"",
			`- \`${KEY}/workers/review-run/**\``,
			"",
			"## 写入禁止面",
			"",
			"- 其它路径。",
			"",
			"## 验收命令",
			"",
			"- 无。",
			"",
			"## 审计目标",
			"",
			"- 审计目标段。读取：`workers/review-run/report.md`、`evidence/planned-output.md`、`artifacts/README.md`。",
			"",
			"## 未覆盖面声明",
			"",
			"- 无。",
			"",
			"## 改动历史",
			"",
			"- 无。",
			"",
		].join("\n");
		// `shared/file-lock.ts` and `mw.py` exist only under a package directory:
		// the suffix / basename resolution must find them.
		const pkg = path.join(fx.projectDir, "packages", "demo", "src", "shared");
		fs.mkdirSync(pkg, { recursive: true });
		fs.writeFileSync(path.join(pkg, "file-lock.ts"), "fixture\n");
		fs.writeFileSync(path.join(fx.projectDir, "packages", "demo", "mw.py"), "fixture\n");
		expect(readPathsMissing(card, fx.options)).toEqual([{ section: "审计目标", path: "artifacts/readme.md" }]);
	});

	it("an absolute path keeps the case it was written in (reported as-is)", () => {
		const fx = fixture();
		// A card-written absolute path on a drive this test never creates: the gap
		// carries the case the card wrote, not `not-there.md` (a case-sensitive
		// file system must be stat'ed as-is; Windows cannot tell the two stat
		// calls apart, so the existence half of the rule is not asserted here).
		const missing = `${process.platform === "win32" ? "Z:" : ""}/definitely-missing/Upper-Case.md`;
		expect(readPathsMissing(["## 上下文", "", `必须读：\`${missing}\`。`].join("\n"), fx.options)).toEqual([
			{ section: "上下文", path: missing },
		]);
	});
});

// ── 4. capped workspace scan ────────────────────────────────────────────────

describe("dispatch card read paths (capped workspace scan)", () => {
	it("capped: an anchored missing path is still refused, an abbreviated one is not", () => {
		const fx = fixture();
		fillWorkspace(fx, CAPPED_AT + 1);
		const pkg = path.join(fx.projectDir, "packages", "demo", "src", "shared");
		fs.mkdirSync(pkg, { recursive: true });
		fs.writeFileSync(path.join(pkg, "file-lock.ts"), "fixture\n");
		const card = ["## 上下文", "", "必须读：`artifacts/README.md`、`shared/file-lock.ts`、`no-such-file.md`。"].join(
			"\n",
		);
		// Complete scans: the suffix resolves, the bare name is disproved.
		expect(readPathsMissing(card, fx.options).map(readPathItem)).toEqual([
			"card-path:上下文:artifacts/readme.md",
			"card-path:上下文:no-such-file.md",
		]);
		// Workspace scan capped: `no-such-file.md` may hide among the unindexed
		// files, so it is not refused. `artifacts/README.md` names a directory of
		// the key dir: its absence under every base is a stat, not a search.
		expect(readPathsMissing(card, { ...fx.options, scanEntryCap: CAPPED_AT }).map(readPathItem)).toEqual([
			"card-path:上下文:artifacts/readme.md",
		]);
	});

	it("capped: the T-008 card is still refused and the corrected T-009 card is not", () => {
		const fx = fixture();
		fillWorkspace(fx, CAPPED_AT + 1);
		fs.writeFileSync(path.join(fx.keyDir, "evidence/pm-t008-path-correction-2026-11-26.md"), "fixture\n");
		const capped = { ...fx.options, scanEntryCap: CAPPED_AT };
		expect(readPathsMissing(T008, capped).map(readPathItem)).toEqual(T008_GAPS);
		expect(readPathsMissing(T009, capped)).toEqual([]);
	});

	it("capped: `.tmp/` is not scanned", () => {
		const fx = fixture();
		for (const rel of [".tmp/a/b.md", ".tmp/a/c.md", ".tmp/d.md"]) write(fx.projectDir, rel);
		const card = ["## 上下文", "", "必须读：`no-such-file.md`。"].join("\n");
		// Without the key dir (17 files, more than this budget) so that the
		// workspace scan alone decides: with `.tmp/` in it the scan would cap and
		// the name could not be disproved.
		expect(readPathsMissing(card, { ...withoutKeyDir(fx.options), scanEntryCap: 3 }).map(readPathItem)).toEqual([
			"card-path:上下文:no-such-file.md",
		]);
	});
});

// ── 5. block lists under a line-ending colon ────────────────────────────────

describe("dispatch card read paths (block lists)", () => {
	it("judges visible required reads and leaves examples, prohibitions and siblings alone", () => {
		const fx = fixture();
		const card = [
			"## 要求",
			"```markdown",
			"Read: `example-only.md`",
			"<!-- unclosed inside the example",
			"```",
			"> ~~~",
			"> Read: `quoted-example.md`",
			"> ~~~",
			"Do not read: `private.md`",
			"不要读：`private-cn.md`",
			"Read: `artifacts/data-contract.md`; Do not read: `inline-private.md`",
			"- 必读：",
			"  - `artifacts/data-contract.md`",
			"  - `artifacts/README.md`",
			"- `generated-later.md` 会在后续生成。",
		].join("\n");
		expect(readPathsMissing(card, fx.options).map(readPathItem)).toEqual(["card-path:要求:artifacts/readme.md"]);
	});

	it("rechecks abbreviated paths after files are created or deleted", () => {
		const fx = fixture();
		const root = fx.options.scanRoots[0];
		const folder = path.join(root, "late-evidence");
		fs.mkdirSync(folder);
		const file = path.join(folder, "late-input.md");
		const card = "## 要求\nRead: `late-input.md`";
		expect(readPathsMissing(card, fx.options)).toHaveLength(1);
		fs.writeFileSync(file, "new evidence");
		expect(readPathsMissing(card, fx.options)).toEqual([]);
		fs.unlinkSync(file);
		expect(readPathsMissing(card, fx.options)).toHaveLength(1);
	});

	it("keeps literal inline punctuation and resumes after a quoted fence", () => {
		const fx = fixture();
		const card = [
			"## 要求",
			"> ```markdown",
			"> Read: `quoted-example.md`",
			"",
			"An example uses `<!--` in an inline code span.",
			"Read: `evidence/a;b.md`",
		].join("\n");
		expect(readPathsMissing(card, fx.options).map(readPathItem)).toEqual(["card-path:要求:evidence/a;b.md"]);
	});

	it("block: list items under a line-ending colon are judged; the list ends at a shallower sibling", () => {
		const fx = fixture();
		expect(
			readPathsMissing(reviewCard("review", T008_CONTEXT, T008_BLOCK_LIST), fx.options).map(readPathItem),
		).toEqual(T008_GAPS);
	});

	it("block: blank lines may precede the list; the list ends at a blank line or a non-list line", () => {
		const fx = fixture();
		const loose = [
			"必须亲自 read：",
			"",
			"- `artifacts/data-contract.md`",
			"- `artifacts/README.md`",
			"",
			"之后引用 `artifacts/after-blank.md`。",
		];
		const tight = ["必须亲自 read：", "- `artifacts/README.md`", "下一段引用 `artifacts/after-paragraph.md`。"];
		for (const lines of [loose, tight]) {
			expect(readPathsMissing(["## 上下文", "", ...lines].join("\n"), fx.options).map(readPathItem)).toEqual([
				"card-path:上下文:artifacts/readme.md",
			]);
		}
	});

	it("block: a line that opens with a backtick continues the sentence", () => {
		const fx = fixture();
		const card = ["## 上下文", "", "必须读：", "`artifacts/README.md`、`artifacts/data-contract.md`。"].join("\n");
		expect(readPathsMissing(card, fx.options).map(readPathItem)).toEqual(["card-path:上下文:artifacts/readme.md"]);
	});

	it("block: an item's inline anchor is not counted twice", () => {
		const fx = fixture();
		// The item is taken by the block; the outer scan must not judge it again.
		const card = [
			"## 上下文",
			"",
			"必须亲自 read：",
			"",
			"- `artifacts/data-contract.md`",
			"- 参考：`artifacts/README.md`",
		].join("\n");
		expect(readPathsMissing(card, fx.options).map(readPathItem)).toEqual(["card-path:上下文:artifacts/readme.md"]);
	});

	it("block: a line after an anchor with no list is still scanned", () => {
		const fx = fixture();
		const card = [
			"## 上下文",
			"",
			"必须读：",
			"下一段引用 `artifacts/data-contract.md`；参考：`artifacts/README.md`。",
		].join("\n");
		expect(readPathsMissing(card, fx.options).map(readPathItem)).toEqual(["card-path:上下文:artifacts/readme.md"]);
	});

	it("block: the corrected list in block form has no gap", () => {
		const fx = fixture();
		const card = reviewCard(
			"review",
			T009_CONTEXT,
			[
				"4. 必须亲自 read（不是引用 PM 转述）：",
				"",
				"- `artifacts/data-contract.md`",
				"- `artifacts/contract-validation.md`",
				"- `artifacts/sources.local.json`",
			].join("\n"),
		);
		fs.writeFileSync(path.join(fx.keyDir, "evidence/pm-t008-path-correction-2026-11-26.md"), "fixture\n");
		expect(readPathsMissing(card, fx.options)).toEqual([]);
	});
});

// ── 6. precision of the coverage key ────────────────────────────────────────

describe("dispatch card read paths (precision: declared outputs, placeholders, anchors, case, key dir)", () => {
	it("every backticked path of an output line is a declared output", () => {
		const fx = fixture();
		const card = [
			"## 上下文",
			"",
			"必须读：`evidence/second.md`、`evidence/first.md`。",
			"",
			"## 交付格式",
			"",
			"- 写入 `evidence/first.md` 与 `evidence/second.md`。",
		].join("\n");
		expect(readPathsMissing(card, fx.options)).toEqual([]);
	});

	it("a `$` placeholder is not a path", () => {
		const fx = fixture();
		const card = [
			"## 上下文",
			"",
			"必须读：`$PROJECT/docs/x.md`、`$" + "{KEY}/workers/x/report.md`、`artifacts/README.md`。",
		].join("\n");
		expect(readPathsMissing(card, fx.options).map(readPathItem)).toEqual(["card-path:上下文:artifacts/readme.md"]);
	});

	it("an inline list must open with a backtick (an opening bracket may precede it)", () => {
		const fx = fixture();
		const card = [
			"## 上下文",
			"",
			// No list: a question; a compound-word / noun anchor whose path is an
			// incidental mention. The fourth IS a list introduced by prose: the
			// documented cost of the rule is that it is not judged. (A compound word
			// followed directly by a backticked path is still judged: 0 of the 326
			// review / research cards of the corpus, so it is not excluded.)
			"Open questions: is `artifacts/README.md` the right file?",
			"- 不重跑（review 角色无 bash）：证据见 `artifacts/README.md`。",
			"- 独立重跑（只读命令，允许在仓库内执行）：目标 5 套聚焦测试，含 `artifacts/README.md` 的静态检查。",
			"- 必须读：第 2 节的 `artifacts/README.md`。",
			"- 必须读：（`artifacts/README.md`）",
		].join("\n");
		expect(readPathsMissing(card, fx.options).map(readPathItem)).toEqual(["card-path:上下文:artifacts/readme.md"]);
	});

	it("a relative path is stat'ed as written before it is lower-cased", () => {
		const fx = fixture();
		write(fx.keyDir, "Docs/Mixed-Case.md");
		const card = ["## 上下文", "", "必须读：`Docs/Mixed-Case.md`、`Docs/Not-There.md`。"].join("\n");
		// The gap carries the lower-case form; on a case-sensitive file system the
		// first token exists only in its written case (Windows cannot tell).
		expect(readPathsMissing(card, fx.options).map(readPathItem)).toEqual(["card-path:上下文:docs/not-there.md"]);
	});

	it("a bare name resolves inside the key directory, which the workspace scan never sees", () => {
		const fx = fixture();
		write(fx.keyDir, "evidence/checks/ac001-derived-book.log");
		// A card of the first follow-up review: the logs it may read are named
		// bare, under a directory named just before the list.
		const card = [
			"## 上下文",
			"",
			"关于 `evidence/checks/`，可读取日志：",
			"",
			"- `ac001-derived-book.log`（7 passed）",
			"- `ac002-no-such.log`",
		].join("\n");
		expect(readPathsMissing(card, fx.options).map(readPathItem)).toEqual(["card-path:上下文:ac002-no-such.log"]);
		// Without the key dir as a scan root the real file looks missing too: the
		// false refusal the first key's gate carried on any uncapped workspace.
		expect(readPathsMissing(card, withoutKeyDir(fx.options)).map(readPathItem)).toEqual([
			"card-path:上下文:ac001-derived-book.log",
			"card-path:上下文:ac002-no-such.log",
		]);
	});
});

// ── 2. the real dispatch_worker tool ────────────────────────────────────────

interface ToolDouble {
	execute: (
		id: string,
		params: unknown,
		signal: undefined,
		onUpdate: undefined,
		ctx: ExtensionContext,
	) => Promise<{ content: Array<{ type: string; text: string }> }>;
}

function fakeCtx(): ExtensionContext {
	return { hasUI: false, ui: { notify: () => {}, setWidget: () => {} } } as unknown as ExtensionContext;
}

function setup(): {
	projectDir: string;
	agenticdocRoot: string;
	keyDir: string;
	store: WorkerStore;
	tool: ToolDouble;
	cardPath: (name: string) => string;
} {
	const fx = fixture();
	const store = new WorkerStore(fx.agenticdocRoot);
	const tools = new Map<string, ToolDouble>();
	const pi = {
		registerTool: (tool: { name: string } & ToolDouble) => {
			tools.set(tool.name, tool);
		},
		appendEntry: () => {},
		sendUserMessage: () => {},
		sendMessage: () => {},
	} as unknown as ExtensionAPI;
	registerWorkerTools(
		pi,
		store,
		new AckStore(fx.agenticdocRoot),
		new IndexStore(fx.agenticdocRoot),
		fx.agenticdocRoot,
		{ key: KEY },
		fx.projectDir,
	);
	const tool = tools.get("dispatch_worker");
	if (!tool) throw new Error("dispatch_worker not registered");
	return {
		projectDir: fx.projectDir,
		agenticdocRoot: fx.agenticdocRoot,
		keyDir: fx.keyDir,
		store,
		tool,
		cardPath: (name: string) => {
			const block = name.includes("block");
			fs.writeFileSync(
				path.join(fx.keyDir, "tasks", name),
				name.startsWith("T-009")
					? T009
					: reviewCard(
							name.startsWith("coding") ? "coding" : "review",
							T008_CONTEXT,
							block ? T008_BLOCK_LIST : T008_READ_LIST,
						),
			);
			// card_path is repo-root relative: the control tree is `.agenticdoc/` under projectDir.
			return `.agenticdoc/${KEY}/tasks/${name}`;
		},
	};
}

async function dispatch(fx: ReturnType<typeof setup>, params: Record<string, unknown>): Promise<string> {
	const result = await fx.tool.execute("id", params, undefined, undefined, fakeCtx());
	return result.content[0]?.text ?? "";
}

describe("dispatch card read paths (dispatch_worker gate)", () => {
	it("gate: a review card with a missing read target is refused before any side effect", async () => {
		const fx = setup();
		const cardPath = fx.cardPath("T-008-independent-review.md");
		const text = await dispatch(fx, {
			task_key: "review-t008",
			key: KEY,
			card_path: cardPath,
			description: "Independently review tasks/T-008-independent-review.md. Record findings in report.md.",
		});
		expect(text).toContain("[dispatch-card-paths] dispatch refused");
		expect(text).toContain("card-path:要求:artifacts/readme.md");
		expect(text).toContain("card-path:要求:evidence/contract-validation.md");
		// The bare third path lives in `<key>/artifacts/`: not named.
		expect(text).not.toContain("sources.local.json");
		expect(text).toContain("nothing was written");
		expect(fs.existsSync(path.join(fx.keyDir, "workers", "review-t008"))).toBe(false);
		expect(fx.store.readAll()).toEqual([]);
	});

	it("gate: the corrected review card dispatches and its receipt has no read-path line", async () => {
		const fx = setup();
		fs.writeFileSync(path.join(fx.keyDir, "evidence", "pm-t008-path-correction-2026-11-26.md"), "fixture\n");
		const cardPath = fx.cardPath("T-009-independent-review.md");
		const text = await dispatch(fx, {
			task_key: "review-t009",
			key: KEY,
			card_path: cardPath,
			description: "Independently review tasks/T-009-independent-review.md. Record findings in report.md.",
		});
		expect(text).toContain("Dispatched worker 'review-t009'");
		expect(text).not.toContain("[read-paths]");
		expect(fs.existsSync(path.join(fx.keyDir, "workers", "review-t009", "task.md"))).toBe(true);
	});

	it("gate: the same text as a coding card dispatches with the advisory line", async () => {
		const fx = setup();
		const cardPath = fx.cardPath("coding-same-text.md");
		const text = await dispatch(fx, {
			task_key: "coding-same",
			key: KEY,
			card_path: cardPath,
			description: "Implement tasks/coding-same-text.md. Record changes in output.md.",
		});
		expect(text).toContain("Dispatched worker 'coding-same'");
		expect(text).toContain(
			`[read-paths] advisory: the card orders paths that do not exist warnings=[${T008_GAPS.join(", ")}]`,
		);
	});

	it("gate: a review card whose read list is a block is refused before any side effect", async () => {
		const fx = setup();
		const text = await dispatch(fx, {
			task_key: "review-block",
			key: KEY,
			card_path: fx.cardPath("block-T-008.md"),
			description: "Independently review tasks/block-T-008.md. Record findings in report.md.",
		});
		expect(text).toContain("[dispatch-card-paths] dispatch refused");
		expect(text).toContain(`missing=[${T008_GAPS.join(", ")}]`);
		// The paragraph after the list is not part of it.
		expect(text).not.toContain("after-list.md");
		expect(fs.existsSync(path.join(fx.keyDir, "workers", "review-block"))).toBe(false);
		expect(fx.store.readAll()).toEqual([]);
	});

	it("gate: the block list as a coding card dispatches with the advisory line", async () => {
		const fx = setup();
		const text = await dispatch(fx, {
			task_key: "coding-block",
			key: KEY,
			card_path: fx.cardPath("coding-block-T-008.md"),
			description: "Implement tasks/coding-block-T-008.md. Record changes in output.md.",
		});
		expect(text).toContain("Dispatched worker 'coding-block'");
		expect(text).toContain(
			`[read-paths] advisory: the card orders paths that do not exist warnings=[${T008_GAPS.join(", ")}]`,
		);
	});

	it("readDispatchCard records the gaps as a fact; the receipt follows the role", () => {
		const fx = fixture();
		const file = path.join(fx.keyDir, "tasks", "T-008-independent-review.md");
		fs.writeFileSync(file, T008);
		const judged = readDispatchCard({
			cardPath: file,
			ownerKey: KEY,
			agenticdocRoot: fx.agenticdocRoot,
			projectDir: fx.projectDir,
		});
		// The single judgement point stays neutral: the card's own `type:` header
		// is not necessarily the role the dispatch resolved.
		expect(judged.ok).toBe(true);
		expect(judged.readPathGaps).toEqual(T008_GAPS);
		expect(readPathsReceiptLine(judged, "review")).toBe("");
		expect(readPathsReceiptLine(judged, "coding")).toContain("[read-paths] advisory");
		const ok: DispatchCardGate = {
			ok: true,
			code: "dispatch-card",
			resolvedPath: file,
			missing: [],
			headerPath: "tasks/x.md",
			sha256: "",
			sections: { context: "", requirements: "", deliverables: "", extras: [] },
			claims: [],
			caps: null,
			warnings: [],
			claimsDeclared: false,
		};
		expect(readPathsReceiptLine(ok, "coding")).toBe("");
	});

	it("gate: the verdict follows the RESOLVED role, not the card's own type header", async () => {
		const fx = setup();
		// A review card dispatched explicitly as coding: not a strict role, so
		// the dispatch proceeds and the receipt carries the advisory line.
		const asCoding = await dispatch(fx, {
			task_key: "review-card-as-coding",
			key: KEY,
			card_path: fx.cardPath("T-008-independent-review.md"),
			type: "coding",
			description: "Implement tasks/T-008-independent-review.md. Record changes in output.md.",
		});
		expect(asCoding).toContain("Dispatched worker 'review-card-as-coding' (type: coding");
		expect(asCoding).toContain("[read-paths] advisory");

		// A coding card dispatched explicitly as review: a strict role, so the
		// same gaps refuse before any write.
		const asReview = await dispatch(fx, {
			task_key: "coding-card-as-review",
			key: KEY,
			card_path: fx.cardPath("coding-same-text.md"),
			type: "review",
			description: "Independently review tasks/coding-same-text.md. Record findings in report.md.",
		});
		expect(asReview).toContain("[dispatch-card-paths] dispatch refused");
		expect(asReview).toContain("card-path:要求:artifacts/readme.md");
		expect(fs.existsSync(path.join(fx.keyDir, "workers", "coding-card-as-review"))).toBe(false);
	});

	it("gate: a partition named root resolves suffix and bare-name read targets", async () => {
		const fx = setup();
		// Partition mode with one named root. The named root, parent and partition
		// all live OUTSIDE the control tree, so the control scan cannot see the file:
		// it resolves only when the named root itself is a scan root. The card names
		// a file that exists only under the named root, once with its root prefix
		// omitted and once as a bare name; review is a strict role, so a wrong
		// refusal here would be `dispatch-card-paths`, not an advisory.
		const q = (p: string) => `'${p.replace(/\\/g, "/")}'`;
		const outside = mkdtemp();
		const parent = path.join(outside, "parent-proj");
		const partition = path.join(outside, "partition-shard");
		const sdk = path.join(outside, "named-sdk");
		fs.mkdirSync(partition, { recursive: true });
		fs.mkdirSync(path.join(sdk, "pkg", "schemas"), { recursive: true });
		fs.writeFileSync(path.join(sdk, "pkg", "schemas", "analysis.schema.json"), "{}\n");
		fs.writeFileSync(
			path.join(fx.agenticdocRoot, "target.yml"),
			[
				"active: partition",
				"partition:",
				`  parent: ${q(parent)}`,
				`  partition: ${q(partition)}`,
				"  roots:",
				`    sdk: ${q(sdk)}`,
				"",
			].join("\n"),
		);
		const card = reviewCard(
			"review",
			"- Goal `.agenticdoc/goal.md:1`；命名根 `sdk` 下的契约文件，对照 `docs/task-replanning.md:1`。",
			"2. 必须亲自 read：`schemas/analysis.schema.json`、`analysis.schema.json`。",
		);
		fs.writeFileSync(path.join(fx.keyDir, "tasks", "review-named-root.md"), card);
		const receipt = await dispatch(fx, {
			task_key: "review-named-root",
			key: KEY,
			card_path: `.agenticdoc/${KEY}/tasks/review-named-root.md`,
			description: "Independently review tasks/review-named-root.md. Record findings in report.md.",
		});
		expect(receipt).toContain("Dispatched worker 'review-named-root' (type: review");
		expect(receipt).not.toContain("dispatch-card-paths");
		expect(receipt).not.toContain("[read-paths]");
	});

	it("gate: a frozen card's read-path refusal names the scope-review refresh command", async () => {
		const fx = setup();
		const cardPath = fx.cardPath("T-008-independent-review.md");
		const request = (taskKey: string) => ({
			task_key: taskKey,
			key: KEY,
			card_path: cardPath,
			description: "Independently review tasks/T-008-independent-review.md. Record findings in report.md.",
		});
		const before = await dispatch(fx, request("review-unfrozen"));
		expect(before).toContain("[dispatch-card-paths] dispatch refused");
		expect(before).not.toContain("scope-review.json freezes");

		fs.writeFileSync(
			path.join(fx.keyDir, "scope-review.json"),
			JSON.stringify({
				cards: { "tasks/T-008-independent-review.md": { verdict: "approve", sha256: "old" } },
			}),
		);
		const after = await dispatch(fx, request("review-frozen"));
		// Everything before the added line is byte-identical to the unfrozen case.
		expect(after.startsWith(before)).toBe(true);
		expect(after).toContain("scope-review.json freezes that card");
		expect(after).toContain(
			`mw scope-review --project ${fx.projectDir} --key ${KEY} --approve-card tasks/T-008-independent-review.md`,
		);
		expect(after).toContain("refresh the frozen sha256");
		expect(fs.existsSync(path.join(fx.keyDir, "workers", "review-frozen"))).toBe(false);
	});
});
