export declare const ENV_UE_BUILD_DIR = "MW_UE_BUILD_DIR";
export declare const UE_BUILD_PROMPT_MARKER = "[mw ue-build] \u5408\u5E76\u6784\u5EFA\u961F\u5217";
export interface UeBuildReceipt {
    batch_id: string;
    target_id: string;
    toolchain: string;
    keys: string[];
    ok: boolean;
    exit_code: number;
    error_line_count: number;
    errors_file: string | null;
    run_dir: string;
    reason: string | null;
    started_at: string;
    finished_at: string;
    seconds: number;
}
/** Deterministic 16-hex target id matching Python `ue_build.compute_target_id`. */
export declare function computeUeBuildTargetId(gameRoot: string, engineRoot: string | null | undefined, toolchain: string): string;
export declare function ueBuildBaseDir(): string;
export interface UeBuildNotifyState {
    initializedKeys: Set<string>;
    seenByKey: Map<string, Set<string>>;
}
export declare function createUeBuildNotifyState(): UeBuildNotifyState;
/**
 * Scan dual UE build `done/` receipts strictly for `watchKey` and return any
 * new receipts not yet delivered to this key. Ack state is persisted per key
 * so another PM window's history never breaks this key's baseline or steals
 * coalesced batch notifications.
 */
export declare function takeNewUeBuildReceipts(controlRoot: string, watchKey: string | null | undefined, state: UeBuildNotifyState): UeBuildReceipt[];
export declare function formatUeBuildAlert(receipt: UeBuildReceipt): string;
export declare function formatUeBuildAlerts(receipts: UeBuildReceipt[]): string;
/**
 * Dual-mode PM prompt section teaching the PM to submit UE builds through the
 * coalescing `mw ue-build` queue instead of manually waiting or running UBT
 * concurrently. Returns null outside dual mode.
 */
export declare function buildUeBuildPromptSection(controlRoot: string): string | null;
//# sourceMappingURL=ue-build-notify.d.ts.map