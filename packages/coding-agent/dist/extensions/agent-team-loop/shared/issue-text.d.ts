/**
 * shared/issue-text.ts — deterministic issue text boundaries.
 *
 * There are TWO distinct, explicitly selected string boundaries:
 *
 *  - RAW ingress (`textMode: "raw"`): an untrusted field is encoded exactly
 *    once. Every raw U+005B `[` becomes `[[LIT:U+005B]]`; every unsafe control
 *    code point becomes `[[CTL:U+XXXX]]`; all other code points (including
 *    normal emoji/Indic ZWJ, Persian/Indic ZWNJ, CJK, combining marks and LF)
 *    remain verbatim. This is NOT idempotent and MUST NOT be repeated by a
 *    canonical render/replay stage. The caller-supplied redaction marker is a
 *    declared canonical fixed-point literal, substituted after raw redaction,
 *    never inferred from token text.
 *  - CANONICAL render/replay (`textMode: "canonical"`): `neutralizeControlText`
 *    escapes only real unsafe control bytes that still exist. Encoded visible
 *    tokens are printable ASCII, so canonical text is a fixed point: f(f)=f.
 *
 * A non-identity globally injective pure string function cannot also be
 * idempotent. No single function here claims both properties. Encoding is
 * deterministic and pure: no cache, clock, randomness, I/O, schema field or
 * source guessing. `decodeCanonicalIssueText` documents the inverse mapping
 * from canonical field text back to the post-redaction raw source.
 *
 * ZWJ U+200D and ZWNJ U+200C are normal text and are preserved. ZWSP, LRM/RLM,
 * bidi overrides/isolates, ESC/C0/C1/OSC/APC bytes, DEL and invisible format
 * characters remain unsafe and are never re-admitted to a terminal surface.
 */
export declare const ISSUE_CONTROL_ESCAPE_PREFIX = "[[CTL:U+";
export declare const ISSUE_CONTROL_ESCAPE_SUFFIX = "]]";
export declare const ISSUE_LITERAL_ESCAPE_PREFIX = "[[LIT:U+";
export declare const ISSUE_LITERAL_ESCAPE_SUFFIX = "]]";
export declare const ISSUE_LITERAL_OPEN_TOKEN = "[[LIT:U+005B]]";
/** Human-readable legacy canonical rule (never contains control bytes). */
export declare const ISSUE_CONTROL_ESCAPE_RULE: string;
/** Human-readable, auditable raw-ingress rule. */
export declare const ISSUE_RAW_TEXT_RULE: string;
export type IssueTextMode = "raw" | "canonical";
/** Whether a UTF-16 code unit is an unsafe control/format code point. */
export declare function isUnsafeControlCode(cp: number): boolean;
export interface ControlTextResult {
    /** Neutralized/encoded text (visible, inert, LF-preserving). */
    text: string;
    /** Number of real unsafe control code points replaced. */
    count: number;
}
/** Deterministic, idempotent CANONICAL neutralization. Pure string work only. */
export declare function neutralizeControlText(text: string): ControlTextResult;
/**
 * RAW ingress encoding, called exactly once at an explicit boundary.
 * `canonicalLiteral` is an explicit post-redaction fixed-point marker; with no
 * marker the core mapping is injective on the raw string alphabet. This
 * encoder deliberately does NOT claim raw-encoder idempotency.
 */
export declare function encodeRawIssueText(text: string, canonicalLiteral?: string): ControlTextResult;
/** Explicit mode bridge for model/command callers. */
export declare function normalizeIssueText(text: string, mode: IssueTextMode, canonicalLiteral?: string): ControlTextResult;
/**
 * Traceability oracle for canonical field text produced by the raw boundary.
 * The result may contain real control bytes: use it only for in-memory source
 * verification, NEVER as preview, status, inbox or terminal output.
 */
export declare function decodeCanonicalIssueText(text: string): string;
/** Convenience wrapper returning just the CANONICAL neutralized text. */
export declare function escapeUntrustedText(text: string): string;
/** CANONICAL terminal representation of a trusted identity value. The stored
 * identity keeps its exact bytes; only real unsafe controls are escaped here.
 * Brackets, already-visible literal/control tokens and normal Unicode (including
 * ZWJ/ZWNJ) are left verbatim, so this display function is a fixed point.
 * Distinct identities may share a display; compare and look up only their exact
 * stored values. Never apply raw ingress encoding to identity. */
export declare function escapeIssueIdentity(text: string): string;
export declare function countUnsafeControls(text: string): number;
export declare function hasUnsafeControls(text: string): boolean;
//# sourceMappingURL=issue-text.d.ts.map