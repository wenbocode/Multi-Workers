"""Exercise durable repair and frozen material at the real CLI boundary."""

import copy
import json
from io import BytesIO
from uuid import uuid4

import pytest

import decision
import decision_backends
import decision_blocked
import decision_drafts
import decision_points
from autopilot import conductor, dispatch, gates, timeline
import test_dp_consolidation_cli as cli
from test_dp_consolidation_cli import _all_entries_enabled
from test_prepared_cli_source_snapshot import isolated_credentials


def invoke(project, monkeypatch, dp, envelope, **fields):
    request = {"meta": envelope["meta"], "trigger": "review", **fields}
    if "draft_ref" not in request:
        request["book"] = {k: v for k, v in envelope.items() if k != "meta"}
    rc, out, err = cli._invoke("draft", project, monkeypatch, dp=dp, stdin=json.dumps(request))
    assert rc == 0, (out, err)
    return json.loads(out)


@pytest.mark.parametrize("dp", decision_points.ACTIVE_DP_IDS)
def test_window_preview_uses_prepared_client(tmp_path, monkeypatch, isolated_credentials, dp):
    env = cli._envelope(dp, "preview-matrix")
    action, args = "run", {"dp": dp}
    if dp == "dp-QG":
        env["material"]["review_findings"] = "The ordering assertion is missing from the evidence."
        env["preparation"]["model_context"] = {"reasons": {"F1": "The ordering assertion is missing."}}
        env["preparation"]["basis_catalog"] = [
            {"id": choice, "text": text, "material_refs": [field], "applies_to": [choice]}
            for choice, field, text in (
                ("fix", "review_findings", "Repair the missing ordering assertion."),
                ("pass", "review_requirements", "If every check has independent evidence."),
                ("reopen", "review_requirements", "If the acceptance standard is inconsistent."),
            )
        ]
        env["preparation"]["basis_catalog"][0]["finding_ids"] = ["F1"]
    if dp == "dp-sign-key":
        tmp_path, _ = cli._sign_project(tmp_path)
        env = cli._sign_envelope("preview-matrix")
        action, args = "sign", cli._sign_args(tmp_path, json=True)
    def answer(state, questions, cfg):
        choice = {"dp-QG": "fixA", "dp-sign-key": "continueA"}.get(dp, questions["decision_selection"]["choices"][0])
        return decision.BackendOutcome(available=True, reason=None, retryable=False, latency_ms=1, detail="",
                                       answers={"decision_selection": {"value": choice, "confidence": 0.99}})
    backend = decision.FakeBackend([answer])
    monkeypatch.setattr(decision, "DEFAULT_BACKEND_FACTORY", lambda cfg: backend)
    (tmp_path / "evidence.txt").write_text("Current gate evidence.\n", encoding="utf-8")
    ready = invoke(tmp_path, monkeypatch, dp, env)
    assert ready["status"] == "ready", ready
    assert ready["transport"] == "not-sent"
    before = cli._lifecycle_events(tmp_path)
    bad = copy.deepcopy(env)
    bad["preparation"]["basis_catalog"] = []
    bad["meta"]["logical_id"] = "invalid-input"
    negative = invoke(tmp_path, monkeypatch, dp, bad)
    assert negative["status"] == "needs-repair" and negative["issues"]
    assert cli._lifecycle_events(tmp_path) == before == []
    assert not backend.calls
    _, failure, _ = cli._invoke(action, tmp_path, monkeypatch, stdin=json.dumps(bad), stdin_flag=True, **args)
    assert not json.loads(failure).get("available") and not backend.calls
    rc, sent, err = cli._invoke(action, tmp_path, monkeypatch, stdin=json.dumps(env), stdin_flag=True,
                                prepared_snapshot=ready["snapshot"], **args)
    result = json.loads(sent)
    if dp == "dp-gate-approve":
        assert result["reason"] == "disabled" and not backend.calls
    else:
        assert len(backend.calls) == 1, (result, err)
        assert rc == 0 and (result.get("available") or result.get("conclusion")), (result, err)


