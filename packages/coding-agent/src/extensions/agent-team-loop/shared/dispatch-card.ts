/**
 * shared/dispatch-card.ts — T-01 dispatch-card envelope contract
 * (key `mw-dispatch-card-gate`, contract C1).
 *
 * SINGLE JUDGEMENT for "is this task card a complete dispatch envelope?".
 * The tool layer (`dispatch_worker` / `/worker`, T-02) and the service layer
 * (`packages/multi-workers/launcher.py::_poll_once`, T-03, a Python mirror of
 * the constants below) both consult this shape, so the two gates cannot drift
 * (design.md §4 G-1/G-3, P-04).
 *
 * Judgement only, never a verdict: `readEnvelope` reports what it found and
 * `typeExtrasMissing` names the type-specific gaps; the caller decides the
 * action (refusal text, failed queue row, ...). No content-quality judgement
 * is made here.
 *
 * Wide-档 section criterion (design.md §6.3, DQ-2): a section counts as
 * present when a heading in its family is matched AND that section has a
 * non-empty body, OR when the whole document carries the family's paragraph
 * semantics. A strict-heading criterion would reject 87.2% of the historical
 * card corpus and 99.4% of the dispatch corpus (P-03: over-blocking is as much
 * a breach as under-blocking).
 *
 * `seedItemsMissing` (T-12/F-05) is the tool-layer seed minimum (AC-002 ①②);
 * `typeExtrasMissing` is the per-type §1.2 criterion both gates share.
 *
 * Vocabulary source: `.agenticdoc/mw-dispatch-card-gate/evidence/research/
 * spec-card-format-corpus-20261012.md` §0.2 (the slot word-frequency table),
 * consumed verbatim; the constants are exported so the Python mirror (T-03)
 * and the card audit (T-06) can lock the same table.
 *
 * Leaf layer: intentionally depends only on `node:fs` (plus the `node:path` /
 * `./paths.ts` allowance of the card). It must not import `pm/**` or
 * `worker/**`, and callers pass a resolved `cardPath` so the module never
 * guesses a project root. The claims section below re-implements the fence
 * state machine of `worker/output-sections.ts` for the same reason instead of
 * importing it (claims design §3.1).
 */

import * as fs from "node:fs";
import * as path from "node:path";
import { readTaskType } from "./task-frontmatter.ts";

/** The three envelope sections every dispatchable card must carry (§1.1). */
export const ENVELOPE_SECTIONS = ["context", "requirements", "deliverables"] as const;

/** Section key union, derived from `ENVELOPE_SECTIONS`. */
export type EnvelopeSection = (typeof ENVELOPE_SECTIONS)[number];

/** Human labels used in refusal text and audit output (design.md §1.1). */
export const ENVELOPE_SECTION_LABELS: Readonly<Record<EnvelopeSection, string>> = {
	context: "上下文",
	requirements: "要求",
	deliverables: "交付格式",
};

/**
 * Per-section detection result. A non-empty string is the evidence that made
 * the section count (`heading:<text>` or `semantics`); `""` means absent. The
 * string shape keeps the frozen `plan.md` interface while remaining truthy /
 * falsy for boolean consumers, and gives the gate something specific to name.
 */
export interface EnvelopeDetected {
	context: string;
	requirements: string;
	deliverables: string;
}

/** `readEnvelope` result (frozen interface, `plan.md` §冻结接口). */
export interface EnvelopeCheck {
	ok: boolean;
	missing: string[];
	/** `type:` value from the card prologue, `""` when the card has none. */
	type: string;
	detected: EnvelopeDetected;
}

// ── Vocabulary (corpus §0.2; mirrored by launcher.py, T-03) ─────────────────

/**
 * Ordered heading families. First hit wins, so `交付` outranks the
 * context/requirement families (corpus classification order). Each family is
 * a prefix match after the numbering prefix is stripped, matching the corpus
 * "标题侧（H2 及以下，正文非空的节）用前缀匹配" rule.
 */
export const ENVELOPE_HEADING_FAMILIES: ReadonlyArray<readonly [EnvelopeSection, readonly string[]]> = [
	[
		"deliverables",
		[
			"交付物",
			"交付",
			"预期产出",
			"预期产物",
			"产物",
			"输出",
			"证据格式",
			"证据",
			"报告要求",
			"回执",
			"Deliverable",
			"Expected Output",
			"Artifact",
		],
	],
	[
		"context",
		[
			"背景",
			"上下文",
			"问题",
			"现状",
			"动机",
			"根因",
			"缺陷",
			"偏差",
			"目标",
			"描述",
			"输入",
			"前置",
			"范围",
			"Context",
			"Motivation",
			"Rationale",
			"Why",
			"Goal",
			"Objective",
			"Description",
			"Input",
			"Scope",
		],
	],
	[
		"requirements",
		[
			"要求",
			"任务",
			"契约",
			"验收",
			"验证",
			"完成判定",
			"完成判据",
			"判据",
			"行为",
			"测试",
			"接口",
			"用例",
			"协议",
			"内容",
			"标准",
			"做法",
			"策略",
			"断言",
			"规范",
			"编码",
			"对照",
			"反例",
			"反向",
			"必须",
			"实现",
			"步骤",
			"改动",
			"变更",
			"Acceptance Criteria",
			"Requirement",
			"Expected Behavior",
			"[VERIFY]",
			"AC ",
			"VC ",
			"TDD",
		],
	],
];

/** Paragraph-semantic fallback hints, scanned line-wise over the whole text. */
export const ENVELOPE_BODY_HINTS: Readonly<Record<EnvelopeSection, RegExp>> = {
	context: /背景|动机|原因|由于|因为|现状|痛点|为什么|为何|根因/,
	requirements: /AC-\d+|VC-\d+/i,
	deliverables: /report\.md|progress\.md|output\.md|evidence\/|回执/,
};

/** Bullet/field key predicates for the paragraph-semantic fallback. */
export const ENVELOPE_BULLET_KEYS: Readonly<Record<EnvelopeSection, RegExp>> = {
	context: /^(背景|动机|问题|现状|范围|规格|目的|前提)$/,
	requirements: /要求|规格|验收|必须|步骤|实现|改动|协议|契约|条件/,
	deliverables: /产物|交付|佐证|证据|输出|结果|报告/,
};

/** Type-specific extra items every `coding` card must declare (§1.2). */
export const CODING_EXTRA_SECTIONS = ["写入允许面", "写入禁止面", "验收命令", "改动历史"] as const;

/** Type-specific extra items every `research` card must declare (§1.2). */
export const RESEARCH_EXTRA_SECTIONS = ["唯一证据文件"] as const;

/** Type-specific extra items every `review` card must declare (§1.2). */
export const REVIEW_EXTRA_SECTIONS = ["审计目标", "未覆盖面声明"] as const;

/** Extra-item names per type, in reporting order. */
export const TYPE_EXTRA_SECTIONS: Readonly<Record<string, readonly string[]>> = {
	coding: CODING_EXTRA_SECTIONS,
	research: RESEARCH_EXTRA_SECTIONS,
	review: REVIEW_EXTRA_SECTIONS,
};

/**
 * Single-source dispatch-role vocabulary (P-08 closure, T-07).
 *
 * Enumerated from the real corpus (probe run 2026-10-12, `.agenticdoc`):
 *   - `tasks/*.md` card prologues: coding 9 / research 1 / vision 0 / 337 none;
 *   - `workers/<task>/task.md` headers: coding 227 / research 94 / review 28 /
 *     vision 1 / 1 missing;
 *   - `trace.log` `[START] ... type=`: coding 983 / research 349 / review 78 /
 *     vision 4 / default 4.
 * plus the code-side aliases the worker runtime and the dispatch role map have
 * always accepted (`verifier`, `reviewer`, `repair`, `phase-writer`,
 * `roadmap-writer`, `rag-research`) and the legacy cli-derived `codex` value
 * T-02 measured hitting `unknown-type:codex` (P-03: over-blocking an in-use
 * value is as much a breach as under-blocking).
 *
 * This ONE tuple is the shared recognition source: `typeExtrasMissing` below
 * (the tool-layer envelope extras) and the worker runtime table in
 * `worker/worker-mode.ts` are locked to it by
 * `test/suite/dispatch-recovery-terminal.test.ts`. Adding a role means changing
 * this tuple once.
 */
