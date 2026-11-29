"""Minimal dp-auto material contract (mw-dp-auto-redesign, AC-001/AC-003/AC-004).

The PM authors only the question, two background facts, the constraints and
its handling options. The registering window adapts that envelope to the
existing prepared-request protocol; no PM-written preparation, basis catalog,
model context or path comparison is part of the new entry.
"""

from __future__ import annotations

import tempfile

import decision_backends
import decision_drafts
import decision_model_context
import decision_points as dpts
import decision_receipts


def minimal_material() -> dict:
    return {
        "question": "How should the PM proceed with the blocked review?",
        "background": {
            "task_goal": "close the current key",
            "current_state": "the review is blocked on a missing file",
            "constraints": "existing claim, role and write face; 300 seconds remain",
        },
        "handling_options": [
            {"id": "collect", "label": "collect evidence", "consequence": "adds one bounded step"},
            {"id": "decide-locally", "label": "decide locally", "consequence": "closes this dp matter"},
        ],
    }


def host_preparation(material: dict) -> dict:
    """Same derivation as the window adapter: one basis per PM candidate."""
    return {
        "prepared_at": "2026-11-28T12:00:00Z",
        "basis_catalog": [
            {
                "id": f"auto-{item['id']}",
                "text": f"Chosen handling option {item['id']}: {item['consequence']}",
                "material_refs": ["handling_options"],
                "applies_to": [item["id"]],
            }
            for item in material["handling_options"]
        ],
        "model_context": {"desc": ["The PM asks one process question with two handling options."]},
    }


def test_minimal_material_needs_no_tried_unknowns_or_comparison():
    material = minimal_material()
    assert dpts.entry_material_issues("dp-auto", material) == ()
    assert dpts.state_unknown_key_issues("dp-auto", material) == ()
    assert dpts.prepared_request_issues("dp-auto", material, host_preparation(material), actor_role="pm") == ()


def test_host_observation_is_allowed_and_is_not_a_pm_field():
    material = {**minimal_material(), "window_excerpt": "[window-output]\ntail of the PM window"}
    assert dpts.entry_material_issues("dp-auto", material) == ()
    assert dpts.state_unknown_key_issues("dp-auto", material) == ()
    spec = dpts.STATE_FIELD_DESCRIPTIONS["window_excerpt"]
    assert spec["max_bytes"] == 16000
    assert "observation" in spec["description"].lower()

    forged = {**minimal_material(), "preparation": {"prepared_at": "now"}, "local_candidates": []}
    unknown = dpts.state_unknown_key_issues("dp-auto", forged)
    assert unknown
    assert all("preparation" not in reason and "local_candidates" not in reason for _, reason in unknown)


def test_candidates_need_only_id_label_and_consequence():
    candidates = minimal_material()["handling_options"]
    assert dpts.pm_candidate_issues(candidates) == ()

    missing = [{"id": "a", "label": "A"}, {"id": "b", "label": "B", "consequence": "B"}]
    issues = dpts.pm_candidate_issues(missing)
    assert any(field.endswith("consequence") for field, _ in issues)

    identical = [
        {"id": "a", "label": "A", "consequence": "same"},
        {"id": "b", "label": "B", "consequence": "same"},
    ]
    assert any("duplicates" in reason for _, reason in dpts.pm_candidate_issues(identical))


def test_auto_comparison_is_not_part_of_the_dp_auto_contract():
    material = minimal_material()
    preparation = host_preparation(material)
    assert "auto_comparison" not in preparation["model_context"]
    assert dpts.prepared_request_issues("dp-auto", material, preparation, actor_role="pm") == ()
    # A legacy caller that still sends one is validated, not silently accepted.
    legacy = {
        **preparation,
        "model_context": {**preparation["model_context"], "auto_comparison": {"budget": {}, "paths": {}, "pairs": []}},
    }
    # The real hydration path still projects and validates a comparison that a
    # legacy caller supplies; the validator is no longer a mandatory gate.
    assert decision_model_context.auto_issues(legacy["model_context"], material) != ()


def test_minimal_material_hydrates_without_a_path_comparison():
    # Independent review F-01: project() used to index context["auto_comparison"]
    # unconditionally, so the host-adapted minimal envelope raised KeyError at
    # hydration even though local validation accepted it. Drive the real
    # projection + prepared source state with the same shape the window adapter
    # produces (prepared_at + basis_catalog only).
    material = minimal_material()
    material["window_excerpt"] = "[window-output] the PM window tail"
    preparation = host_preparation(material)
    del preparation["model_context"]
    options = decision_backends.prepared_selection_options("dp-auto", material, preparation)
    questions = decision_backends.build_prepared_questions("dp-auto", material, preparation, options=options)
    model_fields, _refs, _authored = decision_model_context.project(
        "dp-auto", material, preparation, questions, options
    )
    assert "path_comparison" not in model_fields
    assert model_fields["desc"]
    projected = dpts.model_state_for("dp-auto", material)
    assert set(projected) == {"question", "background", "handling_options", "window_excerpt"}
    with tempfile.TemporaryDirectory() as root:
        state = dpts.prepared_model_request(
            "dp-auto", projected, preparation, questions, root, options=options
        )
    assert state["material"]["background"]["current_state"] == material["background"]["current_state"]
    assert "path_comparison" not in state


def test_a_legacy_comparison_is_still_projected_only_after_validation():
    material = minimal_material()
    preparation = host_preparation(material)
    preparation["model_context"]["auto_comparison"] = {"budget": {}, "paths": {}, "pairs": []}
    options = decision_backends.prepared_selection_options("dp-auto", material, preparation)
    questions = decision_backends.build_prepared_questions("dp-auto", material, preparation, options=options)
    try:
        decision_model_context.project("dp-auto", material, preparation, questions, options)
    except decision_model_context.decision_material_sources.SourceMaterialError as refused:
        assert any("auto_comparison" in field for field, _ in refused.issues)
    else:
        raise AssertionError("an invalid legacy comparison must not be silently dropped")


def test_the_other_seven_entries_still_require_preparation():
    for point in dpts.DP_REGISTRY:
        if point.id == "dp-auto":
            continue
        issues = dpts.prepared_request_issues(point.id, {}, None)
        assert any("preparation" in field for field, _ in issues), point.id


def test_paused_draft_is_the_repair_cap_and_points_back_to_the_pm():
    assert decision_drafts.REPAIR_LIMIT == 3
    next_step = decision_drafts.next_step({"status": "paused", "issues": []}, "draft-ref", "pm")
    assert next_step["owner"] == "pm"
    assert next_step["action"] == "review-material-recovery"


def test_receipt_check_only_words_are_normalized_without_a_stage_error():
    assert decision_receipts.check_only_of({"check_only": "true"}) is True
    assert decision_receipts.check_only_of({"check_only": "false"}) is False
    assert decision_receipts.check_only_of({"check_only": 3}) is None
    assert decision_receipts.FIX["check_only"] == "Use a boolean for check_only."


def test_a_legacy_comparison_is_still_validated_when_supplied():
    # dp-auto no longer requires auto_comparison, but a legacy caller that sends
    # one is still checked instead of being silently ignored.
    issues = decision_model_context.auto_issues(
        {"auto_comparison": {"budget": {}, "paths": {}, "pairs": []}},
        minimal_material(),
    )
    assert issues
    assert issues[0][0] == "preparation.model_context.auto_comparison"
