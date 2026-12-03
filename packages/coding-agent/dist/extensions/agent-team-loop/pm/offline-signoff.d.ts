/** Keep sign-off attestation in the owning PM's process. Only the direct CLI
 * child receives the write challenge. Readers can recheck the same proof
 * without gaining the write challenge or any authority to execute an action. */
export declare function runOfflineSignoff(projectDir: string, key: string, readProof: () => Record<string, unknown> | undefined, signal?: AbortSignal): Promise<Record<string, unknown>>;
//# sourceMappingURL=offline-signoff.d.ts.map