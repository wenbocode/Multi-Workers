import type { ExtensionAPI, ExtensionCommandContext } from "../../../core/extensions/types.ts";
import { type IndexStore } from "../shared/index-store.ts";
export declare function registerTrim(pi: ExtensionAPI, project: string, root: string, index: IndexStore, watchedKey: () => string | undefined, windowClaim: () => string): (args: string, ctx: ExtensionCommandContext) => void;
//# sourceMappingURL=trim.d.ts.map