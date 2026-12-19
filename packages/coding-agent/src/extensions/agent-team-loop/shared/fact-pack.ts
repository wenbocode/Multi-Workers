import * as fs from "node:fs";
import * as path from "node:path";
import { readLastProductSection, readOutputSections } from "./output-sections.ts";

export const WORKER_SUMMARY_HEAD_MARKER = "[mw] 输出头部摘要契约";

export const WORKER_SUMMARY_HEAD_GUIDANCE = [
	`${WORKER_SUMMARY_HEAD_MARKER}：最终交付正文头部（若有 VERDICT=/TASKS= 机读首行，紧跟其后）固定提供简短 ## Summary 小节，包含四个关键字：`,
	"- 结论: <一句话交付结果>",
	"- 验收: <验收命令> -> exit=<码> (<可观察结果>)",
	"- 遗留/风险: 无 | <具体遗留或降级项>",
	"- 未验证: 无 | <未验证项>",
].join("\n");

export interface TraceLineRef {
	line: number;
	text: string;
}

export interface TraceClaims {
	claims: number;
	closed: number;
	partial: number;
	unverified: number;
	fetches: number;
}

export interface TraceEnd {
	exit: number;
	elapsed?: string;
	tools?: number;
}

export interface TraceFacts {
	totalLines: number;
	changedFiles: string[];
	metaFiles: string[];
	unresolvedWrites: TraceLineRef[];
	claims?: TraceClaims;
	end?: TraceEnd;
	toolErrors: TraceLineRef[];
	errors: TraceLineRef[];
	timeouts: TraceLineRef[];
	checkpoints: TraceLineRef[];
}

export interface OutputSectionIndex {
	title: string;
	startLine: number;
	endLine: number;
}

export interface SummaryHeaderFields {
	conclusion?: string;
	verification?: string;
	caveats?: string;
	unverified?: string;
}

export interface SummaryHeaderResult {
	complete: boolean;
	missingKeys: string[];
	hasCaveats: boolean;
	fields: SummaryHeaderFields;
	fallbackSnippet?: string;
	sections: OutputSectionIndex[];
}

export type TriageLevel = "GREEN" | "YELLOW" | "RED";

export interface WorkerFactPack {
	triage: TriageLevel;
	reasons: string[];
	summary: SummaryHeaderResult;
	trace: TraceFacts;
	changedFiles: string[];
	gitDiffHint?: string;
	text: string;
}

const NONE_VALUES = new Set(["", "无", "none", "n/a", "na", "-", "—", "nil", "暂无"]);
const WRITE_FILE_RE = /^\[WRITE_FILE\][ \t]+path=(.+?)[ \t]*$/;
const WRITE_UNRESOLVED_RE = /^\[WRITE_UNRESOLVED\][ \t]+(.+)$/;
const CLAIMS_RE =
	/^\[CLAIMS\]\s+(?:\S+\s+)?claims=(\d+)\s+closed=(\d+)\s+partial=(\d+)\s+unverified=(\d+)\s+fetches=(\d+)/;
const END_RE = /^\[END\]\s+\S+\s+exit=(\d+)(?:\s+elapsed=(\S+))?(?:\s+tools=(\d+))?/;
const HIGH_RISK_FILE_RE =
	/(?:^|\/)(?:test|tests|__tests__)\/|\.(?:test|spec)\.[a-z0-9]+$|(?:^|\/)(?:index|types|protocol|contract|schema|guard|gate|auth|lock|state)[^/]*\.[a-z0-9]+$/i;
const MAX_FALLBACK_CHARS = 600;
const MAX_LISTED_FILES = 20;
const MAX_ERROR_REFS = 5;

