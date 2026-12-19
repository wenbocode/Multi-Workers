"""Per-run offline recovery, real lifecycle reader/receipts and both producer identities."""
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest

import decision
import decision_lifecycle
import decision_wire
import mw_common
import replan_tasks as rp
import scope_review
from autopilot import conductor, dispatch, timeline as timeline_mod


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def card(name, criterion="AC-001"):
    return (f"type: coding\ntimeout: 8\n\n## 上下文\n.agenticdoc/goal.md:1\n## 要求\n{criterion} {name}\n"
            f"## 交付格式\nresult.json\n## 写入允许面\n- src/{name}.py\n## 写入禁止面\n其它\n"
            "## 验收命令\npython -m unittest\n## 改动历史\nfirst\n")


@pytest.fixture
def fixture(tmp_path):
    project = tmp_path.resolve()
    key = project / ".agenticdoc" / "demo"
    put(key.parent / "target.yml", "active: single\n")
    put(key.parent / "_index.parallel", "| demo | active | EXECUTE | host:1 | | | now |\n")
    put(key / "tasks/base.md", card("original", "AC-001 AC-002"))
    folder = key / "workers" / "old"
    put(folder / "task.md", "type: coding\ncard_path: tasks/base.md\ntimeout: 1\n\n## 要求\nold\n")
    run = {"run_id": "old@2026-11-17T00:00:00Z", "task_key": "old", "owner_key": "demo", "status": "failed",
           "started_at": "2026-11-17T00:00:00Z", "ended_at": "2026-11-17T00:01:00Z"}
    put(folder / "run.json", json.dumps(run))
    put(folder / "trace.log", "[TIMEOUT] 2026-11-17T00:01:00Z wall: budget 60s exceeded\n")
    row = {"task_key": "old", "status": "failed", "task_path": str(folder / "task.md"), "cli": "pi",
           "provider": "timi", "dispatched_at": run["started_at"], "updated_at": run["ended_at"], "model": "", "origin": "manual"}
    mw_common.upsert_worker_row(mw_common.workers_path(project), row)
    return project, key, folder, row


def tool(project, operation, **args):
    return rp.execute(project, dict({"key": "demo", "claim": "host:1", "operation": operation}, **args))


def unit(name, ac, parents=()):
    return {"id": name, "markdown": card(name, ac), "covers": [ac], "depends_on": list(parents), "resources": [],
            "reuse": "existing failing case", "first_check": "run the named case", "expected": "record the exit code"}


def prepare(project, plan=None):
    inspected = tool(project, "inspect", task="old")
    args = {k: inspected[k] for k in ("issue", "snapshot")}
    plan = plan or {"action": "split", "reason": "separate independently verifiable results",
                    "units": [unit("one", "AC-001"), unit("two", "AC-002", ["one"])]}
    return args, tool(project, "preview", **args, plan=plan)


def answer(project, prepared, choice="split", task="old"):
    logical = str(uuid4())
    ref = "dp-pm-steer:" + logical
    base = {"scope": "production", "schema_version": 1, "project_id": decision_wire.project_id_for(project),
            "key": "demo", "task_key": task, "origin": "decision-lifecycle", "logical_id": logical, "decision_id": ref}
    p = decision_wire.production_lifecycle_sink(project)
    p.parent.mkdir(parents=True, exist_ok=True)
    meta = decision_lifecycle.DecisionMeta("demo", logical, initiator_role="pm", task_key=task)
    cfg, error = decision.DecisionConfig.from_project(project)
    assert not error
    store = decision_lifecycle.LifecycleStore.production(project, redact=decision.known_secret_redactor(cfg))
    assert decision_lifecycle.record_start(store, meta, decision_id=ref).recorded
    with p.open("a", encoding="utf-8") as out:
        out.write(json.dumps({**base, "kind": "request", "dp": "dp-pm-steer", "choice": choice,
                              "basis_id": prepared["basis_id"], "business_decisions": 1, "available": True}) + "\n")
    return ref


def test_offline_recovery_parallel_apply_and_dispatch(fixture):
    project, key, folder, row = fixture
    rp.collect_terminal(project, row, "failed")
    rp.collect_terminal(project, row, "failed")
    assert len(rp.records(key)) == 1
    assert rp.admission(project, "demo", "renamed", "tasks/base.md").startswith("replan-required:")
    args, prepared = prepare(project)
    assert prepared["initial_batch"] == ["one"] and prepared["waiting"]["two"] == ["one"]
    run = lambda: tool(project, "apply", **args, version=prepared["version"], decision_id=ref)
    ref = answer(project, prepared, choice="direct-exec")
    with pytest.raises(ValueError, match="no matching"):
        run()
    ref = answer(project, prepared)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert all(r["state"] == "applied" for r in pool.map(lambda _: run(), range(2)))
    assert rp.body(folder / "run.json") and len(list((key / "tasks").glob("*.md"))) == 3
    events = decision_wire.read_events(decision_wire.production_lifecycle_sink(project)).events
    assert [e["lifecycle"] for e in events if e.get("decision_id") == ref and e.get("kind") == "lifecycle"] == ["executed", "settled"]
    def send(stem):
        return dispatch.dispatch(project, "demo", stem, "phase-writer", "check", loop="execute", attempt=1)
    assert "dependency-pending" in send("two").reason
    first = send("one")
    assert first.ok and first.row_verified and "timeout: 8" in rp.body(first.task_md)
    assert "already-dispatched" in rp.admission(project, "demo", "manual-one", "tasks/one.md")
    mw_common.update_status(project, first.task_key, "done")
    put(first.task_md.with_name("run.json"), json.dumps({"status": "done"}))
    assert send("two").ok


@pytest.mark.parametrize("action", ["split", "narrow", "direct-exec"])
def test_pm_can_apply_without_decision_and_publish_provenance(fixture, action):
    project, key, _, _ = fixture
    units = [unit("one", "AC-001"), unit("two", "AC-002", ["one"])]
    if action == "narrow":
        units = [unit("one", "AC-001 AC-002")]
        units[0]["covers"] = ["AC-001", "AC-002"]
    if action == "direct-exec":
        units = []
    args, proposal = prepare(project, {"action": action, "reason": "Finish the observed remaining work", "units": units})
    request = {**args, "version": proposal["version"]}

    applied = tool(project, "apply", **request)
    assert applied["state"] == "applied" and applied["source"] == "pm" and applied["decision_id"] is None
    assert tool(project, "apply", **request, decision_id="")["source"] == "pm"
    record = rp.records(key)[0]
    assert record["source"]["task"] == "old" and record["decision_source"] == "pm"
    assert record["applied_claim"] == "host:1"
    assert all((key / f"tasks/{u['id']}.md").is_file() for u in units)
    assert not decision_wire.production_lifecycle_sink(project).exists()
    with pytest.raises(ValueError, match="decision_id differs"):
        tool(project, "apply", **request, decision_id="unrelated")