def test_only_the_bound_matter_can_resume_and_repair(tmp_path, monkeypatch, isolated_credentials):
    dp = "dp-pm-steer"
    env = cli._envelope(dp, "initial")
    env["preparation"]["prepared_at"] = "invalid"
    (tmp_path / "note.md").write_text("One line.\n", encoding="utf-8")
    env["evidence_refs"] = [{"field": "material.task_goal", "path": "note.md", "lines": {"start": 1, "end": 3}}]
    draft = invoke(tmp_path, monkeypatch, dp, env)
    line = next(edit for issue in draft["issues"] for edit in issue.get("repairs", [])
                if edit["field"].endswith("lines.end"))
    field = next(edit for issue in draft["issues"] for edit in issue.get("repairs", [])
                 if edit["field"].endswith("prepared_at"))
    foreign = {"meta": env["meta"], "trigger": "another-matter", "draft_ref": draft["draft_ref"]}
    rc, out, _ = cli._invoke("draft", tmp_path, monkeypatch, dp=dp, stdin=json.dumps(foreign))
    assert rc and json.loads(out)["status"] == "unavailable" and "book" not in json.loads(out)
    ready = invoke(tmp_path, monkeypatch, dp, env, draft_ref=draft["draft_ref"],
                   changes=[{"repair_id": field["repair_id"], "value": cli.PREPARED_AT},
                            {"repair_id": line["repair_id"], "value": 1}])
    assert ready["status"] == "ready"
    assert ready["book"]["material"] == env["material"] and "prepared_at" not in ready["book"]["material"]


def test_merge_conflict_drift_and_one_actual_post(tmp_path, monkeypatch, isolated_credentials):
    dp = "dp-pm-steer"
    env = cli._envelope(dp, "original-submission")
    file = tmp_path / "design.md"
    file.write_text("First recorded fact.\nSecond recorded fact.\n", encoding="utf-8")
    env["material"]["task_goal"] = "Explain XYZ using the verified design."
    env["evidence_refs"] = [{"field": "material.task_goal", "path": "design.md", "lines": {"start": 1, "end": 3}}]
    original = copy.deepcopy(env)
    rejected = invoke(tmp_path, monkeypatch, dp, env)
    assert rejected["status"] == "needs-repair", rejected
    handles = {r["field"]: r["repair_id"] for issue in rejected["issues"] for r in issue.get("repairs", [])}
    end = next(val for field, val in handles.items() if field.endswith("lines.end"))
    term = handles["preparation.model_context.terminology.XYZ"]

    def repair(handle, value):
        return invoke(tmp_path, monkeypatch, dp, env, draft_ref=rejected["draft_ref"],
                      changes=[{"repair_id": handle, "value": value}])

    assert repair(term, "A project measurement.")["status"] == "needs-repair"
    fixed = repair(end, 2)
    assert fixed["status"] == "ready", fixed
    assert repair(end, 2)["snapshot"] == fixed["snapshot"]
    assert repair(end, 1)["status"] == "review"
    env.update(fixed["book"])
    original["evidence_refs"][0]["lines"]["end"] = 2
    original["preparation"].setdefault("model_context", {})["terminology"] = {"XYZ": "A project measurement."}
    assert env == original

    calls = []

    def answer(request, *, timeout):
        body = json.loads(request.data)
        calls.append(body)
        choice = next(iter(body["questions"]["decision_selection"]["criteria"]))
        reply = BytesIO(json.dumps({"id": "test-reply", "model": "jev-latest", "answers": {
            "decision_selection": {"type": "choice", "choice": choice, "confidence": 0.95}}}).encode())
        reply.status = 200
        reply.headers = {"Content-Type": "application/json"}
        return reply

    monkeypatch.setattr(decision_backends.urllib.request, "urlopen", answer)
    file.write_text("Changed source.\nSecond recorded fact.\n", encoding="utf-8")
    changed = invoke(tmp_path, monkeypatch, dp, env, draft_ref=fixed["draft_ref"])
    assert changed["status"] == "review"
    rc, out, _ = cli._invoke("run", tmp_path, monkeypatch, dp=dp, stdin_flag=True,
                             prepared_snapshot=fixed["snapshot"], stdin=json.dumps(env))
    assert not json.loads(out)["available"] and not calls
    env["meta"]["logical_id"] = "current-source"
    rc, out, err = cli._invoke("run", tmp_path, monkeypatch, dp=dp, stdin_flag=True,
                               prepared_snapshot=changed["snapshot"], stdin=json.dumps(env))
    assert rc == 0 and json.loads(out)["available"], (out, err)
    assert len(calls) == 1
    assert calls[0]["state"]["terminology"]["XYZ"] == "A project measurement."
    assert "Changed source." in calls[0]["state"]["evidence_sources"][0]["text"]


