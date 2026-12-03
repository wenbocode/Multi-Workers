import type { AgentMessage } from "@earendil-works/pi-agent-core";
import type { BranchSummaryEntry, CompactionEntry, SessionEntry } from "../../../core/session-manager.ts";
/** Only project an exact native-generated suffix; durable summary/details stay untouched. */
export declare function projectNativeFileHistory(entry: CompactionEntry | BranchSummaryEntry, maxBytes?: number, recentPaths?: readonly string[]): string;
/** Apply the same projection to admission estimates and actual context events, including resumed sessions. */
export declare function projectFileHistoryMessages(messages: AgentMessage[], entries: readonly SessionEntry[], maxBytes?: number): AgentMessage[];
//# sourceMappingURL=context-file-history.d.ts.map