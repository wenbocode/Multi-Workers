export interface FileEvidenceDependency {
    path: string;
    canonical_path: string | null;
    sha256: string | null;
    status?: "missing" | "unreadable" | "oversized";
}
/** undefined means older/no-file response; null means malformed metadata and
 * must never authorize reads or a reusable cached result. */
export declare function parseFileEvidence(raw: unknown): FileEvidenceDependency[] | undefined | null;
export declare function checkFileEvidence(dependencies: FileEvidenceDependency[]): {
    changed: boolean;
    revision: string;
};
//# sourceMappingURL=file-evidence-cache.d.ts.map