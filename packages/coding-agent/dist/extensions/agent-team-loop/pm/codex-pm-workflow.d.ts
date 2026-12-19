import { type IndexStore } from "../shared/index-store.ts";
import type { WorkerDispatchAdapter } from "./ui-bridge.ts";
/** One-click codex-lite retirement switch (mirrors mw_lite.ALLOW_LEGACY_CODEX_LITE).
 * Set false or env MW_DISABLE_CODEX_LITE=1 to retire legacy codex_doc.md / codex-lite. */
export declare const ALLOW_LEGACY_CODEX_LITE = true;
export declare function isLegacyCodexLiteEnabled(): boolean;
/** Only the MW Lite / legacy Codex PM bridge installs this adapter. A task
 * parameter or a document marker alone never changes the ordinary MW dispatch checks. */
export declare function createCodexDispatchAdapter(agenticdocRoot: string, indexStore: IndexStore, expectedKey: string, expectedClaimId: string, cardType: "coding" | "review" | "vision"): WorkerDispatchAdapter;
//# sourceMappingURL=codex-pm-workflow.d.ts.map