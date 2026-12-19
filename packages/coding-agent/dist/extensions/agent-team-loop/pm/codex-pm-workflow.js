import * as fs from "node:fs";
import * as path from "node:path";
import { keyNameRefusal, normalizeKey } from "../shared/index-store.js";
/** One-click codex-lite retirement switch (mirrors mw_lite.ALLOW_LEGACY_CODEX_LITE).
 * Set false or env MW_DISABLE_CODEX_LITE=1 to retire legacy codex_doc.md / codex-lite. */
export const ALLOW_LEGACY_CODEX_LITE = true;
export function isLegacyCodexLiteEnabled() {
    const flag = (process.env.MW_DISABLE_CODEX_LITE ?? "").trim().toLowerCase();
    if (flag === "1" || flag === "true" || flag === "yes" || flag === "on")
        return false;
    return ALLOW_LEGACY_CODEX_LITE;
}
/** Only the MW Lite / legacy Codex PM bridge installs this adapter. A task
 * parameter or a document marker alone never changes the ordinary MW dispatch checks. */
export function createCodexDispatchAdapter(agenticdocRoot, indexStore, expectedKey, expectedClaimId, cardType) {
    return (ownerKey) => {
        try {
            const nameRefusal = keyNameRefusal(ownerKey);
            if (nameRefusal)
                throw new Error(nameRefusal.message);
            if (!expectedClaimId || normalizeKey(ownerKey) !== normalizeKey(expectedKey)) {
                throw new Error("Lightweight dispatch requires the bridge's explicit key and ClaimId");
            }
            const rows = indexStore.readAuthorityRows();
            const matches = rows.filter((row) => normalizeKey(row.key) === normalizeKey(ownerKey));
            if (matches.length !== 1)
                throw new Error("Expected one authoritative lightweight key row");
            const row = matches[0];
            if (!row || row.status !== "active" || row.claimId !== expectedClaimId) {
                throw new Error("Lightweight dispatch requires an active matching claim");
            }
            if (row.phase !== "EXECUTE" && !((cardType === "review" || cardType === "vision") && row.phase === "VERIFY")) {
                throw new Error("Lightweight dispatch requires EXECUTE; lightweight review/vision also supports VERIFY");
            }
            const keyDir = path.join(fs.realpathSync.native(agenticdocRoot), row.key);
            const mwFile = path.join(keyDir, "mw_lite.md");
            const legacyFile = path.join(keyDir, "codex_doc.md");
            const hasMw = fs.existsSync(mwFile);
            const hasLegacy = fs.existsSync(legacyFile);
            if (hasMw && hasLegacy) {
                throw new Error("Key cannot contain both mw_lite.md and codex_doc.md");
            }
            let file;
            let expectedWorkflow;
            if (hasMw) {
                file = mwFile;
                expectedWorkflow = "mw-lite";
            }
            else if (hasLegacy) {
                if (!isLegacyCodexLiteEnabled()) {
                    throw new Error("codex-lite has been retired (MW_DISABLE_CODEX_LITE); use mw_lite.md (mw-lite) instead");
                }
                if (expectedClaimId !== "codex") {
                    throw new Error("Codex dispatch requires the bridge's explicit key and ClaimId codex");
                }
                file = legacyFile;
                expectedWorkflow = "codex-lite";
            }
            else {
                throw new Error("Missing lightweight coordination document (mw_lite.md)");
            }
            const docName = path.basename(file);
            for (const candidate of [keyDir, file]) {
                const resolved = fs.realpathSync.native(candidate);
                const relative = path.relative(candidate, resolved);
                if (relative !== "")
                    throw new Error("Linked lightweight coordination paths are not supported");
            }
            const text = fs.readFileSync(file, "utf8").replace(/<!--[\s\S]*?-->/g, "");
            const fields = {};
            for (const label of ["Workflow", "Key", "Phase", "Claim-Id", "Status"]) {
                const values = [...text.matchAll(new RegExp(`^- ${label}:[ \\t]*([^\\r\\n]*)$`, "gm"))];
                if (values.length !== 1)
                    throw new Error(`${docName} must have exactly one '- ${label}:' line`);
                fields[label] = values[0]?.[1]?.trim() ?? "";
            }
            if (fields.Workflow !== expectedWorkflow ||
                normalizeKey(fields.Key ?? "") !== normalizeKey(row.key) ||
                fields.Phase !== row.phase ||
                fields["Claim-Id"] !== row.claimId ||
                fields.Status !== row.status) {
                throw new Error(`${docName} workflow or state differs from the authoritative key row`);
            }
            for (const heading of ["目标", "范围", "验收标准", "接续须知"]) {
                const sections = [
                    ...text.matchAll(new RegExp(`^##[ \\t]+${heading}[ \\t]*\\r?$([\\s\\S]*?)(?=^#{1,2}[ \\t]|$(?![\\s\\S]))`, "gm")),
                ];
                if (sections.length !== 1 || !(sections[0]?.[1] ?? "").trim()) {
                    throw new Error(`${docName} requires one nonempty '## ${heading}' section`);
                }
                if (heading === "验收标准") {
                    const criteria = [...(sections[0]?.[1] ?? "").matchAll(/^- (AC-\d{3}):[ \t]*\S.*$/gm)];
                    if (criteria.length === 0) {
                        throw new Error(`${docName} 验收标准 requires a numbered '- AC-NNN:' criterion`);
                    }
                    if (new Set(criteria.map((criterion) => criterion[1])).size !== criteria.length) {
                        throw new Error(`Duplicate acceptance criterion in ${docName}`);
                    }
                }
            }
            return { ok: true, phase: row.phase };
        }
        catch (error) {
            return {
                ok: false,
                reason: `Lightweight dispatch refused: ${error instanceof Error ? error.message : "unreadable key state"}`,
            };
        }
    };
}
//# sourceMappingURL=codex-pm-workflow.js.map