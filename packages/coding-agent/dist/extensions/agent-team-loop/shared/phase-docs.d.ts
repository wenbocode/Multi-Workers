/** Minimum phase-doc size, matching advance_phase.py's GATES thresholds. */
export declare const MIN_PHASE_DOC_BYTES = 500;
export interface PhaseDocStatus {
    spec: boolean;
    design: boolean;
    /** Count of optional evidence/research/spec-*.md notes. */
    specEvidence: number;
    /** Count of optional evidence/research/design-*.md notes. */
    designEvidence: number;
    /** spec.md has a non-empty §0 Goal Alignment section naming 预期收益.
     * True by default when goal.md is NOT established (advance_phase.py skips
     * the check in that case — same rule here). */
    specS0: boolean;
    /** spec.md contains >= 1 numbered acceptance criterion (AC-NNN). */
    specAC: boolean;
}
/** Read dispatch prerequisites and optional research counts for the widget.
 * The spec gate requires goal alignment when established and a numbered AC. */
export declare function readPhaseDocs(agenticdocRoot: string, key: string): PhaseDocStatus;
/** The design tier adds the design document to the spec requirements. */
export type GateTier = "spec" | "design";
/** Normalize a phase string (a pm-state `- Phase:` value or a
 * caller-supplied phase) into a gate tier. Placeholder and unknown phases —
 * "init" (the stub `update_index.py claim` writes for new keys), "—" (the
 * index-row placeholder), ""/whitespace, or any unrecognized value — fall
 * back to the spec tier so a new key is never held to design-phase
 * documentation requirements before its design phase even starts
 * (mw-worker-visibility-gate D-102). Matching is case-insensitive and trims
 * surrounding whitespace. */
export declare function gateTierOf(phase: string): GateTier;
/** Missing required documents or contents. Research counts are informational. */
export declare function phaseDocGaps(status: PhaseDocStatus, tier?: GateTier): string[];
/** Compact widget badge for the docs gate, e.g. `S+ D- ev:1/2`. */
export declare function formatDocsBadge(status: PhaseDocStatus): string;
/** Actionable hint appended to every docs-gate refusal. */
export declare const DOC_GATE_HINT: string;
/** Apply the owner key's docs tier from pm-state. _scratch bypasses this gate,
 * and an omitted or unknown phase uses the spec tier. */
export declare function dispatchDocGaps(agenticdocRoot: string, key: string, phase?: string): string[];
//# sourceMappingURL=phase-docs.d.ts.map