def test_repair_loop_counts_distinct_failed_revisions_and_resumes_on_new_evidence(
    tmp_path, monkeypatch, isolated_credentials,
):
    dp = "dp-pm-steer"
    env = cli._envelope(dp, "bounded-repair")
    for name in ("first.md", "second.md"):
        (tmp_path / name).write_text("One line.\nTwo lines.\n", encoding="utf-8")
    env["evidence_refs"] = [
        {"field": field, "path": name, "lines": {"start": 1, "end": 3}}
        for field, name in (("material.task_goal", "first.md"),
                            ("material.task_requirements", "second.md"))
    ]
    initial = invoke(tmp_path, monkeypatch, dp, env, repair_loop=True)
    assert initial["consecutive_no_progress"] == 0
    assert initial["next"]["action"] == "repair-material" and initial["next"]["owner"] == "pm"
    ref = initial["draft_ref"]

    def repair(result, index, end):
        field = f"evidence_refs[{index}].lines.end"
        handle = next(item["repair_id"] for issue in result["issues"]
                      for item in issue.get("repairs", []) if item["field"] == field)
        return invoke(tmp_path, monkeypatch, dp, env, draft_ref=ref, repair_loop=True,
                      changes=[{"repair_id": handle, "value": end}])

    first = repair(initial, 0, 4)
    second = repair(first, 0, 5)
    repeated = repair(second, 0, 4)
    assert repeated["replayed"] and repeated["consecutive_no_progress"] == 2
    assert repeated["draft_ref"] == ref
    progress = repair(repeated, 0, 2)
    third = repair(progress, 1, 4)
    fourth = repair(third, 1, 5)
    paused = repair(fourth, 1, 6)
    assert [reply["consecutive_no_progress"] for reply in
            (initial, first, second, progress, third, fourth, paused)] == [0, 1, 2, 0, 1, 2, 3]
    assert paused["status"] == "paused" and paused["next"]["action"] == "review-material-recovery"
    assert len(paused["attempts"]) == 3 and all(attempt["changes"] for attempt in paused["attempts"])
    assert not cli._lifecycle_events(tmp_path)

    rewritten = copy.deepcopy(env)
    rewritten["evidence_refs"][0]["lines"]["end"] = 2
    rewritten["evidence_refs"][1]["lines"]["end"] = 2
    blocked = invoke(tmp_path, monkeypatch, dp, rewritten, repair_loop=True, trigger="new-trigger")
    assert blocked["status"] == "paused" and blocked["draft_ref"] == ref
    (tmp_path / "first.md").write_text("An unrelated change to the cleared reference.\nTwo lines.\n", encoding="utf-8")
    blocked = invoke(tmp_path, monkeypatch, dp, env, repair_loop=True, draft_ref=ref)
    assert blocked["status"] == "paused"
    (tmp_path / "second.md").write_text("".join(f"Line {i}.\n" for i in range(1, 7)), encoding="utf-8")
    resumed = invoke(tmp_path, monkeypatch, dp, env, repair_loop=True, draft_ref=ref)
    assert resumed["status"] == "review" and resumed["draft_ref"] == ref
    ready = invoke(tmp_path, monkeypatch, dp, env, repair_loop=True, draft_ref=ref)
    assert ready["status"] == "ready" and ready["consecutive_no_progress"] == 0 and "next" not in ready