def deadline_plan(fixture, claim="host:1", matter="stage", deadline=None, *, legacy=False, with_budget=True,
                  with_decision=True):
    project, key, folder, _ = fixture
    put(key.parent / "_index.parallel", f"| demo | active | EXECUTE | {claim} | | | now |\n")
    run = json.loads(rp.body(folder / "run.json"))
    if not legacy:
        run["stop_kind"] = "worker-deadline"
        put(folder / "run.json", json.dumps(run))
        (folder / "trace.log").unlink()
    put(folder / "report.md", "AC-001 PASS")
    progress = {
        "run_id": run["run_id"],
        "milestone": {"at": "2026-11-17T00:00:50Z", "current": "finishing", "remaining": "AC-002",
                      "completed": [{"acceptance": "AC-001", "evidence": ".agenticdoc/demo/workers/old/report.md"}],
                      "blocker": "", "next": "Verify remaining acceptance"},
        "activity": {"source": "tool_update", "at": "2026-11-17T00:00:59Z", "tools": []},
    }
    put(folder / "run-progress.json", json.dumps(progress))
    inspected = tool(project, "inspect", task="old", claim=claim)
    assert inspected["facts"].get("stop_kind") == (None if legacy else "worker-deadline")
    assert inspected["facts"]["run_id"] == run["run_id"]
    assert inspected["progress"] == progress
    assert "output.md" not in inspected["evidence_refs"]
    assert "report.md" in inspected["evidence_refs"]
    recovery = unit("recover", "AC-001 AC-002")
    recovery["covers"] = ["AC-001", "AC-002"]
    deadline = deadline or (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(
        timespec="milliseconds").replace("+00:00", "Z")
    recovery["markdown"] = f"parent_worker_run: {run['run_id']}\n" + recovery["markdown"]
    if with_budget:
        recovery["markdown"] += (
                            "\n## 事项预算事实\n"
                            "- `budget_ref`: `tasks/recover.md#事项预算事实` + SHA\n"
                            "- `matter_ref`: `demo/recover`\n"
                            f"- `parent_matter_ref`: `{matter}`\n"
                            f"- `deadline`: `{deadline}`\n"
                            "- `max_steps`: 2\n"
                            "- `no_progress_limit`: 2\n"
                            "- `remaining_cost`: 2（1 cost unit ≡ 1 tool call）\n"
                            "- `steps_consumed`: 0\n"
                            "- `cost_consumed`: 0\n"
                            "- `no_progress_count`: 0\n"
                            "- `source_refs`: 卡 SHA、`run.json`、`_index.parallel`\n")
    args = {k: inspected[k] for k in ("issue", "snapshot")}
    prepared = tool(project, "preview", **args, claim=claim,
                    plan={"action": "narrow", "reason": "Finish remaining verification from report.md",
                          "units": [recovery]})
    decision_ref = answer(project, prepared, choice="narrow") if with_decision else None
    tool(project, "apply", **args, version=prepared["version"], decision_id=decision_ref, claim=claim)
    if legacy:
        put(folder / "run.json", json.dumps({**run, "stop_kind": "worker-deadline"}))
    pin = dispatch.card_digest(key / "tasks/recover.md")
    return run["run_id"], pin


def test_pm_deadline_successor_dispatch_uses_publication_claim(fixture):
    project, key, _, _ = fixture
    parent, pin = deadline_plan(fixture, with_budget=False, with_decision=False)
    put(key.parent / "_index.parallel", "| demo | active | EXECUTE | host:foreign | | | now |\n")
    with pytest.raises(ValueError, match="PM publication belongs to another claim"):
        rp.deadline_successor(project, "demo", "recover", "tasks/recover.md", pin, parent)
    put(key.parent / "_index.parallel", "| demo | active | EXECUTE | host:1 | | | now |\n")
    expected = rp.deadline_successor(project, "demo", "recover", "tasks/recover.md", pin, parent)
    assert expected["claim"] == "host:1" and expected["decision"] is None
    result = dispatch.dispatch(project, "demo", "recover", "phase-writer", "check", loop="execute", attempt=1)
    assert result.ok and result.row_verified


def replan_unstarted(project, source, successor, parent, *, with_budget=True):
    inspected = tool(project, "inspect", task=source)
    assert inspected["facts"]["status"] == "unstarted"
    args = {k: inspected[k] for k in ("issue", "snapshot")}
    recovery = unit(successor, "AC-001 AC-002")
    recovery["covers"] = ["AC-001", "AC-002"]
    if parent:
        recovery["markdown"] = f"parent_worker_run: {parent}\n" + recovery["markdown"]
    if with_budget:
        recovery["markdown"] += "\n## 事项预算事实\n- `parent_matter_ref`: `stage`\n"
    prepared = tool(project, "preview", **args, plan={
        "action": "narrow", "reason": "Narrow the remaining work before dispatch", "units": [recovery],
    })
    ref = answer(project, prepared, choice="narrow", task=None)
    tool(project, "apply", **args, version=prepared["version"], decision_id=ref)


def deadline_grant(fixture, child, parent, pin, stem="recover"):
    project, key, _, _ = fixture
    card_ref = f"tasks/{stem}.md"
    approval = rp.deadline_successor(project, "demo", child, card_ref, pin, parent)
    deadline = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    stage_path = key / "tasks/stage.md"
    put(stage_path, "# Stage")
    stage_pin = dispatch.card_digest(stage_path)
    channel_id = hashlib.sha256(os.path.normcase(str(project)).encode()).hexdigest()
    channel = project / ".mw-pm-channel" / channel_id
    binding = {"id": "event", "key": "demo", "claim": "host:1", "binding": "window"}
    grant_hash = "verified-stage"
    request = channel / "demo" / "window" / "event.request.json"
    receipt = request.with_name("event.receipt.json")
    put(request, json.dumps({**binding, "stage": {"deadline": deadline, "max_steps": 2, "remaining_cost": 2,
                                                  "project_ref": channel_id, "key": "demo", "card_path": "tasks/stage.md",
                                                  "card_sha256": stage_pin, "write_face": [f"src/{stem}.py"]},
                             "duty": {"shift": "test", "until": 9_999_999_999_999, "stopHash": "missing"}}))
    put(receipt, json.dumps({**binding, "state": "started", "session": "session-a", "stage_digest": grant_hash}))
    session = project / "session.jsonl"
    data = {"unit": "stage", "kind": "event", "key": "demo", "claim_id": "host:1", "source_pin": stage_pin,
            "event": {"kind": "reserve-child",
                      "request": {"reservation_id": f'deadline:["demo","{pin}"]',
                                  "steps": 2, "cost": 2, "deadline": deadline}}}
    put(session, "\n".join(map(json.dumps, [{"type": "session", "id": "session-a"},
                                           {"type": "custom", "customType": "mw-runtime-budget-v1", "data": data}])) + "\n")
    file = key.parent / "_runtime" / "fixed-child-budgets" / "demo" / f"deadline-{pin}.json"
    grant = {"approval": approval, "task": child, "card": card_ref, "pin": pin, "steps": 2, "cost": 2, "deadline": deadline,
             "authority": {"channel": str(channel), "request": request.relative_to(channel).as_posix(),
                           "request_sha256": hashlib.sha256(request.read_bytes()).hexdigest(),
                           "receipt": receipt.relative_to(channel).as_posix(), "session": str(session),
                           "session_id": "session-a", "event_id": "event", "grant_digest": grant_hash,
                           "unit": "stage", "stage_card": "tasks/stage.md", "stage_pin": stage_pin}}
    put(file, json.dumps(grant))
    return file, receipt, session


@pytest.mark.parametrize("cancel_before_recovery", [False, True])
@pytest.mark.parametrize("depth", [0, 1, 3])
def test_deadline_successor_enqueues_once_and_recovers_the_same_reservation(
        fixture, monkeypatch, cancel_before_recovery, depth):
    project, key, folder, _ = fixture
    monkeypatch.setattr(rp.Path, "home", lambda: project)
    parent, pin = deadline_plan(fixture, claim="host:previous" if depth else "host:1")
    stem = "recover"
    if depth:
        put(key.parent / "_index.parallel", "| demo | active | EXECUTE | host:1 | | | now |\n")
    for i in range(depth):
        successor = f"narrowed-{i}"
        replan_unstarted(project, stem, successor, parent)
        stem = successor
    pin = dispatch.card_digest(key / f"tasks/{stem}.md")
    before = (folder / "run.json").read_bytes()
    records_before = {path: path.read_bytes() for path in (key / "evidence" / "replan").glob("*.json")}
    def send(_=None):
        return dispatch.dispatch(project, "demo", stem, "phase-writer", "check", loop="execute", attempt=1)
    assert "allocation is missing" in send().reason
    child = dispatch.task_key_for("demo", stem)
    file, _, session = deadline_grant(fixture, child, parent, pin, stem)
    if depth:
        approval = json.loads(rp.body(file))["approval"]
        assert [edge["card"] for edge in approval["lineage"]] == [
            "tasks/recover.md", *(f"tasks/narrowed-{i}.md" for i in range(depth))
        ]
    original_budget = session.read_bytes()
    # Fail after the envelope is durable and before the worker row is published.
    with patch.object(mw_common, "upsert_worker_row", side_effect=OSError("interrupted")):
        interrupted = send()
    assert interrupted.reason.startswith("queue-write-failed")
    envelope = rp.body(interrupted.task_md)
    assert mw_common.read_task_header_scalar(envelope, "deadline_successor") == "yes"
    assert mw_common.read_task_header_scalar(envelope, "fixed_child_steps") == "2"
    assert dispatch.dispatch_parent_refusal(project, "demo", child, envelope, launching=True) is None
    timeline = timeline_mod.Timeline(timeline_mod.timeline_path(project))
    state = conductor.ConductorState(timeline, conductor.goal_mtime_ns(project))
    if cancel_before_recovery:
        put(folder / "run.json", json.dumps({**json.loads(before), "aborted": True}))
        conductor.reconcile_orphans(project, state)
        assert "parent-cancel" in dispatch.dispatch_parent_refusal(project, "demo", child, envelope, launching=True)
        assert [r["task_key"] for r in mw_common.parse_workers_file(mw_common.workers_path(project))] == ["old"]
        assert session.read_bytes() == original_budget
        return
    conductor.reconcile_orphans(project, state)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert not any(result.ok for result in pool.map(send, range(2)))
    conductor.reconcile_orphans(project, state)
    assert [r["task_key"] for r in mw_common.parse_workers_file(mw_common.workers_path(project))].count(child) == 1
    assert file.is_file() and session.read_bytes() == original_budget
    assert (folder / "run.json").read_bytes() == before
    assert all(path.read_bytes() == content for path, content in records_before.items())


@pytest.mark.parametrize("change,reason", [
    ("missing-pin", "parent_worker_run must name"),
    ("missing-edge", "requires an applied replan"),
    ("edited-intermediate", "card or source evidence changed"),
    ("broken-receipt", "decision receipt is missing"),
    ("dispatched-intermediate", "no longer unstarted"),
    ("superseded", "superseded"),
    ("expired-budget", "expired or invalid"),
])
def test_deadline_successor_refuses_invalid_multihop_recovery(fixture, monkeypatch, change, reason):
    project, key, _, row = fixture
    monkeypatch.setattr(rp.Path, "home", lambda: project)
    parent, _ = deadline_plan(fixture)
    if change == "missing-pin":
        with pytest.raises(ValueError, match=reason):
            replan_unstarted(project, "recover", "leaf", None)
        assert not (key / "tasks/leaf.md").exists()
        return
    replan_unstarted(project, "recover", "leaf", parent)
    child = dispatch.task_key_for("demo", "leaf")
    pin = dispatch.card_digest(key / "tasks/leaf.md")
    file, _, _ = deadline_grant(fixture, child, parent, pin, "leaf")
    if change == "missing-edge":
        original = next(record for record in rp.records(key) if record["source"]["run_id"] == parent)
        (key / "evidence" / "replan" / f"{original['id']}.json").unlink()
    elif change == "edited-intermediate":
        intermediate = key / "tasks/recover.md"
        put(intermediate, rp.body(intermediate) + "changed")
    elif change == "broken-receipt":
        sink = decision_wire.production_lifecycle_sink(project)
        retained = [line for line in rp.body(sink).splitlines() if not (
            json.loads(line).get("lifecycle") == "settled" and json.loads(line).get("task_key") == "old")]
        put(sink, "\n".join(retained) + "\n")
    elif change == "dispatched-intermediate":
        envelope = key / "workers" / "another-task" / "task.md"
        put(envelope, "card_path: tasks/recover.md\n")
        mw_common.upsert_worker_row(mw_common.workers_path(project), {
            **row, "task_key": "another-task", "task_path": str(envelope), "status": "done",
        })
    elif change == "superseded":
        replan_unstarted(project, "leaf", "replacement", parent)
    elif change == "expired-budget":
        grant = json.loads(rp.body(file))
        grant["deadline"] = "2026-01-01T00:00:00.000Z"
        put(file, json.dumps(grant))
    card_data = dispatch.dispatch_card(project, "demo", "leaf")
    envelope = dispatch.render_task_md("phase-writer", "check", loop="execute", attempt=1, card=card_data)
    assert reason in dispatch.dispatch_parent_refusal(project, "demo", child, envelope, allocation={})
    assert not (key / "workers" / child).exists()


@pytest.mark.parametrize("legacy", [False, True])
def test_ordinary_deadline_successor_publishes_and_dispatches_with_worker_timeout(fixture, legacy):
    project, key, folder, _ = fixture
    parent, _ = deadline_plan(fixture, legacy=legacy, with_budget=False)
    replan_unstarted(project, "recover", "leaf", parent, with_budget=False)
    old_run = (folder / "run.json").read_bytes()

    def send():
        return dispatch.dispatch(project, "demo", "leaf", "phase-writer", "check", loop="execute", attempt=1)

    if legacy:
        assert "inspect and authorize" in send().reason
        child = dispatch.task_key_for("demo", "leaf")
        assert not (key / "workers" / child).exists()
        args = {"card": "tasks/leaf.md", "parent": parent}
        reviewed = tool(project, "inspect_deadline_recovery", **args)
        assert tool(project, "authorize_deadline_recovery", **args, snapshot=reviewed["snapshot"],
                    recovery_reason="Verified the original timeout and both applied cards")["state"] == "authorized"

    result = send()
    assert result.ok and result.row_verified, result.reason
    envelope = rp.body(result.task_md)
    assert mw_common.read_task_header_scalar(envelope, "timeout") == "8"
    assert mw_common.read_task_header_scalar(envelope, "deadline_successor") is None
    assert mw_common.read_task_header_scalar(envelope, "fixed_child_steps") is None
    assert dispatch.dispatch_parent_refusal(project, "demo", result.task_key, envelope, launching=True) is None
    assert not send().ok
    assert (folder / "run.json").read_bytes() == old_run
    put(folder / "run.json", json.dumps({**json.loads(old_run), "aborted": True}))
    assert "parent-cancel" in dispatch.dispatch_parent_refusal(project, "demo", result.task_key, envelope, launching=True)


def test_historical_deadline_recovery_requires_current_review_and_fresh_budget(fixture, monkeypatch):
    project, key, folder, _ = fixture
    monkeypatch.setattr(rp.Path, "home", lambda: project)
    parent, _ = deadline_plan(fixture, legacy=True)
    put(key / "plan.md", "# Approved scope revision\n")
    replan_unstarted(project, "recover", "leaf", parent)
    args = {"card": "tasks/leaf.md", "parent": parent}
    child = dispatch.task_key_for("demo", "leaf")
    pin = dispatch.card_digest(key / args["card"])
    historical_records = {path: path.read_bytes() for path in (key / "evidence" / "replan").glob("*.json")}
    before = (folder / "run.json").read_bytes()

    def dispatch_leaf():
        return dispatch.dispatch(project, "demo", "leaf", "phase-writer", "check", loop="execute", attempt=1)

    assert "inspect and authorize" in dispatch_leaf().reason
    inspected = tool(project, "inspect_deadline_recovery", **args)
    assert inspected["state"] == "review-required"
    review = inspected["approval"]["historical_review"]
    assert review["legacy_timeout"] and [s["card"] for s in review["snapshots"]] == ["tasks/recover.md"]
    authorization = {**args, "snapshot": inspected["snapshot"], "recovery_reason": "Confirmed exact wall timeout"}
    with pytest.raises(ValueError, match="does not own"):
        tool(project, "authorize_deadline_recovery", **authorization, claim="other")
    with pytest.raises(ValueError, match="inspect again"):
        tool(project, "authorize_deadline_recovery", **{**authorization, "snapshot": "old"})

    approved = tool(project, "authorize_deadline_recovery", **authorization)
    assert approved["state"] == "authorized"
    assert tool(project, "authorize_deadline_recovery", **authorization) == approved
    assert (project / approved["path"]).is_file()
    assert "allocation is missing" in dispatch_leaf().reason
    deadline_grant(fixture, child, parent, pin, "leaf")

    put(key / "plan.md", "# Another scope revision\n")
    assert "inspect and authorize" in dispatch_leaf().reason
    put(key / "plan.md", "# Approved scope revision\n")
    put(folder / "run.json", json.dumps({**json.loads(before), "aborted": True}))
    assert "parent-cancel" in dispatch_leaf().reason
    put(folder / "run.json", before.decode())
    assert dispatch_leaf().ok
    assert not dispatch_leaf().ok
    assert (folder / "run.json").read_bytes() == before
    assert all(path.read_bytes() == content for path, content in historical_records.items())


@pytest.mark.parametrize("change,reason", [
    ("cancel", "parent-cancel"), ("revoked", "PM stage revoked"), ("duty-stop", "user-stop"),
    ("wrong-task", "allocation binding mismatch"), ("missed-reservation", "reservation is missing"),
    ("edited-card", "pinned dispatch card"), ("expired", "expired"), ("budget", "revoked or exhausted"),
    ("claim", "another claim"), ("wrong-scope", "another project"), ("source-change", "requires an applied replan"),
    ("user-cancelled", "user-stop"), ("envelope-scope", "differs from its frozen card"),
    ("missing-receipt", "decision receipt is missing"),
])
def test_deadline_successor_refusal_preserves_the_queue(fixture, change, reason, monkeypatch):
    project, key, folder, _ = fixture
    monkeypatch.setattr(rp.Path, "home", lambda: project)
    parent, pin = deadline_plan(fixture)
    child = dispatch.task_key_for("demo", "recover")
    file, receipt, session = deadline_grant(fixture, child, parent, pin)
    card_data = dispatch.dispatch_card(project, "demo", "recover")
    envelope = dispatch.render_task_md("phase-writer", "check", loop="execute", attempt=1, card=card_data)
    grant = json.loads(rp.body(file))
    if change == "cancel":
        put(folder / "run.json", json.dumps({**json.loads(rp.body(folder / "run.json")), "aborted": True}))
    elif change == "revoked":
        put(receipt, json.dumps({**json.loads(rp.body(receipt)), "state": "cancelled"}))
    elif change == "duty-stop":
        put(key / "duty" / "test" / "STOP", "stopped")
    elif change == "wrong-task":
        grant["task"] = "some-other-task"
    elif change == "missed-reservation":
        put(session, rp.body(session).splitlines()[0] + "\n")
    elif change == "edited-card":
        card_path = key / "tasks/recover.md"
        put(card_path, rp.body(card_path) + "changed")
    elif change == "expired":
        grant["deadline"] = "2026-01-01T00:00:00.000Z"
    elif change == "budget":
        grant["cost"] = 3
    elif change == "claim":
        put(key.parent / "_index.parallel", "| demo | active | EXECUTE | host:2 | | | now |\n")
    elif change == "wrong-scope":
        grant["authority"]["channel"] = str(project / ".mw-pm-channel" / ("a" * 64))
    elif change == "source-change":
        put(folder / "run-progress.json", json.dumps({"run_id": parent, "milestone": {"remaining": "changed"}}))
    elif change == "user-cancelled":
        put(file.with_suffix(".json.cancelled"), "stopped")
    elif change == "envelope-scope":
        envelope = envelope.replace("write_face: src/recover.py", "write_face: src/another.py")
    elif change == "missing-receipt":
        sink = decision_wire.production_lifecycle_sink(project)
        retained = [line for line in rp.body(sink).splitlines()
                    if json.loads(line).get("lifecycle") != "settled"]
        put(sink, "\n".join(retained) + "\n")
    put(file, json.dumps(grant))
    assert reason in dispatch.dispatch_parent_refusal(project, "demo", child, envelope, allocation={})
    assert [r["task_key"] for r in mw_common.parse_workers_file(mw_common.workers_path(project))] == ["old"]


def test_conflict_missing_ac_cycle_stale_claim_and_snapshot(fixture):
    project, key, _, _ = fixture
    args, prepared = prepare(project)
    plan = {"action": "split", "reason": "example", "units": [unit("a", "AC-001"), unit("b", "AC-002")]}
    assert tool(project, "preview", **args, plan=plan)["initial_batch"] == ["a", "b"]
    for problem in ("shared resource", "shared file", "cycle", "lost ac"):
        bad = copy.deepcopy(plan)
        a, b = bad["units"]
        if problem == "shared resource":
            a["resources"] = b["resources"] = ["shared-editor"]
        elif problem == "shared file":
            b["markdown"] = b["markdown"].replace("src/b.py", "src/a.py")
        elif problem == "cycle":
            a["depends_on"], b["depends_on"] = ["b"], ["a"]
        else:
            b["covers"] = ["AC-001"]
        with pytest.raises(ValueError):
            tool(project, "preview", **args, plan=bad)
    with pytest.raises(ValueError, match="own"):
        tool(project, "apply", **args, claim="foreign", version=prepared["version"])
    put(key / "tasks/base.md", card("updated"))
    with pytest.raises(ValueError, match="source changed"):
        tool(project, "apply", **args, version=prepared["version"])


def test_interrupted_publish_is_inadmissible_and_resumable(fixture):
    project, key, _, _ = fixture
    args, prepared = prepare(project)
    ref = answer(project, prepared)
    publish = rp.publish_new
    def interrupt(path, markdown):
        if path.name == "two.md":
            raise OSError("simulated interruption")
        publish(path, markdown)
    with patch.object(rp, "publish_new", interrupt), pytest.raises(OSError, match="interruption"):
        tool(project, "apply", **args, version=prepared["version"], decision_id=ref)
    assert (key / "tasks/one.md").is_file()
    assert rp.admission(project, "demo", "manual-one", "tasks/one.md") == "replan-plan-not-published"
    with pytest.raises(ValueError, match="decision_id differs from the publishing plan"):
        tool(project, "apply", **args, version=prepared["version"], decision_id="dp-pm-steer:other")
    resumed = tool(project, "apply", **args, version=prepared["version"])
    assert resumed["state"] == "applied"
    assert resumed["decision_id"] == ref and resumed["source"] == "dp-pm-steer"
    assert tool(project, "apply", **args, version=prepared["version"])["decision_id"] == ref
    events = decision_wire.read_events(decision_wire.production_lifecycle_sink(project)).events
    assert [e["lifecycle"] for e in events if e.get("decision_id") == ref and e.get("kind") == "lifecycle"] == [
        "executed", "settled",
    ]


@pytest.mark.parametrize(("status", "line", "expected"), [
    ("failed", "[TIMEOUT] 2026-11-17T00:00:59Z idle: no activity", "idle-timeout"),
    ("failed", "[TIMEOUT] 2026-11-16T00:00:59Z wall: from an older run", "failed"),
    ("failed", "[TOOL] 2026-11-17T00:00:59Z [TIMEOUT] wall: fixture", "failed"),
    ("done", "[TIMEOUT] 2026-11-17T00:00:59Z wall: stale", "done"),
])
def test_only_current_watchdog_failure_triggers(fixture, status, line, expected):
    project, key, folder, row = fixture
    put(folder / "trace.log", line)
    rp.collect_terminal(project, row, status)
    assert rp.run_facts(key, "old", status)["category"] == expected
    assert bool(rp.records(key)) == (expected == "idle-timeout")


def test_model_fallback_and_new_attempt_after_inspection(fixture):
    project, key, folder, row = fixture
    run = json.loads(rp.body(folder / "run.json"))
    put(folder / "run.json", json.dumps({**run, "model_exhausted": True, "exit": 3}))
    rp.collect_terminal(project, row, "failed")
    assert not rp.records(key)
    assert rp.admission(project, "demo", "next", "tasks/base.md").startswith("replan-required:")
    assert tool(project, "inspect", task="old")["facts"]["category"] == "model-unavailable"
    assert rp.admission(project, "demo", "next", "tasks/base.md") is None
    assert rp.admission(project, "demo", "old", "tasks/base.md").startswith("replan-required:")


def test_schedule_independent_work_preserves_timeout(fixture):
    project, key, _, _ = fixture
    put(key / "tasks/other.md", card("other"))
    args, scheduled = prepare(project, {"reason": "editor blocked", "action": "schedule",
                                         "ready_existing": ["other"], "units": []})
    assert scheduled["initial_batch"] == ["other"]
    assert tool(project, "apply", **args, version=scheduled["version"])["state"] == "applied"
    assert tool(project, "inspect")["issues"][0]["needs_attention"]
    assert rp.admission(project, "demo", "again", "tasks/base.md").startswith("replan-required:")
    assert rp.admission(project, "demo", "independent", "tasks/other.md") is None


@pytest.mark.parametrize("action", ["direct-exec", "escalate"])
def test_takeover_and_escalation_need_actual_action(fixture, action):
    project, _, _, _ = fixture
    args, proposal = prepare(project, {"reason": "PM intervention", "action": action, "units": []})
    if action == "escalate":
        with pytest.raises(ValueError, match="escalate requires a matching dp-pm-steer decision_id"):
            tool(project, "apply", **args, version=proposal["version"])
    ref = answer(project, proposal, choice=action)
    apply_args = {**args, "version": proposal["version"], "decision_id": ref, "action_evidence": "actual-action"}
    with pytest.raises(ValueError, match="executed decision_receipt"):
        tool(project, "apply", **apply_args)
    cfg, _ = decision.DecisionConfig.from_project(project)
    store = decision_lifecycle.LifecycleStore.production(project, redact=decision.known_secret_redactor(cfg))
    meta = decision_lifecycle.DecisionMeta("demo", ref.split(":")[1], initiator_role="pm", task_key="old")
    assert decision_lifecycle.record_executed(store, meta, action=action, dp="dp-pm-steer", decision_id=ref,
                                              event_id="actual-action").recorded
    assert tool(project, "apply", **apply_args)["state"] == "applied"
    events = decision_wire.read_events(decision_wire.production_lifecycle_sink(project)).events
    assert [e.get("outcome") for e in events if e.get("lifecycle") == "settled"] == [
        "pending" if action == "escalate" else "ok"]


@pytest.mark.parametrize(("one", "repair"), [("one", "repair-one"), ("One", "Repair")])
def test_replanning_a_predecessor_preserves_its_dependents(fixture, one, repair):
    project, _, _, _ = fixture
    args, prepared = prepare(project, {"action": "split", "reason": "independent checks",
        "units": [unit(one, "AC-001"), unit("two", "AC-002", [one])]})
    tool(project, "apply", **args, version=prepared["version"], decision_id=answer(project, prepared))
    first = dispatch.dispatch(project, "demo", one, "phase-writer", "check", loop="execute", attempt=1)
    assert first.ok
    mw_common.update_status(project, first.task_key, "failed")
    put(first.task_md.with_name("run.json"), json.dumps({"status": "failed"}))
    inspected = tool(project, "inspect", task=one)
    args = {key: inspected[key] for key in ("issue", "snapshot")}
    prepared = tool(project, "preview", **args, plan={"action": "narrow", "reason": "isolate first failing check",
                                                       "units": [unit(repair, "AC-001")]})
    ref = answer(project, prepared, choice="narrow", task=first.task_key)
    tool(project, "apply", **args, version=prepared["version"], decision_id=ref)
    repaired = dispatch.dispatch(project, "demo", repair, "phase-writer", "check", loop="execute", attempt=1)
    assert repaired.ok
    assert "dependency-pending" in rp.admission(project, "demo", "next", "tasks/two.md")
    mw_common.update_status(project, repaired.task_key, "done")
    put(repaired.task_md.with_name("run.json"), json.dumps({"status": "done"}))
    assert rp.admission(project, "demo", "next", "tasks/two.md") is None


def test_reviewed_model_failure_on_successor_can_retry(fixture):
    project, _, _, _ = fixture
    args, prepared = prepare(project)
    tool(project, "apply", **args, version=prepared["version"], decision_id=answer(project, prepared))
    first = dispatch.dispatch(project, "demo", "one", "phase-writer", "check", loop="execute", attempt=1)
    assert first.ok
    mw_common.update_status(project, first.task_key, "failed")
    put(first.task_md.with_name("run.json"), json.dumps({"status": "failed", "task_key": first.task_key,
        "run_id": "model-run", "started_at": "2026-11-17T00:00:00Z", "ended_at": "2026-11-17T00:01:00Z",
        "model_exhausted": True, "exit": 3}))
    assert rp.admission(project, "demo", "new", "tasks/one.md").startswith("replan-required:")
    assert tool(project, "inspect", task=first.task_key)["facts"]["category"] == "model-unavailable"
    assert rp.admission(project, "demo", "new", "tasks/one.md") is None
    assert rp.admission(project, "demo", first.task_key, "tasks/one.md").startswith("replan-required:")
    mw_common.update_status(project, first.task_key, "running")
    assert "already-dispatched" in rp.admission(project, "demo", "new", "tasks/one.md")


@pytest.mark.parametrize("change", [
    "none", "PM evidence", "previewed", "escalate", "no receipt", "wrong receipt", "wrong basis",
    "missing settlement", "empty evidence", "remaining card", "missing coverage",
    "evidence drift", "source drift", "parent card drift",
])
def test_evidence_only_takeover_resolves_transitive_dispatch_dependency(fixture, change):
    project, key, _, _ = fixture
    args, split = prepare(project)
    tool(project, "apply", **args, version=split["version"], decision_id=answer(project, split))

    def send(stem):
        return dispatch.dispatch(project, "demo", stem, "phase-writer", "check", loop="execute", attempt=1)

    def stop(stem, status):
        result = send(stem)
        assert result.ok
        mw_common.update_status(project, result.task_key, status)
        put(result.task_md.with_name("run.json"), json.dumps({"status": status, "task_key": result.task_key}))
        return tool(project, "inspect", task=result.task_key), result.task_md.with_name("run.json")

    first, first_run = stop("one", "needs-clarification")
    args = {field: first[field] for field in ("issue", "snapshot")}
    review_unit = unit("review", "AC-001")
    if change == "missing coverage":
        review_unit["covers"].append("AC-002")
    narrow = tool(project, "preview", **args, plan={"action": "narrow", "reason": "require independent review",
        "units": [review_unit]})
    tool(project, "apply", **args, version=narrow["version"],
         decision_id=answer(project, narrow, choice="narrow", task=first["facts"]["task"]))

    review, review_run = stop("review", "failed")
    blocked = send("two")
    assert not blocked.ok and blocked.reason == "replan-dependency-pending:one"
    args = {field: review[field] for field in ("issue", "snapshot")}
    evidence = key / "evidence/accepted.md"
    put(evidence, "AC-001 PASS · independent review accepted\n")
    action = "escalate" if change == "escalate" else "direct-exec"
    retained = {"AC-001": "evidence/accepted.md"}
    if change == "empty evidence":
        retained = {}
    elif change == "remaining card":
        put(key / "tasks/remaining.md", card("remaining"))
        retained = {"AC-001": "tasks/remaining.md"}
    proposal = tool(project, "preview", **args, plan={"action": action, "reason": "record review outcome",
        "units": [], "retained": retained})
    task = review["facts"]["task"]
    if change == "PM evidence":
        tool(project, "apply", **args, version=proposal["version"])
    elif change != "previewed":
        ref = answer(project, proposal, choice=action, task=task)
        cfg, error = decision.DecisionConfig.from_project(project)
        assert not error
        store = decision_lifecycle.LifecycleStore.production(project, redact=decision.known_secret_redactor(cfg))
        meta = decision_lifecycle.DecisionMeta("demo", ref.split(":")[1], initiator_role="pm", task_key=task)
        assert decision_lifecycle.record_executed(store, meta, action=action, dp="dp-pm-steer", decision_id=ref,
                                                  event_id="review-accepted").recorded
        tool(project, "apply", **args, version=proposal["version"], decision_id=ref,
             action_evidence="review-accepted")

    record_path = key / "evidence/replan" / (review["issue"] + ".json")
    record = json.loads(rp.body(record_path))
    if change in {"no receipt", "wrong receipt"}:
        if change == "no receipt":
            record.pop("action_evidence")
        else:
            record["action_evidence"] = "unrelated-action"
        rp.save(record_path, record)
    elif change == "wrong basis":
        sink = decision_wire.production_lifecycle_sink(project)
        put(sink, rp.body(sink).replace(proposal["basis_id"], "replan-wrong-basis"))
    elif change == "missing settlement":
        sink = decision_wire.production_lifecycle_sink(project)
        put(sink, "".join(line + "\n" for line in rp.body(sink).splitlines()
                          if not (json.loads(line).get("decision_id") == ref
                                  and json.loads(line).get("lifecycle") == "settled")))
    elif change == "evidence drift":
        put(evidence, "AC-001 PASS · different evidence\n")
    elif change == "source drift":
        put(review_run.with_name("report.md"), "Different report\n")
    elif change == "parent card drift":
        path = key / "tasks/review.md"
        put(path, rp.body(path) + "\nNew text\n")

    terminal_before = [p.read_bytes() for p in (first_run, review_run)]
    result = send("two")
    assert [p.read_bytes() for p in (first_run, review_run)] == terminal_before
    statuses = {r["task_key"]: r["status"] for r in rp.worker_rows(project, "demo")}
    assert statuses[first_run.parent.name] == "needs-clarification"
    assert statuses[review_run.parent.name] == "failed"
    if change in {"none", "PM evidence", "no receipt", "wrong receipt", "wrong basis", "missing settlement"}:
        assert result.ok and result.row_verified
    else:
        assert not result.ok and result.reason == "replan-dependency-pending:one"


def test_takeover_of_unstarted_card_waits_for_its_predecessor(fixture):
    project, key, _, _ = fixture
    args, split = prepare(project, {"action": "split", "reason": "three ordered checks", "units": [
        unit("one", "AC-001"), unit("middle", "AC-002", ["one"]), unit("last", "AC-002", ["middle"])]})
    tool(project, "apply", **args, version=split["version"], decision_id=answer(project, split))
    current = tool(project, "inspect", task="middle")
    args = {field: current[field] for field in ("issue", "snapshot")}
    put(key / "evidence/accepted.md", "AC-002 PASS · PM verification\n")
    proposal = tool(project, "preview", **args, plan={"action": "direct-exec", "reason": "verified locally",
        "units": [], "retained": {"AC-002": "evidence/accepted.md"}})
    ref = answer(project, proposal, choice="direct-exec", task=None)
    cfg, error = decision.DecisionConfig.from_project(project)
    assert not error
    store = decision_lifecycle.LifecycleStore.production(project, redact=decision.known_secret_redactor(cfg))
    meta = decision_lifecycle.DecisionMeta("demo", ref.split(":")[1], initiator_role="pm")
    assert decision_lifecycle.record_executed(store, meta, action="direct-exec", dp="dp-pm-steer",
                                              decision_id=ref, event_id="middle-accepted").recorded
    tool(project, "apply", **args, version=proposal["version"], decision_id=ref, action_evidence="middle-accepted")
    assert rp.admission(project, "demo", "new", "tasks/last.md") == "replan-dependency-pending:middle"
    first = dispatch.dispatch(project, "demo", "one", "phase-writer", "check", loop="execute", attempt=1)
    assert first.ok
    mw_common.update_status(project, first.task_key, "done")
    put(first.task_md.with_name("run.json"), json.dumps({"status": "done"}))
    assert rp.admission(project, "demo", "new", "tasks/last.md") is None


def test_windows_crlf_plan_publishes_dispatchable_cards(fixture):
    project, _, _, _ = fixture
    units = [unit("one", "AC-001"), unit("two", "AC-002")]
    for item in units:
        item["markdown"] = item["markdown"].replace("\n", "\r\n")
    args, prepared = prepare(project, {"action": "split", "reason": "Windows input", "units": units})
    tool(project, "apply", **args, version=prepared["version"], decision_id=answer(project, prepared))
    assert rp.admission(project, "demo", "new", "tasks/one.md") is None


@pytest.mark.skipif(rp.os.name != "nt", reason="Windows filesystem identity")
def test_windows_case_variation_cannot_bypass_source_or_successor(fixture):
    project, _, _, _ = fixture
    args, prepared = prepare(project)
    assert rp.admission(project, "demo", "new", "tasks/BASE.md").startswith("replan-required:")
    tool(project, "apply", **args, version=prepared["version"], decision_id=answer(project, prepared))
    assert "dependency-pending" in rp.admission(project, "demo", "new", "tasks/TWO.md")
    first = dispatch.dispatch(project, "demo", "one", "phase-writer", "check", loop="execute", attempt=1)
    assert first.ok
    assert "already-dispatched" in rp.admission(project, "demo", "new", "tasks/ONE.md")


def test_inventory_is_bounded_and_all_sections_remain_pageable(fixture):
    project, key, _, row = fixture
    for i in range(75):
        stem = f"history-{i:03}"
        put(key / f"tasks/{stem}.md", card(stem))
        source = {"task": stem, "category": "wall-timeout"}
        rp.save(key / f"evidence/replan/{stem}.json", {
            "id": stem, "state": "applied" if i % 2 else "open", "source": source,
            "version": stem, "plan": {"action": "split", "units": [unit(stem, "AC-001")]}})
        mw_common.upsert_worker_row(mw_common.workers_path(project), {
            **row, "task_key": stem, "task_path": str(key / "workers" / stem / "task.md"), "status": "done"})
    first = tool(project, "inspect")
    assert set(first) == {"issues", "counts", "page", "plan_path"}
    assert len(first["issues"]) == 20
    assert all(item["needs_attention"] for item in first["issues"])
    assert first["counts"] == {"issues": 76, "cards": 76, "workers": 76, "applied_plans": 37,
                                "needs_attention": 39}
    assert len(json.dumps(first)) < 10000
    for section in ("issues", "cards", "workers", "applied_plans"):
        offset, values = 0, []
        while offset is not None:
            page = tool(project, "inspect", section=section, offset=offset, limit=17)
            assert len(page[section]) <= 17
            assert page["page"]["total"] == first["counts"][section]
            values.extend(page[section])
            offset = page["page"]["next_offset"]
        assert len(values) == first["counts"][section]
        assert len({json.dumps(item, sort_keys=True) for item in values}) == len(values)
        empty = tool(project, "inspect", section=section, offset=1000)
        assert empty[section] == [] and empty["page"]["next_offset"] is None


@pytest.mark.parametrize("args", [
    {"limit": 0}, {"limit": 51}, {"limit": -1}, {"limit": True}, {"limit": 1.5}, {"limit": "20"},
    {"offset": -1}, {"offset": False}, {"offset": 0.5}, {"offset": None}, {"section": "all"},
])
def test_invalid_inventory_bounds_are_refused(fixture, args):
    project, _, _, _ = fixture
    with pytest.raises(ValueError):
        tool(project, "inspect", **args)


def test_task_output_is_bounded_but_preview_checks_every_live_worker(fixture):
    project, key, _, row = fixture
    for i in range(60):
        stem = f"live-{i:02}"
        folder = key / "workers" / stem
        face = dispatch.render_write_face_line(["src/one.py" if i == 59 else f"src/{stem}.py"])
        put(folder / "task.md", f"type: coding\ncard_path: tasks/{stem}.md\n{face}\n")
        mw_common.upsert_worker_row(mw_common.workers_path(project), {
            **row, "task_key": stem, "task_path": str(folder / "task.md"), "status": "running"})
    current = tool(project, "inspect", task="base")
    assert set(current) == {"issue", "snapshot", "state", "facts", "acceptance", "coverage", "evidence_refs"}
    assert current["facts"] == {"task": "old", "status": "failed", "category": "wall-timeout",
                                "run_id": "old@2026-11-17T00:00:00Z"}
    assert current["evidence_refs"]["card"] == ".agenticdoc/demo/tasks/base.md"
    assert current["evidence_refs"]["task.md"] == ".agenticdoc/demo/workers/old/task.md"
    assert "report.md" not in current["evidence_refs"]
    assert current["acceptance"] == ["AC-001", "AC-002"]
    verdict = tool(project, "preview", issue=current["issue"], snapshot=current["snapshot"], plan={
        "action": "split", "reason": "isolate results", "units": [unit("one", "AC-001"), unit("two", "AC-002")]})
    assert "live:live-59" in verdict["waiting"]["one"]
    assert "one" not in verdict["initial_batch"]
    assert "two" in verdict["initial_batch"]


@pytest.mark.parametrize("artifact", ["report.md", "output.md"])
def test_evidence_reference_preserves_full_snapshot_validation(fixture, artifact):
    project, key, folder, _ = fixture
    long_text = "evidence-" * 1000
    put(folder / artifact, long_text)
    current = tool(project, "inspect", task="old")
    assert long_text[:100] not in json.dumps(current)
    assert rp.body(project / current["evidence_refs"][artifact]) == long_text
    args, prepared = prepare(project)
    put(folder / artifact, long_text + "changed after the old excerpt boundary")
    with pytest.raises(ValueError, match="source changed"):
        tool(project, "apply", **args, version=prepared["version"])


def write_closure(key):
    put(key / "plan.md", "## 闭环覆盖\n| AC-001 | `T-base` | VC-001 |\n"
        "| FLOW-001 | `T-base` | VC-001 |\n\n## Later\n| FLOW-003 | base | VC-999 |\n")
    put(key / "design.md", "### 必要功能路径\n| FLOW-001 | command | result | VC-001, VC-002 |\n")


@pytest.mark.parametrize("missing", ["AC-002", "FLOW-001", "VC-001", "VC-002"])
def test_replan_requires_each_source_obligation(fixture, missing):
    project, key, *_ = fixture
    write_closure(key)
    current = tool(project, "inspect", task="old")
    assert current["coverage"] == ["AC-001", "AC-002", "FLOW-001", "VC-001", "VC-002"]
    child = unit("child", "AC-001")
    child["covers"] = [item for item in current["coverage"] if item != missing]
    with pytest.raises(ValueError, match=missing):
        tool(project, "preview", issue=current["issue"], snapshot=current["snapshot"],
             plan={"action": "narrow", "reason": "Focused remaining work", "units": [child]})


def test_replan_binds_retained_proof_and_refuses_unrelated_owners(fixture):
    project, key, *_ = fixture
    write_closure(key)
    current = tool(project, "inspect", task="old")
    args = {field: current[field] for field in ("issue", "snapshot")}
    child = unit("child", "AC-001")
    child["covers"] = ["AC-001", "AC-002", "VC-001"]
    put(key / "tasks/other.md", card("other"))
    plan = {"action": "narrow", "reason": "reuse a working path", "units": [child],
            "retained": {"FLOW-001": "tasks/other.md", "VC-002": "evidence/flow.md"}}
    with pytest.raises(ValueError, match="FLOW-001"):
        tool(project, "preview", **args, plan=plan)
    put(key / "tasks/other.md", card("other", "FLOW-001"))
    with pytest.raises(ValueError, match="VC-002"):
        tool(project, "preview", **args, plan=plan)
    evidence = key / "evidence/flow.md"
    put(evidence, "VC-002 PASS · ran the command and verified stdout\n")
    verdict = tool(project, "preview", **args, plan=plan)
    ref = answer(project, verdict, choice="narrow")
    put(evidence, "VC-002 PASS · observed a different run\n")
    with pytest.raises(ValueError, match="stale plan version"):
        tool(project, "apply", **args, version=verdict["version"], decision_id=ref)
    verdict = tool(project, "preview", **args, plan=plan)
    applied = tool(project, "apply", **args, version=verdict["version"],
                   decision_id=answer(project, verdict, choice="narrow"))
    assert applied["state"] == "applied"
    assert rp.admission(project, "demo", "child", "tasks/child.md") is None


def test_manual_steer_requires_current_run_and_publishes_only_once(fixture):
    project, key, folder, _ = fixture
    write_closure(key)
    before = rp.body(folder / "task.md")
    mw_common.update_status(project, "old", "running")
    run = json.loads(rp.body(folder / "run.json"))
    put(folder / "run.json", json.dumps({**run, "status": "running", "ended_at": None}))
    inspected = tool(project, "inspect", task="old")
    args = {"task": "old", "snapshot": inspected["snapshot"], "verification": "call_7",
            "remaining": "Complete both required cases", "stop": "Extra benchmarking"}
    with pytest.raises(ValueError, match="own"):
        tool(project, "trim_steer", **args, claim="foreign")
    with pytest.raises(ValueError, match="changed"):
        tool(project, "trim_steer", **dict(args, snapshot="stale"))
    assert tool(project, "trim_steer", **args)["state"] == "queued"
    target = folder / "steer-dp2.md"
    message = rp.body(target)
    assert message.startswith("[dp2-narrow-request]\n")
    assert "FLOW-001, VC-001, VC-002" in message and "call_7" in message
    assert rp.body(folder / "task.md") == before
    with pytest.raises(ValueError, match="already has a steer"):
        tool(project, "trim_steer", **args)
    assert rp.body(target) == message
    mw_common.update_status(project, "old", "done")
    with pytest.raises(ValueError, match="no longer running"):
        tool(project, "trim_steer", **args)


def test_trim_inventory_only_surfaces_active_workers(fixture):
    project, _, _, row = fixture
    assert tool(project, "trim_inventory")["workers"] == []
    mw_common.upsert_worker_row(mw_common.workers_path(project), {**row, "task_key": "live", "status": "running"})
    result = tool(project, "trim_inventory")
    assert result["workers"] == [{"task": "live", "status": "running"}]
    assert result["active_workers"] == 1
    assert result["total_workers"] == 2


AMEND_GOAL = (
    "Goal ID: demo/GOAL-01\n"
    "目标: 只读复核同一份合同证据并交付完整逐项判定报告。"
)
AMEND_REASON = "three artifact paths in the card pointed at the project root instead of the key directory"


def amend_fixture(tmp_path):
    """A failed run in a key whose plan/card reviews are active."""
    project = tmp_path.resolve()
    key = project / ".agenticdoc" / "demo"
    put(key.parent / "target.yml", "active: single\n")
    put(key.parent / "_index.parallel", "| demo | active | EXECUTE | host:1 | | | now |\n")
    base = card("original", "AC-001 AC-002")
    put(key / "tasks/base.md", base)
    put(key / scope_review.SPEC_GOAL_CONFIG_FILE, json.dumps({"enabled": True}))
    put(key / "spec.md", "## §0 Goal Alignment\n### spec_goal\n" + AMEND_GOAL
        + "\n\n## AC\n| AC-001 | 合同 |\n| AC-002 | 证据 |\n")
    put(key / "plan.md", "## 保留任务\n| 任务 | 产出 |\n| --- | --- |\n| T-base | 复核 |\n"
        "## 闭环覆盖\n| AC-001 | T-base | VC-001 |\n| AC-002 | T-base | VC-002 |\n")
    put(key / "design.md", "### 必要功能路径\n| FLOW-001 | 只读入口 | 报告 | VC-001 |\n")
    verdict = {"verdict": "approve", "anchor": "AC-001", "entry": "read",
               "failure": "无报告", "minimum": "写报告"}
    pin = dispatch.card_digest(key / "tasks/base.md")
    ledger = {"goal_sha256": scope_review.sha(AMEND_GOAL),
              "plan_sha256": scope_review.sha(scope_review.read(key / "plan.md")),
              "plan": {"T-base": verdict},
              "cards": {"tasks/base.md": {**verdict, "sha256": pin}}}
    put(key / scope_review.REVIEW_FILE, json.dumps(ledger, ensure_ascii=False))
    folder = key / "workers" / "old"
    put(folder / "task.md",
        f"type: coding\ncard_path: tasks/base.md\ncard_sha256: {pin}\ntimeout: 1\n\n## 要求\nold\n")
    run = {"run_id": "old@2026-11-17T00:00:00Z", "task_key": "old", "owner_key": "demo",
           "status": "failed", "started_at": "2026-11-17T00:00:00Z", "ended_at": "2026-11-17T00:01:00Z"}
    put(folder / "run.json", json.dumps(run))
    put(folder / "output.md", "no product\n")
    row = {"task_key": "old", "status": "failed", "task_path": str(folder / "task.md"),
           "cli": "pi", "provider": "timi", "dispatched_at": run["started_at"],
           "updated_at": run["ended_at"], "model": "", "origin": "manual"}
    mw_common.upsert_worker_row(mw_common.workers_path(project), row)
    return project, key, folder, row, base


def cli(project, operation, **args):
    """The real PM entry: requestReplan spawns replan_tasks.py with JSON on stdin."""
    payload = json.dumps({"project": str(project), "key": "demo", "claim": "host:1",
                          "operation": operation, **args})
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(Path(rp.__file__).resolve())],
                            input=payload, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def amended_card(original, requirement, run_id):
    text = re.sub(r"(?m)^parent_worker_run:.*\n", "", original)
    text = text.replace("timeout: 8\n", f"timeout: 8\nparent_worker_run: {run_id}\n")
    return re.sub(r"(?ms)^## 要求\n.*?(?=\n## )", "## 要求\n" + requirement, text)


