"""Tests for mw ue-verify, ue-build physical-target coordination, and ue-verify task type."""
from __future__ import annotations

import json
import os
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import launcher
import mw_common
import ue_build
import ue_verify
from autopilot import dispatch as autopilot_dispatch


def _make_dual_project(tmp_path: pathlib.Path, *, mode: str = "dual") -> tuple[pathlib.Path, pathlib.Path, pathlib.Path, pathlib.Path]:
    control = tmp_path / "control"
    game = tmp_path / "game"
    engine = tmp_path / "engine"
    uproject = game / "Demo.uproject"
    (control / ".agenticdoc").mkdir(parents=True)
    game.mkdir(parents=True)
    (engine / "Engine" / "Binaries" / "Win64").mkdir(parents=True)
    uproject.write_text("{}\n", encoding="utf-8")
    (engine / "Engine" / "Binaries" / "Win64" / "UnrealEditor.exe").write_bytes(b"exe")
    (engine / "Engine" / "Binaries" / "Win64" / "UnrealEditor-Cmd.exe").write_bytes(b"cmd")

    if mode == "dual":
        target_yml = (
            "mode: dual\n"
            f"game: '{game.as_posix()}'\n"
            f"engine: '{engine.as_posix()}'\n"
            f"uproject: '{uproject.as_posix()}'\n"
            "toolchain:\n"
            "  build_editor: 'echo ok'\n"
        )
    else:
        target_yml = "mode: single\n"
    (control / ".agenticdoc" / "target.yml").write_text(target_yml, encoding="utf-8")
    return control, game, engine, uproject


def test_automation_pass_and_artifacts(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(tmp_path / "builds"))
    monkeypatch.setenv(ue_build.ENV_UE_PHYS_DIR, str(tmp_path / "phys"))
    control, _game, _engine, _uproject = _make_dual_project(tmp_path)
    watched = control / "watched.cpp"
    watched.write_text("int x = 1;\r\n", encoding="utf-8")
    out_dir = tmp_path / "out_auto"

    captured_argv: list[str] = []

    def fake_exec(argv, cwd, timeout_sec, modal_titles, watcher_log):
        captured_argv.extend(argv)
        report_arg = next(a for a in argv if a.startswith("-ReportExportPath="))
        report_dir = pathlib.Path(report_arg.split("=", 1)[1])
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "index.json").write_text(
            json.dumps({"succeeded": 2, "succeededWithWarnings": 0, "failed": 0, "notRun": 0, "tests": []}),
            encoding="utf-8",
        )
        log_arg = next(a for a in argv if a.startswith("-abslog="))
        pathlib.Path(log_arg.split("=", 1)[1]).write_text("LogInit: Display: Done\n", encoding="utf-8")
        return {"pid": 123, "exit_code": 0, "timed_out": False, "seconds": 1.2, "stdout": ""}

    res = ue_verify.run_automation(
        control,
        "Project.Unit",
        out_dir,
        key="k1",
        watch=[str(watched)],
        exec_fn=fake_exec,
        editor_running_fn=lambda: False,
    )
    assert res["ok"] is True
    assert res["reason"] is None
    assert res["report"]["succeeded"] == 2
    assert "-NullRHI" in captured_argv
    assert any(a == "-ExecCmds=Automation RunTests Project.Unit; Quit" for a in captured_argv)
    for name in ("cmd.txt", "run.log", "exit.txt", "errors.txt", "verdict.json"):
        assert (out_dir / name).is_file()
    # Verify slot is released after completion.
    assert ue_build.active_verify_holder(str(_game), str(_engine)) is None


