"""dp-QG two-conclusion ballot through a REAL independent review binding.

No monkeypatch of ``current_scoped_qg_binding`` or ``_decide_qg_review``: the
fixture writes the durable artifacts the host actually validates (spec,
design, project goal, contract freeze, terminal review worker with a
hash-bound ``## Quality Gate Report``, and the workers queue row). The
tampering case proves that a changed evidence byte removes the binding and
withholds ``pass`` again.
"""

import hashlib
import json
import os
import socket
from io import BytesIO

import pytest

import decision
import decision_backends
import decision_points
import decision_signoff_result
import mw_common
import test_dp_consolidation_cli as cli
from autopilot import contract_guard
from test.test_dp_material_pipeline_l2 import reply_with
from test_decision_drafts import invoke
from test_dp_consolidation_cli import _all_entries_enabled
from test_prepared_cli_source_snapshot import isolated_credentials

KEY = "qg-real-binding-key"
TASK = "qg-review-1"
STARTED = "2026-11-26T00:00:00+00:00"
ENDED = "2026-11-26T00:01:00+00:00"
DP = "dp-QG"
SCOPE = frozenset({"AC-001"})


@pytest.fixture(autouse=True)
def _decide_config_dir(tmp_path):
    """isolated_credentials writes <tmp>/.mw/decide.json; keep that dir."""
    (tmp_path / ".mw").mkdir(exist_ok=True)


def _write_qg_project(project):
    """Durable, hash-bound independent QG review artifacts under one key."""
    doc = project / ".agenticdoc"
    key_dir = doc / KEY
    key_dir.mkdir(parents=True, exist_ok=True)
    (doc / "goal.md").write_text("# Goal\n\nVerify the ordered import and its evidence.\n", encoding="utf-8")
    spec = ("# Spec\n\n> Decision signoff: required\n\n"
            "| AC-001 | The check detects reordering of imported rows. |\n")
    design = ("# Design\n\n| FLOW-001 | Import rows in supplied order. |\n\n"
              "VC-001: Run the check against the implementation and a reordered mutant.\n"
              "       Layer: L2\n       Output: [VERIFY] ordering\n       Source: AC-001\n")
    (key_dir / "spec.md").write_text(spec, encoding="utf-8")
    (key_dir / "design.md").write_text(design, encoding="utf-8")
    contract_guard.freeze_contract(key_dir, KEY, spec, design)
    evidence = project / "check-ac001.txt"
    evidence.write_text("AC-001: ordering assertion passed\n", encoding="utf-8")
    digest = hashlib.sha256(evidence.read_bytes()).hexdigest()

    card = key_dir / "tasks" / "qg-review.md"
    card.parent.mkdir(exist_ok=True)
    card.write_text("# Independent QG review\n\nCheck AC-001 against the saved evidence.\n", encoding="utf-8")
    worker = key_dir / "workers" / TASK
    worker.mkdir(parents=True, exist_ok=True)
    envelope = worker / "task.md"
    envelope.write_text(
        "type: review\n"
        "images: no\n"
        "card_path: tasks/qg-review.md\n"
        f"card_sha256: {mw_common.sha256_eol_normalized(card)}\n"
        "\n# Independent QG review card\n", encoding="utf-8",
    )
    report = (
        "## Conclusion\n\nIndependent review: AC-001 is met.\n\n"
        "## Quality Gate Report\n\n"
        "| ID | Result | Evidence |\n|---|---|---|\n"
        f"| AC-001 | PASS | check-ac001.txt@{digest} |\n"
    )
    (worker / "report.md").write_text(report, encoding="utf-8")
    (worker / "run.json").write_text(json.dumps({
        "schema": 1, "task_key": TASK, "run_id": f"{TASK}@{STARTED}",
        "owner_key": KEY, "kind": "review", "status": "done",
        "started_at": STARTED, "ended_at": ENDED, "exit": 0,
        "artifacts": ["report.md"],
    }), encoding="utf-8")
    queue = doc / "_workers.parallel"
    existing = queue.read_text(encoding="utf-8") if queue.is_file() else "# mw-queue:v2\n"
    if not existing.endswith("\n"):
        existing += "\n"
    queue.write_text(existing + f"{TASK} | done | pi | provider | {envelope} | {STARTED} | {ENDED}\n",
                     encoding="utf-8")
    cli._append_index_row(project, KEY, claim=f"{socket.gethostname()}:{os.getpid()}")
    return key_dir, evidence


def _envelope(review_status="met", reasons=None, *, with_fix=True):
    env = cli._envelope(DP, f"qg-real-{review_status}", key=KEY, task_key=None)
    reasons = {"F1": "The ordering assertion needs one more case."} if reasons is None else reasons
    env["material"] = {
        "review_requirements": "AC-001: Detect row reordering.",
        "review_evidence": ["check-ac001.txt"],
        "review_findings": "F1 is an optional hardening item." if reasons else "No open findings.",
        "uncovered_scope": "Runtime deployment is out of scope.",
    }
    catalog = [
        {"id": "passA", "text": "Independent review meets the locked criterion.",
         "applies_to": ["pass"], "material_refs": ["review_evidence"]},
        {"id": "reopenA", "text": "Resolve a conflict in the locked criteria.",
         "applies_to": ["reopen"], "material_refs": ["review_requirements"]},
    ]
    if with_fix:
        catalog.insert(1, {"id": "fixA", "text": "Repair the reported finding.",
                           "applies_to": ["fix"], "material_refs": ["review_findings"],
                           "finding_ids": list(reasons)})
    env["preparation"] = {
        "prepared_at": cli.PREPARED_AT,
        "model_context": {
            "desc": ["Verify the ordered import against its current criterion.",
                     "The independent review recorded the current evidence bytes."],
            "review": {"AC-001": {"status": review_status, "evidence": "check-ac001.txt:1"}},
            "reasons": reasons,
        },
        "basis_catalog": catalog,
    }
    return env