export const DISPATCH_TYPE_VOCABULARY = [
	"coding",
	"review",
	"research",
	"rag-research",
	"vision",
	// Decision-book writer (mw-decision-substitution W8, renamed W10): a role
	// that only fills a decision book from evidence, never edits code. The type
	// value is `decide_prepare` (was `decision`; no alias kept).
	"decide_prepare",
	"ue-verify",
	"verifier",
	"reviewer",
	"repair",
	"phase-writer",
	"roadmap-writer",
	"codex",
] as const;

/** Is `type` part of the single-source dispatch vocabulary? */
export function isKnownDispatchType(type: string): boolean {
	return (DISPATCH_TYPE_VOCABULARY as readonly string[]).includes(type);
}

/**
 * Known dispatchable roles that carry no envelope extras in this key.
 * Kept as an exported subset of {@link DISPATCH_TYPE_VOCABULARY} for the
 * Python mirror and audit consumers; the extras check now consults the
 * vocabulary directly, so this is descriptive rather than exhaustive.
 */
export const TYPES_WITHOUT_EXTRA_RULES: readonly string[] = ["vision", "rag-research", "ue-verify"];

/** Item-name patterns for `typeExtrasMissing`; keys mirror `TYPE_EXTRA_SECTIONS`. */
const TYPE_EXTRA_PATTERNS: Readonly<Record<string, ReadonlyArray<readonly [string, RegExp]>>> = {
	coding: [
		["写入允许面", /写入允许面|允许写入|允许写|写入范围|写面|write_scope|allow[-_ ]?write/i],
		["写入禁止面", /写入禁止面|禁止写入|禁止写|不得写|写入禁区|禁止范围|deny[-_ ]?write|forbid/i],
		["验收命令", /验收命令|验证命令|验收标准|验收判据|验收方式|验收|完成判据|acceptance/i],
		["改动历史", /改动历史|改动清单|变更历史|写入事件|trace\.log|write[-_ ]?history|change[-_ ]?log/i],
	],
	research: [["唯一证据文件", /唯一证据文件|唯一证据|唯一产物|仅此一写|sole[-_ ]?evidence/i]],
	decide_prepare: [
		["dp", /^\s*(?:[-*+]\s*)?(?:\*\*)?dp(?:\*\*)?\s*[:：]/im],
		["证据来源", /证据来源|证据清单|证据出处|evidence[-_ ]?sources?/i],
		["分支后果", /分支后果|各分支|后果说明|branch[-_ ]?(consequences?|outcomes?)/i],
		["allow-send", /allow[-_ ]?send/i],
	],
	review: [
		["审计目标", /审计目标|审计问题|审计对象|审计范围|审计维度|问题域|要回答|audit[-_ ]?(target|scope|question)/i],
		[
			"未覆盖面声明",
			/未覆盖面|未覆盖声明|未覆盖范围|未及范围|未查看|未探索|未涉及|not[-_ ]?covered|out[-_ ]?of[-_ ]?scope/i,
		],
	],
};

// ── Text primitives ─────────────────────────────────────────────────────────

const HEADING_RE = /^(#{2,6})\s+(.*)$/;
const BULLET_LABEL_RE = /^\s*(?:[-*+]|\d+[.)])\s+(?:\*\*)?([^:：]{1,48}?)(?:\*\*)?\s*[:：]/;
const FIELD_LABEL_RE = /^\s*(?:\*\*)?([A-Za-z_][A-Za-z0-9_.-]{0,40})(?:\*\*)?\s*:/;

/**
 * A `type:` declaration anywhere in the card prologue. The historical card
 * corpus has almost no fenced `type:` header (0/345 cards, RQ-2), while the
 * live PM convention writes it inline in the metadata prologue
 * (`- Key: …｜type: coding`, `> key: … | type: coding`); a header-only reader
 * would reject every real card, so the prologue is the card-level header.
 * The lookbehind alternation also accepts the bare `type: …` frontmatter form.
 */
const CARD_TYPE_RE = /(?:^|[\s|｜>*+-])type:\s*([^\s|｜]+)/;

/**
 * Same newline folding as `shared/task-frontmatter.ts` so both sides index one
 * `\n` space: `\r\n`, `\r`, U+2028, U+2029 fold to `\n`, one trailing empty
 * line drops, each line trims. A leading BOM is stripped first.
 */
function splitLines(text: string, preserveIndent = false): string[] {
	const lines = (text.startsWith("\uFEFF") ? text.slice(1) : text).replace(/\r\n?|[\u2028\u2029]/g, "\n").split("\n");
	if (lines.length > 1 && lines[lines.length - 1] === "") lines.pop();
	if (!preserveIndent) for (let i = 0; i < lines.length; i++) lines[i] = lines[i].trim();
	return lines;
}

/**
 * First `type:` declaration in the card prologue (lines before the first H2
 * heading), `""` when absent or empty. Everything at or below the first H2 is
 * body: a `type:` written there must not flip the role (the same rule as
 * `task-frontmatter.ts::readTaskType`'s F-10 body-type exclusion).
 */
function readCardType(lines: string[]): string {
	// P-08 single source (T-07): `shared/task-frontmatter.ts::readTaskType` owns
	// the `type:` header semantics (fence -> first blank line -> key run; a body
	// `type:` never flips the role). A live PM card that writes
	// `- Key: ...｜type: coding` below a blank line sits outside that header
	// region, so the card-prologue scan below is the fallback — it never
	// overrides a value the shared reader already found, and it never reads a
	// `type:` below the first H2 (F-10). readEnvelope's verdict is unchanged.
	const shared = readTaskType(lines.join("\n")).type;
	if (shared !== undefined && shared !== "") return shared.trim();
	const firstHeading = lines.findIndex((line) => HEADING_RE.test(line));
	const end = firstHeading === -1 ? lines.length : firstHeading;
	for (let i = 0; i < end; i++) {
		const match = CARD_TYPE_RE.exec(lines[i]);
		if (match) return match[1].trim();
	}
	return "";
}

/** Strip a leading `1.` / `1.2.` / `(2)` / `A.` / `一、` numbering prefix. */
function stripNumbering(text: string): string {
	let out = text.trim();
	out = out.replace(/^[（(]\s*[0-9A-Za-z一二三四五六七八九十]+\s*[)）]\s*/, "");
	out = out.replace(/^[0-9]+(?:\.[0-9]+)*\s*[.、)）]\s*/, "");
	out = out.replace(/^[A-Za-z]\s*[.、)）]\s*/, "");
	out = out.replace(/^[一二三四五六七八九十]+\s*[、.)）]\s*/, "");
	return out.trim();
}

/** First heading family the heading belongs to (deliverables > context > requirements). */
function classifyHeading(heading: string): EnvelopeSection | undefined {
	const lower = heading.toLowerCase();
	for (const [section, tokens] of ENVELOPE_HEADING_FAMILIES) {
		for (const token of tokens) {
			if (lower.startsWith(token.toLowerCase())) return section;
		}
	}
	return undefined;
}

/** A bullet/field label in the card (`- 允许写：…`, `write_scope: …`). */
function labelOf(line: string): string | undefined {
	const bullet = BULLET_LABEL_RE.exec(line);
	if (bullet) return bullet[1].trim();
	const field = FIELD_LABEL_RE.exec(line);
	if (field) return field[1].trim();
	return undefined;
}

function anyLabelMatches(lines: string[], keyRe: RegExp): boolean {
	for (const line of lines) {
		const label = labelOf(line);
		if (label !== undefined && keyRe.test(label)) return true;
	}
	return false;
}

interface Heading {
	level: number;
	text: string;
	line: number;
}

function collectHeadings(lines: string[]): Heading[] {
	const headings: Heading[] = [];
	for (let i = 0; i < lines.length; i++) {
		const match = HEADING_RE.exec(lines[i].trim());
		if (match) headings.push({ level: match[1].length, text: stripNumbering(match[2]), line: i });
	}
	return headings;
}

function bodySemanticHit(section: EnvelopeSection, lines: string[]): boolean {
	if (lines.some((line) => ENVELOPE_BODY_HINTS[section].test(line))) return true;
	return anyLabelMatches(lines, ENVELOPE_BULLET_KEYS[section]);
}

