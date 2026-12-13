import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { describe, expect, it } from "vitest";
import { dispatchTask } from "../../src/extensions/agent-team-loop/pm/task-dispatcher.ts";
import {
	DISPATCH_TYPE_VOCABULARY,
	TYPES_WITHOUT_EXTRA_RULES,
} from "../../src/extensions/agent-team-loop/shared/dispatch-card.ts";
import {
	DISPATCH_ROLE_BY_TYPE,
	DISPATCHABLE_TYPES,
	roleForTaskType,
} from "../../src/extensions/agent-team-loop/shared/dispatch-models.ts";
import { WorkerStore } from "../../src/extensions/agent-team-loop/shared/worker-store.ts";
import { toolsForType } from "../../src/extensions/agent-team-loop/worker/worker-mode.ts";

describe("ue-verify dual-only task type", () => {
	it("registers ue-verify with read-only + bash tools and review role", () => {
		expect(DISPATCH_ROLE_BY_TYPE["ue-verify"]).toBe("review");
		expect(roleForTaskType("ue-verify")).toBe("review");
		expect(DISPATCHABLE_TYPES).toContain("ue-verify");
		expect(DISPATCH_TYPE_VOCABULARY).toContain("ue-verify");
		expect(TYPES_WITHOUT_EXTRA_RULES).toContain("ue-verify");
		expect(toolsForType("ue-verify")).toEqual(["read", "find", "grep", "ls", "bash"]);
	});

	it("rejects type: ue-verify dispatch in non-dual workspaces", async () => {
		const root = fs.mkdtempSync(path.join(os.tmpdir(), "mw-ue-verify-single-"));
		try {
			fs.mkdirSync(path.join(root, ".agenticdoc", "k1", "workers", "v1"), { recursive: true });
			fs.mkdirSync(path.join(root, ".mw"), { recursive: true });
			fs.writeFileSync(path.join(root, ".agenticdoc", "target.yml"), "mode: single\n", "utf8");
			const taskPath = path.join(root, ".agenticdoc", "k1", "workers", "v1", "task.md");
			fs.writeFileSync(
				taskPath,
				[
					"type: ue-verify",
					"owner: k1",
					"",
					"## 上下文",
					"验证 UE 自动化测试",
					"",
					"## 要求",
					"执行 mw ue-verify automation",
					"",
					"## 交付格式",
					"输出 verdict.json 路径与结论",
					"",
				].join("\n"),
				"utf8",
			);
			const store = new WorkerStore(path.join(root, ".agenticdoc"));
			const res = await dispatchTask(
				{
					taskKey: "v1",
					status: "pending",
					cli: "pi",
					provider: "timi",
					taskPath,
					model: "",
				},
				store,
			);
			expect(res.ok).toBe(false);
			if (!res.ok) {
				expect(res.reason).toBe("ue-verify-requires-dual");
			}
		} finally {
			fs.rmSync(root, { recursive: true, force: true });
		}
	});
});
