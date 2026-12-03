import type { ExtensionAPI, ToolResultEvent } from "../../../core/extensions/types.ts";
export interface PmWriteEvent {
    ts: string;
    key: string;
    source: "pm-tool-result";
    tool: string;
    path: string;
}
export interface PmUnresolvedEvent {
    ts: string;
    key: string;
    source: "unresolved";
    tool: string;
    pattern: string;
    target: string;
}
export type PmJournalEvent = PmWriteEvent | PmUnresolvedEvent;
export interface BashTargets {
    resolved: string[];
    unresolved: string[];
}
/** Conservative static extraction. An empty result means "no recognized
 * write", not "no write happened" — a script-driven write stays unobservable
 * from the tool layer and is surfaced through coverage, never faked. */
export declare function bashWriteTargets(command: string): BashTargets;
/** Repo-relative path of a tool target. Absolute targets outside the
 * workspace stay absolute: an honest record is better than a dropped write. */
export declare function journalPath(raw: string, projectDir: string): string;
export declare function isProcessState(rel: string): boolean;
/** Best-effort append. A journal failure must never break a tool call or a
 * write that already succeeded. */
export declare function appendJournalEvents(keyDir: string, events: readonly PmJournalEvent[]): void;
/** Turn one successful tool_result into journal events. Pure: no filesystem
 * access, so the registration can be tested without a live agent loop. */
export declare function journalEventsForResult(event: ToolResultEvent, key: string, projectDir: string): PmJournalEvent[];
/** Registered only in the PM branch of activate(), so a worker window is never
 * double-recorded (its own trace.log remains the single source). */
export declare function registerPmWriteJournal(pi: ExtensionAPI, projectDir: string, getWatchedKey: () => string | undefined): void;
//# sourceMappingURL=write-journal.d.ts.map