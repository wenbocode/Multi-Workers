# Spec: mw-provider-recovery-20261106

## Goal alignment
Restore existing pi/Multi-Workers provider access after migration from an old PC, preserving credential isolation and existing model routing.

## Scope
Operational configuration recovery only. No product source, model catalog, dependency, worker-dispatch, or unrelated settings changes.
The user confirmed migration from the old PC without a backup.

## Acceptance criteria
- AC-001: With the existing catalog, report exact Timi and zai-coding-cn model counts and identify the absent authentication source.
- AC-002: If an authentic Timi credential is available in the local sibling Overcode configuration, back up current auth.json, merge only the missing timi entry, and verify pi lists all 27 built-in Timi models.
- AC-003: Preserve all existing auth entries. Never emit or commit credential values.
- AC-004: If no authentic ZAI credential can be recovered, explicitly report the 7 preserved models and missing credential rather than inventing authentication.

## Evidence
See evidence/research/spec-local-recovery.md.

## Risks
Recovered credentials may have expired. Local model-list visibility does not establish successful remote inference.
No live model generation is required for this configuration recovery.