def test_pause_is_scoped_and_accepts_a_current_human_recovery_approval(tmp_path, monkeypatch, isolated_credentials):
    dp = "dp-pm-steer"
    primary = cli._envelope(dp, "repair-primary", task_key="task-primary")
    cli._write_worker_runtime(tmp_path, owner="key-1", task="task-primary")
    (tmp_path / ".agenticdoc" / "target.yml").write_text("active: single\n", encoding="utf-8")
    (tmp_path / "first.md").write_text("One line.\n", encoding="utf-8")
    primary["evidence_refs"] = [
        {"field": "material.task_goal", "path": "first.md", "lines": {"start": 1, "end": 2}},
    ]
    result = invoke(tmp_path, monkeypatch, dp, primary, repair_loop=True)
    ref = result["draft_ref"]
    for end in (3, 4, 5):
        handle = next(item["repair_id"] for item in result["next"]["repairs"] if item["field"].endswith(".end"))
        result = invoke(tmp_path, monkeypatch, dp, primary, draft_ref=ref, repair_loop=True,
                        changes=[{"repair_id": handle, "value": end}])
    assert result["status"] == "paused"
    launched = dispatch.dispatch(tmp_path, "key-1", "independent", "reviewer", "Independently review this file.",
                                 loop="l3:key-1", attempt=1, read_scope=("first.md",))
    assert launched.ok and launched.row_verified, launched
    independent = cli._envelope(dp, "send-independent", task_key=launched.task_key)

    def answer(state, questions, cfg):
        choice = questions["decision_selection"]["choices"][0]
        return decision.BackendOutcome(available=True, reason=None, retryable=False, latency_ms=1, detail="",
                                       answers={"decision_selection": {"value": choice, "confidence": 0.99}})

    backend = decision.FakeBackend([answer])
    monkeypatch.setattr(decision, "DEFAULT_BACKEND_FACTORY", lambda cfg: backend)
    ready = invoke(tmp_path, monkeypatch, dp, independent, repair_loop=True)
    assert ready["status"] == "ready" and ref != ready["draft_ref"]
    _, result, _ = cli._invoke("run", tmp_path, monkeypatch, dp=dp, stdin_flag=True,
                               stdin=json.dumps(independent), prepared_snapshot=ready["snapshot"])
    assert json.loads(result)["available"] and len(backend.calls) == 1
    assert invoke(tmp_path, monkeypatch, dp, primary, draft_ref=ref, repair_loop=True)["status"] == "paused"

    gate = gates.create(conductor.gates_dir(tmp_path), "stalled", "Resume this specific repair.",
                        [f"decision-draft:{ref}"], key="key-1")
    controller = conductor.ConductorState(timeline.Timeline(timeline.timeline_path(tmp_path)), None)
    approval = conductor.answer_gate_confirmed(tmp_path, controller, gate.stem, "approve", answered_by="human")
    assert approval.ok, approval.error
    resumed = invoke(tmp_path, monkeypatch, dp, primary, draft_ref=ref, repair_loop=True, recovery_approval=gate.stem)
    assert resumed["status"] == "needs-repair" and resumed["consecutive_no_progress"] == 0


def test_a_durable_result_resolves_the_hold_and_replays_without_a_post(tmp_path, monkeypatch, isolated_credentials):
    dp = "dp-pm-steer"
    env = cli._envelope(dp, "original-action", task_key=None)
    selected = decision.BackendOutcome(available=True, reason=None, retryable=False, latency_ms=1, detail="",
                                       answers={"decision_selection": {"value": "narrowA", "confidence": 0.99}})
    backend = decision.FakeBackend([selected])
    monkeypatch.setattr(decision, "DEFAULT_BACKEND_FACTORY", lambda cfg: backend)
    argv = {"dp": dp, "stdin_flag": True, "stdin": json.dumps(env)}
    _, sent, _ = cli._invoke("run", tmp_path, monkeypatch, **argv)
    action_ref = json.loads(sent)["decision_id"]
    held = invoke(tmp_path, monkeypatch, dp, env, repair_loop=True, hold_action=action_ref)
    assert held["status"] == "effect-unknown" and held["next"]["action_ref"] == action_ref
    resumed = invoke(tmp_path, monkeypatch, dp, env, repair_loop=True, draft_ref=held["draft_ref"])
    assert resumed["status"] == "review" and resumed["next"]["action_ref"] == action_ref
    ready = invoke(tmp_path, monkeypatch, dp, env, repair_loop=True, draft_ref=held["draft_ref"])
    assert ready["recorded_action"] == action_ref
    _, existing, _ = cli._invoke("run", tmp_path, monkeypatch, **argv, prepared_snapshot=ready["snapshot"])
    assert json.loads(existing)["available"] and len(backend.calls) == 1


