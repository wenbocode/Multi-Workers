import * as fs from "node:fs";
import { tmpdir } from "node:os";
import * as path from "node:path";
import { afterEach, expect, it } from "vitest";
import {
	buildWorkerFactPack,
	extractSummaryHeader,
	extractTraceFacts,
} from "../../src/extensions/agent-team-loop/shared/fact-pack.ts";

const roots: string[] = [];

function write(file: string, content: string): void {
	fs.mkdirSync(path.dirname(file), { recursive: true });
	fs.writeFileSync(file, content, "utf8");
}

function makeProject(withGit: boolean): string {
	const root = fs.mkdtempSync(path.join(tmpdir(), "mw-fact-pack-"));
	roots.push(root);
	fs.mkdirSync(path.join(root, ".agenticdoc", "alpha"), { recursive: true });
	if (withGit) fs.mkdirSync(path.join(root, ".git"), { recursive: true });
	return root;
}

afterEach(() => {
	for (const root of roots.splice(0)) fs.rmSync(root, { recursive: true, force: true });
});

it("extracts last non-placeholder 4-keyword Summary across append-only retries and respects VERDICT first line", () => {
	const appended = [
		"## Summary",
		"任务未产出可解析输出，见 trace.log。",
		"---",
		"VERDICT=PASS",
		"## Summary",
		"- 结论: 完成参数校验修复",
		"- 验收: pytest test_a.py -> exit=0 (12 passed)",
		"- 遗留/风险: 无",
		"- 未验证: 无",
		"",
		"## 改动细节",
		"Lots of long detail...",
	].join("\n");

	const parsed = extractSummaryHeader(appended);
	expect(parsed.complete).toBe(true);
	expect(parsed.hasCaveats).toBe(false);
	expect(parsed.fields.conclusion).toBe("完成参数校验修复");
	expect(parsed.fields.verification).toContain("exit=0");
	expect(parsed.sections.some((s) => s.title === "改动细节")).toBe(true);
});

it("flags YELLOW on missing keywords or non-empty caveats/unverified, never silent GREEN", () => {
	const missingKeys = extractSummaryHeader("## Summary\n- 结论: Done\n");
	expect(missingKeys.complete).toBe(false);
	expect(missingKeys.missingKeys).toEqual(["验收", "遗留/风险", "未验证"]);

	const withCaveats = extractSummaryHeader(
		[
			"## Summary",
			"- 结论: 主路径通过",
			"- 验收: cmd -> exit=0",
			"- 遗留/风险: 跳过负例 X",
			"- 未验证: 真机未跑",
		].join("\n"),
	);
	expect(withCaveats.complete).toBe(true);
	expect(withCaveats.hasCaveats).toBe(true);
});

