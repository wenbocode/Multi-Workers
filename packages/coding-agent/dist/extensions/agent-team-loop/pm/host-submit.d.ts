/** T04B: local PLANNED selection entry — ask → host offer → submit_decision_handoff
 * → the single frozen `LocalSelectionStore.commitSelection`.
 *
 * This module is deliberately a thin HOST-side bridge:
 *  - The ONLY externally callable tool is `submit_decision_handoff` with three
 *    non-blank string params `{offer_id, choice, basis_id}` and
 *    additionalProperties=false. No model parameter can mint a host/key/role/
 *    source/claim/task/run/parent/budget/proof authority.
 *  - An immutable host-signed OFFER is a preparation SNAPSHOT, never a DP
 *    answer and never a capability. `offer_id`/`local_ref` are opaque host
 *    values, physically separate from any DP decision_id. A real parent DP is
 *    referenced ONLY by the frozen `{kind:'dp',decision_id}` ref.
 *  - A successful submit writes ONLY through the frozen store's
 *    `commitSelection`, and returns `planned / business_completed=false`.
 *    It never writes an execution, DP lifecycle/local receipt, gate/QG/sign/Done.
 *  - The default adapter exists but supplies NO grant without explicit host
 *    authorization and live accounting hooks. This bridge freezes the pin/unit
 *    binding per offer; C/D/I supply real accounting and action observations.
 */
import { Type } from "typebox";
import type { ExtensionAPI } from "../../../core/extensions/types.ts";
import { type DecisionPreparation } from "../shared/decide-policy.ts";
import { type HostRole, type LocalSelectionRecordV1, type LocalSource } from "../shared/decision-handoff.ts";
import { type LocalSelectionHostAdapter } from "../shared/local-selection-store.ts";
import type { LocalTrustedOfferCertificate, LocalTrustedOfferProvenance } from "./decision-followup.ts";
import { type RuntimeHostAdapterConfig, type RuntimeHostToolRuntimeSource, type RuntimeOfferExpected } from "./runtime-host-adapter.ts";
/** The ONE external submit entry. */
export declare const SUBMIT_DECISION_HANDOFF_TOOL = "submit_decision_handoff";
/** Strict external parameters — three non-empty strings, nothing else. */
export declare const SUBMIT_DECISION_HANDOFF_PARAMETERS: Type.TObject<{
    offer_id: Type.TString;
    choice: Type.TString;
    basis_id: Type.TString;
}>;
/** Structural identity of the registering window, derived in CODE from the
 *  live PM claim / worker card+run. A model parameter can never set these. */
export interface OfferHostIdentity {
    source: LocalSource;
    key: string;
    role: HostRole;
    claimId?: string;
    owner?: string;
    taskKey?: string;
    runId?: string;
    /** Host-derived PM stage coordinates; never model parameters. */
    stageId?: string;
    scopeRef?: string;
}
/** Re-derived by the ask host closure at prepare AND submit time. It is the
 *  ONLY source for drift revalidation; never a model string. */
export interface OfferRevalidation {
    configSignature: string;
    hostSignature: string;
    identity: OfferHostIdentity;
    trustedStop: boolean;
    /** Stable typed stage matter; a changed value cannot reuse an old offer. */
    stageMatterRef?: string;
}
/** Explicit parent→successor join from the host's authoritative gate/lifecycle
 *  reader. Never derived from an offer id, local_ref or a fallback parent ref. */
export interface OfferParentJoin {
    decision_id: string;
    logical_id: string;
    matter_ref: string;
    matter_version: string;
}
export interface PrepareOfferInput {
    dp: string;
    identity: OfferHostIdentity;
    material?: Record<string, unknown>;
    preparation?: DecisionPreparation;
    context?: Record<string, unknown>;
    /** A REAL available DP decision_id only; absent otherwise (never a local_ref). */
    parentDecisionId?: string;
    /** Optional explicit parent→successor join for the local follow-up consumer. */
    parentJoin?: OfferParentJoin;
    /** Stable matter identity from the ask host context (turn/trigger-free). */
    matterRef: string;
    /** Host-derived stable stage matter identity, when this is a PM stage offer. */
    stageMatterRef?: string;
    /** Frozen T01 classification effect_state === "unknown" marker. */
    feedbackEffectUnknown: boolean;
    /** Host-only thunk re-deriving current config/host/identity/stop facts. */
    revalidate: () => OfferRevalidation;
}
export interface SubmitOfferMetadata {
    submittable: boolean;
    submit_tool: typeof SUBMIT_DECISION_HANDOFF_TOOL;
    offer_id?: string;
    local_ref?: string;
    dp?: string;
    candidates?: string[];
    basis_ids?: string[];
    gaps?: string[];
}
export type PrepareOfferResult = {
    prepared: true;
    metadata: SubmitOfferMetadata;
} | {
    prepared: false;
    metadata: SubmitOfferMetadata;
};
/** Minimal host-observed expected projection for the T06/L1 adapter junction.
 *  `budget_ref` is owned by the adapter (it appears in both budget and expected). */
