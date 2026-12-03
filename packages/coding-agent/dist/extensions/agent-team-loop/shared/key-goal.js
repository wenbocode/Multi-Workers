import { randomUUID } from "node:crypto";
import * as fs from "node:fs";
import * as path from "node:path";
import { keyNameRefusal } from "./index-store.js";
import { GOAL_REANCHOR_PROMPT } from "./spec-goal-prompt.js";
const KEY_GOAL_HEADING = "## [mw] Current key goal";
export const KEY_GOAL_REANCHOR_HEADING = "[mw 主线回锚]";
export const SPEC_GOAL_CONFIG_FILE = "spec-goal.json";
const GOAL_ALIGNMENT = /^(?:§0(?:\s|$)|Goal Alignment$)/i;
const SPEC_GOAL = /^spec_goal$/;
function readKeyDoc(docRoot, key, file) {
    try {
        const expected = path.join(fs.realpathSync(docRoot), key, file);
        const resolved = fs.realpathSync(expected);
        if (path.relative(expected, resolved) !== "" || !fs.statSync(resolved).isFile())
            return "";
        return fs
            .readFileSync(resolved, "utf8")
            .replace(/^\uFEFF/, "")
            .replace(/\r\n?/g, "\n")
            .replace(/<!--[\s\S]*?(?:-->|$)/g, "");
    }
    catch {
        return "";
    }
}
function sectionRange(lines, level, title) {
    let start = -1;
    let fence = "";
    for (const [index, line] of lines.entries()) {
        const marker = /^ {0,3}(`{3,}|~{3,})/.exec(line)?.[1];
        if (fence) {
            if (marker?.[0] === fence[0] && marker.length >= fence.length && line.trim() === marker)
                fence = "";
            continue;
        }
        if (marker) {
            fence = marker;
            continue;
        }
        const heading = /^ {0,3}(#{1,6})[ \t]+(.+?)\s*#*\s*$/.exec(line);
        if (!heading)
            continue;
        const headingLevel = heading[1].length;
        if (start !== -1 && headingLevel <= level)
            return [start, index];
        if (start === -1 && headingLevel === level && title.test(heading[2]))
            start = index + 1;
    }
    return start === -1 ? undefined : [start, lines.length];
}
function sectionBody(text, level, title) {
    const lines = text.split("\n");
    const range = sectionRange(lines, level, title);
    return range
        ? lines
            .slice(...range)
            .join("\n")
            .trim()
        : "";
}
function specGoal(text) {
    return sectionBody(sectionBody(text, 2, GOAL_ALIGNMENT), 3, SPEC_GOAL);
}
/** Add a confirmed goal while retaining the existing spec's bytes and line endings. */
export function insertKeySpecGoal(spec, goal) {
    const lines = spec.split("\n");
    const visible = spec
        .replace(/^\uFEFF/, "")
        .replace(/<!--[\s\S]*?(?:-->|$)/g, (comment) => comment.replace(/[^\n]/g, " "))
        .split("\n");
    const alignment = sectionRange(visible, 2, GOAL_ALIGNMENT);
    const existing = alignment && sectionRange(visible.slice(...alignment), 3, SPEC_GOAL);
    if (alignment &&
        existing &&
        visible
            .slice(alignment[0] + existing[0], alignment[0] + existing[1])
            .join("")
            .trim())
        return undefined;
    const eol = spec.includes("\r\n") ? "\r\n" : "\n";
    const heading = alignment ? "" : `## §0 Goal Alignment${eol}${eol}`;
    const subheading = existing ? "" : `### spec_goal${eol}${eol}`;
    let position = 0;
    if (alignment) {
        position = existing ? alignment[0] + existing[0] : alignment[1];
    }
    else {
        const firstSection = sectionRange(visible, 2, /./);
        position = firstSection ? firstSection[0] - 1 : lines.length;
    }
    const before = lines.slice(0, position).join("\n");
    const after = lines.slice(position).join("\n");
    const bom = position === 0 && spec.startsWith("\uFEFF") ? "\uFEFF" : "";
    const separator = !position ? bom : before.endsWith("\n") ? eol : `${before.endsWith("\r") ? "\n" : eol}${eol}`;
    const updated = `${before}${separator}${heading}${subheading}${goal.replace(/\r?\n/g, eol)}${eol}${eol}${after.slice(bom.length)}`;
    if (specGoal(updated
        .replace(/^\uFEFF/, "")
        .replace(/\r\n?/g, "\n")
        .replace(/<!--[\s\S]*?(?:-->|$)/g, "")) !== goal.replace(/\r\n?/g, "\n"))
        throw new Error("无法在 spec.md 中找到可读取的 spec_goal 位置，请检查 Markdown 结构。");
    return updated;
}
export function isKeySpecGoalEnabled(docRoot, key) {
    if (!key || keyNameRefusal(key))
        return false;
    try {
        const root = fs.realpathSync(docRoot);
        const expected = path.join(root, key, SPEC_GOAL_CONFIG_FILE);
        const resolved = fs.realpathSync(expected);
        if (path.relative(expected, resolved) !== "" || !fs.statSync(resolved).isFile())
            return false;
        const parsed = JSON.parse(fs.readFileSync(resolved, "utf8").replace(/^\uFEFF/, ""));
        return (typeof parsed === "object" &&
            parsed !== null &&
            !Array.isArray(parsed) &&
            parsed.enabled === true);
    }
    catch {
        return false;
    }
}
export function writeKeySpecGoalEnabled(docRoot, key, enabled) {
    if (!key || keyNameRefusal(key))
        throw new Error("无效的 key 名称。");
    const root = fs.realpathSync(docRoot);
    const keyDir = path.join(root, key);
    fs.mkdirSync(keyDir, { recursive: true });
    const resolvedDir = fs.realpathSync(keyDir);
    if (path.relative(keyDir, resolvedDir) !== "" || !fs.statSync(resolvedDir).isDirectory())
        throw new Error("key 目录必须位于控制工作区内。");
    const target = path.join(resolvedDir, SPEC_GOAL_CONFIG_FILE);
    if (fs.existsSync(target) &&
        (path.relative(target, fs.realpathSync(target)) !== "" || !fs.statSync(target).isFile()))
        throw new Error("spec-goal.json 必须是控制工作区内的常规文件。");
    const temporary = path.join(resolvedDir, `.spec-goal-toggle-${randomUUID()}.tmp`);
    try {
        fs.writeFileSync(temporary, `${JSON.stringify({ enabled }, null, 2)}\n`, { flag: "wx" });
        fs.renameSync(temporary, target);
    }
    finally {
        fs.rmSync(temporary, { force: true });
    }
}
export function readKeyGoal(docRoot, key) {
    if (!key || keyNameRefusal(key))
        return "";
    const mwLite = readKeyDoc(docRoot, key, "mw_lite.md");
    const mwLiteHeader = mwLite.split(/^##[ \t]+/m, 1)[0];
    const legacyLite = readKeyDoc(docRoot, key, "codex_doc.md");
    const legacyHeader = legacyLite.split(/^##[ \t]+/m, 1)[0];
    if (/^- Workflow:[ \t]*mw-lite[ \t]*$/m.test(mwLiteHeader)) {
        return sectionBody(mwLite, 2, /^目标$/);
    }
    if (/^- Workflow:[ \t]*codex-lite[ \t]*$/m.test(legacyHeader)) {
        return sectionBody(legacyLite, 2, /^目标$/);
    }
    return specGoal(readKeyDoc(docRoot, key, "spec.md"));
}
export function appendKeyGoal(systemPrompt, docRoot, key) {
    if (!key || systemPrompt.includes(KEY_GOAL_HEADING) || !isKeySpecGoalEnabled(docRoot, key))
        return systemPrompt;
    const goal = readKeyGoal(docRoot, key);
    if (!goal)
        return systemPrompt;
    const block = `${KEY_GOAL_HEADING} (${key})\n\n${goal}`;
    return systemPrompt ? `${systemPrompt}\n\n${block}` : block;
}
export function formatKeyGoalReanchor(docRoot, key) {
    if (!key || !isKeySpecGoalEnabled(docRoot, key))
        return "";
    const goal = readKeyGoal(docRoot, key);
    if (!goal)
        return "";
    return `${KEY_GOAL_REANCHOR_HEADING} (${key})\n${goal}\n${GOAL_REANCHOR_PROMPT}`;
}
//# sourceMappingURL=key-goal.js.map