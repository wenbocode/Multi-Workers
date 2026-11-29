# Spec: Local Multi-Workers installation

Date: 2026-11-06
User request: Install using the existing project installer; discuss GPT-6 integration without implementing it.

## Goal alignment
Enable the existing PM/Worker framework on this Windows machine using the documented bootstrap. Preserve file-driven coordination and existing task work.

## Scope
Install Node/npm, hydrate pinned dependencies without lifecycle scripts, run the documented bootstrap and required build, install existing adapters and extension, and verify CLI/service health. No provider implementation or model-routing changes. No commits. Existing mw-dp-consolidation remains a separate unfinished deliverable.

## Acceptance criteria
- AC-001: Node >= 22.19.0, Python >= 3.11, npm and Git are executable.
- AC-002: The documented bootstrap completes, or its exact failing step and residual work are recorded.
- AC-003: pi --version succeeds and the installed extension exists.
- AC-004: doctor reports service and installed-bundle status; model authentication limitations are explicitly distinguished from installation health.
- AC-005: Existing user changes are preserved and no GPT-6 integration configuration is changed during discussion.

## Initial evidence
README.md and packages/multi-workers/README.md document bootstrap. Initial node_modules absent, npm absent, global extension absent and service stopped. Python 3.12.10. Three pre-existing deleted synthetic fixture files under mw-dp-consolidation evidence. Existing codex login status reports ChatGPT login, not general OpenAI API access.

## Decision
Use a separate installation key because the active decision-point redesign is unrelated and already EXECUTE. Environment setup invokes existing scripts; no new product implementation is planned. Any source fix beyond installation needs its own scoped workflow before edits.
