import type { ExtensionAPI } from "../../core/extensions/types.ts";
import { type SubmitDecisionHostHandle } from "./pm/host-submit.ts";
import { ProductionRuntimeHost } from "./pm/runtime-host-adapter.ts";
export interface AgentTeamLoopComposition {
    /** The SAME handle shared into ask, PM and worker lifecycle. */
    submitHandle: SubmitDecisionHostHandle;
    /** ONE host object / store / C / D per activated window. */
    host: ProductionRuntimeHost;
}
/** Host/test composition entry; returns the exact per-window host object. */
export declare function activateWithRuntimeHost(pi: ExtensionAPI): Promise<AgentTeamLoopComposition>;
export declare function activate(pi: ExtensionAPI): Promise<void>;
export default activate;
//# sourceMappingURL=index.d.ts.map