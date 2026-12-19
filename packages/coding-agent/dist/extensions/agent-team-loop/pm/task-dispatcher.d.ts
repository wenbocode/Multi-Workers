import type { ModelRegistry } from "../../../core/model-registry.ts";
import { type WorkerEntry, type WorkerStore } from "../shared/worker-store.ts";
import { type WriteFaceRejectCode } from "../shared/write-face.ts";
import { type ReplanEnvelopeLineage } from "./replan.ts";
import { type ProductionRuntimeHost } from "./runtime-host-adapter.ts";
export type ImageCapability = "yes" | "no" | "unknown";
export interface ImageCapabilityFacts {
    model: string;
    provider: string;
    cli: string;
    taskType: string;
    imagesRequired: boolean;
}
/** Production callers must prove image support before an image-reading vision
 * task can enter the worker queue. Tests inject the same lookup seam with faux
 * model facts; no provider call or image read occurs here. */
export type ImageCapabilityLookup = (facts: ImageCapabilityFacts) => ImageCapability;
export interface DispatchTaskOptions {
    budgetHost?: ProductionRuntimeHost;
    card?: {
        headerPath: string;
        sha256: string;
        resolvedPath: string;
        sections?: {
            parentWorkerRun?: string;
        };
    };
    publishCard?: (lineage?: ReplanEnvelopeLineage) => void;
    signal?: AbortSignal;
    imageCapability?: ImageCapabilityLookup;
    /** Runtime catalog supplied by the PM window. UI wiring is owned by T30. */
    modelRegistry?: ModelRegistry;
}
export declare function deadlineOrphanEnvelope(taskPath: string): string | undefined;
export declare function dispatchTask(entry: Omit<WorkerEntry, "dispatchedAt" | "updatedAt">, store: WorkerStore, dispatchOptions?: DispatchTaskOptions): Promise<DispatchOutcome>;
/** Stable PM-side refusal codes. `write-face-overlap` / `write-face-undeclared`
 * are the conductor's codes (`dispatch.py:1173/1198/1208`); the remaining
 * values are the parse-time codes the shared operator emits, which the
 * conductor refuses with the same code (`dispatch.py:1164`). */
export type DispatchRefusalCode = "resource-limited" | "replan-required" | "scope-review" | "user-stop" | "parent-cancel" | "worker-deadline" | "parent-run-unavailable" | "write-face-overlap" | "write-face-undeclared" | "image-capability-unproven" | WriteFaceRejectCode;
/** A zero-side-effect dispatch refusal / D-003 deferral (D-008). The PM audit
 * channel is this return value (the conductor writes `timeline.jsonl`). */
export interface DispatchRefusal {
    ok: false;
    code: DispatchRefusalCode;
    /** `overlap-with:<task_key>` payload (overlap refusals only). */
    overlapWith?: string;
    /** Lexically-provable conflict sample path (provable overlap only). */
    sample?: string;
    /** Image capability observed by the vision dispatch hard gate. */
    capability?: ImageCapability;
    /** D-003: serial-only deferral, not an invalid task. */
    serialOnly?: boolean;
    /** Number of same-owner in-flight workers (undeclared deferral only). */
    inFlight?: number;
    /** Machine reason, byte-identical to the conductor's `DispatchResult.reason`. */
    reason: string;
    /** Human audit line, byte-identical to the conductor's timeline detail. */
    detail: string;
}
/** The PM dispatch result: `{ ok: true }` queued (or idempotently re-queued);
 * a {@link DispatchRefusal} wrote nothing. */
export type DispatchOutcome = {
    ok: true;
} | DispatchRefusal;
/** Base for every write-face parse: the `.agenticdoc` parent — the same root
 * `WorkerStore` anchors its queue under. Given at the call site, never
 * inferred inside the operator (D-006/AC-007; mirrors
 * `dispatch.py::write_face_base`). */
export declare function writeFaceBase(agenticdocRoot: string): string;
/** Explicit case mode for the write-face operator (D-006/AC-007): mirrors
 * `dispatch.py::write_face_case_insensitive` (`os.name == "nt"`). */
export declare function writeFaceCaseInsensitive(): boolean;
//# sourceMappingURL=task-dispatcher.d.ts.map