function detectSections(lines: string[]): EnvelopeDetected {
	const detected: EnvelopeDetected = { context: "", requirements: "", deliverables: "" };
	const headings = collectHeadings(lines);
	for (let i = 0; i < headings.length; i++) {
		const heading = headings[i];
		const section = classifyHeading(heading.text);
		if (section === undefined || detected[section] !== "") continue;
		let end = lines.length;
		for (let j = i + 1; j < headings.length; j++) {
			if (headings[j].level <= heading.level) {
				end = headings[j].line;
				break;
			}
		}
		let hasBody = false;
		for (let k = heading.line + 1; k < end; k++) {
			if (lines[k] !== "") {
				hasBody = true;
				break;
			}
		}
		if (hasBody) detected[section] = `heading:${heading.text}`;
	}
	for (const section of ENVELOPE_SECTIONS) {
		if (detected[section] === "" && bodySemanticHit(section, lines)) detected[section] = "semantics";
	}
	return detected;
}

// ── Public judgement ────────────────────────────────────────────────────────

/** The empty detection record (used for unreadable cards). */
function emptyDetected(): EnvelopeDetected {
	return { context: "", requirements: "", deliverables: "" };
}

/**
 * Judge an already-read card body (pure; no fs). Exported so a caller that
 * already holds the text (queue row, corpus scan) shares the exact judgement
 * instead of re-implementing it.
 */
export function inspectEnvelope(text: string): EnvelopeCheck {
	const lines = splitLines(text);
	const type = readCardType(lines);
	const detected = detectSections(lines);
	const missing: string[] = [];
	if (type === "") missing.push("type");
	for (const section of ENVELOPE_SECTIONS) {
		if (detected[section] === "") missing.push(section);
	}
	return { ok: missing.length === 0, missing, type, detected };
}

/**
 * Read a task card and report its envelope status. A missing/unreadable card
 * yields `missing: ["file"]` (all sections absent) so the caller can name the
 * path it was given; every other finding is a normal `ok: false` report.
 */
export function readEnvelope(cardPath: string): EnvelopeCheck {
	let text: string;
	try {
		text = fs.readFileSync(cardPath, "utf8");
	} catch {
		return { ok: false, missing: ["file"], type: "", detected: emptyDetected() };
	}
	return inspectEnvelope(text);
}

/**
 * Type-specific gaps of `text` for `type`: the item names listed in
 * design.md §1.2 that the card does not declare, `[]` when none. An
 * unrecognised type returns `["unknown-type:<type>"]` so the gate names the
 * role rather than silently passing it. Every role in the single-source
 * `DISPATCH_TYPE_VOCABULARY` (dispatchable roles + the runtime aliases +
 * legacy `codex`) is recognised here and carries no extras in this key.
 *
 * "Declared" is wide on purpose (heading, bullet/field label, or the canonical
 * item name anywhere in the card): the per-type extras exist to catch an
 * omitted contract, not to police wording (P-03).
 */
export function typeExtrasMissing(type: string, text: string): string[] {
	const patterns = TYPE_EXTRA_PATTERNS[type];
	if (patterns === undefined) {
		// P-08: every in-use role is in the single-source vocabulary; only a
		// genuinely unknown value is named (keeps the unknown-type branch
		// discriminating without over-blocking the legacy/runtime roles).
		return isKnownDispatchType(type) ? [] : [`unknown-type:${type}`];
	}
	const lines = splitLines(text);
	const missing: string[] = [];
	for (const [item, pattern] of patterns) {
		if (text.includes(item)) continue;
		if (anyLabelMatches(lines, pattern)) continue;
		let headingHit = false;
		for (const line of lines) {
			const heading = HEADING_RE.exec(line);
			if (heading && pattern.test(stripNumbering(heading[2]))) {
				headingHit = true;
				break;
			}
		}
		if (!headingHit) missing.push(item);
	}
	return missing;
}

// ── Seed minimum (T-12/F-05, AC-002 ①②) ─────────────────────────────────────

/**
 * The seed four-item acceptance (AC-002 ①②) had no machine judge, so a card
 * that handed the worker no starting anchor passed the tool gate (F-05). The
 * judged minimum is deliberately just two items, both WIDE (P-03):
 *
 *  - a literal `goal.md` reference — the project-level goal anchor; and
 *  - at least one `path:line` reference — a resolvable starting point.
 *
 * The card's own 上下文/要求 sections are delivered verbatim as the seed already,
 * so they need no separate judgement here. This is the tool-layer (G-1)
 * criterion; the service layer re-checks the envelope + type extras on the
 * derived task.md, into which the card context (and so these references) is
 * injected.
 */
export const GOAL_ANCHOR = "goal.md";
export const SEED_GOAL_ITEM = "seed:goal.md";
export const SEED_PATH_ITEM = "seed:path:line";

/** `name.ext:123` — a file reference with a line number. The dot + letter-init
 * extension requirement keeps times (`12:30`) and extensionless tokens out. */
const PATH_LINE_RE = /[A-Za-z0-9_][\w./-]*\.[A-Za-z][A-Za-z0-9]{0,7}:\d+/;

/** Seed items the card does not declare, `[]` when it declares both. */
export function seedItemsMissing(text: string): string[] {
	const missing: string[] = [];
	if (!text.includes(GOAL_ANCHOR)) missing.push(SEED_GOAL_ITEM);
	if (!PATH_LINE_RE.test(text)) missing.push(SEED_PATH_ITEM);
	return missing;
}

// ── read-list path judgement (mw-dispatch-card-read-paths) ───────────────────

/**
 * A read-only role that is ordered to read a path which does not exist burns
 * its whole run (the RenderPerformance T-008 review card: three evidence paths
 * written wrong, 38.8 minutes and 28 reads, no product). The judgement below
 * names such a path BEFORE anything is written.
 *
 * Scope is deliberately narrow, calibrated on the historical cards
 * (`.agenticdoc/mw-dispatch-card-read-paths/evidence/calibration.md`): a lexical
 * scan of every backticked path refuses 52% of real cards and even the corrected
 * T-009 card, because cards legitimately describe planned outputs and paths
 * that are NOT the right one. So only the paths a card explicitly orders the
 * worker to read are judged: a read verb followed by a colon, then the
 * backticked list in that sentence (`必须亲自 read（…）：`a`、`b`、`c``) or, when
 * the colon ends the line, the list items below it. With an extension
 * allow-list and workspace suffix / basename resolution the same corpus drops
 * to 16%, all genuine missing or cross-workspace paths.
 *
 * Resolution, most reliable first:
 * 1. Explicit bases (control root, `.agenticdoc/`, key dir, target workspace
 *    roots): a token that exists under one of them, as written or lower-cased.
 * 2. ANCHORED: a token whose first segment is a directory of a base states its
 *    own location (`evidence/x.md` is `<key>/evidence/x.md`). When no base has
 *    it, it is missing — by stat alone, whatever the workspace size.
 * 3. ABBREVIATED: any other token (a package prefix omitted, or a bare name)
 *    resolves when a scanned file's relative path ends with `/<token>` or has
 *    that basename. Scanned: the workspace roots and the owning key's own
 *    directory (a bare name usually names one of the key's files, and the
 *    workspace scan skips `.agenticdoc/`). Each scan skips dependency / build
 *    / state directories and is capped; a capped root cannot disprove
 *    anything, so an abbreviated token is only refused when EVERY scan root
 *    was indexed completely. Over-blocking is as much a breach as
 *    under-blocking (P-03).
 */
export const READ_PATH_ITEM = "card-path";

/** Item shape frozen for the refusal list and the advisory receipt line:
 * `card-path:<section>:<path>`. */
export function readPathItem(gap: ReadPathGap): string {
	return `${READ_PATH_ITEM}:${gap.section}:${gap.path}`;
}

/** One read target the card orders and the workspace does not have. */
export interface ReadPathGap {
	/** Numbering-stripped heading of the section the read list sits in. */
	section: string;
	/** Normalized token as written: line suffix removed, `/` separators. Relative
	 * and bare names are lower-case; an absolute path keeps its case (it is
	 * stat'ed as-is). */
	path: string;
}

