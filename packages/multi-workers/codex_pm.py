"""Legacy Codex PM compatibility entry point (delegates to mw_lite.py).

One-click retirement:
  Set `MW_DISABLE_CODEX_LITE=1` or flip `mw_lite.ALLOW_LEGACY_CODEX_LITE = False`
  to immediately retire `codex-lite` and this wrapper.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import mw_common
import mw_lite
import change_set
import decision_signoff_result
from autopilot import active_projection, config, contract_guard, gates, roadmap

LITE_WORKFLOW = mw_lite.LEGACY_CODEX_WORKFLOW
LITE_PHASES = mw_lite.LITE_PHASES
NO_CLAIM = mw_lite.NO_CLAIM
SOURCE_EXCLUDES = mw_lite.SOURCE_EXCLUDES

# Re-export helpers for backward compatibility with existing callers/tests.
section = mw_lite.section
lite_document = mw_lite.lite_document
is_lite = mw_lite.is_lite
atomic_text = mw_lite.atomic_text
contract_hash = mw_lite.contract_hash
source_hash = mw_lite.source_hash
current_basis = mw_lite.current_basis
selected_criteria = mw_lite.selected_criteria
identifier = mw_lite.identifier
child = mw_lite.child
key_state = mw_lite.key_state
acceptance_argv = mw_lite.acceptance_argv
queue = mw_lite.queue
run_binding = mw_lite.run_binding
snapshot = mw_lite.snapshot
dispatch_lock = mw_lite.dispatch_lock
dispatch = mw_lite.dispatch
verify = mw_lite.verify
run_check = mw_lite.run_check
lite_checks = mw_lite.lite_checks
completion_checks = mw_lite.completion_checks
complete = mw_lite.complete


def lite_transition(project: Path, key: str, action: str, phase: str | None = None) -> dict:
    return mw_lite.lite_transition(
        project,
        key,
        action,
        phase,
        workflow=mw_lite.LEGACY_CODEX_WORKFLOW,
        claim_id=mw_lite.LEGACY_CODEX_CLAIM_ID,
    )


def main() -> int:
    return mw_lite.run_cli(
        default_workflow=mw_lite.LEGACY_CODEX_WORKFLOW,
        default_claim_id=mw_lite.LEGACY_CODEX_CLAIM_ID,
    )


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (
        ValueError, OSError, RuntimeError, config.ConfigError, roadmap.RoadmapError, mw_common.TargetConfigError
    ) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        sys.exit(2)