function isNoneValue(value: string | undefined): boolean {
	if (!value) return true;
	const normalized = value
		.trim()
		.replace(/^[`'"（(]+|[`'"）)。.;；]+$/g, "")
		.toLowerCase();
	return NONE_VALUES.has(normalized);
}

function isAgenticdocPath(filePath: string): boolean {
	const parts = filePath.replace(/\\/g, "/").split("/");
	return parts.includes(".agenticdoc");
}

function normalizeDisplayPath(filePath: string, projectDir: string): string {
	const raw = filePath.trim();
	if (!raw) return raw;
	try {
		const resolvedProject = path.resolve(projectDir);
		const resolvedFile = path.isAbsolute(raw) ? path.resolve(raw) : path.resolve(resolvedProject, raw);
		const rel = path.relative(resolvedProject, resolvedFile);
		if (rel && !rel.startsWith("..") && !path.isAbsolute(rel)) {
			return rel.replace(/\\/g, "/");
		}
	} catch {
		// Keep raw path when normalization fails.
	}
	return raw.replace(/\\/g, "/");
}

/** Deterministic keyword scan of worker `trace.log` with 1-based line references. */
export function extractTraceFacts(traceText: string, projectDir = ""): TraceFacts {
	const lines = traceText ? traceText.split(/\r?\n/) : [];
	const changedSet = new Set<string>();
	const metaSet = new Set<string>();
	const unresolvedWrites: TraceLineRef[] = [];
	const toolErrors: TraceLineRef[] = [];
	const errors: TraceLineRef[] = [];
	const timeouts: TraceLineRef[] = [];
	const checkpoints: TraceLineRef[] = [];
	let claims: TraceClaims | undefined;
	let end: TraceEnd | undefined;

	for (let i = 0; i < lines.length; i++) {
		const raw = lines[i] ?? "";
		const trimmed = raw.trim();
		if (!trimmed) continue;
		const lineNo = i + 1;

		const writeMatch = WRITE_FILE_RE.exec(trimmed);
		if (writeMatch) {
			const normalized = projectDir
				? normalizeDisplayPath(writeMatch[1], projectDir)
				: writeMatch[1].replace(/\\/g, "/");
			if (isAgenticdocPath(normalized)) metaSet.add(normalized);
			else changedSet.add(normalized);
			continue;
		}
		const unresolvedMatch = WRITE_UNRESOLVED_RE.exec(trimmed);
		if (unresolvedMatch) {
			unresolvedWrites.push({ line: lineNo, text: unresolvedMatch[1].trim().slice(0, 140) });
			continue;
		}
		const claimsMatch = CLAIMS_RE.exec(trimmed);
		if (claimsMatch) {
			claims = {
				claims: Number(claimsMatch[1]),
				closed: Number(claimsMatch[2]),
				partial: Number(claimsMatch[3]),
				unverified: Number(claimsMatch[4]),
				fetches: Number(claimsMatch[5]),
			};
			continue;
		}
		const endMatch = END_RE.exec(trimmed);
		if (endMatch) {
			end = {
				exit: Number(endMatch[1]),
				...(endMatch[2] ? { elapsed: endMatch[2] } : {}),
				...(endMatch[3] !== undefined ? { tools: Number(endMatch[3]) } : {}),
			};
			continue;
		}
		if (trimmed.startsWith("[TOOL_ERR]")) {
			toolErrors.push({ line: lineNo, text: trimmed.slice(0, 140) });
		} else if (trimmed.startsWith("[ERROR]")) {
			errors.push({ line: lineNo, text: trimmed.slice(0, 140) });
		} else if (trimmed.startsWith("[TIMEOUT]")) {
			timeouts.push({ line: lineNo, text: trimmed.slice(0, 140) });
		} else if (trimmed.startsWith("[CHECKPOINT]")) {
			checkpoints.push({ line: lineNo, text: trimmed.slice(0, 140) });
		}
	}

	return {
		totalLines: lines.length,
		changedFiles: [...changedSet],
		metaFiles: [...metaSet],
		unresolvedWrites,
		...(claims ? { claims } : {}),
		...(end ? { end } : {}),
		toolErrors,
		errors,
		timeouts,
		checkpoints,
	};
}

/** Extract the last non-placeholder `## Summary` 4-keyword header + section line index. */
export function extractSummaryHeader(outputText: string): SummaryHeaderResult {
	const rawLines = outputText ? outputText.split(/\r?\n/) : [];
	const blocks = readOutputSections(outputText);
	const sections: OutputSectionIndex[] = blocks.map((block, index) => {
		const nextStart = blocks[index + 1]?.startLine;
		return {
			title: block.title,
			startLine: block.startLine,
			endLine: nextStart !== undefined ? Math.max(block.startLine, nextStart - 1) : rawLines.length,
		};
	});

	const summaryBlock = readLastProductSection(outputText, ["Summary"]);
	const fields: SummaryHeaderFields = {};
	if (summaryBlock) {
		for (const line of summaryBlock.body.split(/\r?\n/)) {
			const match =
				/^\s*(?:[-*]\s+)?(结论|conclusion|验收|验证|verification|遗留\/风险|遗留|风险|残留与未验证|remaining|risks|未验证|unverified)\s*[:：]\s*(.*)$/i.exec(
					line,
				);
			if (!match) continue;
			const key = match[1].toLowerCase();
			const value = match[2].trim();
			if (key === "结论" || key === "conclusion") fields.conclusion = value;
			else if (key === "验收" || key === "验证" || key === "verification") fields.verification = value;
			else if (
				key === "遗留/风险" ||
				key === "遗留" ||
				key === "风险" ||
				key === "残留与未验证" ||
				key === "remaining" ||
				key === "risks"
			) {
				fields.caveats = value;
			} else if (key === "未验证" || key === "unverified") {
				fields.unverified = value;
			}
		}
	}

	const missingKeys: string[] = [];
	if (!fields.conclusion) missingKeys.push("结论");
	if (!fields.verification) missingKeys.push("验收");
	if (fields.caveats === undefined || fields.caveats === "") missingKeys.push("遗留/风险");
	if (fields.unverified === undefined || fields.unverified === "") missingKeys.push("未验证");

	const complete = missingKeys.length === 0;
	const hasCaveats = !isNoneValue(fields.caveats) || !isNoneValue(fields.unverified);

	let fallbackSnippet: string | undefined;
	if (!complete) {
		const candidate =
			readLastProductSection(outputText, ["Summary", "TL;DR", "结论", "结果"])?.body ?? outputText.trim();
		if (candidate) {
			fallbackSnippet =
				candidate.length > MAX_FALLBACK_CHARS
					? `${candidate.slice(0, MAX_FALLBACK_CHARS)}... (truncated; read full output.md)`
					: candidate;
		}
	}

	return {
		complete,
		missingKeys,
		hasCaveats,
		fields,
		...(fallbackSnippet ? { fallbackSnippet } : {}),
		sections,
	};
}

function isGitRepository(projectDir: string): boolean {
	try {
		return fs.existsSync(path.join(projectDir, ".git"));
	} catch {
		return false;
	}
}

function readSafe(filePath: string): string {
	try {
		return fs.readFileSync(filePath, "utf8");
	} catch {
		return "";
	}
}

function relFromProject(projectDir: string, targetPath: string): string {
	try {
		const rel = path.relative(path.resolve(projectDir), path.resolve(targetPath));
		if (rel && !rel.startsWith("..") && !path.isAbsolute(rel)) return rel.replace(/\\/g, "/");
	} catch {
		// Fall back to targetPath
	}
	return targetPath.replace(/\\/g, "/");
}

function quoteShellPath(file: string): string {
	return /\s/.test(file) ? JSON.stringify(file) : file;
}

export interface BuildWorkerFactPackOptions {
	projectDir: string;
	agenticdocRoot: string;
	key: string;
	taskKey: string;
	taskDir: string;
	status: string;
}

/**
 * Build the minimal structured fact pack sent to PM on worker completion:
 * triage traffic light + 4-keyword Summary + trace facts + VCS-agnostic real write surface
 * (+ optional Git diff shortcut) + exact line-number drill-down pointers.
 */
export function buildWorkerFactPack(opts: BuildWorkerFactPackOptions): WorkerFactPack {
	const outputPath = path.join(opts.taskDir, "output.md");
	const tracePath = path.join(opts.taskDir, "trace.log");
	const runPath = path.join(opts.taskDir, "run.json");
	const devSummaryPath = path.join(opts.agenticdocRoot, opts.key, "dev-summary.md");

	const outputText = readSafe(outputPath);
	const traceText = readSafe(tracePath);
	const summary = extractSummaryHeader(outputText);
	const trace = extractTraceFacts(traceText, opts.projectDir);

	const changedFiles = trace.changedFiles.length > 0 ? trace.changedFiles : trace.metaFiles;
	const redReasons: string[] = [];
	const yellowReasons: string[] = [];

	if (opts.status !== "done") redReasons.push(`status=${opts.status}`);
	if (trace.end && trace.end.exit !== 0) redReasons.push(`exit=${trace.end.exit}`);
	if (trace.timeouts.length > 0) redReasons.push(`timeouts=${trace.timeouts.length}`);
	if (trace.errors.length > 0) redReasons.push(`errors=${trace.errors.length}`);

	if (!summary.complete) yellowReasons.push(`summary_incomplete(${summary.missingKeys.join(",")})`);
	if (summary.hasCaveats) yellowReasons.push("has_caveats");
	if (trace.claims && (trace.claims.unverified > 0 || trace.claims.partial > 0)) {
		yellowReasons.push(`claims_open(unverified=${trace.claims.unverified},partial=${trace.claims.partial})`);
	}
	if (trace.unresolvedWrites.length > 0) yellowReasons.push(`write_unresolved=${trace.unresolvedWrites.length}`);
	if (trace.toolErrors.length > 0) yellowReasons.push(`tool_errors=${trace.toolErrors.length}`);
	if (changedFiles.length > 5) yellowReasons.push(`wide_changes=${changedFiles.length}`);
	if (changedFiles.some((file) => HIGH_RISK_FILE_RE.test(file))) yellowReasons.push("touched_test_or_contract");

	const triage: TriageLevel = redReasons.length > 0 ? "RED" : yellowReasons.length > 0 ? "YELLOW" : "GREEN";
	const reasons = [...redReasons, ...yellowReasons];

	const gitDiffHint =
		isGitRepository(opts.projectDir) && trace.changedFiles.length > 0
			? `git diff -- ${trace.changedFiles.slice(0, MAX_LISTED_FILES).map(quoteShellPath).join(" ")}`
			: undefined;

	const lines: string[] = [`[triage] ${triage}${reasons.length > 0 ? ` (${reasons.join("; ")})` : " (可轻验推进)"}`];

	if (summary.complete) {
		lines.push(
			"[summary]",
			`- 结论: ${summary.fields.conclusion}`,
			`- 验收: ${summary.fields.verification}`,
			`- 遗留/风险: ${summary.fields.caveats}`,
			`- 未验证: ${summary.fields.unverified}`,
		);
	} else {
		lines.push(`[summary] 缺失字段: ${summary.missingKeys.join(", ")}`);
		if (summary.fallbackSnippet) lines.push(summary.fallbackSnippet);
	}

	const traceBits: string[] = [];
	if (trace.end) {
		traceBits.push(
			`exit=${trace.end.exit}${trace.end.elapsed ? ` elapsed=${trace.end.elapsed}` : ""}${trace.end.tools !== undefined ? ` tools=${trace.end.tools}` : ""}`,
		);
	}
	if (trace.claims) {
		traceBits.push(
			`claims=${trace.claims.claims} closed=${trace.claims.closed} partial=${trace.claims.partial} unverified=${trace.claims.unverified}`,
		);
	}
	if (trace.toolErrors.length > 0 || trace.errors.length > 0 || trace.timeouts.length > 0) {
		traceBits.push(
			`tool_errs=${trace.toolErrors.length} errors=${trace.errors.length} timeouts=${trace.timeouts.length}`,
		);
	}
	if (traceBits.length > 0) lines.push(`[trace] ${traceBits.join(" | ")}`);

	if (changedFiles.length > 0) {
		const shown = changedFiles.slice(0, MAX_LISTED_FILES);
		const extra = changedFiles.length > shown.length ? ` (+${changedFiles.length - shown.length} more)` : "";
		lines.push(`[changed_files] (${changedFiles.length}): ${shown.join(", ")}${extra}`);
	} else {
		lines.push("[changed_files] (0)");
	}
	if (trace.unresolvedWrites.length > 0) {
		lines.push(
			`[write_unresolved] ${trace.unresolvedWrites
				.slice(0, MAX_ERROR_REFS)
				.map((item) => `L${item.line}: ${item.text}`)
				.join(" | ")}`,
		);
	}
	if (gitDiffHint) {
		lines.push(`[git_diff] ${gitDiffHint}`);
	}

	const sectionSummary =
		summary.sections.length > 0
			? ` (${summary.sections
					.slice(0, 8)
					.map((s) => `${s.title} L${s.startLine}-${s.endLine}`)
					.join(" | ")})`
			: "";
	const errRefs = [...trace.errors, ...trace.timeouts, ...trace.toolErrors].slice(-MAX_ERROR_REFS);
	const traceRefDetail =
		trace.totalLines > 0
			? ` (lines=${trace.totalLines}${errRefs.length > 0 ? ` | errs=${errRefs.map((e) => `L${e.line}`).join(",")}` : ""})`
			: "";

	lines.push("[drill-down]");
	lines.push(`- output: ${relFromProject(opts.projectDir, outputPath)}${sectionSummary}`);
	if (traceText) lines.push(`- trace: ${relFromProject(opts.projectDir, tracePath)}${traceRefDetail}`);
	if (fs.existsSync(runPath)) lines.push(`- run: ${relFromProject(opts.projectDir, runPath)}`);
	if (fs.existsSync(devSummaryPath)) lines.push(`- digest: ${relFromProject(opts.projectDir, devSummaryPath)}`);

	return {
		triage,
		reasons,
		summary,
		trace,
		changedFiles,
		...(gitDiffHint ? { gitDiffHint } : {}),
		text: lines.join("\n"),
	};
}