def amend_unit(inspected, original, name="fixed", requirement="AC-001 AC-002 corrected path", **overrides):
    value = {"id": name, "markdown": amended_card(original, requirement, inspected["facts"]["run_id"]),
             "covers": list(inspected["coverage"]), "depends_on": [], "resources": [],
             "reuse": "the original card", "first_check": "read the corrected path",
             "expected": "a report file"}
    value.update(overrides)
    return value


def amend_plan(unit_value, reason=AMEND_REASON):
    return {"action": "amend", "reason": reason, "retained": {}, "units": [unit_value]}


def test_amend_publishes_via_cli_without_scope_approval(tmp_path):
    project, key, _folder, _row, base = amend_fixture(tmp_path)
    inspected = cli(project, "inspect", task="old")
    assert inspected["ok"] is True, inspected
    unit_value = amend_unit(inspected, base)
    plan = amend_plan(unit_value)
    prepared = cli(project, "preview", issue=inspected["issue"], snapshot=inspected["snapshot"], plan=plan)
    assert prepared["ok"] is True, prepared
    applied = cli(project, "apply", issue=inspected["issue"], snapshot=inspected["snapshot"],
                  version=prepared["version"], plan=plan)
    assert applied["ok"] is True, applied
    published = key / "tasks/fixed.md"
    assert published.is_file()
    record = json.loads(rp.body(next((key / "evidence" / "replan").glob("*.json"))))
    evidence = record["amendment"]
    assert evidence["kind"] == "lightweight-amendment"
    assert evidence["source_run"] == "old@2026-11-17T00:00:00Z"
    assert evidence["parent_card"] == "tasks/base.md"
    assert evidence["parent_card_sha256"] == mw_common.sha256_eol_normalized(key / "tasks/base.md")
    assert evidence["parent_scope_review_required"] is True
    assert evidence["card_sha256"] == mw_common.sha256_eol_normalized(published)
    assert evidence["coverage"] == sorted(unit_value["covers"])
    assert evidence["failures"] == 1
    assert evidence["version"] == prepared["version"]
    ledger = json.loads(rp.body(key / scope_review.REVIEW_FILE))
    assert prepared["version"] not in ledger.get("replans", {})
    assert "tasks/fixed.md" not in ledger.get("cards", {})
    assert cli(project, "admission", task="fixed", card="tasks/fixed.md") == {"ok": True, "reason": None}