def test_auto_reopen_replays_a_repaired_draft_after_host_observations_change(tmp_path, monkeypatch, isolated_credentials):
    dp = "dp-auto"
    env = cli._envelope(dp, "auto-original-action", task_key=None)
    env["preparation"] = {"prepared_at": cli.PREPARED_AT}
    env["material"]["window_excerpt"] = "Original window observation."
    del env["material"]["background"]["constraints"]
    first = invoke(tmp_path, monkeypatch, dp, env, repair_loop=True, minimal_auto=True)
    repair = next(edit for issue in first["issues"] for edit in issue.get("repairs", [])
                  if edit["field"] == "background.constraints")
    ready = invoke(tmp_path, monkeypatch, dp, env, repair_loop=True, draft_ref=first["draft_ref"],
                   changes=[{"repair_id": repair["repair_id"], "value": "Stay within the current policy."}])
    assert ready["status"] == "ready" and ready["minimal_auto"] is True
    frozen = ready["book"]
    original = {"meta": env["meta"], **frozen}

    def answer(state, questions, cfg):
        choice = questions["decision_selection"]["choices"][0]
        return decision.BackendOutcome(
            available=True, reason=None, retryable=False, latency_ms=1, detail="",
            answers={"decision_selection": {"value": choice, "confidence": 0.99}},
        )

    backend = decision.FakeBackend([answer])
    monkeypatch.setattr(decision, "DEFAULT_BACKEND_FACTORY", lambda cfg: backend)
    run = {"dp": dp, "stdin_flag": True, "stdin": json.dumps(original), "prepared_snapshot": ready["snapshot"]}
    _, sent, _ = cli._invoke("run", tmp_path, monkeypatch, **run)
    action = json.loads(sent)["decision_id"]
    held = invoke(tmp_path, monkeypatch, dp, original, repair_loop=True, draft_ref=first["draft_ref"], hold_action=action)
    assert held["status"] == "effect-unknown"

    reopened = copy.deepcopy(original)
    reopened["material"]["window_excerpt"] = "A later window observation."
    reopened["preparation"]["prepared_at"] = "2026-11-08T10:01:00+00:00"
    lookup = invoke(tmp_path, monkeypatch, dp, reopened, repair_loop=True, minimal_auto=True, lookup=True)
    assert lookup["status"] == "effect-unknown"
    reviewed = invoke(tmp_path, monkeypatch, dp, reopened, repair_loop=True, minimal_auto=True)
    assert reviewed["status"] == "review" and reviewed["next"]["action_ref"] == action
    lookup = invoke(tmp_path, monkeypatch, dp, reopened, repair_loop=True, minimal_auto=True, lookup=True)
    assert lookup["status"] == "recorded"
    receipt = invoke(tmp_path, monkeypatch, dp, reopened, repair_loop=True, minimal_auto=True)
    assert receipt["recorded_action"] == action and receipt["book"] == frozen
    assert receipt["snapshot"] == ready["snapshot"]
    _, replayed, _ = cli._invoke("run", tmp_path, monkeypatch, **run)
    assert json.loads(replayed)["replayed"] and len(backend.calls) == 1

    replacement = copy.deepcopy(env)
    replacement["material"]["question"] = "What should happen for the next review?"
    fresh = invoke(tmp_path, monkeypatch, dp, replacement, repair_loop=True, minimal_auto=True)
    assert fresh["status"] == "needs-repair" and fresh["repair_rounds"] == 0
    for count in range(1, 4):
        replacement["material"]["background"]["current_state"] = f"Review {count} remains in progress."
        current = invoke(tmp_path, monkeypatch, dp, replacement, repair_loop=True, minimal_auto=True)
        assert current["repair_rounds"] == count
        assert current["status"] == ("paused" if count == 3 else "needs-repair")


def test_existing_draft_and_repair_handle_continue_under_the_scoped_loop(tmp_path, monkeypatch, isolated_credentials):
    dp = "dp-pm-steer"
    env = cli._envelope(dp, "old-draft")
    env["preparation"]["prepared_at"] = "invalid"
    previous = invoke(tmp_path, monkeypatch, dp, env)
    field = next(item["repair_id"] for issue in previous["issues"] for item in issue.get("repairs", [])
                 if item["field"].endswith("prepared_at"))
    repaired = invoke(tmp_path, monkeypatch, dp, env, repair_loop=True, draft_ref=previous["draft_ref"],
                      changes=[{"repair_id": field, "value": cli.PREPARED_AT}])
    assert repaired["status"] == "ready" and repaired["draft_ref"] != previous["draft_ref"]


