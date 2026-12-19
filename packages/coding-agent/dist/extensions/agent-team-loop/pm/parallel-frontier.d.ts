import { type WorkerStore } from "../shared/worker-store.ts";
/** Parse `depends_on:` from a task card's frontmatter/header region. */
export declare function parseCardDependsOn(text: string): string[];
export interface ParallelFrontierInput {
    projectDir: string;
    agenticdocRoot: string;
    ownerKey: string;
    workerStore: WorkerStore;
}
/** Return undispatched task-card stems under `<ownerKey>/tasks/` that are
 * immediately dispatchable in parallel right now (upfront mode only):
 * - not superseded by a publishing/applied non-schedule replan
 * - all `depends_on` entries are already done
 * - no `write_face` overlap with any currently in-flight worker of `ownerKey`
 * - non-writeless cards without a declared `write_face` are treated as
 *   serial-only when another worker is already in flight. */
export declare function computeReadyParallelCards(input: ParallelFrontierInput): string[];
/** Optional one-line receipt suffix appended after a successful upfront
 * `dispatch_worker` call when conflict-free ready cards remain undispatched. */
export declare function parallelReadyReceiptLine(input: ParallelFrontierInput): string;
//# sourceMappingURL=parallel-frontier.d.ts.map