def test_amend_preserves_predecessor_and_rechecks_completion(fixture):
    project, key, _, _ = fixture
    args, split = prepare(project)
    tool(project, "apply", **args, version=split["version"])

    def send(stem):
        return dispatch.dispatch(project, "demo", stem, "phase-writer", "check", loop="execute", attempt=1)

    predecessor = send("one")
    assert predecessor.ok
    mw_common.update_status(project, predecessor.task_key, "done")
    predecessor_run = predecessor.task_md.with_name("run.json")
    put(predecessor_run, json.dumps({"status": "done"}))
    failed = send("two")
    assert failed.ok
    mw_common.update_status(project, failed.task_key, "failed")
    started = "2026-11-17T00:05:00Z"
    put(failed.task_md.with_name("run.json"), json.dumps({
        "status": "failed", "run_id": f"{failed.task_key}@{started}", "task_key": failed.task_key,
        "owner_key": "demo", "started_at": started,
    }))

    inspected = cli(project, "inspect", task=failed.task_key)
    args = {name: inspected[name] for name in ("issue", "snapshot")}
    amend = amend_unit(inspected, rp.body(key / "tasks/two.md"), requirement="AC-002 corrected path",
                       depends_on=["one"])
    for invalid in ([], ["one", "unrelated"]):
        refused = cli(project, "preview", **args, plan=amend_plan({**amend, "depends_on": invalid}))
        assert not refused["ok"] and "dependencies must match" in refused["reason"]
    prepared = cli(project, "preview", **args, plan=amend_plan(amend))
    assert prepared["ok"] and prepared["initial_batch"] == ["fixed"] and prepared["waiting"] == {"fixed": []}

    put(predecessor_run, json.dumps({"status": "running"}))
    applied = cli(project, "apply", **args, version=prepared["version"])
    assert applied["ok"] and applied["initial_batch"] == [] and applied["waiting"] == {"fixed": ["one"]}
    record = next(record for record in rp.records(key) if record["id"] == inspected["issue"])
    assert record["plan"]["units"][0]["depends_on"] == ["one"]
    blocked = send("fixed")
    assert not blocked.ok and blocked.reason == "replan-dependency-pending:one"
    assert not (key / "workers" / dispatch.task_key_for("demo", "fixed")).exists()
    put(predecessor_run, json.dumps({"status": "done"}))
    sent = send("fixed")
    assert sent.ok and sent.row_verified, sent.reason