def submit(project, monkeypatch, env, preview=None):
    _, out, _ = cli._invoke("run", project, monkeypatch, dp=DP, stdin_flag=True, stdin=json.dumps(env),
                            prepared_snapshot=preview["snapshot"] if preview else None)
    return json.loads(out)


def _offline_reply(selection, *, fail=False):
    def reply(request, *, timeout):
        if fail:
            raise OSError("offline transport")
        raw = json.dumps({"id": "qg-real-binding-fixture", "model": "jev-latest", "answers": {
            "decision_selection": {"type": "choice", "choice": selection, "confidence": 0.92},
        }}).encode()
        response = BytesIO(raw)
        response.status = 200
        response.headers = {"Content-Type": "application/json"}
        return response
    return reply


def test_real_independent_review_binding_gives_two_conclusions(tmp_path, monkeypatch, isolated_credentials):
    key_dir, _ = _write_qg_project(tmp_path)
    binding = decision_signoff_result.current_scoped_qg_binding(key_dir, KEY, SCOPE)
    assert binding is not None and binding["review_task"] == TASK  # real host reader, not a stub
    env = _envelope()
    preview = invoke(tmp_path, monkeypatch, DP, env)
    assert preview["status"] == "ready" and preview["choices"] == ["fix", "pass"], preview
    assert "ballot_notice" not in preview
    calls = reply_with(monkeypatch, "passA")
    result = submit(tmp_path, monkeypatch, env, preview)
    assert result["available"] and result["choice"] == "pass", result
    assert result.get("ballot_notice") is None
    assert len(calls) == 1
    criteria = json.loads(calls[0][0])["questions"]["decision_selection"]["criteria"]
    assert "passA" in criteria and "fixA" in criteria and "reopenA" not in criteria


def test_tampered_review_evidence_withholds_pass(tmp_path, monkeypatch, isolated_credentials):
    key_dir, evidence = _write_qg_project(tmp_path)
    assert decision_signoff_result.current_scoped_qg_binding(key_dir, KEY, SCOPE) is not None
    evidence.write_text(evidence.read_text(encoding="utf-8") + "changed\n", encoding="utf-8")
    assert decision_signoff_result.current_scoped_qg_binding(key_dir, KEY, SCOPE) is None
    env = _envelope()
    preview = invoke(tmp_path, monkeypatch, DP, env)
    assert preview["status"] == "ready" and preview["choices"] == ["fix"], preview
    assert preview["ballot_notice"]["code"] == "qg-independent-review-required"
    calls = reply_with(monkeypatch, "fixA")
    result = submit(tmp_path, monkeypatch, env, preview)
    assert result["available"] and result["choice"] == "fix", result
    assert result["ballot_notice"] == preview["ballot_notice"]
    assert "passA" not in json.loads(calls[0][0])["questions"]["decision_selection"]["criteria"]


@pytest.mark.parametrize(("review_status", "expected_code"), [
    ("met", "qg-independent-review-required"),
    ("unmet", "qg-review-incomplete"),
])
def test_notice_reason_distinguishes_incomplete_review(tmp_path, monkeypatch, isolated_credentials,
                                                       review_status, expected_code):
    _, evidence = _write_qg_project(tmp_path)
    evidence.write_text(evidence.read_text(encoding="utf-8") + "changed\n", encoding="utf-8")
    env = _envelope(review_status=review_status)
    preview = invoke(tmp_path, monkeypatch, DP, env)
    assert preview["status"] == "ready" and preview["choices"] == ["fix"], preview
    notice = preview["ballot_notice"]
    assert notice["code"] == expected_code
    assert notice["withheld"] == ["pass"] and notice["eligible"] == ["fix"]
    assert notice["reason"]


@pytest.mark.parametrize("failure", [
    "transport-input", "transport-unavailable", "bad-decode", "post-selection",
])
def test_notice_survives_send_time_failures(tmp_path, monkeypatch, isolated_credentials, failure):
    _, evidence = _write_qg_project(tmp_path)
    evidence.write_text(evidence.read_text(encoding="utf-8") + "changed\n", encoding="utf-8")
    env = _envelope()
    preview = invoke(tmp_path, monkeypatch, DP, env)
    assert preview["status"] == "ready" and preview["ballot_notice"]["code"] == "qg-independent-review-required"
    if failure == "transport-input":
        def reject(self, state, questions, *, dp="unspecified"):
            raise decision.DecisionInputError("injected transport input refusal")
        monkeypatch.setattr(decision.DecisionClient, "decide", reject)
    elif failure == "transport-unavailable":
        monkeypatch.setattr(decision_backends.urllib.request, "urlopen", _offline_reply("fixA", fail=True))
    elif failure == "bad-decode":
        monkeypatch.setattr(decision_backends.urllib.request, "urlopen", _offline_reply("not-an-option"))
    elif failure == "post-selection":
        monkeypatch.setattr(decision_backends.urllib.request, "urlopen", _offline_reply("fixA"))
        monkeypatch.setattr(decision_points, "basis_selection_issues",
                            lambda basis_id, catalog, choice=None: (("basis_id", "injected post-selection failure"),))
    result = submit(tmp_path, monkeypatch, env, preview)
    assert not result["available"], result
    assert result.get("ballot_notice") == preview["ballot_notice"], (failure, result)
