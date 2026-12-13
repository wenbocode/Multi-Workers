import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { engineCopyBlockReason } from "../../src/extensions/agent-team-loop/shared/workspace-engine-guard.ts";
import { parseWriteFaceEntries } from "../../src/extensions/agent-team-loop/shared/write-face.ts";
import {
	type BashWriteScopeConfig,
	checkBashWriteScopeTarget,
	extractBashWriteCandidates,
	tokenizeShellCommand,
} from "../../src/extensions/agent-team-loop/worker/worker-mode.ts";

const tempDirs: string[] = [];

function makeTempDir(): string {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "mw-ps-parser-"));
	tempDirs.push(dir);
	return dir;
}

afterEach(() => {
	for (const dir of tempDirs.splice(0)) {
		fs.rmSync(dir, { recursive: true, force: true });
	}
});

describe("tokenizeShellCommand — block braces and CRLF", () => {
	it("emits `{` and `}` as operators for PowerShell scriptblocks", () => {
		const tokens = tokenizeShellCommand('foreach ($name in $names) { $response | Set-Content "$e/api-$name.json" }');
		expect(tokens.filter((t) => t.text === "{" || t.text === "}")).toEqual([
			{ text: "{", operator: true, verbatim: true },
			{ text: "}", operator: true, verbatim: true },
		]);
	});

	it("handles compact blocks without surrounding spaces (`){...}`, `try{...}catch{...}`)", () => {
		const compact = tokenizeShellCommand('foreach ($n in $ns){$r | Set-Content "$e/$n.json"}');
		expect(compact.filter((t) => t.text === "{" || t.text === "}")).toEqual([
			{ text: "{", operator: true, verbatim: true },
			{ text: "}", operator: true, verbatim: true },
		]);
		const tryCatch = tokenizeShellCommand('try{Set-Content a.txt "x"}catch{Set-Content b.txt "y"}');
		expect(tryCatch.filter((t) => t.text === "{" || t.text === "}")).toHaveLength(4);
		expect(tryCatch.filter((t) => t.text === "{" || t.text === "}").every((t) => t.operator)).toBe(true);
	});

	it(`preserves \`{}\` placeholders, \`\${VAR}\` expansions, and brace expansions as non-operator words`, () => {
		const findTokens = tokenizeShellCommand("find . -exec rm {} \\;");
		expect(findTokens.find((t) => t.text === "{}")).toEqual({ text: "{}", operator: false, verbatim: false });

		const varTokens = tokenizeShellCommand(`echo \${HOME}/a.txt \${a:-{b}}`);
		expect(varTokens.map((t) => ({ text: t.text, operator: t.operator, verbatim: t.verbatim }))).toEqual([
			{ text: "echo", operator: false, verbatim: true },
			{ text: `\${HOME}/a.txt`, operator: false, verbatim: false },
			{ text: `\${a:-{b}}`, operator: false, verbatim: false },
		]);

		const braceTokens = tokenizeShellCommand("rm {a,b}.txt {1..3}.txt file.{js,ts}");
		expect(braceTokens.map((t) => ({ text: t.text, operator: t.operator, verbatim: t.verbatim }))).toEqual([
			{ text: "rm", operator: false, verbatim: true },
			{ text: "{a,b}.txt", operator: false, verbatim: false },
			{ text: "{1..3}.txt", operator: false, verbatim: false },
			{ text: "file.{js,ts}", operator: false, verbatim: false },
		]);
	});

	it("treats unquoted CR (`\\r`) as whitespace so CRLF commands stay clean", () => {
		const tokens = tokenizeShellCommand('Set-Content\r\n"$e/api.json"\r\n');
		expect(tokens.some((t) => t.text.includes("\r"))).toBe(false);
		expect(tokens[0]).toEqual({ text: "Set-Content", operator: false, verbatim: true });
	});
});