@pytest.mark.parametrize(("mismatch", "reason"), [
    ("edited-card", "does not match the failed run's card_sha256"),
    ("scope-review", "reviewed content changed"),
    ("missing-pin", "failed run's card_sha256 is missing or invalid"),
])
def test_amend_refuses_unbound_parent_at_preview(tmp_path, mismatch, reason):
    project, key, folder, _, base = amend_fixture(tmp_path)
    review = key / scope_review.REVIEW_FILE
    ledger = json.loads(rp.body(review))
    if mismatch == "edited-card":
        base += "\nReview note changed after dispatch.\n"
        put(key / "tasks/base.md", base)
        ledger["cards"]["tasks/base.md"]["sha256"] = dispatch.card_digest(key / "tasks/base.md")
    elif mismatch == "scope-review":
        ledger["cards"]["tasks/base.md"]["sha256"] = "0" * 64
    else:
        envelope = folder / "task.md"
        put(envelope, re.sub(r"(?m)^card_sha256:.*\n", "", rp.body(envelope)))
    put(review, json.dumps(ledger, ensure_ascii=False))
    inspected = cli(project, "inspect", task="old")
    refused = cli(project, "preview", issue=inspected["issue"], snapshot=inspected["snapshot"],
                  plan=amend_plan(amend_unit(inspected, base)))
    assert not refused["ok"] and reason in refused["reason"]
    assert rp.records(key)[0]["state"] == "open"
    assert not (key / "tasks/fixed.md").exists()