@pytest.mark.parametrize("third_value, expected", [("Stay within policy.", "ready"), (None, "paused")])
def test_auto_counts_total_rounds_even_when_fields_are_fixed(
    tmp_path, monkeypatch, isolated_credentials, third_value, expected,
):
    dp = "dp-auto"
    env = cli._envelope(dp, "auto-repair-rounds", task_key=None)
    env["preparation"] = {"prepared_at": cli.PREPARED_AT}
    background = env["material"]["background"]
    for field in ("task_goal", "current_state", "constraints"):
        del background[field]
    tracked = {"repair_loop": True, "host_stage_ref": "same-stage"}
    current = invoke(tmp_path, monkeypatch, dp, env, minimal_auto=True, **tracked)
    assert current["status"] == "needs-repair" and current["repair_rounds"] == 0
    ref = current["draft_ref"]
    for count, (field, value) in enumerate((
        ("background.task_goal", "Finish verification."),
        ("background.current_state", "One check remains."),
        ("background.constraints", third_value),
    ), start=1):
        current = invoke(tmp_path, monkeypatch, dp, env, draft_ref=ref, **tracked)
        assert current["repair_rounds"] == count - 1
        handle = next(edit["repair_id"] for issue in current["issues"] for edit in issue.get("repairs", [])
                      if edit["field"] == field)
        current = invoke(tmp_path, monkeypatch, dp, env, draft_ref=ref, **tracked,
                         changes=[{"repair_id": handle, "value": value}])
        assert current["repair_rounds"] == count
        assert current["status"] == ("needs-repair" if count < 3 else expected)
    if expected == "ready":
        assert current["snapshot"]
        # A host-only recheck can still discover a local validation error at the limit.
        checked = invoke(tmp_path, monkeypatch, dp, env, draft_ref=ref, **tracked,
                         book_digest=current["book_digest"],
                         local_issues=[{"field": "background.constraints", "issue": "Local validation failed."}])
        assert checked["status"] == "paused" and checked["repair_rounds"] == 3
    else:
        assert current["reason"] == "repair-limit" and current["next"]["action"] == "decide-locally"
        blocked = invoke(tmp_path, monkeypatch, dp, env, draft_ref=ref, **tracked,
                         changes=[{"repair_id": handle, "value": "Stay within policy."}])
        assert blocked["status"] == "paused" and blocked["repair_rounds"] == 3
        background.update(task_goal="Finish verification.", current_state="One check remains.",
                          constraints="Stay within policy.")
        rewritten = invoke(tmp_path, monkeypatch, dp, env, minimal_auto=True, **tracked)
        assert rewritten["status"] == "paused" and rewritten["draft_ref"] == ref
        independent = invoke(tmp_path, monkeypatch, dp, env, minimal_auto=True,
                             repair_loop=True, host_stage_ref="new-stage")
        assert independent["status"] == "ready" and independent["repair_rounds"] == 0
        gate = gates.create(conductor.gates_dir(tmp_path), "stalled", "Authorize the next repair cycle.",
                            [f"decision-draft:{ref}"], key=env["meta"]["key"])
        controller = conductor.ConductorState(timeline.Timeline(timeline.timeline_path(tmp_path)), None)
        approval = conductor.answer_gate_confirmed(tmp_path, controller, gate.stem, "approve", answered_by="human")
        assert approval.ok, approval.error
        reopened = invoke(tmp_path, monkeypatch, dp, env, draft_ref=ref, **tracked, recovery_approval=gate.stem)
        assert reopened["status"] == "needs-repair" and reopened["repair_rounds"] == 0


def test_auto_transient_unavailable_draft_does_not_stick(tmp_path):
    binding = ["dp-auto", "key-1", None, "pm", "owner", None]
    scope = ["dp-auto", "key-1", "pm", None]
    request = {"book": {"material": {}}}
    status = "unavailable"

    def inspect(_book):
        return {"status": status, "issues": []}, {}

    redactor = decision.known_secret_redactor(decision.DecisionConfig())
    first = decision_drafts.operate(tmp_path, binding, request, inspect, redactor, scope=scope)
    assert first["status"] == "unavailable"
    lookup = decision_drafts.operate(tmp_path, binding, {**request, "lookup": True}, inspect, redactor, scope=scope)
    assert lookup["status"] == "absent"
    status = "ready"
    ready = decision_drafts.operate(tmp_path, binding, request, inspect, redactor, scope=scope)
    assert ready["status"] == "ready" and ready["repair_rounds"] == 0


