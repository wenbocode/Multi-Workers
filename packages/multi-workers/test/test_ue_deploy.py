"""Hermetic AC-001/AC-002 deployment tests: no UE, P4 server or fixed roots."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import mw
import mw_common
import ue_deploy as deploy


@pytest.fixture(autouse=True)
def isolated_target_env(monkeypatch):
    for key in ("MW_TARGET_GAME", "MW_TARGET_ENGINE", "MW_PARTITION_PARENT", "MW_PARTITION_ROOT"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def dual(tmp_path):
    control, game, engine = (tmp_path / name for name in ("control", "game", "engine"))
    for path in (control / ".agenticdoc", control / ".mw", game / "Source", engine):
        path.mkdir(parents=True)
    (game / "Source" / "SampleEditor.Target.cs").write_text("// fabricated target", encoding="utf-8")
    fixture = {"control": control, "game": game, "engine": engine,
               "source": control / "Plugins" / "Sample", "mirror": game / "Plugins" / "Sample"}
    fixture["source"].mkdir(parents=True)
    fixture["mirror"].mkdir(parents=True)
    set_command(fixture, "print('toolchain-ok')")
    (control / ".mw" / "ue-deploy.json").write_text(json.dumps({
        "source": "Plugins/Sample", "mirror": "Plugins/Sample", "toolchain": "ping", "cl": "1234",
    }), encoding="utf-8")
    return fixture


def set_command(dual, script):
    command = f'"{sys.executable}" -c "{script}"'
    text = "mode: dual\n" + "\n".join(f"{key}: '{str(dual[key]).replace(chr(39), chr(39) * 2)}'" for key in ("game", "engine"))
    text += "\nvcs: p4\ntoolchain:\n  ping: '" + command.replace("'", "''") + "'\n"
    (dual["control"] / ".agenticdoc" / "target.yml").write_text(text, encoding="utf-8")


def configure(dual, **changes):
    path = dual["control"] / ".mw" / "ue-deploy.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(changes)
    path.write_text(json.dumps(data), encoding="utf-8")


def put(root, relative, data):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() if path.is_file() else None
            for path in root.rglob("*")}


def cli(dual, action, *extra):
    return subprocess.run([sys.executable, "-X", "utf8", str(Path(mw.__file__)), "ue-deploy", action,
                           "--project", str(dual["control"]), *extra],
                          capture_output=True, text=True, encoding="utf-8", check=False)


def args(dual, action, **changes):
    values = dict(deploy_action=action, project=str(dual["control"]), cl=None, cl_desc=None, branch=None,
                  stage=None, toolchain=None, plan=None, reconcile_from=None, limit=20, json=True, stat=False)
    values.update(changes)
    return argparse.Namespace(**values)


class FakeP4:
    def __init__(self, *, missing=False, fail=None, created_cl="5678"):
        self.calls = []
        self.specs = []
        self.opened = {}
        self.opened_cl = {}
        self.missing = missing
        self.fail = fail
        self.created_cl = created_cl

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        assert argv[0] == "p4"
        verb = argv[2] if argv[1] == "-ztag" else argv[1]
        assert verb in {"opened", "edit", "add", "reopen", "change"}
        assert "submit" not in argv
        if self.fail == verb:
            return subprocess.CompletedProcess(argv, 1, "", "unavailable fake P4")
        if verb == "change":
            assert argv == ["p4", "change", "-i"]
            self.specs.append(kwargs.get("input", ""))
            return subprocess.CompletedProcess(argv, 0, f"Change {self.created_cl} created.\n", "")
        path = os.path.normcase(argv[-1])
        cl_num = argv[argv.index("-c") + 1] if "-c" in argv else "1234"
        if verb in {"edit", "add"}:
            self.opened[path] = verb
            self.opened_cl[path] = cl_num
        if verb == "reopen":
            self.opened_cl[path] = cl_num
        if verb == "opened":
            action = self.opened.get(path)
            recorded_cl = self.opened_cl.get(path, "1234")
            if action and not self.missing and recorded_cl == cl_num:
                return subprocess.CompletedProcess(argv, 0, f"... depotFile //depot/arbitrary-name\n... action {action}\n... change {recorded_cl}\n", "")
            return subprocess.CompletedProcess(argv, 1, "", "file(s) not opened on this client.")
        return subprocess.CompletedProcess(argv, 0, "", "")


def planned(dual):
    put(dual["source"], "changed.txt", b"new\n")
    put(dual["mirror"], "changed.txt", b"old\r\n")
    put(dual["source"], "nested/added.txt", b"added\n")
    config = deploy.load_deploy_config(dual["control"])
    return config, deploy.make_plan(config)


def history(dual):
    return [json.loads(line) for line in (dual["control"] / ".mw/ue-deploy/history.jsonl").read_text(encoding="utf-8").splitlines()]


def test_diff_four_classes_eol_unified_binary_and_json(dual):
    for relative, old, new in (("changed.txt", b"old\n", b"new\n"),
                               ("same.txt", b"same\r\n", b"same\n"),
                               ("binary.bin", b"\x00old", b"\x00new")):
        put(dual["mirror"], relative, old)
        put(dual["source"], relative, new)
    put(dual["source"], "added.txt", b"add\n")
    put(dual["mirror"], "removed.txt", b"remove\n")
    for name in ("Binaries", "Intermediate", "Saved", "DerivedDataCache", ".git"):
        put(dual["source"], f"{name}/ignore.txt", b"ignore")
    before = snapshot(dual["control"].parent)
    config = deploy.load_deploy_config(dual["control"])
    diff = deploy.build_diff(config)
    assert {entry["path"]: entry["status"] for entry in diff["files"]} == {
        "changed.txt": "modified", "same.txt": "identical", "binary.bin": "modified",
        "added.txt": "added", "removed.txt": "removed"}
    text = deploy.render_diff(diff)
    assert "--- a/changed.txt" in text and "+++ b/changed.txt" in text and "@@" in text
    assert "Binary files differ" in text and "\x00" not in text
    assert "@@" not in deploy.render_diff(diff, stat_only=True)
    result = cli(dual, "diff", "--json")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == diff
    assert snapshot(dual["control"].parent) == before
    print("[VERIFY] VC-001/VC-002: four_classes=true eol_identical=true unified=true writes=0")


def test_diff_unified_normalizes_context_line_endings(dual):
    put(dual["mirror"], "context.txt", b"context\r\nold\r\nend\r\n")
    put(dual["source"], "context.txt", b"context\nnew\nend\n")
    diff = deploy.build_diff(deploy.load_deploy_config(dual["control"]))
    text = deploy.render_diff(diff)
    assert " context\n-old\n+new\n end\n" in text
    assert "\r" not in text


@pytest.mark.parametrize("case", ["single", "missing_target", "missing_config", "source_root", "mirror_root", "traversal", "absolute", "windows_absolute", "include_escape", "include_absolute", "missing_source", "missing_mirror", "engine", "unconfigured", "missing_toolchain", "overlap"])
def test_diff_invalid_config_exit_one_zero_writes(dual, case):
    target = dual["control"] / ".agenticdoc/target.yml"
    if case == "single":
        target.write_text("active: single\n", encoding="utf-8")
    elif case == "missing_target":
        target.unlink()
    elif case == "missing_config":
        (dual["control"] / ".mw/ue-deploy.json").unlink()
    elif case == "source_root":
        configure(dual, source=".")
    elif case == "mirror_root":
        configure(dual, mirror=".")
    elif case == "traversal":
        configure(dual, source="../game/Plugins/Sample")
    elif case == "absolute":
        configure(dual, source=str(dual["source"]))
    elif case == "windows_absolute":
        configure(dual, mirror="C:\\bad")
    elif case == "include_escape":
        configure(dual, include=["../escape"])
    elif case == "include_absolute":
        configure(dual, include=["/escape"])
    elif case == "missing_source":
        dual["source"].rmdir()
    elif case == "missing_mirror":
        dual["mirror"].rmdir()
    elif case == "engine":
        target.write_text(target.read_text(encoding="utf-8").replace(str(dual["engine"]), str(dual["mirror"])), encoding="utf-8")
    elif case == "unconfigured":
        target.write_text("\n".join(target.read_text(encoding="utf-8").splitlines()[:-2]) + "\n", encoding="utf-8")
    elif case == "missing_toolchain":
        configure(dual, toolchain=None)
    elif case == "overlap":
        target.write_text(target.read_text(encoding="utf-8").replace(str(dual["game"]), str(dual["control"])), encoding="utf-8")
    before = snapshot(dual["control"].parent)
    result = cli(dual, "diff", "--json")
    assert result.returncode == 1, result.stdout
    assert "Error:" in result.stderr
    if case == "unconfigured":
        assert "configured: none" in result.stderr
    assert snapshot(dual["control"].parent) == before
    print(f"[VERIFY] VC-001/VC-006: invalid={case} rc=1 writes=0")


def test_diff_include_and_cl_missing_are_readonly(dual):
    put(dual["source"], "Source/yes.txt", b"yes")
    put(dual["source"], "Docs/no.txt", b"no")
    configure(dual, include=["Source"])
    config = deploy.load_deploy_config(dual["control"])
    p4 = FakeP4()
    before = snapshot(dual["control"].parent)
    diff = deploy.build_diff(config, check_cl=True, runner=p4)
    assert diff["cl_missing"] == ["Source/yes.txt"]
    p4.opened[os.path.normcase(str(dual["mirror"] / "Source/yes.txt"))] = "add"
    assert deploy.build_diff(config, check_cl=True, runner=p4)["cl_missing"] == []
    assert all(call[1:5] == ["-ztag", "opened", "-c", "1234"] for call in p4.calls)
    assert snapshot(dual["control"].parent) == before
    print("[VERIFY] VC-003: cl_missing_detected=true readonly=true")


def test_plan_freezes_config_and_files_history_empty_and_limit(dual, capsys):
    put(dual["source"], "file.txt", b"new")
    before = snapshot(dual["game"])
    result = cli(dual, "history", "--json")
    assert result.returncode == 0 and json.loads(result.stdout) == []
    assert not (dual["control"] / ".mw/ue-deploy").exists()
    result = cli(dual, "plan", "--json")
    assert result.returncode == 0, result.stderr
    response = json.loads(result.stdout)
    config = deploy.load_deploy_config(dual["control"])
    plan = deploy.load_plan(config, response["plan_id"])
    assert plan == response["plan"]
    assert plan["diff_sha256"] == deploy._digest(plan)
    assert plan["cl"] == "1234" and plan["toolchain"] == "ping" and plan["created_at"]
    assert snapshot(dual["game"]) == before
    for i in range(3):
        deploy.append_history(dual["control"], {"id": str(i), "verdict": "failed"})
    assert mw.cmd_ue_deploy(args(dual, "history", limit=2)) == 0
    assert [row["id"] for row in json.loads(capsys.readouterr().out)] == ["1", "2"]
    assert mw.cmd_ue_deploy(args(dual, "history", limit=0)) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert mw.cmd_ue_deploy(args(dual, "history", limit=-1)) == 1
    print("[VERIFY] VC-004/VC-005: frozen=true mirror_writes=0 history=true")


@pytest.mark.parametrize("field", ["toolchain", "created_at", "files", "roots", "cl", "include"])
def test_plan_manual_edit_refused_before_execute(dual, field):
    config, plan = planned(dual)
    path = dual["control"] / ".mw/ue-deploy" / plan["id"] / "plan.json"
    plan[field] = "tampered"
    path.write_text(json.dumps(plan), encoding="utf-8")
    before = snapshot(dual["game"])
    with pytest.raises(deploy.DeployError, match="diff_sha256"):
        deploy.execute_plan(config, plan["id"], runner=FakeP4())
    assert snapshot(dual["game"]) == before
    assert not path.with_name("run").exists()


@pytest.mark.parametrize("case", ["expired", "future", "naive", "duplicate", "invalid_status", "escape", "config_drift"])
def test_plan_validates_timestamp_manifest_and_current_config(dual, case):
    config, plan = planned(dual)
    if case == "expired":
        plan["created_at"] = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    elif case == "future":
        plan["created_at"] = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    elif case == "naive":
        plan["created_at"] = "2026-01-01T00:00:00"
    elif case == "duplicate":
        plan["files"].append(plan["files"][0])
    elif case == "invalid_status":
        plan["files"][0]["status"] = "identical"
    elif case == "escape":
        plan["files"][0]["path"] = "../outside"
    else:
        config["cl"] = "5678"
    plan["diff_sha256"] = deploy._digest(plan)
    path = dual["control"] / ".mw/ue-deploy" / plan["id"] / "plan.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    with pytest.raises(deploy.DeployError):
        deploy.load_plan(config, plan["id"])


def test_execute_success_backup_atomic_readback_p4_real_toolchain_and_history(dual, monkeypatch):
    config, plan = planned(dual)
    p4 = FakeP4()
    replace = os.replace
    replacements = []
    def observed_replace(src, dst):
        assert Path(src).parent == Path(dst).parent
        replacements.append((src, dst))
        replace(src, dst)
    monkeypatch.setattr(deploy.os, "replace", observed_replace)
    result = deploy.execute_plan(config, plan["id"], runner=p4)
    assert result["verdict"] == "success" and result["cl_coverage"] == 2
    assert len(replacements) == 2
    assert (dual["mirror"] / "changed.txt").read_bytes() == b"new\n"
    directory = dual["control"] / ".mw/ue-deploy" / plan["id"]
    assert (directory / "before/changed.txt").read_bytes() == b"old\r\n"
    assert not (directory / "before/nested/added.txt").exists()
    assert not list(dual["mirror"].rglob(".ue-deploy-*"))
    assert [call[1] for call in p4.calls] == ["edit", "reopen", "add", "reopen", "-ztag", "-ztag"]
    evidence = Path(result["toolchain_evidence"])
    assert evidence.is_relative_to(directory / "run/toolchain")
    meta = json.loads((evidence / "meta.json").read_text(encoding="utf-8"))
    assert meta["ok"] is True and meta["watched_drift_count"] == 0
    assert len(meta["watched"]) == 4
    assert "toolchain-ok" in (evidence / "run.log").read_text(encoding="utf-8")
    assert history(dual) == [result]
    assert not (directory.parent / "execute.lock").exists()
    with pytest.raises(OSError):
        deploy.execute_plan(config, plan["id"], runner=p4)
    print("[VERIFY] VC-008/VC-009/VC-010/VC-011: backup=true atomic=true readback=true cl=2 toolchain=true history=success")


def test_execute_cli_json_real_entry_and_injected_p4(dual, monkeypatch, capsys):
    config, plan = planned(dual)
    p4 = FakeP4()
    real = deploy.run_p4
    def injected(argv, *, cwd, runner=None):
        return real(argv, cwd=cwd, runner=p4)
    monkeypatch.setattr(deploy, "run_p4", injected)
    assert mw.cmd_ue_deploy(args(dual, "execute", plan=plan["id"])) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["verdict"] == "success"
    assert "SampleEditor" in captured.err
    assert all("submit" not in command for command in p4.calls)
    print("[VERIFY] VC-018: CLI_execute=true hermetic=true")


@pytest.mark.parametrize("where", ["source", "mirror", "new_file", "missing_file"])
def test_execute_drift_refuses_before_backup_or_p4(dual, where):
    config, plan = planned(dual)
    if where in {"source", "mirror"}:
        put(dual[where], "changed.txt", b"unexpected")
    elif where == "new_file":
        put(dual["source"], "other.txt", b"other")
    else:
        (dual["mirror"] / "changed.txt").unlink()
    before = snapshot(dual["game"])
    p4 = FakeP4()
    with pytest.raises(deploy.DeployError, match="drift"):
        deploy.execute_plan(config, plan["id"], runner=p4)
    assert snapshot(dual["game"]) == before and not p4.calls
    assert history(dual)[-1]["verdict"] == "failed"
    assert not (dual["control"] / ".mw/ue-deploy" / plan["id"] / "before").exists()
    print(f"[VERIFY] VC-006/VC-007: drift={where} refused=true mirror_writes=0")


def test_execute_readback_mismatch_stops_before_p4_and_toolchain(dual, monkeypatch):
    config, plan = planned(dual)
    original = os.replace
    def corrupt(src, dst):
        original(src, dst)
        Path(dst).write_bytes(b"corrupted readback")
    monkeypatch.setattr(deploy.os, "replace", corrupt)
    p4 = FakeP4()
    with pytest.raises(deploy.DeployError, match="readback mismatch"):
        deploy.execute_plan(config, plan["id"], runner=p4)
    assert not p4.calls
    assert history(dual)[-1]["verdict"] == "failed"
    assert not (dual["mirror"] / "nested/added.txt").exists()
    print("[VERIFY] VC-008: readback_mismatch=true stopped=true")


@pytest.mark.parametrize("case", ["coverage", "edit", "add", "reopen", "opened"])
def test_execute_p4_failure_never_verifies_or_succeeds(dual, case):
    config, plan = planned(dual)
    p4 = FakeP4(missing=case == "coverage", fail=None if case == "coverage" else case)
    def never(_args):
        pytest.fail("toolchain must not run after P4 failure")
    with pytest.raises(deploy.DeployError, match="CL coverage|P4"):
        deploy.execute_plan(config, plan["id"], runner=p4, toolchain_runner=never)
    assert history(dual)[-1]["verdict"] == "failed"
    assert all("submit" not in argv for argv in p4.calls)
    print(f"[VERIFY] VC-009: failure={case} history=failed")


@pytest.mark.parametrize("script, expected", [
    ("import sys; sys.exit(2)", "exit_code"),
    ("print('x.cpp(1): error C2039: failure')", "error_line_count"),
    ("open(r'{game}/Plugins/Sample/changed.txt','a').write('drift')", "watched_drift_count"),
])
def test_execute_real_toolchain_nonzero_signature_watch_drift(dual, script, expected, capsys):
    set_command(dual, script)
    config, plan = planned(dual)
    with pytest.raises(deploy.DeployError, match="ue-toolchain run failed"):
        deploy.execute_plan(config, plan["id"], runner=FakeP4(), toolchain_runner=mw.cmd_toolchain)
    row = history(dual)[-1]
    assert row["verdict"] == "failed"
    metas = list(Path(row["run_dir"]).glob("toolchain/*/meta.json"))
    meta = json.loads(metas[0].read_text(encoding="utf-8"))
    assert meta[expected] > 0 and meta["ok"] is False
    assert "就绪" not in capsys.readouterr().out
    print(f"[VERIFY] VC-010/VC-011: failure={expected} rc=1 history=failed")


def test_execute_toolchain_targets_failure_and_missing_evidence(dual):
    config, plan = planned(dual)
    calls = []
    def unavailable(args):
        calls.append(args.toolchain_action)
        return 1
    with pytest.raises(deploy.DeployError, match="targets failed"):
        deploy.execute_plan(config, plan["id"], runner=FakeP4(), toolchain_runner=unavailable)
    assert calls == ["targets"]
    plan = deploy.make_plan(config)
    with pytest.raises(deploy.DeployError, match="verification record"):
        deploy.execute_plan(config, plan["id"], runner=FakeP4(), toolchain_runner=lambda args: 0)
    assert all(row["verdict"] == "failed" for row in history(dual))


@pytest.mark.parametrize("baseline", ["absent", "failed", "foreign", "wrong_hash"])
def test_execute_reconcile_requires_matching_successful_baseline(dual, baseline):
    config, plan = planned(dual)
    put(dual["mirror"], "changed.txt", b"external")
    row = {"id": "baseline", "verdict": "success", "roots": config["roots"], "files": []}
    if baseline == "failed":
        row["verdict"] = "failed"
    elif baseline == "foreign":
        row["roots"] = {}
    if baseline != "absent":
        deploy.append_history(dual["control"], row)
    before = snapshot(dual["game"])
    with pytest.raises(deploy.DeployError, match="reconcile"):
        deploy.execute_plan(config, plan["id"], runner=FakeP4(), reconcile_from="baseline")
    assert snapshot(dual["game"]) == before
    assert history(dual)[-1]["verdict"] == "failed"


def test_execute_reconcile_success_uses_actual_tool_history_and_backup(dual):
    config, stale_plan = planned(dual)
    put(dual["source"], "changed.txt", b"intermediate\n")
    intermediate = deploy.make_plan(config)
    result = deploy.execute_plan(config, intermediate["id"], runner=FakeP4(), toolchain_runner=mw.cmd_toolchain)
    put(dual["source"], "changed.txt", b"new\n")
    final = deploy.execute_plan(config, stale_plan["id"], runner=FakeP4(),
                                reconcile_from=result["id"], toolchain_runner=mw.cmd_toolchain)
    assert final["verdict"] == "success"
    backup = dual["control"] / ".mw/ue-deploy" / stale_plan["id"] / "before/changed.txt"
    assert backup.read_bytes() == b"intermediate\n"
    assert (dual["mirror"] / "changed.txt").read_bytes() == b"new\n"
    print("[VERIFY] VC-007: successful_history_baseline=true backup_actual=true")


def test_execute_removed_requires_preopened_delete_and_tracks_cl(dual):
    put(dual["mirror"], "removed.txt", b"old")
    config = deploy.load_deploy_config(dual["control"])
    plan = deploy.make_plan(config)
    with pytest.raises(deploy.DeployError, match="already be opened for delete"):
        deploy.execute_plan(config, plan["id"], runner=FakeP4())
    assert (dual["mirror"] / "removed.txt").read_bytes() == b"old"
    plan = deploy.make_plan(config)
    p4 = FakeP4()
    p4.opened[os.path.normcase(str(dual["mirror"] / "removed.txt"))] = "delete"
    result = deploy.execute_plan(config, plan["id"], runner=p4, toolchain_runner=mw.cmd_toolchain)
    assert result["verdict"] == "success" and result["cl_coverage"] == 1
    assert not (dual["mirror"] / "removed.txt").exists()
    assert all(argv[1] == "-ztag" for argv in p4.calls)


def test_execute_auto_creates_pending_cl_reuses_at_execute_and_enforces_lock(dual):
    configure(dual, cl=None)
    config, plan = planned(dual)
    assert plan["cl"] is None

    # 1) No CL -> auto-creates a pending CL via `p4 change -i` (never submits)
    p4 = FakeP4(created_cl="9001")
    cfg_desc = deploy.load_deploy_config(dual["control"], cl_desc="feat: sample deploy")
    result = deploy.execute_plan(cfg_desc, plan["id"], runner=p4, toolchain_runner=mw.cmd_toolchain)
    assert result["verdict"] == "success" and result["cl"] == "9001" and result["cl_created"] is True
    assert result["cl_coverage"] == 2
    assert p4.calls[0] == ["p4", "change", "-i"]
    assert "feat: sample deploy" in p4.specs[0]

    # 2) Plan with cl=None allows passing --cl at execute time without re-planning
    put(dual["source"], "changed.txt", b"v2\n")
    plan2 = deploy.make_plan(deploy.load_deploy_config(dual["control"]))
    assert plan2["cl"] is None
    p4_reuse = FakeP4()
    cfg_reuse = deploy.load_deploy_config(dual["control"], cl="4321")
    res_reuse = deploy.execute_plan(cfg_reuse, plan2["id"], runner=p4_reuse, toolchain_runner=mw.cmd_toolchain)
    assert res_reuse["verdict"] == "success" and res_reuse["cl"] == "4321" and res_reuse["cl_created"] is False
    assert all(call[1] != "change" for call in p4_reuse.calls)

    # 3) Removed file with cl=None fails closed before creating any CL or touching mirror
    put(dual["mirror"], "orphan.txt", b"old\n")
    plan_rm = deploy.make_plan(deploy.load_deploy_config(dual["control"]))
    p4_rm = FakeP4()
    with pytest.raises(deploy.DeployError, match="removed files require an existing CL"):
        deploy.execute_plan(deploy.load_deploy_config(dual["control"]), plan_rm["id"], runner=p4_rm)
    assert not p4_rm.calls and (dual["mirror"] / "orphan.txt").exists()
    (dual["mirror"] / "orphan.txt").unlink()

    # 4) Closed P4 command table rejects non-`-i` change commands
    with pytest.raises(deploy.DeployError, match="p4 change -i"):
        deploy.run_p4(["change", "-d", "9001"], cwd=dual["game"], runner=FakeP4())

    # 5) Project execute.lock prevents concurrent deployments
    configure(dual, cl="1234")
    config = deploy.load_deploy_config(dual["control"])
    plan_lock = deploy.make_plan(config)
    before = snapshot(dual["game"])
    lock = dual["control"] / ".mw/ue-deploy/execute.lock"
    lock.write_text("another deployment", encoding="utf-8")
    with pytest.raises(deploy.DeployError):
        deploy.execute_plan(config, plan_lock["id"], runner=FakeP4())
    assert lock.read_text(encoding="utf-8") == "another deployment"
    assert snapshot(dual["game"]) == before


def test_plan_path_ids_and_closed_p4_commands(dual):
    config = deploy.load_deploy_config(dual["control"])
    for plan_id in ("../outside", "C:\\outside", "x", "", None):
        with pytest.raises(deploy.DeployError):
            deploy.load_plan(config, plan_id)
    p4 = FakeP4()
    with pytest.raises(deploy.DeployError, match="not allowed"):
        deploy.run_p4(["sync"], cwd=dual["game"], runner=p4)
    assert not p4.calls


def make_link(link, target):
    if os.name == "nt":
        result = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                                capture_output=True, check=False)
        assert result.returncode == 0, result.stderr
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("case", ["source", "mirror", "include", "nested", "state"])
def test_diff_linked_paths_fail_closed_zero_writes(dual, case):
    outside = dual["control"].parent / "outside"
    outside.mkdir()
    put(outside, "untouched.txt", b"outside")
    if case == "source":
        make_link(dual["control"] / "linked", outside)
        configure(dual, source="linked")
    elif case == "mirror":
        make_link(dual["game"] / "linked", dual["engine"])
        configure(dual, mirror="linked")
    elif case == "include":
        make_link(dual["source"] / "linked", outside)
        configure(dual, include=["linked"])
    elif case == "nested":
        safe = dual["source"] / "safe"
        safe.mkdir()
        make_link(dual["source"] / "linked", safe)
    else:
        make_link(dual["control"] / ".mw/ue-deploy", outside)
    before = snapshot(dual["control"].parent)
    result = cli(dual, "diff", "--json")
    assert result.returncode == 1, result.stdout
    assert snapshot(dual["control"].parent) == before
    print(f"[VERIFY] VC-006: linked={case} refused=true writes=0")


@pytest.mark.parametrize("case", ["exit", "errors", "drift", "not_ok", "log_error", "configured_none", "missing_artifact", "invalid_meta", "new_file"])
def test_execute_rejects_bad_verification_evidence_even_when_runner_returns_zero(dual, case):
    config, plan = planned(dual)
    calls = []
    def fake(args):
        calls.append(args.toolchain_action)
        if args.toolchain_action == "targets":
            return 0
        assert args.name == "ping" and len(args.watch) == 4
        output = Path(args.out) / "fake-run"
        output.mkdir(parents=True)
        meta = {"ok": True, "exit_code": 0, "error_line_count": 0, "watched_drift_count": 0}
        if case == "exit":
            meta["exit_code"] = 2
        elif case == "errors":
            meta["error_line_count"] = 1
        elif case == "drift":
            meta["watched_drift_count"] = 1
        elif case == "not_ok":
            meta["ok"] = False
        elif case == "invalid_meta":
            meta = []
        for filename, value in {"cmd.txt": "fake", "run.log": "fake-ok", "exit.txt": "0", "errors.txt": ""}.items():
            (output / filename).write_text(value, encoding="utf-8")
        if case == "log_error":
            (output / "run.log").write_text("x.cpp: LNK2001", encoding="utf-8")
        elif case == "configured_none":
            (output / "run.log").write_text("configured: none", encoding="utf-8")
        elif case == "missing_artifact":
            (output / "cmd.txt").unlink()
        elif case == "new_file":
            put(dual["source"], "surprise.txt", b"new source during build")
        (output / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        return 0
    with pytest.raises(deploy.DeployError):
        deploy.execute_plan(config, plan["id"], runner=FakeP4(), toolchain_runner=fake)
    assert calls == ["targets", "run"]
    assert history(dual)[-1]["verdict"] == "failed"
    print(f"[VERIFY] VC-010/VC-011: bad_evidence={case} refused=true")


def test_execute_backup_failure_stops_before_writes(dual, monkeypatch):
    config, plan = planned(dual)
    before = snapshot(dual["game"])
    def unavailable(*_args, **_kwargs):
        raise OSError("backup storage unavailable")
    monkeypatch.setattr(deploy.shutil, "copy2", unavailable)
    p4 = FakeP4()
    with pytest.raises(deploy.DeployError, match="backup storage unavailable"):
        deploy.execute_plan(config, plan["id"], runner=p4)
    assert snapshot(dual["game"]) == before and not p4.calls
    assert history(dual)[-1]["verdict"] == "failed"


def test_execute_mid_validation_cancel_records_failure_and_releases_lock(dual):
    config, plan = planned(dual)
    def cancelled(args):
        if args.toolchain_action == "run":
            raise KeyboardInterrupt()
        return 0
    with pytest.raises(deploy.DeployError, match="interrupted"):
        deploy.execute_plan(config, plan["id"], runner=FakeP4(), toolchain_runner=cancelled)
    assert history(dual)[-1]["verdict"] == "failed"
    assert not (dual["control"] / ".mw/ue-deploy/execute.lock").exists()
    print("[VERIFY] VC-011: cancelled=true history=failed lock_released=true")


def _set_target_vcs(dual, vcs_line: str | None):
    target = dual["control"] / ".agenticdoc/target.yml"
    lines = [line for line in target.read_text(encoding="utf-8").splitlines() if not line.startswith("vcs:")]
    if vcs_line is not None:
        lines.insert(3, f"vcs: {vcs_line}")
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _init_git_repo(repo: Path, branch: str = "main"):
    def git(*argv):
        res = subprocess.run(["git", *argv], cwd=str(repo), capture_output=True, text=True, check=False)
        assert res.returncode == 0, f"git {argv} failed: {res.stderr or res.stdout}"
        return res.stdout
    git("init", "-b", branch)
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test User")
    git("add", "-A")
    git("commit", "-m", "initial")
    return git


def test_vcs_follows_target_yml_and_mw_target_vcs_updates_in_place(dual):
    # Default when target.yml omits vcs -> p4
    _set_target_vcs(dual, None)
    assert deploy.load_deploy_config(dual["control"])["vcs"] == "p4"

    # mw target vcs switches v1 target.yml in-place while preserving game/engine/toolchain
    res = subprocess.run(
        [sys.executable, "-X", "utf8", str(Path(mw.__file__)), "target", "vcs", "local", "--project", str(dual["control"])],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )
    assert res.returncode == 0, res.stderr
    cfg = deploy.load_deploy_config(dual["control"])
    assert cfg["vcs"] == "none" and cfg["cl"] is None and cfg["toolchain"] == "ping"
    assert Path(cfg["roots"]["game"]) == Path(os.path.normcase(os.path.realpath(dual["game"])))

    # mw target vcs (no value) prints current vcs
    res_show = subprocess.run(
        [sys.executable, "-X", "utf8", str(Path(mw.__file__)), "target", "vcs", "--project", str(dual["control"])],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )
    assert res_show.returncode == 0 and "vcs: none" in res_show.stdout

    # v2 target.yml: mw target vcs updates only dual.vcs, preserving comments and toolchain
    target_yml = dual["control"] / ".agenticdoc/target.yml"
    target_yml.write_text(
        f"active: dual\ndual:\n  # keep comment\n  game: '{dual['game']}'\n  engine: '{dual['engine']}'\n"
        f"  toolchain:\n    ping: '\"{sys.executable}\" -c \"print(1)\"'\n",
        encoding="utf-8",
    )
    res_v2 = subprocess.run(
        [sys.executable, "-X", "utf8", str(Path(mw.__file__)), "target", "vcs", "git", "--project", str(dual["control"])],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )
    assert res_v2.returncode == 0, res_v2.stderr
    v2_text = target_yml.read_text(encoding="utf-8")
    assert "# keep comment" in v2_text and "  vcs: git" in v2_text
    assert deploy.load_deploy_config(dual["control"])["vcs"] == "git"

    # ue-deploy.json vcs is rejected (VCS lives in target.yml)
    configure(dual, vcs="none")
    with pytest.raises(deploy.DeployError, match="target.yml"):
        deploy.load_deploy_config(dual["control"])
    configure(dual, vcs=None)

    # Cross-mode flag rejections (using mw target vcs on the v2 target.yml)
    def set_vcs_cli(val):
        r = subprocess.run(
            [sys.executable, "-X", "utf8", str(Path(mw.__file__)), "target", "vcs", val, "--project", str(dual["control"])],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        assert r.returncode == 0, r.stderr

    set_vcs_cli("none")
    with pytest.raises(deploy.DeployError, match="--cl is only valid in p4"):
        deploy.load_deploy_config(dual["control"], cl="1234")
    with pytest.raises(deploy.DeployError, match="--cl-desc is only valid in p4"):
        deploy.load_deploy_config(dual["control"], cl_desc="desc")
    with pytest.raises(deploy.DeployError, match="--stage is only valid in git"):
        deploy.load_deploy_config(dual["control"], stage=True)
    set_vcs_cli("p4")
    with pytest.raises(deploy.DeployError, match="--branch is only valid in git"):
        deploy.load_deploy_config(dual["control"], branch="main")
    set_vcs_cli("git")
    with pytest.raises(deploy.DeployError, match="valid git branch"):
        deploy.load_deploy_config(dual["control"], branch="-bad")
    with pytest.raises(deploy.DeployError, match="valid git branch"):
        deploy.load_deploy_config(dual["control"], branch="HEAD")


def test_local_isolation_mode_executes_without_vcs_commands(dual):
    _set_target_vcs(dual, "none")
    configure(dual, cl=None)
    put(dual["source"], "changed.txt", b"new\n")
    put(dual["mirror"], "changed.txt", b"old\r\n")
    put(dual["source"], "nested/added.txt", b"added\n")
    put(dual["mirror"], "removed.txt", b"gone\n")

    def forbid_vcs(*_args, **_kwargs):
        pytest.fail("no external VCS command may run in none/local isolation mode")

    config = deploy.load_deploy_config(dual["control"])
    assert config["vcs"] == "none"
    plan = deploy.make_plan(config)
    assert plan["vcs"] == "none" and plan["cl"] is None
    result = deploy.execute_plan(config, plan["id"], runner=forbid_vcs, toolchain_runner=mw.cmd_toolchain)
    assert result["verdict"] == "success" and result["vcs"] == "none" and result["cl"] is None
    assert (dual["mirror"] / "changed.txt").read_bytes() == b"new\n"
    assert (dual["mirror"] / "nested/added.txt").read_bytes() == b"added\n"
    assert not (dual["mirror"] / "removed.txt").exists()
    assert (dual["control"] / ".mw/ue-deploy" / plan["id"] / "before/changed.txt").read_bytes() == b"old\r\n"
    assert (dual["control"] / ".mw/ue-deploy" / plan["id"] / "before/removed.txt").read_bytes() == b"gone\n"
    assert history(dual) == [result]


def test_local_isolation_cli_end_to_end(dual):
    _set_target_vcs(dual, "none")
    configure(dual, cl=None)
    put(dual["source"], "a.txt", b"hello\n")
    diff_res = cli(dual, "diff", "--json")
    assert diff_res.returncode == 0, diff_res.stderr
    assert json.loads(diff_res.stdout)["vcs"] == "none"
    plan_res = cli(dual, "plan", "--json")
    assert plan_res.returncode == 0, plan_res.stderr
    plan_id = json.loads(plan_res.stdout)["plan_id"]
    exec_res = cli(dual, "execute", "--plan", plan_id, "--json")
    assert exec_res.returncode == 0, exec_res.stderr
    rec = json.loads(exec_res.stdout)
    assert rec["verdict"] == "success" and rec["vcs"] == "none"


def test_git_closed_command_table_blocks_mutating_and_commit_commands(dual):
    for bad in (["commit", "-m", "x"], ["push"], ["reset", "--hard"], ["checkout", "."],
                ["clean", "-fd"], ["-c", "core.editor=x", "status"]):
        with pytest.raises(deploy.DeployError, match="Git command is not allowed"):
            deploy.run_git(bad, cwd=dual["game"])


def test_git_mode_unstaged_and_staged_never_commits(dual):
    _set_target_vcs(dual, "git")
    configure(dual, cl=None)
    put(dual["mirror"], "changed.txt", b"old\n")
    put(dual["mirror"], "removed.txt", b"remove-me\n")
    git = _init_git_repo(dual["game"], branch="dev/dual")
    head_before = git("rev-parse", "HEAD").strip()

    # 1) Unstaged execute with branch check
    put(dual["source"], "changed.txt", b"new\n")
    put(dual["source"], "added.txt", b"added\n")
    cfg = deploy.load_deploy_config(dual["control"], branch="dev/dual")
    plan = deploy.make_plan(cfg)
    result = deploy.execute_plan(cfg, plan["id"], toolchain_runner=mw.cmd_toolchain)
    assert result["verdict"] == "success" and result["vcs"] == "git"
    assert result["git_branch"] == "dev/dual" and result["git_staged"] is False and result["git_coverage"] == 3
    assert git("rev-parse", "HEAD").strip() == head_before  # never commits
    assert git("diff", "--cached", "--name-only").strip() == ""  # unstaged

    # 2) Staged execute (--stage) stages modified/added files without committing
    put(dual["source"], "changed.txt", b"newer\n")
    cfg_stage = deploy.load_deploy_config(dual["control"], branch="dev/dual", stage=True)
    plan_stage = deploy.make_plan(cfg_stage)
    result_stage = deploy.execute_plan(cfg_stage, plan_stage["id"], toolchain_runner=mw.cmd_toolchain)
    assert result_stage["verdict"] == "success" and result_stage["git_staged"] is True and result_stage["git_coverage"] == 1
    assert git("rev-parse", "HEAD").strip() == head_before  # still never commits
    assert "Plugins/Sample/changed.txt" in git("diff", "--cached", "--name-only")


def test_git_mode_refuses_non_repo_wrong_branch_and_gitignored_file(dual):
    _set_target_vcs(dual, "git")
    configure(dual, cl=None)
    put(dual["source"], "a.txt", b"hello\n")

    # Non-git directory fails before backup/write
    cfg = deploy.load_deploy_config(dual["control"])
    plan = deploy.make_plan(cfg)
    before = snapshot(dual["game"])
    with pytest.raises(deploy.DeployError, match="Git rev-parse failed|not inside a git"):
        deploy.execute_plan(cfg, plan["id"], toolchain_runner=mw.cmd_toolchain)
    assert snapshot(dual["game"]) == before
    assert not (dual["control"] / ".mw/ue-deploy" / plan["id"] / "before").exists()

    # Initialize git repo on 'main', request wrong branch -> fails before backup/write
    _init_git_repo(dual["game"], branch="main")
    cfg_wrong = deploy.load_deploy_config(dual["control"], branch="release")
    plan_wrong = deploy.make_plan(cfg_wrong)
    before = snapshot(dual["game"])
    with pytest.raises(deploy.DeployError, match="git branch mismatch"):
        deploy.execute_plan(cfg_wrong, plan_wrong["id"], toolchain_runner=mw.cmd_toolchain)
    assert snapshot(dual["game"]) == before
    assert not (dual["control"] / ".mw/ue-deploy" / plan_wrong["id"] / "before").exists()

    # Plan frozen with vcs=git cannot be executed after switching project target.yml to vcs=none
    _set_target_vcs(dual, "none")
    cfg_none = deploy.load_deploy_config(dual["control"])
    with pytest.raises(deploy.DeployError, match="plan vcs differs"):
        deploy.load_plan(cfg_none, plan_wrong["id"])

    # Gitignored deployed file fails coverage check
    _set_target_vcs(dual, "git")
    put(dual["game"], ".gitignore", b"*.ignored\n")
    put(dual["source"], "secret.ignored", b"hidden\n")
    cfg_ok = deploy.load_deploy_config(dual["control"], branch="main")
    plan_ign = deploy.make_plan(cfg_ok)
    with pytest.raises(deploy.DeployError, match="git coverage missing"):
        deploy.execute_plan(cfg_ok, plan_ign["id"], toolchain_runner=mw.cmd_toolchain)


def test_run_p4_auto_discovers_ancestor_p4config_without_overriding_explicit_env(tmp_path, monkeypatch):
    for var in ("P4CONFIG", "P4CLIENT", "P4USER", "P4PORT", "P4IGNORE"):
        monkeypatch.delenv(var, raising=False)

    workspace_parent = tmp_path / "Dark"
    game_dir = workspace_parent / "DarkGame"
    game_dir.mkdir(parents=True)

    captured: list[dict] = []

    def fake_runner(argv, **kwargs):
        captured.append(kwargs)
        return subprocess.CompletedProcess(argv, 0, stdout="Change 12345 created.\n", stderr="")

    # Without any p4config file, env is not injected.
    deploy.run_p4(["change", "-i"], cwd=game_dir, runner=fake_runner, stdin="Change: new\n")
    assert "env" not in captured[-1]

    # With ancestor p4config.txt, P4CONFIG and P4* entries are populated automatically.
    (workspace_parent / "p4config.txt").write_text(
        "P4PORT=ssl:example:1666\nP4USER=alice\nP4CLIENT=alice_ws\nP4IGNORE=.p4ignore\n",
        encoding="utf-8",
    )
    deploy.run_p4(["change", "-i"], cwd=game_dir, runner=fake_runner, stdin="Change: new\n")
    env1 = captured[-1]["env"]
    assert env1["P4CONFIG"] == "p4config.txt"
    assert env1["P4PORT"] == "ssl:example:1666"
    assert env1["P4USER"] == "alice"
    assert env1["P4CLIENT"] == "alice_ws"

    # Explicit environment variables take precedence over p4config.txt.
    monkeypatch.setenv("P4CLIENT", "explicit_client")
    deploy.run_p4(["change", "-i"], cwd=game_dir, runner=fake_runner, stdin="Change: new\n")
    env2 = captured[-1]["env"]
    assert env2["P4CLIENT"] == "explicit_client"
    assert env2["P4USER"] == "alice"