def test_amend_rechecks_parent_scope_review_on_apply(tmp_path):
    project, key, _, _, base = amend_fixture(tmp_path)
    inspected = cli(project, "inspect", task="old")
    args = {name: inspected[name] for name in ("issue", "snapshot")}
    prepared = cli(project, "preview", **args, plan=amend_plan(amend_unit(inspected, base)))
    assert prepared["ok"]
    path = key / scope_review.REVIEW_FILE
    ledger = json.loads(rp.body(path))
    ledger["cards"]["tasks/base.md"]["sha256"] = "0" * 64
    put(path, json.dumps(ledger, ensure_ascii=False))
    refused = cli(project, "apply", **args, version=prepared["version"])
    assert not refused["ok"] and "reviewed content changed" in refused["reason"]
    assert not (key / "tasks/fixed.md").exists()


@pytest.mark.parametrize(("scoped", "mismatch", "reason"), [
    (False, "pin", "does not match the failed run's card_sha256"),
    (True, "pin", "does not match the failed run's card_sha256"),
    (True, "approval removed", "original parent scope approval is missing"),
    (False, "run done", "failed parent run now reports done"),
])
def test_amend_rechecks_parent_on_dispatch(tmp_path, scoped, mismatch, reason):
    project, key, folder, _, base = amend_fixture(tmp_path)
    if not scoped:
        (key / scope_review.REVIEW_FILE).unlink()
        (key / "spec.md").unlink()
    inspected = cli(project, "inspect", task="old")
    args = {name: inspected[name] for name in ("issue", "snapshot")}
    prepared = cli(project, "preview", **args, plan=amend_plan(amend_unit(inspected, base)))
    assert prepared["ok"]
    assert cli(project, "apply", **args, version=prepared["version"])["ok"]
    assert cli(project, "admission", task="fixed", card="tasks/fixed.md")["ok"]
    if mismatch == "pin":
        envelope = folder / "task.md"
        put(envelope, re.sub(r"(?m)^card_sha256:.*$", "card_sha256: " + "0" * 64, rp.body(envelope)))
    elif mismatch == "approval removed":
        (key / scope_review.REVIEW_FILE).unlink()
        (key / "spec.md").unlink()
    else:
        run_file = folder / "run.json"
        put(run_file, json.dumps({**json.loads(rp.body(run_file)), "status": "done"}))
    before = mw_common.workers_path(project).read_bytes()
    refused = dispatch.dispatch(project, "demo", "fixed", "phase-writer", "check", loop="execute", attempt=1)
    assert not refused.ok and reason in refused.reason
    assert mw_common.workers_path(project).read_bytes() == before
    assert not (key / "workers" / dispatch.task_key_for("demo", "fixed")).exists()


def test_amend_rejects_scope_header_and_face_changes(tmp_path):
    project, key, _folder, _row, base = amend_fixture(tmp_path)
    inspected = tool(project, "inspect", task="old")
    args = {name: inspected[name] for name in ("issue", "snapshot")}
    good = amend_unit(inspected, base)

    def refused(unit_value, match, reason=AMEND_REASON):
        with pytest.raises(ValueError, match=match):
            tool(project, "preview", **args, plan=amend_plan(unit_value, reason))

    refused({**good, "covers": ["AC-001"]}, "covers must stay")
    refused({**good, "depends_on": ["other"]}, "dependencies must match")
    refused(good, "concrete card defect", reason="x")
    with pytest.raises(ValueError, match="retained obligations"):
        tool(project, "preview", **args, plan={**amend_plan(good), "retained": {"AC-002": "evidence/x.md"}})
    changed_header = good["markdown"].replace("timeout: 8\n", "timeout: 9\n")
    refused({**good, "markdown": changed_header}, "headers other than parent_worker_run")
    changed_face = good["markdown"].replace("- src/original.py", "- src/other.py")
    refused({**good, "markdown": changed_face}, "write face")
    wrong_run = amended_card(base, "AC-001 AC-002 corrected path", "some-other-run")
    refused({**good, "markdown": wrong_run}, "parent_worker_run must name the failed run")
    assert not (key / "tasks/fixed.md").exists()
    mw_common.update_status(project, "old", "done")
    done = tool(project, "inspect", task="old")
    with pytest.raises(ValueError, match="source worker must be failed"):
        tool(project, "preview", issue=done["issue"], snapshot=done["snapshot"],
             plan=amend_plan(amend_unit(done, base)))


def test_amend_escalates_after_second_failure(tmp_path):
    project, key, _folder, _row, base = amend_fixture(tmp_path)
    inspected = cli(project, "inspect", task="old")
    plan = amend_plan(amend_unit(inspected, base))
    prepared = cli(project, "preview", issue=inspected["issue"], snapshot=inspected["snapshot"], plan=plan)
    assert prepared["ok"] is True, prepared
    assert cli(project, "apply", issue=inspected["issue"], snapshot=inspected["snapshot"],
               version=prepared["version"], plan=plan)["ok"] is True
    assert cli(project, "admission", task="fixed", card="tasks/fixed.md")["ok"] is True
    second = key / "workers" / "fixed2"
    put(second / "task.md", "type: coding\ncard_path: tasks/fixed.md\ntimeout: 1\n\n## 要求\nretry\n")
    run = {"run_id": "fixed2@2026-11-17T00:05:00Z", "task_key": "fixed2", "owner_key": "demo",
           "status": "needs-clarification", "started_at": "2026-11-17T00:05:00Z",
           "ended_at": "2026-11-17T00:06:00Z"}
    put(second / "run.json", json.dumps(run))
    put(second / "output.md", "no product\n")
    mw_common.upsert_worker_row(mw_common.workers_path(project), {
        "task_key": "fixed2", "status": "needs-clarification", "task_path": str(second / "task.md"),
        "cli": "pi", "provider": "timi", "dispatched_at": run["started_at"],
        "updated_at": run["ended_at"], "model": "", "origin": "manual"})
    second_inspect = cli(project, "inspect", task="fixed2")
    assert second_inspect["ok"] is True, second_inspect
    parent = rp.body(key / "tasks/fixed.md")
    second_plan = amend_plan(amend_unit(second_inspect, parent, name="fixed3"))
    refused = cli(project, "preview", issue=second_inspect["issue"],
                  snapshot=second_inspect["snapshot"], plan=second_plan)
    assert refused["ok"] is False
    assert refused["reason"].startswith("escalation-required:")
    assert "narrow/split" in refused["reason"]
    blocked = cli(project, "admission", task="fixed", card="tasks/fixed.md")
    assert blocked["ok"] is False
    assert blocked["reason"].startswith("replan-required:")
    assert not (key / "tasks/fixed3.md").exists()


def test_amend_normalizes_omitted_resources(tmp_path):
    """Omitted resources and an explicit empty list both mean no exclusive resource."""
    project, key, _folder, _row, base = amend_fixture(tmp_path)
    inspected = cli(project, "inspect", task="old")
    unit_value = amend_unit(inspected, base)
    omitted = {name: value for name, value in unit_value.items() if name != "resources"}
    plan = amend_plan(omitted)
    prepared = cli(project, "preview", issue=inspected["issue"], snapshot=inspected["snapshot"], plan=plan)
    assert prepared["ok"] is True, prepared
    assert cli(project, "apply", issue=inspected["issue"], snapshot=inspected["snapshot"],
               version=prepared["version"], plan=plan)["ok"] is True
    assert (key / "tasks/fixed.md").is_file()
    unrelated = amend_fixture(tmp_path / "second")
    project2, key2, _folder2, _row2, base2 = unrelated
    inspected2 = cli(project2, "inspect", task="old")
    args2 = {name: inspected2[name] for name in ("issue", "snapshot")}
    with pytest.raises(ValueError, match="declared resources"):
        tool(project2, "preview", **args2, plan=amend_plan(amend_unit(inspected2, base2, resources=["gpu"])))
    assert not (key2 / "tasks/fixed.md").exists()


def test_split_downstream_l0_dispatch_injects_lineage_and_context_refs_without_replan(fixture):
    """AC-001/AC-002/AC-004: downstream card has no parent_worker_run, dispatches directly on L0
    after predecessor completes, receives auto-resolved upstream_runs + replan_source_run +
    read-only context_refs paths (never inlined), and marks superseded source card in inventory."""
    project, key, _, _ = fixture
    inspected = tool(project, "inspect", task="old")
    args = {name: inspected[name] for name in ("issue", "snapshot")}
    plan = {
        "action": "split",
        "reason": "split build and downstream demo",
        "units": [
            unit("step-a", "AC-001"),
            unit("step-b", "AC-002", ["step-a"]),
        ],
    }
    prepared = tool(project, "preview", **args, plan=plan)
    tool(project, "apply", **args, version=prepared["version"])

    # Before step-a completes: base is superseded, step-a is ready, step-b is blocked.
    cards_before = {item["card"]: item["status"] for item in tool(project, "inspect", section="cards")["cards"]}
    assert cards_before["base"] == "superseded"
    assert cards_before["step-a"] == "ready"
    assert cards_before["step-b"] == "blocked"
    assert "parent_worker_run:" not in rp.body(key / "tasks/step-b.md")

    # Dispatch and complete step-a with a real run_id.
    res_a = dispatch.dispatch(project, "demo", "step-a", "phase-writer", "build", loop="execute", attempt=1)
    assert res_a.ok, res_a
    step_a_dir = key / "workers" / res_a.task_key
    step_a_run_id = f"{res_a.task_key}@2026-12-12T07:14:21.902Z"
    put(step_a_dir / "run.json", json.dumps({
        "run_id": step_a_run_id, "owner_key": "demo", "task_key": res_a.task_key,
        "status": "done", "started_at": "2026-12-12T07:14:21.902Z", "ended_at": "2026-12-12T07:22:42.000Z",
    }))
    mw_common.update_status(project, res_a.task_key, "done")

    cards_after = {item["card"]: item["status"] for item in tool(project, "inspect", section="cards")["cards"]}
    assert cards_after["step-a"] == "done"
    assert cards_after["step-b"] == "ready"

    # CLI admission with include_envelope returns resolved lineage before dispatch.
    adm_ready = cli(project, "admission", task="demo-step-b", card="tasks/step-b.md", include_envelope=True)
    assert adm_ready["ok"] is True, adm_ready
    assert adm_ready["envelope"]["upstream_runs"] == [{"card": "step-a", "run_id": step_a_run_id}]
    assert adm_ready["envelope"]["replan_source_run"] == "old@2026-11-17T00:00:00Z"

    # Write upstream acceptance evidence; verify it is referenced by path ONLY, never inlined.
    secret_marker = "UNIQUE_EVIDENCE_BODY_NOT_INLINED_98765"
    put(key / "evidence/build/pm-acceptance.md", f"# Build Acceptance\n{secret_marker}\n")
    step_b_bytes_before = (key / "tasks/step-b.md").read_bytes()
    replan_count_before = len(list((key / "evidence/replan").glob("*.json")))

    res_b = dispatch.dispatch(
        project, "demo", "step-b", "phase-writer", "run demo",
        loop="execute", attempt=1,
        context_refs=["evidence/build/pm-acceptance.md", ".agenticdoc/demo/evidence/build/pm-acceptance.md"],
    )
    assert res_b.ok, res_b
    envelope = rp.body(res_b.task_md)
    assert f"upstream_runs: step-a={step_a_run_id}" in envelope
    assert "replan_source_run: old@2026-11-17T00:00:00Z" in envelope
    assert "## 上游只读证据引用" in envelope
    assert "- `.agenticdoc/demo/evidence/build/pm-acceptance.md`" in envelope
    assert envelope.count("evidence/build/pm-acceptance.md") == 1  # deduplicated
    assert secret_marker not in envelope  # path only, never inlined
    assert (key / "tasks/step-b.md").read_bytes() == step_b_bytes_before  # frozen card untouched
    assert len(list((key / "evidence/replan").glob("*.json"))) == replan_count_before  # zero extra replan