describe("extractBashWriteCandidates — PowerShell loops, blocks, and cmdlet arguments", () => {
	it("does not misparse loop closing `}` as a second write target (reported incident)", () => {
		const singleLine = 'foreach ($name in $names) { $response | Set-Content "$e/api-$name.json" }';
		expect(extractBashWriteCandidates(singleLine)).toEqual([
			{ target: "$e/api-$name.json", pattern: "set-content", verbatim: false },
		]);

		const multiLineLf = 'foreach ($name in $names) {\n    $response | Set-Content "$e/api-$name.json"\n}';
		expect(extractBashWriteCandidates(multiLineLf)).toEqual([
			{ target: "$e/api-$name.json", pattern: "set-content", verbatim: false },
		]);

		const multiLineCrlf = 'foreach ($name in $names) {\r\n    $response | Set-Content "$e/api-$name.json"\r\n}';
		expect(extractBashWriteCandidates(multiLineCrlf)).toEqual([
			{ target: "$e/api-$name.json", pattern: "set-content", verbatim: false },
		]);

		const compact = 'foreach ($name in $names){$response | Set-Content "$e/api-$name.json"}';
		expect(extractBashWriteCandidates(compact)).toEqual([
			{ target: "$e/api-$name.json", pattern: "set-content", verbatim: false },
		]);

		const wrapped = 'pwsh -c "foreach (\\$n in \\$ns) { \\$r | Set-Content \\"\\$e/api-\\$n.json\\" }"';
		expect(extractBashWriteCandidates(wrapped)).toEqual([
			{ target: "$e/api-$n.json", pattern: "set-content", verbatim: false },
		]);
	});

	it("still extracts real writes inside blocks without a leading pipe or newline", () => {
		expect(extractBashWriteCandidates('foreach ($n in $ns) { Set-Content "packages/evil.ts" "x" }')).toEqual([
			{ target: "packages/evil.ts", pattern: "set-content", verbatim: true },
		]);
		expect(extractBashWriteCandidates("if ($ok) { cp src.txt dst.txt }")).toEqual([
			{ target: "dst.txt", pattern: "cp", verbatim: true },
		]);
		expect(extractBashWriteCandidates("foreach ($x in $xs) { rm evil.txt }")).toEqual([
			{ target: "evil.txt", pattern: "rm", verbatim: true },
		]);
		expect(extractBashWriteCandidates('try{Set-Content a.txt "v"}catch{Set-Content b.txt "w"}')).toEqual([
			{ target: "a.txt", pattern: "set-content", verbatim: true },
			{ target: "b.txt", pattern: "set-content", verbatim: true },
		]);
		expect(
			extractBashWriteCandidates('$names | ForEach-Object { $response | Set-Content "$e/api-$_.json" }'),
		).toEqual([{ target: "$e/api-$_.json", pattern: "set-content", verbatim: false }]);
	});

	it("ignores positional -Value/-Encoding and handles PowerShell switch flags, colon syntax, and comma arrays", () => {
		expect(extractBashWriteCandidates('Set-Content "$e/out.json" "hello"')).toEqual([
			{ target: "$e/out.json", pattern: "set-content", verbatim: false },
		]);
		expect(extractBashWriteCandidates('Set-Content -Path "out.json" "hello"')).toEqual([
			{ target: "out.json", pattern: "set-content -Path", verbatim: true },
		]);
		expect(extractBashWriteCandidates('Set-Content -Force "out.json" "hello"')).toEqual([
			{ target: "out.json", pattern: "set-content", verbatim: true },
		]);
		expect(extractBashWriteCandidates('Out-File -Append "out.log"')).toEqual([
			{ target: "out.log", pattern: "out-file", verbatim: true },
		]);
		expect(extractBashWriteCandidates('Remove-Item -Recurse -Force "stale.txt"')).toEqual([
			{ target: "stale.txt", pattern: "remove-item", verbatim: true },
		]);
		expect(extractBashWriteCandidates('New-Item -ItemType Directory -Force "out-dir"')).toEqual([
			{ target: "out-dir", pattern: "new-item", verbatim: true },
		]);
		expect(extractBashWriteCandidates('Set-Content -Path:"out.json" -Value:"hello"')).toEqual([
			{ target: "out.json", pattern: "set-content -Path", verbatim: true },
		]);
		expect(extractBashWriteCandidates('Set-Content -Path "a.txt", "b.txt" -Value "x"')).toEqual([
			{ target: "a.txt", pattern: "set-content -Path", verbatim: true },
			{ target: "b.txt", pattern: "set-content -Path", verbatim: true },
		]);
		expect(extractBashWriteCandidates('Set-Content -Value "line1", "line2" "out.txt"')).toEqual([
			{ target: "out.txt", pattern: "set-content", verbatim: true },
		]);
		expect(extractBashWriteCandidates('Set-Content -Path "out.json" -Value \'{"version":1}\'')).toEqual([
			{ target: "out.json", pattern: "set-content -Path", verbatim: true },
		]);
	});

	it("allows the reported foreach Set-Content command under a declared write_face while blocking literal out-of-face writes", () => {
		const root = makeTempDir();
		const trueRoot = path.join(root, ".agenticdoc");
		const keyDir = path.join(trueRoot, "k1");
		const taskDir = path.join(keyDir, "workers", "t1");
		fs.mkdirSync(taskDir, { recursive: true });
		const parsedFace = parseWriteFaceEntries(["src/allowed/**"], {
			base: root,
			caseInsensitive: process.platform === "win32",
		});
		expect(parsedFace.kind).toBe("declared");
		if (parsedFace.kind !== "declared") return;

		const config: BashWriteScopeConfig = {
			projectRoot: root,
			taskDir,
			keyDir,
			trueRoot,
			writeScope: undefined,
			roleClass: "writable",
			writeFace: parsedFace.face,
		};

		const okCandidates = extractBashWriteCandidates(
			'foreach ($name in $names) { $response | Set-Content "$e/api-$name.json" }',
		);
		expect(okCandidates).toHaveLength(1);
		for (const candidate of okCandidates) {
			expect(checkBashWriteScopeTarget(config, candidate.target, candidate.verbatim).allowed).toBe(true);
		}

		const badCandidates = extractBashWriteCandidates('foreach ($n in $ns) { Set-Content "src/other/evil.ts" "x" }');
		expect(badCandidates).toEqual([{ target: "src/other/evil.ts", pattern: "set-content", verbatim: true }]);
		expect(checkBashWriteScopeTarget(config, badCandidates[0].target, badCandidates[0].verbatim)).toMatchObject({
			allowed: false,
			rule: "write-scope",
		});
	});

	it("still blocks engine source copy inside a PowerShell scriptblock", () => {
		const root = makeTempDir();
		const control = path.join(root, "control");
		const game = path.join(root, "game");
		const engine = path.join(root, "engine");
		fs.mkdirSync(control, { recursive: true });
		fs.mkdirSync(game, { recursive: true });
		fs.mkdirSync(path.join(engine, "Source"), { recursive: true });
		const engineFile = path.join(engine, "Source", "Foo.cpp");
		fs.writeFileSync(engineFile, "// engine", "utf8");

		const reason = engineCopyBlockReason(
			{
				mode: "dual",
				controlRoot: control,
				gameRoot: game,
				engineRoot: engine,
				engineWritable: false,
				parentRoot: null,
				partitionRoot: null,
				roots: null,
				vcs: "none",
				uproject: null,
				toolchain: {},
				ignore: { deny_globs: [] },
				contract: { forbidden_paths: [], conventions: null, docs: [] },
				source: "target-yml",
			},
			game,
			`foreach ($f in $files) { cp '${engineFile}' Foo.cpp }`,
		);
		expect(reason).toContain("engine-copy-forbidden");
	});
});