def test_automation_zero_tests_and_watch_drift_fail_closed(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(tmp_path / "builds"))
    monkeypatch.setenv(ue_build.ENV_UE_PHYS_DIR, str(tmp_path / "phys"))
    control, _game, _engine, _uproject = _make_dual_project(tmp_path)
    watched = control / "watched.cpp"
    watched.write_text("int x = 1;\n", encoding="utf-8")

    def fake_zero(argv, cwd, timeout_sec, modal_titles, watcher_log):
        report_arg = next(a for a in argv if a.startswith("-ReportExportPath="))
        report_dir = pathlib.Path(report_arg.split("=", 1)[1])
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "index.json").write_text(
            json.dumps({"succeeded": 0, "succeededWithWarnings": 0, "failed": 0, "notRun": 0, "tests": []}),
            encoding="utf-8",
        )
        log_arg = next(a for a in argv if a.startswith("-abslog="))
        pathlib.Path(log_arg.split("=", 1)[1]).write_text("LogInit: ok\n", encoding="utf-8")
        return {"pid": 124, "exit_code": 0, "timed_out": False, "seconds": 0.5, "stdout": ""}

    res_zero = ue_verify.run_automation(
        control,
        "NonExistent.Filter",
        tmp_path / "out_zero",
        exec_fn=fake_zero,
        editor_running_fn=lambda: False,
    )
    assert res_zero["ok"] is False
    assert res_zero["reason"] == "no-tests-matched"

    def fake_drift(argv, cwd, timeout_sec, modal_titles, watcher_log):
        watched.write_text("int x = 2;\n", encoding="utf-8")
        report_arg = next(a for a in argv if a.startswith("-ReportExportPath="))
        report_dir = pathlib.Path(report_arg.split("=", 1)[1])
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "index.json").write_text(
            json.dumps({"succeeded": 1, "failed": 0, "notRun": 0, "tests": []}),
            encoding="utf-8",
        )
        log_arg = next(a for a in argv if a.startswith("-abslog="))
        pathlib.Path(log_arg.split("=", 1)[1]).write_text("LogInit: ok\n", encoding="utf-8")
        return {"pid": 125, "exit_code": 0, "timed_out": False, "seconds": 0.5, "stdout": ""}

    res_drift = ue_verify.run_automation(
        control,
        "Project.Unit",
        tmp_path / "out_drift",
        watch=[str(watched)],
        exec_fn=fake_drift,
        editor_running_fn=lambda: False,
    )
    assert res_drift["ok"] is False
    assert res_drift["reason"] == "watch-drift"
    assert res_drift["watch_drifted"] == [str(watched.resolve())]


def test_editor_self_proof_and_dll_init_crash(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(tmp_path / "builds"))
    monkeypatch.setenv(ue_build.ENV_UE_PHYS_DIR, str(tmp_path / "phys"))
    control, _game, _engine, _uproject = _make_dual_project(tmp_path)
    driver = control / "driver.py"
    driver.write_text("print('hello')\n", encoding="utf-8")

    # Reject forbidden -ExecutePythonScript in extra_args.
    with pytest.raises(ue_verify.UeVerifyError, match="ExecutePythonScript"):
        ue_verify.run_editor(
            control,
            driver,
            tmp_path / "out_forbid",
            extra_args="-ExecutePythonScript=foo.py",
            editor_running_fn=lambda: False,
        )

    # Pass case: Cmd: PY == 1 and expected verify token present.
    def fake_ok(argv, cwd, timeout_sec, modal_titles, watcher_log):
        assert any(a == f"-ExecCmds=PY {driver.resolve()}" for a in argv)
        log_arg = next(a for a in argv if a.startswith("-abslog="))
        pathlib.Path(log_arg.split("=", 1)[1]).write_text(
            f"[2026.12.13]Cmd: PY {driver.resolve()}\n[VERIFY] VC-001: status=ok\n",
            encoding="utf-8",
        )
        return {"pid": 200, "exit_code": 0, "timed_out": False, "seconds": 2.0, "stdout": ""}

    res_ok = ue_verify.run_editor(
        control,
        driver,
        tmp_path / "out_ed_ok",
        expect_verify=["[VERIFY] VC-001: status=ok"],
        exec_fn=fake_ok,
        editor_running_fn=lambda: False,
    )
    assert res_ok["ok"] is True
    assert res_ok["cmd_py_count"] == 1

    # DLL init failure (0xC0000142) with no abslog created.
    def fake_dll_crash(argv, cwd, timeout_sec, modal_titles, watcher_log):
        return {"pid": 201, "exit_code": -1073741502, "timed_out": False, "seconds": 0.4, "stdout": ""}

    res_crash = ue_verify.run_editor(
        control,
        driver,
        tmp_path / "out_ed_crash",
        exec_fn=fake_dll_crash,
        editor_running_fn=lambda: False,
    )
    assert res_crash["ok"] is False
    assert res_crash["reason"] == "dll-init-failed"

    # Missing Cmd: PY fails closed even on exit 0.
    def fake_no_cmdpy(argv, cwd, timeout_sec, modal_titles, watcher_log):
        log_arg = next(a for a in argv if a.startswith("-abslog="))
        pathlib.Path(log_arg.split("=", 1)[1]).write_text("LogInit: booted without driver\n", encoding="utf-8")
        return {"pid": 202, "exit_code": 0, "timed_out": False, "seconds": 1.0, "stdout": ""}

    res_no_py = ue_verify.run_editor(
        control,
        driver,
        tmp_path / "out_ed_nopy",
        exec_fn=fake_no_cmdpy,
        editor_running_fn=lambda: False,
    )
    assert res_no_py["ok"] is False
    assert res_no_py["reason"] == "driver-not-executed:cmd_py=0"


