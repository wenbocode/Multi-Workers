#!/usr/bin/env node

import { execFileSync } from "node:child_process";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { type ModelDataManifest, syncModelDataToDist } from "./model-data.ts";

const packageRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = resolve(packageRoot, "../..");
const args = new Set(process.argv.slice(2));
const checkOnly = args.has("--check-only");
const allowDowngrade = args.has("--allow-downgrade");

function readGitHeadDistManifest(): ModelDataManifest | undefined {
	try {
		const raw = execFileSync("git", ["show", "HEAD:packages/ai/dist/providers/data/.manifest.json"], {
			cwd: repoRoot,
			encoding: "utf8",
			stdio: ["ignore", "pipe", "ignore"],
		});
		const parsed = JSON.parse(raw) as Partial<ModelDataManifest>;
		if (
			typeof parsed.schemaVersion === "number" &&
			typeof parsed.generatedAt === "string" &&
			typeof parsed.structureHash === "string" &&
			typeof parsed.files === "object" &&
			parsed.files !== null
		) {
			return parsed as ModelDataManifest;
		}
		return undefined;
	} catch {
		return undefined;
	}
}

try {
	const baselineManifest = readGitHeadDistManifest();
	syncModelDataToDist(packageRoot, {
		baselineManifest,
		baselineLabel: "HEAD:packages/ai/dist/providers/data",
		allowDowngrade,
		checkOnly,
	});
	if (checkOnly) {
		console.log("Model data downgrade guard passed.");
	} else {
		console.log(`Synced model data to ${join(packageRoot, "dist", "providers", "data")}`);
	}
} catch (error) {
	console.error(error instanceof Error ? error.message : String(error));
	process.exitCode = 1;
}
