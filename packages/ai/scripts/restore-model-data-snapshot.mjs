#!/usr/bin/env node
// Restore a tracked provider model snapshot into the ignored src/providers/data.
// Default mode restores the pinned check baseline recorded in model-data-check-snapshot.json
// for reproducible `npm run check` / type-checking of checked-in tests.
// `--runtime` restores the latest committed runtime catalog from HEAD (or `--ref <ref>`),
// and `--include-dist` also restores packages/ai/dist/providers/data from that ref.
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "../../..");
const source = "packages/ai/dist/providers/data";
const srcTarget = join(root, "packages/ai/src/providers/data");
const distTarget = join(root, "packages/ai/dist/providers/data");

const argv = process.argv.slice(2);
const runtimeMode = argv.includes("--runtime");
const includeDist = argv.includes("--include-dist");
const refFlagIndex = argv.indexOf("--ref");
const explicitRef = refFlagIndex >= 0 ? argv[refFlagIndex + 1] : undefined;
if (refFlagIndex >= 0 && !explicitRef) {
	throw new Error("--ref requires a git ref argument");
}

let ref;
let modeLabel;
if (runtimeMode) {
	ref = explicitRef ?? "HEAD";
	modeLabel = "runtime";
} else {
	if (explicitRef) {
		throw new Error("--ref is only supported with --runtime");
	}
	const snapshot = JSON.parse(readFileSync(join(root, "packages/ai/model-data-check-snapshot.json"), "utf8"));
	if (!/^[a-f0-9]{40}$/.test(snapshot.gitRef)) throw new Error("The check snapshot must name an exact Git commit");
	ref = snapshot.gitRef;
	const manifest = JSON.parse(execFileSync("git", ["show", `${ref}:${source}/.manifest.json`], { cwd: root }));
	if (manifest.generatedAt !== snapshot.generatedAt || manifest.structureHash !== snapshot.structureHash) {
		throw new Error("The check snapshot manifest does not match its recorded source");
	}
	modeLabel = "check";
}

const resolvedCommit = execFileSync("git", ["rev-parse", "--verify", `${ref}^{commit}`], { cwd: root })
	.toString("utf8")
	.trim();

const names = execFileSync("git", ["ls-tree", "--name-only", resolvedCommit, `${source}/`], { cwd: root })
	.toString("utf8")
	.split(/\r?\n/)
	.filter(Boolean)
	.map((line) => line.split("/").pop());
if (names.length === 0 || !names.includes(".manifest.json")) {
	throw new Error(`No tracked provider model snapshot at ${resolvedCommit}:${source}`);
}

const targets = includeDist ? [srcTarget, distTarget] : [srcTarget];
const fileBuffers = new Map();
for (const name of names) {
	fileBuffers.set(
		name,
		execFileSync("git", ["show", `${resolvedCommit}:${source}/${name}`], {
			cwd: root,
			maxBuffer: 64 * 1024 * 1024,
		}),
	);
}

for (const target of targets) {
	rmSync(target, { recursive: true, force: true });
	mkdirSync(target, { recursive: true });
	for (const [name, bytes] of fileBuffers) {
		writeFileSync(join(target, name), bytes);
	}
}

console.log(
	`Restored ${names.length} ${modeLabel} files from ${resolvedCommit} (${source}) to ${targets.join(", ")}`,
);