def test_build_verify_mutual_exclusion_and_wait_build(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(tmp_path / "builds"))
    monkeypatch.setenv(ue_build.ENV_UE_PHYS_DIR, str(tmp_path / "phys"))
    control, game, engine, _uproject = _make_dual_project(tmp_path)

    # 1) ue-build respects active verify.json on the same physical target.
    sub = ue_build.submit_build(control, "k1", "build_editor", no_spawn=True)
    phys_dir = ue_build.phys_dir_for(str(game), str(engine))
    phys_dir.mkdir(parents=True, exist_ok=True)
    (phys_dir / "verify.json").write_text(
        json.dumps({"pid": os.getpid(), "mode": "editor", "key": "k2"}),
        encoding="utf-8",
    )
    done = ue_build.run_queue(
        pathlib.Path(sub["queue_dir"]),
        editor_running_fn=lambda: False,
        editor_wait_sec=0.05,
        editor_poll_sec=0.01,
        toolchain_exec_fn=lambda *a: {"ok": True, "exit_code": 0},
    )
    assert len(done) == 1
    assert done[0]["ok"] is False
    assert done[0]["reason"] == "verify-running"
    (phys_dir / "verify.json").unlink()

    # 2) ue-verify refuses when an active ue-build is running on the same physical target.
    sub2 = ue_build.submit_build(control, "k3", "build_editor", no_spawn=True)
    qfile = pathlib.Path(sub2["queue_dir"]) / "queue.json"
    qdata = json.loads(qfile.read_text(encoding="utf-8"))
    qdata["active"]["pid"] = os.getpid()
    qfile.write_text(json.dumps(qdata), encoding="utf-8")

    res_blocked = ue_verify.run_automation(
        control,
        "Project.Unit",
        tmp_path / "out_blocked",
        editor_running_fn=lambda: False,
    )
    assert res_blocked["ok"] is False
    assert str(res_blocked["reason"]).startswith("build-running:")

    # 3) --wait-build fails closed if build receipt ok=False.
    res_build_fail = ue_verify.run_automation(
        control,
        "Project.Unit",
        tmp_path / "out_bfail",
        key="k3",
        wait_build="build_editor",
        wait_build_fn=lambda *a, **kw: {"ok": False, "batch_id": "b-99", "exit_code": 6, "run_dir": "/tmp/r"},
        active_build_fn=lambda *a, **kw: None,
        editor_running_fn=lambda: False,
    )
    assert res_build_fail["ok"] is False
    assert res_build_fail["build_batch_id"] == "b-99"
    assert "build-failed" in str(res_build_fail["reason"])


def test_non_dual_mode_refused_and_task_type_registered(tmp_path: pathlib.Path) -> None:
    control, _game, _engine, _uproject = _make_dual_project(tmp_path, mode="single")
    with pytest.raises(ue_verify.UeVerifyError, match="requires dual mode"):
        ue_verify.get_verify_status(control)

    assert mw_common.TASK_TYPE_TO_ROLE["ue-verify"] == "review"
    assert "ue-verify" in launcher.DISPATCH_TYPE_VOCABULARY
    assert "ue-verify" in launcher.TYPES_WITHOUT_EXTRA_RULES
    reg = autopilot_dispatch.REGISTRY["ue-verify"]
    assert reg.tools == ("read", "find", "grep", "ls", "bash")
    assert "write" not in reg.tools
    assert "edit" not in reg.tools
    assert reg.conductor_dispatchable is False