it("extracts trace.log keywords with exact line numbers and preserves real write surface with and without Git", () => {
	const nonGitRoot = makeProject(false);
	const docRoot = path.join(nonGitRoot, ".agenticdoc");
	const taskDir = path.join(docRoot, "alpha", "workers", "t-01");
	const srcA = path.join(nonGitRoot, "src", "feature.ts");
	write(
		path.join(taskDir, "output.md"),
		[
			"## Summary",
			"- 结论: 实现 feature 路径",
			"- 验收: node check.js -> exit=0 (ok)",
			"- 遗留/风险: 无",
			"- 未验证: 无",
			"",
			"## 详细过程",
			"VERY_LONG_DETAIL_THAT_MUST_NOT_BE_DUMPED_VERBATIM ".repeat(40),
		].join("\n"),
	);
	write(
		path.join(taskDir, "trace.log"),
		[
			"[START] 2026-12-19T00:00:00Z task=t-01 type=coding phases=-",
			`[WRITE_FILE] path=${srcA}`,
			"[CLAIMS] 2026-12-19T00:01:00Z claims=2 closed=2 partial=0 unverified=0 fetches=2",
			"[END] 2026-12-19T00:01:05Z exit=0 elapsed=65s tools=6 phases=-",
		].join("\n"),
	);
	write(path.join(docRoot, "alpha", "dev-summary.md"), "# Dev Summary\n");

	const nonGitPack = buildWorkerFactPack({
		projectDir: nonGitRoot,
		agenticdocRoot: docRoot,
		key: "alpha",
		taskKey: "t-01",
		taskDir,
		status: "done",
	});
	expect(nonGitPack.triage).toBe("GREEN");
	expect(nonGitPack.changedFiles).toEqual(["src/feature.ts"]);
	expect(nonGitPack.gitDiffHint).toBeUndefined();
	expect(nonGitPack.text).toContain("[changed_files] (1): src/feature.ts");
	expect(nonGitPack.text).not.toContain("[git_diff]");
	expect(nonGitPack.text).not.toContain("VERY_LONG_DETAIL_THAT_MUST_NOT_BE_DUMPED_VERBATIM");
	expect(nonGitPack.text).toContain("[drill-down]");
	expect(nonGitPack.text).toContain("详细过程 L7-");
	expect(nonGitPack.text).toContain("dev-summary.md");

	// In a Git repo, real changed_files AND git diff shortcut coexist.
	fs.mkdirSync(path.join(nonGitRoot, ".git"), { recursive: true });
	const gitPack = buildWorkerFactPack({
		projectDir: nonGitRoot,
		agenticdocRoot: docRoot,
		key: "alpha",
		taskKey: "t-01",
		taskDir,
		status: "done",
	});
	expect(gitPack.changedFiles).toEqual(["src/feature.ts"]);
	expect(gitPack.gitDiffHint).toBe("git diff -- src/feature.ts");
	expect(gitPack.text).toContain("[changed_files] (1): src/feature.ts");
	expect(gitPack.text).toContain("[git_diff] git diff -- src/feature.ts");
});

it("escalates to RED on failed status / errors and YELLOW on unresolved writes or open claims with line pointers", () => {
	const trace = [
		"[START] 2026-12-19T00:00:00Z task=t-02 type=coding phases=-",
		"[WRITE_FILE] path=src/a.ts",
		"[WRITE_UNRESOLVED] pattern=redirect target=$OUT",
		"[TOOL_ERR] 2026-12-19T00:00:10Z bash exit 1",
		"[CLAIMS] 2026-12-19T00:00:20Z claims=3 closed=2 partial=0 unverified=1 fetches=4",
		"[ERROR] 2026-12-19T00:00:30Z unhandled crash",
		"[END] 2026-12-19T00:00:31Z exit=1 elapsed=31s tools=4 phases=-",
	].join("\n");
	const facts = extractTraceFacts(trace);
	expect(facts.changedFiles).toEqual(["src/a.ts"]);
	expect(facts.unresolvedWrites).toHaveLength(1);
	expect(facts.unresolvedWrites[0]?.line).toBe(3);
	expect(facts.toolErrors[0]?.line).toBe(4);
	expect(facts.claims?.unverified).toBe(1);
	expect(facts.errors[0]?.line).toBe(6);
	expect(facts.end?.exit).toBe(1);

	const root = makeProject(false);
	const docRoot = path.join(root, ".agenticdoc");
	const taskDir = path.join(docRoot, "alpha", "workers", "t-02");
	write(
		path.join(taskDir, "output.md"),
		"## Summary\n- 结论: Failed\n- 验收: pytest -> exit=1\n- 遗留/风险: 未完成\n- 未验证: AC-002\n",
	);
	write(path.join(taskDir, "trace.log"), trace);
	const pack = buildWorkerFactPack({
		projectDir: root,
		agenticdocRoot: docRoot,
		key: "alpha",
		taskKey: "t-02",
		taskDir,
		status: "failed",
	});
	expect(pack.triage).toBe("RED");
	expect(pack.text).toContain("[write_unresolved] L3:");
	expect(pack.text).toContain("errs=L6,L4");
});