@pytest.mark.parametrize("bad_refs,expected", [
    (["evidence/missing.md"], "context-refs-invalid"),
    (["evidence/../spec.md"], "context-refs-invalid"),
    (["tasks/step-a.md"], "context-refs-invalid"),
    (["/etc/passwd"], "context-refs-invalid"),
    ([f"evidence/f{i}.md" for i in range(6)], "context-refs-limit"),
])
def test_context_refs_rejects_invalid_and_oversized_with_zero_side_effects(fixture, bad_refs, expected):
    project, key, _, _ = fixture
    for i in range(6):
        put(key / f"evidence/f{i}.md", f"evidence {i}\n")
    inspected = tool(project, "inspect", task="old")
    args = {name: inspected[name] for name in ("issue", "snapshot")}
    only = {**unit("only", "AC-001"), "markdown": card("only", "AC-001 AC-002"), "covers": ["AC-001", "AC-002"]}
    plan = {"action": "narrow", "reason": "single unit", "units": [only]}
    prepared = tool(project, "preview", **args, plan=plan)
    tool(project, "apply", **args, version=prepared["version"])

    rows_before = mw_common.parse_workers_file(mw_common.workers_path(project))
    res = dispatch.dispatch(
        project, "demo", "only", "phase-writer", "go",
        loop="execute", attempt=1, context_refs=bad_refs,
    )
    assert res.ok is False
    assert res.reason.startswith(expected)
    assert not (key / "workers" / dispatch.task_key_for("demo", "only")).exists()
    assert mw_common.parse_workers_file(mw_common.workers_path(project)) == rows_before


def test_drift_error_codes_distinguish_frozen_modification_and_hash_race(fixture):
    project, key, _, _ = fixture
    inspected = tool(project, "inspect", task="old")
    args = {name: inspected[name] for name in ("issue", "snapshot")}
    only = {**unit("only", "AC-001"), "markdown": card("only", "AC-001 AC-002"), "covers": ["AC-001", "AC-002"]}
    plan = {"action": "narrow", "reason": "single unit", "units": [only]}
    prepared = tool(project, "preview", **args, plan=plan)
    tool(project, "apply", **args, version=prepared["version"])

    # Stale card_hash while file matches frozen text -> card-concurrent-change.
    assert rp.admission(project, "demo", "demo-only", "tasks/only.md", card_hash="0" * 64) == "card-concurrent-change"

    # Hand-editing the frozen card -> frozen-card-modified with actionable L0 hint.
    put(key / "tasks/only.md", rp.body(key / "tasks/only.md") + "\n# hand edit\n")
    assert rp.admission(project, "demo", "demo-only", "tasks/only.md") == "frozen-card-modified"
    res = dispatch.dispatch(project, "demo", "only", "phase-writer", "go", loop="execute", attempt=1)
    assert res.ok is False
    assert res.reason == "frozen-card-modified"
    assert "context_refs" in res.detail


def test_block_list_depends_on_prefix_alias_and_validate_context_refs_cli(tmp_path):
    """AC-001/AC-002/AC-003: block-list depends_on + T-001 prefix alias + validate-context-refs SSOT CLI."""
    project = tmp_path.resolve()
    key = project / ".agenticdoc" / "lite"
    put(key.parent / "target.yml", "active: single\n")
    put(key.parent / "_index.parallel", "| lite | active | EXECUTE | codex | | | now |\n")
    put(key / "tasks/T-001-prep.md", card("T-001-prep", "AC-001"))
    put(
        key / "tasks/T-002-run.md",
        "type: coding\ntimeout: 8\ndepends_on:\n  - T-001\n\n## 上下文\n.agenticdoc/goal.md:1\n"
        "## 要求\nAC-002 run\n## 交付格式\nresult.json\n## 写入允许面\n- src/run.py\n"
        "## 写入禁止面\n其它\n## 验收命令\npython -m unittest\n## 改动历史\nfirst\n",
    )
    put(key / "evidence/prep/ok.md", "AC-001 PASS\n")

    # Before T-001-prep finishes, T-002-run is blocked.
    statuses_before = rp.card_status_map(project, key, [], [])
    assert statuses_before["T-001-prep"] == "ready"
    assert statuses_before["T-002-run"] == "blocked"

    # Complete T-001-prep with a real run_id.
    wdir = key / "workers" / "t001"
    run_id = "t001@2026-12-13T01:00:00Z"
    put(wdir / "task.md", "type: coding\ncard_path: tasks/T-001-prep.md\ntimeout: 8\n")
    put(wdir / "run.json", json.dumps({
        "run_id": run_id, "owner_key": "lite", "task_key": "t001", "status": "done",
        "started_at": "2026-12-13T01:00:00Z", "ended_at": "2026-12-13T01:01:00Z",
    }))
    mw_common.upsert_worker_row(mw_common.workers_path(project), {
        "task_key": "t001", "status": "done", "task_path": str(wdir / "task.md"), "cli": "pi",
        "provider": "timi", "dispatched_at": "2026-12-13T01:00:00Z", "updated_at": "2026-12-13T01:01:00Z",
        "model": "", "origin": "manual",
    })

    statuses_after = rp.card_status_map(project, key, [], rp.worker_rows(project, "lite"))
    assert statuses_after["T-002-run"] == "ready"
    adm = cli(project, "admission", key="lite", task="t002", card="tasks/T-002-run.md", include_envelope=True)
    assert adm["ok"] is True, adm
    assert adm["envelope"]["upstream_runs"] == [{"card": "T-001", "run_id": run_id}]

    # validate-context-refs CLI SSOT.
    ok_refs = cli(project, "validate-context-refs", key="lite", context_refs=["evidence/prep/ok.md"])
    assert ok_refs == {"ok": True, "refs": [".agenticdoc/lite/evidence/prep/ok.md"]}
    bad_refs = cli(project, "validate-context-refs", key="lite", context_refs=["evidence/../tasks/T-001-prep.md"])
    assert bad_refs["ok"] is False
    assert bad_refs["reason"].startswith("context-refs-invalid")


def test_direct_exec_takeover_annotates_upstream_evidence_in_lineage(fixture):
    """AC-001: dependency satisfied via direct-exec evidence takeover is annotated as evidence:<path>."""
    project, key, _, _ = fixture
    inspected = tool(project, "inspect", task="old")
    args = {name: inspected[name] for name in ("issue", "snapshot")}
    plan = {
        "action": "split",
        "reason": "split a and b",
        "units": [unit("step-a", "AC-001"), unit("step-b", "AC-002", ["step-a"])],
    }
    prepared = tool(project, "preview", **args, plan=plan)
    tool(project, "apply", **args, version=prepared["version"])

    # PM takes over unstarted step-a with PASS evidence.
    put(key / "evidence/takeover.md", "- AC-001: PASS verified by PM\n")
    insp_a = tool(project, "inspect", task="step-a")
    takeover_plan = {
        "action": "direct-exec",
        "reason": "PM completed step-a directly with PASS evidence",
        "retained": {"AC-001": "evidence/takeover.md"},
        "units": [],
    }
    prev_a = tool(project, "preview", issue=insp_a["issue"], snapshot=insp_a["snapshot"], plan=takeover_plan)
    tool(project, "apply", issue=insp_a["issue"], snapshot=insp_a["snapshot"], version=prev_a["version"])

    adm = cli(project, "admission", task="demo-step-b", card="tasks/step-b.md", include_envelope=True)
    assert adm["ok"] is True, adm
    assert adm["envelope"]["upstream_runs"] == [{"card": "step-a", "run_id": "evidence:evidence/takeover.md"}]


def test_mw_lite_dispatch_forwards_context_refs_to_codex_dispatch(tmp_path, monkeypatch):
    """AC-002: mw_lite.dispatch forwards context_refs into codex_dispatch.mjs payload."""
    import mw_lite

    project = tmp_path.resolve()
    key = project / ".agenticdoc" / "lite-ctx"
    put(key.parent / "target.yml", "active: single\n")
    mw_lite.lite_transition(project, "lite-ctx", "init", claim_id="codex", workflow="mw-lite")
    doc_path = key / "mw_lite.md"
    put(
        doc_path,
        "# lite-ctx\n\n"
        "- Workflow: mw-lite\n- Key: lite-ctx\n- Phase: SPEC\n- Claim-Id: codex\n- Status: active\n\n"
        "## 目标\n验证 context_refs 透传。\n\n## 范围\n单工作区测试。\n\n"
        "## 验收标准\n- AC-001: 透传成功。\n\n## 接续须知\n准备派发。\n",
    )
    mw_lite.lite_transition(project, "lite-ctx", "advance", phase="EXECUTE", claim_id="codex", workflow="mw-lite")
    put(key / "evidence/prev.md", "ok\n")
    put(
        key / "tasks/T-01.md",
        "type: coding\n\n## 上下文\n.agenticdoc/goal.md:1\n## 要求\nAC-001\n## 交付格式\noutput.md\n"
        "## 写入允许面\n- src/a.py\n## 写入禁止面\n其它\n## 验收命令\n```json\n[\"python\", \"-V\"]\n```\n## 改动历史\nv1\n",
    )

    captured = {}

    def fake_run(cmd, **kwargs):
        captured["payload"] = json.loads(kwargs["input"])
        task_key = captured["payload"]["task_key"]
        mw_common.upsert_worker_row(mw_common.workers_path(project), {
            "task_key": task_key, "status": "pending",
            "task_path": str(key / "workers" / task_key / "task.md"),
            "cli": "pi", "provider": "timi", "dispatched_at": "2026-12-13T01:00:00Z",
            "updated_at": "2026-12-13T01:00:00Z", "model": "", "origin": "manual",
        })
        return type("Proc", (), {"returncode": 0, "stdout": "Dispatched", "stderr": ""})()

    monkeypatch.setattr(mw_lite.subprocess, "run", fake_run)
    res = mw_lite.dispatch(
        project, "lite-ctx", "T-01", "cx-test-01", "codex",
        context_refs=["evidence/prev.md"],
    )
    assert res["reused"] is False
    assert captured["payload"]["context_refs"] == ["evidence/prev.md"]


def test_preview_refuses_card_missing_dispatch_seeds(fixture):
    """replan_tasks preview refuses cards missing seed:goal.md or seed:path:line before freezing."""
    project, _, _, _ = fixture
    inspected = tool(project, "inspect", task="old")
    args = {k: inspected[k] for k in ("issue", "snapshot")}

    def make_plan(context_line: str) -> dict:
        md = (
            f"type: coding\ntimeout: 8\n\n## 上下文\n{context_line}\n## 要求\nAC-001 AC-002\n"
            "## 交付格式\nresult.json\n## 写入允许面\n- src/seeded.py\n## 写入禁止面\n其它\n"
            "## 验收命令\npython -m unittest\n## 改动历史\nfirst\n"
        )
        return {
            "action": "narrow",
            "reason": "seed check",
            "units": [{
                "id": "seeded",
                "markdown": md,
                "covers": ["AC-001", "AC-002"],
                "depends_on": [],
                "resources": [],
                "reuse": "existing artifacts",
                "first_check": "check seed",
                "expected": "pass",
            }],
        }

    with pytest.raises(ValueError) as exc_path:
        tool(project, "preview", **args, plan=make_plan("目标见 goal.md"))
    assert "seed:path:line" in str(exc_path.value)
    assert "seed:goal.md" not in str(exc_path.value)

    with pytest.raises(ValueError) as exc_goal:
        tool(project, "preview", **args, plan=make_plan("入口见 src/seeded.py:12"))
    assert "seed:goal.md" in str(exc_goal.value)
    assert "seed:path:line" not in str(exc_goal.value)

    with pytest.raises(ValueError) as exc_both:
        tool(project, "preview", **args, plan=make_plan("无锚点上下文"))
    assert "seed:goal.md" in str(exc_both.value)
    assert "seed:path:line" in str(exc_both.value)

    both = tool(project, "preview", **args, plan=make_plan("目标见 goal.md；入口 src/seeded.py:12"))
    assert both["initial_batch"] == ["seeded"]


def test_preview_unknown_dependency_names_unit_and_external_dep_before_coverage(fixture):
    """unknown dependency names the offending unit/dep in plan.units[].depends_on and runs before coverage."""
    project, _, _, _ = fixture
    inspected = tool(project, "inspect", task="old")
    args = {k: inspected[k] for k in ("issue", "snapshot")}

    # Intentionally omit AC-002 from covers (matching a partial probe) while referencing an external card.
    bad_plan = {
        "action": "narrow",
        "reason": "replan with external predecessor",
        "units": [unit("T-003-replan", "AC-001", ["T-002-vault-feasibility-research"])],
    }
    with pytest.raises(ValueError) as exc:
        tool(project, "preview", **args, plan=bad_plan)
    reason = str(exc.value)
    assert "unknown dependency in proposed units" in reason
    assert "T-003-replan" in reason
    assert "T-002-vault-feasibility-research" in reason
    assert "plan.units[].depends_on" in reason
    assert "[]" in reason

    good_plan = {
        "action": "narrow",
        "reason": "replan with empty intra-plan depends_on",
        "units": [{
            **unit("T-003-replan", "AC-001", []),
            "covers": ["AC-001", "AC-002"],
        }],
    }
    good = tool(project, "preview", **args, plan=good_plan)
    assert good["initial_batch"] == ["T-003-replan"]