def test_auto_distinct_questions_share_the_key_but_keep_independent_repair_limits(
    tmp_path, monkeypatch, isolated_credentials,
):
    dp = "dp-auto"
    tracked = {"repair_loop": True, "minimal_auto": True}
    budget = cli._envelope(dp, "budget-draft", task_key=None)
    budget["preparation"] = {"prepared_at": cli.PREPARED_AT}
    budget["material"]["question"] = "Should we request more budget?"
    del budget["material"]["background"]["constraints"]
    authority = copy.deepcopy(budget)
    authority["material"]["question"] = "Should we request authority for a new write face?"

    first = invoke(tmp_path, monkeypatch, dp, budget, **tracked)
    for count in range(1, 4):
        budget["material"]["background"]["current_state"] = f"Budget investigation {count}."
        blocked = invoke(tmp_path, monkeypatch, dp, budget, **tracked)
        assert blocked["draft_ref"] == first["draft_ref"] and blocked["repair_rounds"] == count
    assert blocked["status"] == "paused"

    second = invoke(tmp_path, monkeypatch, dp, authority, **tracked)
    assert second["status"] == "needs-repair" and second["repair_rounds"] == 0
    assert second["draft_ref"] != first["draft_ref"]
    for count in range(1, 4):
        authority["material"]["background"]["current_state"] = f"Authority investigation {count}."
        result = invoke(tmp_path, monkeypatch, dp, authority, **tracked)
        assert result["draft_ref"] == second["draft_ref"] and result["repair_rounds"] == count
    assert result["status"] == "paused"
    budget["material"]["question"] = "  SHOULD we request more budget?  "
    original = invoke(tmp_path, monkeypatch, dp, budget, **tracked)
    assert original["status"] == "paused" and original["draft_ref"] == first["draft_ref"]


def test_auto_imports_an_existing_untracked_draft(tmp_path, monkeypatch, isolated_credentials):
    dp = "dp-auto"
    book = cli._envelope(dp, "untracked-auto", task_key=None)
    constraints = book["material"]["background"].pop("constraints")
    initial = invoke(tmp_path, monkeypatch, dp, book)
    repair = next(edit for issue in initial["issues"] for edit in issue.get("repairs", [])
                  if edit["field"] == "background.constraints")
    ready = invoke(tmp_path, monkeypatch, dp, book, repair_loop=True, draft_ref=initial["draft_ref"],
                   changes=[{"repair_id": repair["repair_id"], "value": constraints}])
    assert ready["status"] == "ready" and ready["repair_rounds"] == 1, ready
    assert ready["draft_ref"] != initial["draft_ref"]


def test_dp_off_updates_the_effective_normalized_row(tmp_path, capsys):
    points = tmp_path / ".mw" / "decide-points.json"
    points.parent.mkdir(exist_ok=True)
    points.write_text(json.dumps({"points": {
        "dp-auto": {"enabled": False},
        " dp-auto ": {"enabled": True},
    }}), encoding="utf-8")
    args = cli.mw._parse_args(["decide", "dp", "off", "dp-auto", "--project", str(tmp_path)])
    rc = cli.mw.cmd_decide(args)
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    assert json.loads(points.read_bytes())["points"][" dp-auto "]["enabled"] is False
    config = decision_points.load_points_config(tmp_path, use_cache=False)
    assert config.effective(decision_points.get_decision_point("dp-auto")).enabled is False


def test_prepared_qg_failure_replays_its_persisted_ballot_notice(tmp_path, isolated_credentials):
    dp, logical = "dp-QG", str(uuid4())
    notice = {"code": "qg-independent-review-required", "withheld": ["pass"], "eligible": ["fix"],
              "reason": "Current independent review is required."}
    event_id = decision_blocked.record(
        tmp_path, source="mw-decide-run", stage="request", key="key-1", task_key=None,
        result={"dp": dp, "logical_id": logical, "reason": "upstream-error", "ballot_notice": notice},
    )
    assert event_id
    block = decision_blocked.recall_prepared_block(tmp_path, logical, dp, "key-1", None)
    replay = cli.mw._decide_replayed_payload(dp, logical, [], replay_block=block)
    assert replay["available"] is False and replay["replayed"] is True
    assert replay["ballot_notice"] == notice and replay["original_blocked_event_id"] == event_id