/** Options of {@link readPathsMissing}. */
export interface ReadPathOptions {
	/** Absolute directories an explicit relative path resolves against, in
	 * precedence order (control root, `.agenticdoc/`, key dir, target roots). */
	bases: string[];
	/** Absolute workspace roots scanned for the suffix / basename resolution. */
	scanRoots: string[];
	/** The owning key. Write-face paths are written relative to `.agenticdoc/`
	 * (`<key>/workers/<task>/**`) or absolute; both are reduced to key-relative
	 * form so a read-list token under the same directory counts as an output. */
	ownerKey?: string;
	/** The owning key's directory. Scanned for abbreviated tokens on its own:
	 * a bare name in a card usually names one of the key's files
	 * (`evidence/checks/x.log`), which the workspace scan never sees. */
	keyDir?: string;
	/** Entry budget of one workspace scan; defaults to the production budget
	 * (a test lowers it to exercise a capped workspace). */
	scanEntryCap?: number;
}

// A read verb as a whole word (so `read-only:` is not an anchor), then at most
// 24 non-backtick, non-colon characters (a parenthetical note fits), then the
// colon that opens the list.
const READ_ANCHOR_RE =
	/(?:读|阅读|读取|查看|打开|审阅|查阅|对照|参考|(?<![A-Za-z])(?:read|open|inspect|review)(?![A-Za-z-]))[^`：:\n]{0,24}[：:]/gi;
const NEGATED_READ_RE = /(?:\b(?:do\s+not|don't|never|not\s+to)\s+|(?:不要|不得|禁止|无需|不必|别)\s*)$/i;
/** `:12`, `:12-20`, `:12/20/30`, `:268/427/1010-1014` — the line part of a reference. */
const READ_LINE_SUFFIX_RE = /:[\d/-]+$/g;
/** `name.ext` without a separator; the extension starts with a letter so
 * `AC-001..004` and `T-007` are not file names. */
const READ_BARE_NAME_RE = /^[\w.-]+\.[A-Za-z][A-Za-z0-9]{0,7}$/;
const READ_EXT_RE = /\.([A-Za-z][A-Za-z0-9]{0,7})$/;
const READ_ABSOLUTE_RE = /^(?:[A-Za-z]:[\\/]|\/)/;
const READ_TICK_RE = /`([^`\n]+)`/g;
/** An inline list opens right after its colon with a backtick (an opening
 * bracket may precede it). Prose between the colon and the first backtick means
 * the anchor was not a list: a compound word (`只读：`, `读面：`) or the noun in
 * `review 角色…：`. Of 92 inline anchors followed by a path on the historical
 * cards, the 19 that do not open with a backtick are mostly of that kind. */
const READ_LIST_OPEN_RE = /^\s*(?:[（(]\s*)?`/;
/** A list item under a line-ending colon: `- `, `* `, `+ `, `1. `, `1、`, `1)`;
 * capture 1 is its indentation. */
const READ_LIST_ITEM_RE = /^(\s*)(?:[-*+]|\d+[.、)])\s/;
/** The line under a line-ending colon may continue the sentence with the list
 * itself instead of opening a list block (a fence opens with two backticks). */
const READ_LIST_CONTINUATION_RE = /^\s*`[^`]/;
const READ_SENTENCE_END_RE = /`[^`]*`|([。；;]|(?<=\S)\.(?=\s|$))/g;
const WRITE_FACE_HEADING_RE =
	/写入允许面|允许写入|允许写|写入范围|写面|write_scope|allow[-_ ]?write|写入禁止面|禁止写入|禁止写|不得写|写入禁区|禁止范围|deny[-_ ]?write|forbid/i;

/** File extensions a read target may carry; anything else is a symbol, an
 * identifier or prose (`type_extra_patterns.review`, `gates.pending`). */
export const READ_PATH_EXTENSIONS: ReadonlySet<string> = new Set([
	"ts",
	"tsx",
	"mts",
	"cts",
	"js",
	"jsx",
	"mjs",
	"cjs",
	"py",
	"pyi",
	"json",
	"jsonl",
	"json5",
	"ndjson",
	"md",
	"markdown",
	"rst",
	"txt",
	"log",
	"yml",
	"yaml",
	"toml",
	"ini",
	"cfg",
	"conf",
	"env",
	"xml",
	"html",
	"htm",
	"css",
	"csv",
	"tsv",
	"sh",
	"bash",
	"zsh",
	"ps1",
	"psm1",
	"cmd",
	"bat",
	"png",
	"jpg",
	"jpeg",
	"gif",
	"webp",
	"bmp",
	"svg",
	"pdf",
	"lock",
	"pid",
	"sql",
	"proto",
	"snap",
	"golden",
	"input",
	"expected",
]);

/** Files the framework itself generates during a run or at closure; a card
 * may order the worker to read the run's own `report.md` before it exists. */
export const FRAMEWORK_OUTPUT_NAMES: ReadonlySet<string> = new Set([
	"report.md",
	"output.md",
	"progress.md",
	"achieved.md",
	"trace.log",
	"worker.log",
	"run.json",
	"run-progress.json",
	"change-set.json",
	"change-set.md",
	"completion.json",
]);

/** Directories the workspace scan never enters. */
const READ_SCAN_SKIP_DIRS: ReadonlySet<string> = new Set([
	"node_modules",
	".git",
	"dist",
	"build",
	"out",
	"coverage",
	"__pycache__",
	".venv",
	"venv",
	".mw",
	".agenticdoc",
	".cache",
	".pytest_cache",
	".tmp",
	".vs",
	".idea",
	".next",
	"Saved",
	"Intermediate",
	"DerivedDataCache",
	"Binaries",
]);

/** Entry budget of one workspace scan. Past it the scan stops and marks the
 * root capped: an abbreviated path that no complete index holds is then not
 * refused (it cannot be disproved). An anchored path never depends on it. */
const READ_SCAN_ENTRY_CAP = 50000;

interface WorkspaceIndex {
	/** Lower-case `/`-joined paths relative to the scanned root. */
	rels: string[];
	/** Lower-case basenames. */
	names: Set<string>;
	capped: boolean;
}

function indexWorkspace(root: string, cap: number): WorkspaceIndex {
	const index: WorkspaceIndex = { rels: [], names: new Set(), capped: false };
	const rootLen = root.replace(/[\\/]+$/, "").length + 1;
	const walk = (dir: string): boolean => {
		let entries: fs.Dirent[];
		try {
			entries = fs.readdirSync(dir, { withFileTypes: true });
		} catch {
			return true;
		}
		for (const entry of entries) {
			if (index.rels.length >= cap) return false;
			const full = path.join(dir, entry.name);
			if (entry.isDirectory()) {
				if (READ_SCAN_SKIP_DIRS.has(entry.name)) continue;
				if (!walk(full)) return false;
				continue;
			}
			if (!entry.isFile() && !entry.isSymbolicLink()) continue;
			index.rels.push(full.slice(rootLen).replace(/\\/g, "/").toLowerCase());
			index.names.add(entry.name.toLowerCase());
		}
		return true;
	};
	index.capped = !walk(root);
	return index;
}

function readPathExists(candidate: string): boolean {
	try {
		fs.statSync(candidate);
		return true;
	} catch {
		return false;
	}
}

function readPathExtOk(token: string): boolean {
	const match = READ_EXT_RE.exec(token.slice(token.lastIndexOf("/") + 1));
	return match !== null && READ_PATH_EXTENSIONS.has(match[1].toLowerCase());
}

interface ReadToken {
	section: string;
	/** Normalized token: line suffix removed, `/` separators, lower-case except
	 * for an absolute path (it is stat'ed as-is). */
	path: string;
	/** The same token in the case the card wrote it; stat'ed first. */
	asWritten: string;
	kind: "absolute" | "relative" | "bare";
}

function normalizeReadToken(raw: string): Omit<ReadToken, "section"> | undefined {
	// `$PROJECT/docs/x.md` is a placeholder, not a path.
	if (/[\s|]/.test(raw) || raw.includes("://") || /[*?[\]{}<>~$]/.test(raw)) return undefined;
	const asWritten = raw.trim().replace(READ_LINE_SUFFIX_RE, "").replace(/\\/g, "/");
	if (asWritten === "" || !readPathExtOk(asWritten)) return undefined;
	// Every other form is lower-cased for the comparison against the
	// (lower-case) workspace index; the as-written form is tried against the
	// file system first, so a case-sensitive one still sees `E:/Docs/A.md`.
	const path = READ_ABSOLUTE_RE.test(asWritten) ? asWritten : asWritten.toLowerCase();
	if (READ_ABSOLUTE_RE.test(path)) return { path, asWritten, kind: "absolute" };
	if (path.includes("/")) return { path, asWritten, kind: "relative" };
	if (READ_BARE_NAME_RE.test(path)) return { path, asWritten, kind: "bare" };
	return undefined;
}

interface CardSectionSpan {
	heading: string;
	lines: string[];
}

function cardSectionSpans(lines: string[]): CardSectionSpan[] {
	const headings = collectHeadings(lines);
	const spans: CardSectionSpan[] = [];
	for (let i = 0; i < headings.length; i++) {
		const heading = headings[i];
		if (heading === undefined) continue;
		let end = lines.length;
		for (let j = i + 1; j < headings.length; j++) {
			const next = headings[j];
			if (next !== undefined && next.level <= heading.level) {
				end = next.line;
				break;
			}
		}
		spans.push({ heading: heading.text, lines: lines.slice(heading.line + 1, end) });
	}
	return spans;
}

/** A write-face path reduced to key-relative form: `<key>/workers/x/**` and
 * `…/.agenticdoc/<key>/workers/x/**` both become `workers/x`; a path that does
 * not name the key stays as written. */
function keyRelative(token: string, ownerKey: string | undefined): string {
	if (ownerKey === undefined || ownerKey === "") return token;
	const marker = `/${ownerKey.toLowerCase()}/`;
	const at = token.indexOf(marker);
	if (token.startsWith(marker.slice(1))) return token.slice(marker.length - 1);
	if (at !== -1) return token.slice(at + marker.length);
	return token;
}

function visibleReadSections(text: string): CardSectionSpan[] {
	const visible = splitLines(text, true);
	let fence = "";
	let fenceQuoteDepth = 0;
	let inComment = false;
	for (const [index, line] of visible.entries()) {
		let content = line;
		if (inComment) {
			const end = line.indexOf("-->");
			if (end === -1) {
				visible[index] = "";
				continue;
			}
			inComment = false;
			content = line.slice(end + 3);
		}
		const quoteDepth = /^\s*(?:>\s*)*/.exec(content)?.[0].match(/>/g)?.length ?? 0;
		if (fence && quoteDepth < fenceQuoteDepth) fence = "";
		const marker = /^\s*(?:>\s*)*(`{3,}|~{3,})(.*)$/.exec(content);
		if (fence) {
			if (quoteDepth === fenceQuoteDepth && marker?.[1].startsWith(fence) && marker[2].trim() === "") fence = "";
			visible[index] = "";
		} else if (marker) {
			fence = marker[1];
			fenceQuoteDepth = quoteDepth;
			visible[index] = "";
		} else {
			visible[index] = content.replace(/(`+)(.*?)\1|<!--.*?-->|<!--.*$/g, (match: string, ticks?: string) => {
				if (ticks) return match;
				if (!match.endsWith("-->")) inComment = true;
				return "";
			});
		}
	}
	return cardSectionSpans(visible);
}

function declaredOutputs(
	sections: CardSectionSpan[],
	ownerKey: string | undefined,
): { files: Set<string>; dirs: string[] } {
	const files = new Set<string>();
	const dirs: string[] = [];
	for (const span of sections) {
		const isOutput = classifyHeading(span.heading) === "deliverables" || WRITE_FACE_HEADING_RE.test(span.heading);
		if (!isOutput) continue;
		for (const line of span.lines) {
			// Every backticked path of the line: one declaration line often
			// names several outputs.
			for (const tick of line.matchAll(READ_TICK_RE)) {
				const normalized = keyRelative((tick[1] ?? "").trim().replace(/\\/g, "/").toLowerCase(), ownerKey);
				if (normalized.endsWith("**") || normalized.endsWith("/*")) {
					dirs.push(normalized.replace(/(?:\/\*\*|\/\*)\/?$/, ""));
					continue;
				}
				files.add(normalized);
			}
		}
	}
	return { files, dirs };
}

function isDeclaredOutput(
	path: string,
	outputs: { files: Set<string>; dirs: string[] },
	ownerKey: string | undefined,
): boolean {
	const keyPath = keyRelative(path, ownerKey);
	if (outputs.files.has(keyPath) || outputs.dirs.includes(keyPath)) return true;
	return outputs.dirs.some((dir) => dir !== "" && keyPath.startsWith(`${dir}/`));
}

function readListTokens(sections: CardSectionSpan[]): ReadToken[] {
	const found: ReadToken[] = [];
	const take = (section: string, chunk: string): void => {
		for (const tick of chunk.matchAll(READ_TICK_RE)) {
			const token = normalizeReadToken(tick[1] ?? "");
			if (token !== undefined) found.push({ section, ...token });
		}
	};
	for (const span of sections) {
		const lines = span.lines;
		for (let i = 0; i < lines.length; i++) {
			const line = lines[i] ?? "";
			for (const anchor of line.matchAll(READ_ANCHOR_RE)) {
				if (NEGATED_READ_RE.test(line.slice(0, anchor.index))) continue;
				const rest = line.slice((anchor.index ?? 0) + anchor[0].length);
				if (rest.trim() === "") {
					i = takeListBlock(lines, i, span.heading, take);
					break;
				}
				if (!READ_LIST_OPEN_RE.test(rest)) continue;
				take(span.heading, readSentence(rest));
			}
		}
	}
	return found;
}

function readSentence(text: string): string {
	for (const match of text.matchAll(READ_SENTENCE_END_RE)) {
		if (match[1] !== undefined) return text.slice(0, match.index);
	}
	return text;
}

/** The list under a line-ending colon (line `anchorLine`). Either the next
 * line opens with a backtick: it continues the sentence and ends the list. Or
 * it is a block of list items: blank lines are allowed before the first item
 * only; the block ends at the first blank line or non-item line after it, and
 * at an item indented less than the first one (a shallower sibling is not
 * part of a list that its anchor item opened). Returns the last line taken. */
function takeListBlock(
	lines: string[],
	anchorLine: number,
	heading: string,
	take: (section: string, chunk: string) => void,
): number {
	let level: number | undefined;
	const anchorItem = READ_LIST_ITEM_RE.exec(lines[anchorLine] ?? "");
	let last = anchorLine;
	for (let j = anchorLine + 1; j < lines.length; j++) {
		const line = lines[j] ?? "";
		if (line.trim() === "") {
			if (level !== undefined) break;
			continue;
		}
		if (level === undefined && READ_LIST_CONTINUATION_RE.test(line)) {
			take(heading, readSentence(line));
			return j;
		}
		const item = READ_LIST_ITEM_RE.exec(line);
		if (item === null) break;
		const indent = (item[1] ?? "").length;
		if (anchorItem !== null && indent <= anchorItem[1].length) break;
		if (level === undefined) level = indent;
		if (indent < level) break;
		take(heading, line);
		last = j;
	}
	return last;
}

/** Lower-case names of the directories directly under the bases (a link is
 * followed: workspaces junction their target roots). */
function baseDirectories(bases: string[]): Set<string> {
	const names = new Set<string>();
	for (const base of bases) {
		let entries: fs.Dirent[];
		try {
			entries = fs.readdirSync(base, { withFileTypes: true });
		} catch {
			continue;
		}
		for (const entry of entries) {
			if (entry.isDirectory() || (entry.isSymbolicLink() && readPathExists(path.join(base, entry.name)))) {
				names.add(entry.name.toLowerCase());
			}
		}
	}
	return names;
}

/**
 * Read targets the card orders and the workspace does not have, in document
 * order. `[]` when every ordered target resolves (and for a card that orders
 * nothing). Never throws.
 */
export function readPathsMissing(text: string, opts: ReadPathOptions): ReadPathGap[] {
	const sections = visibleReadSections(text);
	const tokens = readListTokens(sections);
	if (tokens.length === 0) return [];
	const outputs = declaredOutputs(sections, opts.ownerKey);
	const bases = [...new Set(opts.bases)].filter((base) => readPathExists(base));
	const baseDirs = baseDirectories(bases);
	const cap = opts.scanEntryCap ?? READ_SCAN_ENTRY_CAP;
	const roots = opts.keyDir === undefined ? opts.scanRoots : [...new Set([...opts.scanRoots, opts.keyDir])];
	const gaps: ReadPathGap[] = [];
	const scanned = new Map<string, WorkspaceIndex | undefined>();
	const underBase = (candidate: string): boolean =>
		bases.some((base) => readPathExists(path.resolve(base, candidate)));
	// An abbreviated token is refused only when every scan root was indexed
	// completely; one capped root keeps it unrefused.
	let disprovable = true;
	for (const token of tokens) {
		if (isDeclaredOutput(token.path, outputs, opts.ownerKey)) continue;
		if (token.kind === "bare" && FRAMEWORK_OUTPUT_NAMES.has(token.path)) continue;
		if (underBase(token.asWritten) || (token.path !== token.asWritten && underBase(token.path))) continue;
		if (token.kind === "absolute") {
			gaps.push({ section: token.section, path: token.path });
			continue;
		}
		// Anchored: the token names a directory of a base, so it is not an
		// abbreviation of some deeper workspace file.
		if (token.kind === "relative" && baseDirs.has(token.path.slice(0, token.path.indexOf("/")))) {
			gaps.push({ section: token.section, path: token.path });
			continue;
		}
		let resolved = false;
		for (const root of roots) {
			if (!scanned.has(root)) scanned.set(root, readPathExists(root) ? indexWorkspace(root, cap) : undefined);
			const index = scanned.get(root);
			if (index === undefined) continue;
			if (index.capped) {
				disprovable = false;
				continue;
			}
			if (
				token.kind === "relative"
					? index.rels.some((rel) => rel.endsWith(`/${token.path}`))
					: index.names.has(token.path)
			) {
				resolved = true;
				break;
			}
		}
		if (!resolved && disprovable) gaps.push({ section: token.section, path: token.path });
	}
	return gaps;
}

// ── claims: constants (design §2.1/§2.3, parity-locked by T-06) ─────────────

/**
 * Self-reported judgement kind of one claim. The classifier never infers the
 * kind (agreement with the corpus is only 63.5%, RQ-3 §2.4); the card declares
 * it and {@link claimsGaps} only checks that the `判据` prefix agrees.
 */
export const CLAIM_TYPES = ["cmd", "grep", "struct", "manual"] as const;

/** One member of {@link CLAIM_TYPES}. */
export type ClaimType = (typeof CLAIM_TYPES)[number];

/**
 * `unverified` reason vocabulary (design §2.3). Single source: the Python
 * mirror (`autopilot/dispatch.py`) and the T-06 parity lock read this tuple
 * verbatim. Never write a second copy — the `ESCALATED_REASONS` precedent
 * (`packages/multi-workers/decision_points.py:111-120`) records exactly that
 * drift lesson.
 */
export const UNVERIFIED_REASONS = [
	"budget",
	"no-access",
	"not-found",
	"ambiguous",
	"environment",
	"out-of-scope",
	"awaiting-input",
] as const;

/** One member of {@link UNVERIFIED_REASONS}. */
export type UnverifiedReason = (typeof UNVERIFIED_REASONS)[number];

/**
 * Default gate mode (D-006): `advisory` warns only, `enforce` refuses with zero
 * side effects. `MW_CLAIM_GATE=enforce` overrides it at runtime; both sides of
 * the TS/Python pair use the same constant and the same env name.
 */
export const CLAIM_GATE_DEFAULT = "advisory" as const;

/**
 * Calibrated read budget of one dispatch unit (RQ-1 §5, D-007): 30 calls,
 * 393,216 B cumulative, from the p90 single-fetch cost (4,854 tokens) and the
 * <400k chars safe band. `perClaim` is the fetch allowance ONE claim buys
 * (D-014: `6 × n`, capped at `callCap`), `hardCap` the floor(177856/4977)
 * ceiling and `claimByteCap` the per-claim byte allowance. The separate `Σ预算`
 * planning weight (`manual` = 2) only prices the card for `claimsGaps`.
 */
export const CLAIM_BUDGET = {
	perClaim: 6,
	callCap: 30,
	hardCap: 35,
	claimByteCap: 65536,
	byteCapMax: 393216,
} as const;

/** One parsed claim row of the card's `<!-- mw-claims: v1 -->` block. */
export interface Claim {
	/** Normalized `C-01` / `C-01.3` id. */
	id: string;
	/** Lower-cased self-reported 类型, `""` when the cell or column is absent. */
	type: string;
	/** Parent id of a `C-01.3` child row, `""` for a top-level claim. */
	parent: string;
	statement: string;
	falsifier: string;
	locator: string;
	judgement: string;
	/** Parsed 预算; `Number.NaN` when missing or not a non-negative integer. */
	budget: number;
	/** 1-based line of the row in the parsed text (diagnostics only). */
	row: number;
}

/** Result of {@link parseClaimsBlock}. Never throws (P-048). */
export interface ClaimBlock {
	/** A `<!-- mw-claims: v1 -->` marker was seen outside a fence. */
	present: boolean;
	claims: Claim[];
	/** `claim:<row>:unparsable` findings, row = 1-based source line. */
	errors: string[];
}

// ── claims: 解析 / parsing (design §2.1, P-048 tolerance) ────────────────────

/** Opening marker of the card's claims block. */
const CLAIMS_OPEN_RE = /^<!--\s*mw-claims\s*:\s*v1\s*-->$/i;
/** Closing marker; when absent the block tolerates up to the next H2. */
const CLAIMS_CLOSE_RE = /^<!--\s*\/\s*mw-claims\s*-->$/i;
/** H2 on an already-trimmed line: the tolerance end of an unterminated block. */
const CLAIMS_STOP_H2_RE = /^##(?!#)\s+/;
/** Fence opener/closer; same semantics as `worker/output-sections.ts`. */
const CLAIMS_FENCE_RE = /^(`{3,}|~{3,})(.*)$/;

/** `C-01` / `C-01.3` (the `C` is case-insensitive, digits are 2-3 wide). */
const CLAIM_ID_RE = /^C-(\d{2,3})(?:\.(\d+))?$/i;

type ClaimField = "id" | "type" | "statement" | "falsifier" | "locator" | "judgement" | "budget";

/** Field -> header index of one parsed table, filled in header order. */
type ClaimColumns = Partial<Record<ClaimField, number>>;

/**
 * Header aliases per field (P-048, RQ-3 §5.6): column order is free, extra
 * columns are ignored, and either script of the header word is accepted.
 */
const CLAIM_COLUMN_ALIASES: ReadonlyArray<readonly [ClaimField, readonly string[]]> = [
	["id", ["claim", "claim id", "claim id /", "断言", "断言 id"]],
	["type", ["类型", "type", "类别"]],
	["statement", ["陈述", "statement", "主张", "断言内容"]],
	["falsifier", ["反证条件", "反证", "falsifier", "refutation"]],
	["locator", ["定位", "locator", "anchor", "锚点"]],
	["judgement", ["判据", "judgement", "judgment", "criterion"]],
	["budget", ["预算", "budget"]],
];

/** Tracks fenced-code-block state across lines (mirror of the worker copy). */
function advanceClaimFence(
	line: string,
	open: { char: string; len: number } | undefined,
): { char: string; len: number } | undefined {
	const match = CLAIMS_FENCE_RE.exec(line);
	if (match === null) return open;
	const marker = match[1] ?? "";
	const rest = match[2] ?? "";
	const char = marker[0] ?? "";
	if (open === undefined) return { char, len: marker.length };
	if (char === open.char && marker.length >= open.len && rest.trim() === "") return undefined;
	return open;
}

/**
 * Fold the full-width forms the card corpus mixes in (P-048): `：` -> `:`,
 * `｜` -> `|`, full-width digits -> ASCII digits, ideographic space -> space.
 */
function normalizeClaimText(text: string): string {
	return text
		.replace(/[\uFF10-\uFF19]/g, (digit) => String.fromCharCode(digit.charCodeAt(0) - 0xfee0))
		.replace(/\uFF1A/g, ":")
		.replace(/\uFF5C/g, "|")
		.replace(/\u3000/g, " ")
		.trim();
}

/** Cells never carry markdown code fences: strip the backticks a writer adds. */
function stripClaimTicks(text: string): string {
	return text.replace(/`/g, "").trim();
}

/** Split a `| a | b |` row into trimmed cells (leading/trailing pipes dropped). */
function splitClaimRow(line: string): string[] {
	const cells = normalizeClaimText(line).split("|");
	if (cells.length > 0 && (cells[0] ?? "").trim() === "") cells.shift();
	if (cells.length > 0 && (cells[cells.length - 1] ?? "").trim() === "") cells.pop();
	return cells.map((cell) => cell.trim());
}

/** Header of a claims table, `undefined` when the row is not a claims header. */
function matchClaimHeader(cells: string[]): ClaimColumns | undefined {
	const columns: ClaimColumns = {};
	let hasClaimColumn = false;
	for (let i = 0; i < cells.length; i++) {
		const name = stripClaimTicks(normalizeClaimText(cells[i] ?? ""))
			.toLowerCase()
			.replace(/\s+/g, " ")
			.replace(/:$/, "");
		for (const [field, aliases] of CLAIM_COLUMN_ALIASES) {
			if (!aliases.includes(name)) continue;
			if (columns[field] === undefined) columns[field] = i;
			if (field === "id") hasClaimColumn = true;
			break;
		}
	}
	return hasClaimColumn ? columns : undefined;
}

/** `| --- | --- |` separator row (any dash count, optional alignment colons). */
function isClaimSeparatorRow(cells: string[]): boolean {
	if (cells.length === 0) return false;
	return cells.every((cell) => cell === "" || /^:?-{1,}:?$/.test(cell));
}

/** Cell of `field` in `cells`, `""` when the column is absent (P-048). */
function claimCell(cells: string[], columns: ClaimColumns, field: ClaimField): string {
	const index = columns[field];
	if (index === undefined) return "";
	return (cells[index] ?? "").trim();
}

/**
 * Parse the card's `<!-- mw-claims: v1 -->` block (design §2.1).
 *
 * Tolerance is the contract, not a nicety (P-048: an over-strict schema caused
 * 30 minutes of consecutive false refusals): the block end falls back to the
 * next H2 or EOF, column order is free, extra columns are ignored, header
 * words take aliases, full-width `：｜`/digits fold to ASCII, and fenced code
 * blocks contribute nothing. An unparsable row is reported as
 * `claim:<row>:unparsable` and skipped — this function never throws.
 */
export function parseClaimsBlock(text: string): ClaimBlock {
	const block: ClaimBlock = { present: false, claims: [], errors: [] };
	const byId = new Map<string, Claim>();
	let fence: { char: string; len: number } | undefined;
	let inBlock = false;
	let columns: ClaimColumns | undefined;
	const lines = splitLines(text);
	for (let i = 0; i < lines.length; i++) {
		const line = lines[i] ?? "";
		fence = advanceClaimFence(line, fence);
		if (fence !== undefined) continue;
		if (!inBlock) {
			if (CLAIMS_OPEN_RE.test(line)) {
				inBlock = true;
				block.present = true;
			}
			continue;
		}
		if (CLAIMS_CLOSE_RE.test(line) || CLAIMS_STOP_H2_RE.test(line)) {
			inBlock = false;
			columns = undefined;
			continue;
		}
		if (!normalizeClaimText(line).startsWith("|")) {
			columns = undefined;
			continue;
		}
		const cells = splitClaimRow(line);
		if (columns === undefined) {
			columns = matchClaimHeader(cells);
			continue;
		}
		if (isClaimSeparatorRow(cells)) continue;
		const claim = claimFromRow(cells, columns, i + 1, byId);
		if (claim === undefined) {
			block.errors.push(`claim:${i + 1}:unparsable`);
			continue;
		}
		block.claims.push(claim);
		byId.set(claim.id, claim);
	}
	return block;
}

/** One table row -> {@link Claim}, `undefined` when the row cannot be parsed. */
function claimFromRow(
	cells: string[],
	columns: ClaimColumns,
	row: number,
	byId: ReadonlyMap<string, Claim>,
): Claim | undefined {
	const idMatch = CLAIM_ID_RE.exec(stripClaimTicks(claimCell(cells, columns, "id")));
	if (idMatch === null) return undefined;
	const number = idMatch[1] ?? "";
	const child = idMatch[2];
	const parent = child === undefined ? "" : `C-${number}`;
	const id = `C-${number}${child === undefined ? "" : `.${child}`}`;
	if (parent !== "") {
		// RQ-3 §5.1 / B-10: a `父.序号` child row is only legal under a `struct`
		// parent (a struct enumerates the sub-items of one shape).
		const parentClaim = byId.get(parent);
		if (parentClaim === undefined || parentClaim.type !== "struct") return undefined;
	}
	const declaredType = stripClaimTicks(claimCell(cells, columns, "type")).toLowerCase();
	const budgetText = stripClaimTicks(claimCell(cells, columns, "budget"));
	return {
		id,
		// A struct child restates part of the parent shape, so an empty `类型`
		// cell inherits `struct` instead of manufacturing a second gap.
		type: declaredType === "" && parent !== "" ? "struct" : declaredType,
		parent,
		statement: claimCell(cells, columns, "statement"),
		falsifier: claimCell(cells, columns, "falsifier"),
		locator: claimCell(cells, columns, "locator"),
		judgement: claimCell(cells, columns, "judgement"),
		budget: /^\d+$/.test(budgetText) ? Number(budgetText) : Number.NaN,
		row,
	};
}

// ── claims: 校验 / validation (design §2.1, AC-001) ──────────────────────────

/** `判据` prefix each self-reported type must carry (design §2.1). */
const CLAIM_TYPE_PREFIX: Readonly<Record<ClaimType, string>> = {
	cmd: "cmd:",
	grep: "grep:",
	struct: "shape:",
	manual: "manual:",
};

/** `Σ预算` cap, manual rows counted twice (AC-001 ⑤). */
const CLAIM_BUDGET_SUM_MAX = 40;
/** `manual` cap numerator of `min(4, ceil(n/3))` (AC-001 ⑤, RQ-3 §6.1). */
const CLAIM_MANUAL_CAP = 4;
/** Normalized-similarity threshold of the tautology judge (RQ-3 B-5). */
const CLAIM_TAUTOLOGY_SIMILARITY = 0.9;
/** Above this size a `定位` must name a line range (AC-001 ④). */
const CLAIM_LOCATOR_RANGE_BYTES = 32768;
/** D-005: a `cmd` locator is the PM's pre-executed evidence file row. */
const CLAIM_CMD_LOCATOR_RE = /^evidence\/claims\/[^#\s]+#(C-\d{2,3}(?:\.\d+)?)$/i;

/** Resolution outcome of one `定位` cell. */
interface ClaimLocatorTarget {
	kind: "skipped" | "unresolved" | "resolved";
	size: number;
	/** The locator named an explicit `path:a-b` line segment. */
	ranged: boolean;
}

/** A locator names a file when it has a separator or a file extension. */
function looksLikeClaimPath(text: string): boolean {
	if (text.includes("/")) return true;
	return /\.[A-Za-z][A-Za-z0-9]{0,7}$/.test(text);
}

/**
 * Resolve a `定位` cell against `projectDir` without reading content: only
 * `statSync` runs (design §3.1). A bare symbol, a missing file, a non-file and
 * a path outside `projectDir` are all `unresolved` (never a throw).
 */
function resolveClaimLocator(locator: string, projectDir: string): ClaimLocatorTarget {
	const raw = stripClaimTicks(locator);
	if (raw === "" || raw === "-") return { kind: "skipped", size: 0, ranged: false };
	const withoutFragment = raw.replace(/#.*$/, "");
	const range = /^(.*?):(\d+)(?:-(\d+))?$/.exec(withoutFragment);
	const pathText = (range === null ? withoutFragment : (range[1] ?? "")).trim();
	const ranged = range !== null && range[3] !== undefined;
	if (pathText === "" || !looksLikeClaimPath(pathText)) return { kind: "unresolved", size: 0, ranged };
	const absolute = path.resolve(projectDir, pathText);
	const relative = path.relative(projectDir, absolute);
	if (relative === "" || relative === ".." || relative.startsWith(`..${path.sep}`) || path.isAbsolute(relative)) {
		return { kind: "unresolved", size: 0, ranged };
	}
	try {
		const stat = fs.statSync(absolute);
		if (!stat.isFile()) return { kind: "unresolved", size: 0, ranged };
		return { kind: "resolved", size: stat.size, ranged };
	} catch {
		return { kind: "unresolved", size: 0, ranged };
	}
}

/**
 * Negation / absence words plus aspect fillers stripped before the tautology
 * similarity test, so that "X 已修复" vs "X 未修复" compares the same
 * remainder (RQ-3 B-5: the whole point is that a minimal rewrite only differs
 * by these words). Longest-first so `不再` wins over `不` and `已经` over `已`.
 */
const CLAIM_NEGATION_TOKENS: readonly string[] = [
	"已经",
	"不再",
	"不会",
	"不能",
	"不得",
	"没有",
	"无法",
	"禁止",
	"absent",
	"cannot",
	"didn't",
	"doesn't",
	"failed",
	"fails",
	"isn't",
	"aren't",
	"missing",
	"never",
	"without",
	"can't",
	"fail",
	"not",
	"已",
	"不",
	"未",
	"无",
	"非",
	"否",
	"缺",
].sort((a, b) => b.length - a.length);

/** Drop negation words (ASCII ones with word boundaries), then all separators. */
function normalizeClaimSimilarityText(text: string): string {
	let out = text.toLowerCase().replace(/`/g, " ");
	for (const token of CLAIM_NEGATION_TOKENS) {
		out = /^[a-z']+$/.test(token) ? out.replace(new RegExp(`\\b${token}\\b`, "gi"), " ") : out.split(token).join(" ");
	}
	return out.replace(/[^\p{L}\p{N}]+/gu, "");
}

/** Levenshtein distance over code points (both inputs are short in practice). */
function claimEditDistance(a: string, b: string): number {
	const left = Array.from(a);
	const right = Array.from(b);
	let previous: number[] = right.map((_, index) => index);
	previous = [0, ...previous];
	for (let i = 1; i <= left.length; i++) {
		const current: number[] = [i];
		for (let j = 1; j <= right.length; j++) {
			const cost = left[i - 1] === right[j - 1] ? 0 : 1;
			current[j] = Math.min(
				(previous[j] ?? Number.POSITIVE_INFINITY) + 1,
				(current[j - 1] ?? Number.POSITIVE_INFINITY) + 1,
				(previous[j - 1] ?? Number.POSITIVE_INFINITY) + cost,
			);
		}
		previous = current;
	}
	return previous[right.length] ?? 0;
}

/** Artifact tokens (paths, symbols, commands) that a `判据` can point at. */
const CLAIM_ARTIFACT_TOKEN_RE = /[A-Za-z0-9_][A-Za-z0-9_./-]*/g;

/** Artifact tokens of a `判据`, with the leading type prefix removed. */
function claimJudgementArtifacts(judgement: string): string[] {
	const body = judgement.replace(/^\s*(?:cmd|grep|shape|manual)\s*:\s*/i, "");
	const tokens = body.match(CLAIM_ARTIFACT_TOKEN_RE) ?? [];
	return tokens.filter((token) => token.length >= 3);
}

/**
 * Tautology judge (RQ-3 B-5): `陈述` and `反证条件` become the same text once
 * negation words are dropped (similarity >= 0.90) AND the `判据` names no
 * artifact that `陈述` does not already name. Any new artifact (path, symbol,
 * command) means the claim is still falsifiable, so it is not tautological.
 */
function isTautologicalClaim(claim: Claim): boolean {
	if (claim.statement === "" || claim.falsifier === "" || claim.judgement === "") return false;
	const statement = normalizeClaimSimilarityText(claim.statement);
	const falsifier = normalizeClaimSimilarityText(claim.falsifier);
	if (statement === "" || falsifier === "") return false;
	const distance = claimEditDistance(statement, falsifier);
	const similarity = 1 - distance / Math.max(statement.length, falsifier.length);
	if (similarity < CLAIM_TAUTOLOGY_SIMILARITY) return false;
	const haystack = claim.statement.toLowerCase();
	return !claimJudgementArtifacts(claim.judgement).some((token) => !haystack.includes(token.toLowerCase()));
}

/** Options of {@link claimsGaps}. */
export interface ClaimsGapOptions {
	/** Absolute project root the `定位` paths resolve against. */
	projectDir: string;
	/** `true` upgrades the advisory findings to gaps (D-006 grey release). */
	enforce: boolean;
}

/**
 * Judge a parsed claims block (design §2.1/§3.1, AC-001). Never throws.
 *
 * Structural gaps (`type` / `statement` / `falsifier` / `locator` /
 * `judgement` / `budget`) are gaps in both modes: a claim missing a required
 * cell is not a claim. The soft findings — `type-prefix`, `cmd-locator`,
 * `locator-unresolved`, `locator-range`, `tautology` and the two `claims:*`
 * aggregates — are returned only when `opts.enforce` is true; an advisory
 * caller gets `[]` for them here and can re-query with `enforce: true` to
 * render the same string list as warnings (D-006: advisory warns, never
 * refuses).
 *
 * Item shapes are frozen because T-02 concatenates them into the refusal text:
 * `claim:<id>:<element>` and `claims:<rule>:<detail>`.
 */
export function claimsGaps(block: ClaimBlock, opts: ClaimsGapOptions): string[] {
	const structural: string[] = [];
	const advisory: string[] = [];
	let budgetSum = 0;
	let manualCount = 0;
	for (const claim of block.claims) {
		const type = claim.type.toLowerCase();
		const known = (CLAIM_TYPES as readonly string[]).includes(type);
		budgetSum += type === "manual" ? 2 : 1;
		if (type === "manual") manualCount += 1;
		if (!known) structural.push(`claim:${claim.id}:type`);
		if (claim.statement === "") structural.push(`claim:${claim.id}:statement`);
		if (claim.falsifier === "") structural.push(`claim:${claim.id}:falsifier`);
		if (claim.locator === "") structural.push(`claim:${claim.id}:locator`);
		if (claim.judgement === "") structural.push(`claim:${claim.id}:judgement`);
		if (!Number.isInteger(claim.budget) || claim.budget < 0) structural.push(`claim:${claim.id}:budget`);
		if (!known) continue;
		if (claim.judgement !== "") {
			const prefix = CLAIM_TYPE_PREFIX[type as ClaimType];
			if (!claim.judgement.trim().toLowerCase().startsWith(prefix)) advisory.push(`claim:${claim.id}:type-prefix`);
		}
		if (type === "cmd" && claim.locator !== "") {
			const cmdLocator = CLAIM_CMD_LOCATOR_RE.exec(stripClaimTicks(claim.locator));
			if (cmdLocator === null || (cmdLocator[1] ?? "").toUpperCase() !== claim.id.toUpperCase()) {
				advisory.push(`claim:${claim.id}:cmd-locator`);
			}
		}
		const target = resolveClaimLocator(claim.locator, opts.projectDir);
		if (target.kind === "unresolved") advisory.push(`claim:${claim.id}:locator-unresolved`);
		if (target.kind === "resolved" && target.size > CLAIM_LOCATOR_RANGE_BYTES && !target.ranged) {
			advisory.push(`claim:${claim.id}:locator-range`);
		}
		if (isTautologicalClaim(claim)) advisory.push(`claim:${claim.id}:tautology`);
	}
	const total = block.claims.length;
	if (budgetSum > CLAIM_BUDGET_SUM_MAX) advisory.push(`claims:budget-sum:${budgetSum}>${CLAIM_BUDGET_SUM_MAX}`);
	const manualCap = Math.min(CLAIM_MANUAL_CAP, Math.ceil(total / 3));
	if (manualCount > manualCap) advisory.push(`claims:manual-overflow:${manualCount}/${total}`);
	return opts.enforce ? [...structural, ...advisory] : structural;
}

// ── claims: 预算 / budget (design §4, AC-003) ────────────────────────────────

/**
 * Read-scope caps derived from the claims block (design §4, D-014):
 * `fileCap = min(30, perClaim × n)`, `byteCap = min(393,216, 65,536 × n)`.
 * The file cap is a FETCH allowance per claim (6 calls), not the `Σ预算`
 * planning weight: `Σ预算` prices a card (a `manual` claim counts double because
 * it buys PM attention) and is gated at 40 by `claimsGaps`, while the worker
 * needs a read budget that scales with how many claims it must settle —
 * `Σ预算` gave a 5-claim grep card 5 calls and starved it after the 5th
 * (measured, T-07 e2e: `5/5 calls already allowed`).
 * No claims means no derived cap — `{ fileCap: 0, byteCap: 0 }` lets the caller
 * keep the project-level default instead of zeroing a read budget.
 */
export function claimBudgetCaps(claims: Claim[]): { fileCap: number; byteCap: number } {
	if (claims.length === 0) return { fileCap: 0, byteCap: 0 };
	return {
		fileCap: Math.min(CLAIM_BUDGET.callCap, CLAIM_BUDGET.perClaim * claims.length),
		byteCap: Math.min(CLAIM_BUDGET.byteCapMax, CLAIM_BUDGET.claimByteCap * claims.length),
	};
}
