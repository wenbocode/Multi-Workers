import * as fs from "node:fs";
import { tmpdir } from "node:os";
import * as path from "node:path";
import { fauxAssistantMessage } from "@earendil-works/pi-ai";
import { afterEach, expect, it, vi } from "vitest";
import type { ExtensionUIContext } from "../../src/core/extensions/types.ts";
import { registerGoalCommand } from "../../src/extensions/agent-team-loop/pm/goal-command.ts";
import { registerSpecGoalCommand } from "../../src/extensions/agent-team-loop/pm/spec-goal-command.ts";
import { createHarness, type Harness } from "./harness.ts";

const roots: string[] = [];
const harnesses: Harness[] = [];

afterEach(() => {
	for (const harness of harnesses.splice(0)) harness.cleanup();
	for (const root of roots.splice(0)) fs.rmSync(root, { recursive: true, force: true });
});

async function setup(goalContent?: string) {
	const project = fs.mkdtempSync(path.join(tmpdir(), "mw-goal-command-"));
	roots.push(project);
	const docs = path.join(project, ".agenticdoc");
	fs.mkdirSync(docs, { recursive: true });
	if (goalContent !== undefined) {
		fs.writeFileSync(path.join(docs, "goal.md"), goalContent, "utf8");
	}
	const harness = await createHarness({
		extensionFactories: [
			(pi) => {
				registerGoalCommand(pi, project);
				registerSpecGoalCommand(pi, project);
			},
		],
	});
	harnesses.push(harness);
	const notify = vi.fn();
	await harness.session.bindExtensions({
		uiContext: { notify } as unknown as ExtensionUIContext,
		mode: "tui",
	});
	return { project, docs, harness, notify };
}

it("starts workflow-goal co-creation without requiring a claimed SDD key when goal.md is draft or missing", async () => {
	const { harness, notify } = await setup("> status: draft\n\n## Goal\n\n<!-- pending -->\n");
	let seenUserText = "";
	harness.setResponses([
		(context) => {
			const last = context.messages[context.messages.length - 1];
			seenUserText =
				typeof last?.content === "string"
					? last.content
					: Array.isArray(last?.content)
						? last.content.map((part) => (part.type === "text" ? part.text : "")).join("\n")
						: "";
			return fauxAssistantMessage("我们先从 Step 1 开始梳理项目总目标。");
		},
	]);

	await harness.session.prompt("/goal");
	await harness.session.agent.waitForIdle();

	expect(notify).not.toHaveBeenCalledWith("请先在本窗口认领一个进行中的 SDD key。", "error");
	expect(seenUserText).toContain("[agent-team-loop] /goal");
	expect(seenUserText).toContain("尚未确立");
	expect(seenUserText).toContain("workflow-goal");
});

it("passes user arguments and notes established status when goal.md is already active", async () => {
	const { harness } = await setup("> status: active\n\n## Goal\nBuild a fast tool.\n");
	let seenUserText = "";
	harness.setResponses([
		(context) => {
			const last = context.messages[context.messages.length - 1];
			seenUserText =
				typeof last?.content === "string"
					? last.content
					: Array.isArray(last?.content)
						? last.content.map((part) => (part.type === "text" ? part.text : "")).join("\n")
						: "";
			return fauxAssistantMessage("已读取当前项目总目标。");
		},
	]);

	await harness.session.prompt("/goal 补充支持 UE 插件");
	await harness.session.agent.waitForIdle();

	expect(seenUserText).toContain("已确立");
	expect(seenUserText).toContain("用户补充说明：补充支持 UE 插件");
});

it("keeps /mw-spec-goal SDD key guard intact alongside /goal", async () => {
	const { harness, notify } = await setup();
	await harness.session.prompt("/mw-spec-goal");
	expect(notify).toHaveBeenCalledWith("请先在本窗口认领一个进行中的 SDD key。", "error");
});