export interface OfferExpected {
    /** Detached host identity and raw matter, independent from model submit. */
    identity?: OfferHostIdentity;
    matter_identity?: string;
    stage_matter_ref?: string;
    matter_ref: string;
    matter_version: string;
    material_digest: string;
    basis_digest: string;
    parent_decision_id?: string;
}
/** A real successful submit, joinable ONLY by its actual toolCallId. */
export interface CommittedSelection {
    toolCallId: string;
    offerId: string;
    localRef: string;
    choice: string;
    basisId: string;
    code: "written" | "duplicate";
    record: LocalSelectionRecordV1;
}
/** The typed host handle shared between ask (prepareOffer) and T05
 *  (readCommittedSelection). Not a capability; host-only object. */
/** Scope values are PM-consumer LOCATORS/equality constraints only. The
 *  certificate fields are built from the host's current FrozenOffer. */
/** Locator fields only. The real taskKey comes from the frozen offer's host
 *  identity and is returned in the certificate, not supplied by the consumer. */
export interface CurrentOfferCertificateScope {
    key: string;
    source: LocalSource;
    claim_id: string;
    parent_ref: string;
    parent_decision_id: string;
    parent_logical_id: string;
    parent_matter_version: string;
    target_dp: string;
    material_version: string;
    basis_version: string;
    restricted_action: string;
}
export interface CurrentOfferCertificate extends LocalTrustedOfferCertificate {
    identity_task_key: string;
    provenance: LocalTrustedOfferProvenance;
}
export interface SubmitDecisionHostHandle {
    prepareOffer(input: PrepareOfferInput): PrepareOfferResult;
    readCommittedSelection(toolCallId: string): CommittedSelection | undefined;
    /** Host-only junction for the trusted adapter to read the frozen expected
     *  projection for an offer's local_ref. Never a model tool parameter. */
    hostExpectedFor(localRef: string): OfferExpected | undefined;
    /** Optional production junction supplied by registerSubmitDecisionHandoffTool. */
    currentOfferCertificateFor?(localRef: string, scope: CurrentOfferCertificateScope): CurrentOfferCertificate | undefined;
    /** The ONE production host object shared with PM/worker lifecycle. */
    runtimeHost?: RuntimeHostToolRuntimeSource;
}
export interface SubmitDecisionToolConfig {
    /** Control workspace root. Derived from PI_WORKER_TASK / cwd when omitted. */
    projectDir?: string;
    /** T06 production adapter / L1 fixture. Omitted ⇒ controlled write fails closed. */
    hostAdapter?: LocalSelectionHostAdapter;
    /** Host-only A/C/D/I integration hooks, never business tool parameters.
     * Missing authorization or live accounting keeps default runtime refused. */
    runtimeHost?: Pick<RuntimeHostAdapterConfig, "authorizationFor" | "budgetSnapshotFor" | "verifyExecution"> & {
        authorizationGapsFor?: (expected: RuntimeOfferExpected) => string[];
    };
    /** ONE host object / frozen store / C / D for this activated window. */
    hostRuntime?: RuntimeHostToolRuntimeSource;
    /** Deterministic test clock; production uses the real host clock. */
    clock?: () => number;
    /** Isolated test agenticdoc root; production derives from projectDir. */
    agenticdocRootOverride?: string;
}
export interface SubmitDecisionHandoffDetails {
    status: "planned" | "refused";
    business_completed: false;
    /** True only for a store verified planned selection. */
    selection_written: boolean;
    offer_id: string;
    choice: string;
    basis_id: string;
    local_ref?: string;
    code?: string;
    kind?: string;
    gaps: string[];
    reason: string;
}
/** The frozen contract/mode version of a local selection matter. */
export declare const SUBMIT_MATTER_VERSION = "decision-handoff/v1:local-selection-v1";
export declare function registerSubmitDecisionHandoffTool(pi: ExtensionAPI, config: SubmitDecisionToolConfig): SubmitDecisionHostHandle;
//# sourceMappingURL=host-submit.d.ts.map