def test_preflight_deferred_allows_inplace_retry_after_inspection(fixture):
    project, key, folder, row = fixture
    run = json.loads(rp.body(folder / "run.json"))
    put(folder / "trace.log", "[WRITE_FILE] path=.agenticdoc/demo/evidence/preflight.json\n")
    put(folder / rp.PREFLIGHT_DEFERRED_FILE, json.dumps({
        "status": "deferred",
        "reason": "ram_low",
        "measured": {"free_mib": 25406, "required_mib": 32768},
        "detail": "RAM free below preflight gate",
        "run_id": run["run_id"],
    }))
    rp.collect_terminal(project, row, "failed")
    assert not rp.records(key)
    assert rp.admission(project, "demo", "retry-1", "tasks/base.md").startswith("replan-required:")
    inspected = tool(project, "inspect", task="old")
    assert inspected["facts"]["category"] == "preflight-deferred"
    assert inspected["facts"]["preflight_deferred"]["reason"] == "ram_low"
    assert inspected["facts"]["preflight_deferred"]["measured"]["free_mib"] == 25406
    assert rp.PREFLIGHT_DEFERRED_FILE in inspected["evidence_refs"]
    assert rp.admission(project, "demo", "retry-1", "tasks/base.md") is None
    assert rp.admission(project, "demo", "old", "tasks/base.md").startswith("replan-required:")


def test_preflight_deferred_on_successor_card_allows_inplace_retry(fixture):
    project, _, _, _ = fixture
    args, prepared = prepare(project)
    tool(project, "apply", **args, version=prepared["version"], decision_id=answer(project, prepared))
    first = dispatch.dispatch(project, "demo", "one", "phase-writer", "check", loop="execute", attempt=1)
    assert first.ok
    mw_common.update_status(project, first.task_key, "failed")
    put(first.task_md.with_name("run.json"), json.dumps({
        "status": "failed",
        "task_key": first.task_key,
        "run_id": "preflight-run-1",
        "started_at": "2026-11-17T00:00:00Z",
        "ended_at": "2026-11-17T00:00:15Z",
    }))
    put(first.task_md.with_name(rp.PREFLIGHT_DEFERRED_FILE), json.dumps({
        "status": "deferred",
        "reason": "gpu_vram_low",
        "measured": {"free_mib": 9861, "required_mib": 10240},
        "run_id": "preflight-run-1",
    }))
    assert rp.admission(project, "demo", "one-retry-1", "tasks/one.md").startswith("replan-required:")
    inspected = tool(project, "inspect", task=first.task_key)
    assert inspected["facts"]["category"] == "preflight-deferred"
    assert rp.admission(project, "demo", "one-retry-1", "tasks/one.md") is None
    assert rp.admission(project, "demo", first.task_key, "tasks/one.md").startswith("replan-required:")


@pytest.mark.parametrize(("payload", "trace_line"), [
    ({"status": "failed", "reason": "ram_low", "measured": {"free_mib": 100}}, ""),
    ({"status": "deferred", "reason": "unknown_reason", "measured": {"free_mib": 100}}, ""),
    ({"status": "deferred", "reason": "ram_low", "measured": {}}, ""),
    ({"status": "deferred", "reason": "ram_low", "measured": {"free_mib": 100}, "run_id": "wrong-run"}, ""),
    ({"status": "deferred", "reason": "ram_low", "measured": {"free_mib": 100}},
     "[WRITE_FILE] path=packages/app/src/main.py\n"),
    ({"status": "deferred", "reason": "ram_low", "measured": {"free_mib": 100}},
     "[WRITE_UNRESOLVED] pattern=redirect target=$OUT\n"),
])
def test_preflight_deferred_rejects_invalid_or_side_effect_runs(fixture, payload, trace_line):
    project, _, folder, _ = fixture
    put(folder / "trace.log", trace_line)
    put(folder / rp.PREFLIGHT_DEFERRED_FILE, json.dumps(payload))
    inspected = tool(project, "inspect", task="old")
    assert inspected["facts"]["category"] == "failed"
    assert "preflight_deferred" not in inspected["facts"]
    assert rp.admission(project, "demo", "retry-1", "tasks/base.md").startswith("replan-required:")


def test_in_card_retry_allows_bounded_local_fix_without_new_card(fixture):
    project, _, _, _ = fixture
    inspected = tool(project, "inspect", task="old")
    assert rp.admission(project, "demo", "old-fix-1", "tasks/base.md").startswith("replan-required:")
    auth = tool(
        project,
        "authorize_in_card_retry",
        issue=inspected["issue"],
        snapshot=inspected["snapshot"],
        correction="Fix missing placement return contract check without changing scope",
    )
    assert auth["state"] == "authorized"
    assert auth["attempt"] == 1
    assert auth["remaining"] == rp.MAX_IN_CARD_RETRIES - 1
    # Idempotent repeat with identical correction
    again = tool(
        project,
        "authorize_in_card_retry",
        issue=inspected["issue"],
        snapshot=inspected["snapshot"],
        correction="Fix missing placement return contract check without changing scope",
    )
    assert again["attempt"] == 1
    # Different correction on same run is refused
    with pytest.raises(ValueError, match="different correction"):
        tool(
            project,
            "authorize_in_card_retry",
            issue=inspected["issue"],
            snapshot=inspected["snapshot"],
            correction="Another unrelated correction",
        )
    reason, envelope = rp.admission_with_envelope(project, "demo", "old-fix-1", "tasks/base.md")
    assert reason is None
    assert envelope is not None
    assert envelope["in_card_correction"]["attempt"] == 1
    assert envelope["in_card_correction"]["source_task"] == "old"
    assert "placement return contract" in envelope["in_card_correction"]["correction"]
    assert rp.admission(project, "demo", "old", "tasks/base.md").startswith("replan-required:")


def test_in_card_retry_on_done_successor_and_exhaustion_excludes_infra(fixture):
    project, key, _, row = fixture
    args, prepared = prepare(project)
    tool(project, "apply", **args, version=prepared["version"], decision_id=answer(project, prepared))
    first = dispatch.dispatch(project, "demo", "one", "phase-writer", "check", loop="execute", attempt=1)
    assert first.ok
    # Run 1 finishes done, but review found a local defect -> L1 in-card retry #1
    mw_common.update_status(project, first.task_key, "done")
    put(first.task_md.with_name("run.json"), json.dumps({
        "status": "done", "task_key": first.task_key, "run_id": "run-1",
    }))
    assert "already-dispatched" in rp.admission(project, "demo", "one-fix-1", "tasks/one.md")
    insp1 = tool(project, "inspect", task=first.task_key)
    auth1 = tool(project, "authorize_in_card_retry", issue=insp1["issue"], snapshot=insp1["snapshot"],
                 correction="Fix review defect #1")
    assert auth1["attempt"] == 1
    reason, env1 = rp.admission_with_envelope(project, "demo", "one-fix-1", "tasks/one.md")
    assert reason is None and env1["in_card_correction"]["attempt"] == 1

    # Run 2 hits preflight-deferred (infrastructure retry) -> must NOT consume L1 correction budget
    fix1_dir = key / "workers" / "one-fix-1"
    put(fix1_dir / "task.md", f"card_path: tasks/one.md\n" + rp.body(first.task_md))
    put(fix1_dir / "run.json", json.dumps({"status": "failed", "task_key": "one-fix-1", "run_id": "run-2"}))
    put(fix1_dir / rp.PREFLIGHT_DEFERRED_FILE, json.dumps({
        "status": "deferred", "reason": "ram_low", "measured": {"free_mib": 12000}, "run_id": "run-2",
    }))
    mw_common.upsert_worker_row(mw_common.workers_path(project), {
        **row, "task_key": "one-fix-1", "task_path": str(fix1_dir / "task.md"), "status": "failed",
    })
    assert tool(project, "inspect", task="one-fix-1")["facts"]["category"] == "preflight-deferred"
    assert rp.admission(project, "demo", "one-fix-1b", "tasks/one.md") is None

    # Run 3 fails with a code defect -> L1 in-card retry #2 (last allowed)
    fix1b_dir = key / "workers" / "one-fix-1b"
    put(fix1b_dir / "task.md", f"card_path: tasks/one.md\n" + rp.body(first.task_md))
    put(fix1b_dir / "run.json", json.dumps({"status": "failed", "task_key": "one-fix-1b", "run_id": "run-3"}))
    mw_common.upsert_worker_row(mw_common.workers_path(project), {
        **row, "task_key": "one-fix-1b", "task_path": str(fix1b_dir / "task.md"), "status": "failed",
    })
    insp2 = tool(project, "inspect", task="one-fix-1b")
    auth2 = tool(project, "authorize_in_card_retry", issue=insp2["issue"], snapshot=insp2["snapshot"],
                 correction="Fix remaining edge case #2")
    assert auth2["attempt"] == 2 and auth2["remaining"] == 0
    assert rp.admission(project, "demo", "one-fix-2", "tasks/one.md") is None

    # Run 4 fails -> L1 budget exhausted, must escalate to Layer 2 replan
    fix2_dir = key / "workers" / "one-fix-2"
    put(fix2_dir / "task.md", f"card_path: tasks/one.md\n" + rp.body(first.task_md))
    put(fix2_dir / "run.json", json.dumps({"status": "failed", "task_key": "one-fix-2", "run_id": "run-4"}))
    mw_common.upsert_worker_row(mw_common.workers_path(project), {
        **row, "task_key": "one-fix-2", "task_path": str(fix2_dir / "task.md"), "status": "failed",
    })
    insp3 = tool(project, "inspect", task="one-fix-2")
    with pytest.raises(ValueError, match="in-card-retry-exhausted"):
        tool(project, "authorize_in_card_retry", issue=insp3["issue"], snapshot=insp3["snapshot"],
             correction="Third local retry should fail")


def test_split_rejects_horizontal_phase_slicing_and_accepts_invalidated_assumption(fixture):
    project, key, _, _ = fixture
    inspected = tool(project, "inspect", task="old")
    args = {k: inspected[k] for k in ("issue", "snapshot")}

    horizontal_plan = {
        "action": "split",
        "reason": "prep then review then runtime for same target",
        "units": [
            {**unit("prep", "AC-001"), "covers": ["AC-001", "AC-002"]},
            {**unit("runtime", "AC-001", ["prep"]), "covers": ["AC-001", "AC-002"]},
        ],
    }
    with pytest.raises(ValueError, match="horizontal-phase-split-disallowed"):
        tool(project, "preview", **args, plan=horizontal_plan)

    vertical_plan = {
        "action": "split",
        "reason": "vaulting falsified; split into bypass path and export",
        "invalidated_assumption": "native vaulting over 150cm obstacle without glide is reachable",
        "units": [unit("bypass", "AC-001"), unit("export", "AC-002", ["bypass"])],
    }
    prepared = tool(project, "preview", **args, plan=vertical_plan)
    assert prepared["initial_batch"] == ["bypass"]
    saved = json.loads(rp.body(key / "evidence" / "replan" / (inspected["issue"] + ".json")))
    assert saved["plan"]["invalidated_assumption"] == vertical_plan["invalidated_assumption"]


def test_missing_or_unknown_issue_and_params_return_actionable_errors(fixture):
    project, key, _, _ = fixture

    with pytest.raises(ValueError, match="missing required 'issue'.*operation='inspect'.*task='<task_key>'"):
        tool(project, "preview")

    with pytest.raises(ValueError, match="is a task/card name, not a replan issue ID.*task='old'"):
        tool(project, "authorize_in_card_retry", issue="old", snapshot="snap", correction="fix")

    with pytest.raises(ValueError, match="unknown replan issue 'no-such-issue'.*operation='inspect'"):
        tool(project, "preview", issue="no-such-issue", snapshot="snap", plan={"action": "narrow", "units": []})

    inspected = tool(project, "inspect", task="old")
    with pytest.raises(ValueError, match="missing required 'snapshot'"):
        tool(project, "preview", issue=inspected["issue"])

    with pytest.raises(ValueError, match="missing required 'plan'"):
        tool(project, "preview", issue=inspected["issue"], snapshot=inspected["snapshot"])

    with pytest.raises(ValueError, match="missing required 'version'"):
        tool(project, "apply", issue=inspected["issue"], snapshot=inspected["snapshot"])
