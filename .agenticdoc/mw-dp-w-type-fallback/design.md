# Design: explicit PM type fallback

## Premise
spec_path: spec.md; ac_count: 4; ac_ids: AC-001, AC-002, AC-003, AC-004. User explicitly prioritizes implementation of the failed classifier continuation.

## Architecture
Shared pm/type-fallback.ts checks the single classification point, current claim, original material and prepared basis. No shared service policy changes: all other decisions preserve their semantics. Alternative of only changing prompts is rejected because dispatch has a second hard refusal. Alternative of accepting every failed decision is rejected because this scope authorizes only type classification.

## Function Flow
Ask/dispatch receives original task material and preparation. Local validation refuses invalid identity or evidence. A valid service answer follows existing handling. A service failure returns PM selection instructions; dispatch uses the type explicitly chosen on the matching card and an applicable basis. Task creation records PM provenance, then existing worker queue/capability/write guards run. Invalid local input and foreign claims remain refusal exits.

## Coverage Matrix
| Path | Contract | Level |
| --- | --- | --- |
| PM ask outage and retry breaker | VC-001 | L2 faux harness |
| valid coding/research/review fallback | VC-002 | L1/L2 offline |
| foreign claim, missing basis, card mismatch, image failure | VC-002 | L1/L2 offline |
| task header/trace/receipt and no DP success | VC-003 | L2 faux harness |
| static and targeted verification | VC-004 | L0/L1/L2 |

## Verification Contract
VC-001: Source AC-001. Eligible dp-w-type unavailable payload has action=pm-select-type, no human-wait text, no terminate. Other DPs remain blocked.
VC-002: Source AC-002. Valid PM selection permits dispatch; missing preparation, invalid claim, mismatching type and image gates refuse.
VC-003: Source AC-003. Task header/trace and receipt contain source=pm and original reason/basis; no decision authorization or successful DP lifecycle is manufactured.
VC-004: Source AC-004. Run specific vitest suites with faux provider and npm run check; preserve complete logs and distinguish any baseline failures.

## AC → VC
AC-001 → VC-001; AC-002 → VC-002; AC-003 → VC-003; AC-004 → VC-004.

## Evidence
evidence/research/design-fallback.md documents the existing producer/consumer paths. Acceptance uses offline runners, real task writer and faux provider, without live paid providers.
