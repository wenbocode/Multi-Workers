import { type WorkspaceConfig } from "./target-config.ts";
import type { WriteFaceParseOptions } from "./write-face.ts";
/** Declarations remain control-relative; separated roots use absolute identities
 * so dispatch and worker cwd cannot give the same entry different meanings. */
export declare function workspaceWriteFaceOptions(controlRoot: string, config?: WorkspaceConfig): WriteFaceParseOptions;
//# sourceMappingURL=workspace-write-face.d.ts.map