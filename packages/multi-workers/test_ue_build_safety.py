"""test_ue_build_safety.py - bounded execution deadline + frozen queue identity.

Covers mw-ue-build-preparation-safety T-001:
  * AC-001 / VC-001: a request's whole execution identity (--args, --timeout-sec,
    --prepare) is frozen inside the queue lock; identical requests merge, anything
    else is an explicit conflict and the queue file stays byte-identical. Covered
    for active, next and stale/expired recovery, plus the blocked queue state.
  * AC-002 / VC-002: --timeout-sec is a hard execution deadline for the command's
    own process tree (Job Object on win32), confirmed gone before the batch is
    released; normal exit codes are preserved and unrelated processes survive.
  * VC-003 prep seam: a --prepare request is refused *before* start (nothing is
    executed) and is not claimed as a safe export.

Covers mw-ue-build-preparation-safety T-003 (preparation admission, AC-003/AC-004):
  * a preparation request is refused before the queue is resolved, created, mutated
    or spawned - a real CLI sentinel proves the toolchain command never ran, an
    existing test queue stays byte-for-byte identical, and a legacy queue entry that
    still carries `prepare` is refused before any toolchain call;
  * `prepare` stays part of the frozen identity, so a preparation-flavoured request
    can never be merged into (or silently dropped from) a normal queued build;
  * both real entries (`ue-build submit`, `ue-toolchain run`) refuse it before their
    own run dir/spawn, including a command string that carries an action-graph
    export flag - presence of export text is a refusal trigger, never a proof.

Covers mw-ue-build-preparation-safety T-005 (deadline/identity/exit boundaries):
  * a completion is only accepted with evidence that it happened *inside* the
    deadline (the PM-owned short-child probe is a product regression here);
  * a frozen non-round deadline round-trips losslessly and two different positive
    deadlines never merge through a tolerance;
  * a missing/unknown own-tree exit fact blocks the successor batch, while a
    proven zero-start rejection stays distinguishable;
  * an unbounded (no --timeout-sec) run whose own descendants outlive the command
    is reported as a failure instead of a clean success.

Everything here uses temporary control/game/engine roots and fake toolchain
commands. No real UBT/Editor/Engine/Game path is touched.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import time

import pytest

MW_DIR = pathlib.Path(__file__).resolve().parent
if str(MW_DIR) not in sys.path:
    sys.path.insert(0, str(MW_DIR))

import ue_build  # noqa: E402
import ue_build_process  # noqa: E402

PY = sys.executable
MW_PY = MW_DIR / "mw.py"


# ── fixtures ────────────────────────────────────────────────────────────────

def _py(code: str) -> str:
    return f'"{PY}" -c "{code}"'


def _sentinel_command(sentinel: pathlib.Path) -> str:
    """A fake toolchain command that proves by its own write whether it ever ran."""
    path = str(sentinel).replace("\\", "/")
    return _py(f"import pathlib; pathlib.Path('{path}').write_text('ran')")


def _write_control(
    tmp_path: pathlib.Path,
    commands: dict[str, str],
    *,
    name: str = "ctrl",
) -> pathlib.Path:
    ctrl = tmp_path / name
    game = tmp_path / "Game"
    engine = tmp_path / "Engine"
    (ctrl / ".agenticdoc").mkdir(parents=True, exist_ok=True)
    game.mkdir(parents=True, exist_ok=True)
    engine.mkdir(parents=True, exist_ok=True)

    def q(text: str) -> str:
        return "'" + text.replace("'", "''") + "'"

    lines = [
        "active: dual",
        "dual:",
        f"  game: {q(str(game))}",
        f"  engine: {q(str(engine))}",
        "  toolchain:",
    ]
    for cmd_name, cmd in commands.items():
        lines.append(f"    {cmd_name}: {q(cmd)}")
    (ctrl / ".agenticdoc" / "target.yml").write_text(
        "\n".join(lines) + "\n", encoding="utf-8", newline="\n"
    )
    return ctrl


def _cli_env(broker: pathlib.Path) -> dict[str, str]:
    env = dict(os.environ)
    env[ue_build.ENV_UE_BUILD_DIR] = str(broker)
    env[ue_build.ENV_EDITOR_WAIT_SEC] = "0"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # Child processes keep their temp files next to the fixture, never in the
    # machine-wide TEMP the shared queue and other keys use.
    local_tmp = broker.parent / "child-temp"
    local_tmp.mkdir(parents=True, exist_ok=True)
    for name in ("TEMP", "TMP", "TMPDIR"):
        env[name] = str(local_tmp)
    return env


def _run_cli(args: list[str], env: dict[str, str], *, timeout: float = 180.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        [PY, "-B", str(MW_PY), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
        timeout=timeout,
    )


def _status(ctrl: pathlib.Path, env: dict[str, str], toolchain: str = "build_editor") -> dict:
    res = _run_cli(
        ["ue-build", "status", "--project", str(ctrl), "--toolchain", toolchain, "--json"],
        env,
    )
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def _wait_until(predicate, timeout: float = 30.0, interval: float = 0.1) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


# ── AC-001 / VC-001: frozen execution identity, explicit conflict ───────────

def test_conflicting_args_rejected_and_queue_untouched(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    broker = tmp_path / "broker"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker))
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})

    r1 = ue_build.submit_build(
        ctrl, "key-a", "build_editor", extra_args="-Foo",
        timeout_sec=30, pid_alive_fn=lambda pid: pid == 99999, spawn_fn=lambda _q: 99999,
    )
    assert r1["slot"] == "active"
    assert r1["args"] == "-Foo"
    assert r1["timeout_sec"] == 30.0
    queue_file = pathlib.Path(r1["queue_dir"]) / "queue.json"
    before = queue_file.read_bytes()

    with pytest.raises(ue_build.UeBuildConflict) as excinfo:
        ue_build.submit_build(
            ctrl, "key-b", "build_editor", extra_args="-Bar",
            timeout_sec=30, pid_alive_fn=lambda pid: pid == 99999, spawn_fn=lambda _q: 88888,
        )
    assert "execution-identity-conflict" in str(excinfo.value)
    assert excinfo.value.conflict["fields"] == ["args"]
    assert queue_file.read_bytes() == before

    # A different deadline is equally a conflict (the deadline is identity, not noise).
    with pytest.raises(ue_build.UeBuildConflict) as excinfo2:
        ue_build.submit_build(
            ctrl, "key-c", "build_editor", extra_args="-Foo",
            timeout_sec=5, pid_alive_fn=lambda pid: pid == 99999, spawn_fn=lambda _q: 88888,
        )
    assert excinfo2.value.conflict["fields"] == ["timeout_sec"]
    assert queue_file.read_bytes() == before

    # A preparation restriction is part of the identity too, but it is now refused
    # before the queue is even read: the preparation intent can never be lost into
    # the existing (normal) slot, and that slot stays byte-identical.
    with pytest.raises(ue_build.UeBuildPreparationUnsupported) as excinfo3:
        ue_build.submit_build(
            ctrl, "key-d", "build_editor", extra_args="-Foo",
            timeout_sec=30, prepare="export",
            pid_alive_fn=lambda pid: pid == 99999, spawn_fn=lambda _q: 88888,
        )
    assert "not supported" in str(excinfo3.value)
    assert excinfo3.value.requested == "export"
    assert queue_file.read_bytes() == before
    queued_active = json.loads(before.decode("utf-8"))["active"]
    assert queued_active["prepare"] is None
    assert queued_active["args"] == "-Foo"


def test_same_identity_coalesces_into_next(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    broker = tmp_path / "broker"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker))
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})

    r1 = ue_build.submit_build(
        ctrl, "key-a", "build_editor", extra_args="-Foo", timeout_sec=12.5,
        pid_alive_fn=lambda pid: pid == 99999, spawn_fn=lambda _q: 99999,
    )
    r2 = ue_build.submit_build(
        ctrl, "key-b", "build_editor", extra_args="-Foo", timeout_sec=12.5,
        pid_alive_fn=lambda pid: pid == 99999, spawn_fn=lambda _q: 88888,
    )
    assert r2["slot"] == "next"
    assert r2["next_keys"] == ["key-b"]
    assert r2["timeout_sec"] == 12.5


def test_stale_identity_conflict_then_same_identity_reclaim(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broker = tmp_path / "broker"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker))
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})

    r1 = ue_build.submit_build(
        ctrl, "key-a", "build_editor", extra_args="-Stale", timeout_sec=30,
        pid_alive_fn=lambda _pid: False, spawn_fn=lambda _q: 11111,
    )
    queue_file = pathlib.Path(r1["queue_dir"]) / "queue.json"
    before = queue_file.read_bytes()

    # Expired/dead slot: a differing identity must not silently replace its args.
    with pytest.raises(ue_build.UeBuildConflict) as excinfo:
        ue_build.submit_build(
            ctrl, "key-b", "build_editor", extra_args="-Fresh", timeout_sec=30,
            pid_alive_fn=lambda _pid: False, spawn_fn=lambda _q: 22222,
        )
    assert excinfo.value.conflict["slot"] == "active(stale)"
    assert "execution-identity-conflict" in str(excinfo.value)
    assert queue_file.read_bytes() == before

    # Same identity reclaims the dead batch's keys instead.
    r2 = ue_build.submit_build(
        ctrl, "key-b", "build_editor", extra_args="-Stale", timeout_sec=30,
        pid_alive_fn=lambda _pid: False, spawn_fn=lambda _q: 22222,
    )
    assert r2["slot"] == "active"
    assert r2["keys"] == ["key-a", "key-b"]
    assert r2["args"] == "-Stale"


@pytest.mark.parametrize("bad", [0, -1, "nan", "inf", float("nan"), float("inf"), "abc"])
def test_invalid_deadline_rejected_before_queue_write(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, bad
) -> None:
    broker = tmp_path / "broker"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker))
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})
    with pytest.raises(ue_build.UeBuildError):
        ue_build.submit_build(
            ctrl, "key-a", "build_editor", timeout_sec=bad,
            pid_alive_fn=lambda _pid: False, spawn_fn=lambda _q: assert_not_called(),
        )
    # Nothing was enqueued: no queue file under the broker at all.
    assert not list(broker.glob("*/queue.json"))


def assert_not_called():  # pragma: no cover - only reached on a regression
    raise AssertionError("spawn must not happen for a rejected request")


# ── VC-003 seam: preparation requests are refused before start ──────────────

def _legacy_prepare_queue(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, prepare_mode: str = "export"
) -> tuple[pathlib.Path, pathlib.Path]:
    """A queue.json as an older/foreign writer would leave it (prepare pinned)."""
    broker = tmp_path / "broker"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker))
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})
    r = ue_build.submit_build(
        ctrl, "key-prep", "build_editor", extra_args="-Foo", timeout_sec=30, no_spawn=True
    )
    queue_dir = pathlib.Path(r["queue_dir"])
    queue_file = queue_dir / "queue.json"
    state = json.loads(queue_file.read_text(encoding="utf-8"))
    state["active"]["prepare"] = prepare_mode
    queue_file.write_text(json.dumps(state, indent=2), encoding="utf-8", newline="\n")
    return ctrl, queue_dir


def test_prepare_submit_refused_before_queue_resolve_or_create(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal precedes the queue entirely: no broker/queue dir, no queue.json
    and no spawn attempt (a preparation request must never reach a runner)."""
    broker = tmp_path / "broker"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker))
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})

    with pytest.raises(ue_build.UeBuildPreparationUnsupported) as excinfo:
        ue_build.submit_build(
            ctrl, "key-prep", "build_editor", timeout_sec=30, prepare="export",
            spawn_fn=lambda _q: assert_not_called(),
        )
    assert "not supported" in str(excinfo.value)
    assert excinfo.value.requested == "export"
    assert not broker.exists(), "the queue broker must not even be created"
    assert not list(tmp_path.rglob("queue.json"))


def test_prepare_flag_stays_in_the_frozen_identity() -> None:
    """`prepare` is a frozen identity field, not a decoration on the request: it is
    preserved by normalization and any difference in it is an identity difference."""
    ident = ue_build.normalize_request_identity(
        extra_args=" -Foo ", timeout_sec=None, prepare=" export "
    )
    assert ident["prepare"] == "export"
    assert ident["args"] == "-Foo"
    plain = ue_build.normalize_request_identity(
        extra_args="-Foo", timeout_sec=None, prepare=None
    )
    assert plain["prepare"] is None
    assert ue_build._identity_diff(plain, ident) == ["prepare"]
    # Export text alone is never read as a safe preparation request.
    assert ue_build.preparation_flag_in("-WriteOutdatedActions=out.json") == "-WriteOutdatedActions"
    assert ue_build.preparation_flag_in("-MaxParallelActions=16") is None


def test_legacy_prepare_queue_entry_refused_before_any_execution(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Defence in depth for a queue.json written by an older/foreign writer: the
    runner still refuses it without calling the toolchain or creating a run dir."""
    ctrl, queue_dir = _legacy_prepare_queue(tmp_path, monkeypatch)
    called = False

    def should_not_run(*_args, **_kwargs):
        nonlocal called
        called = True
        return {"ok": True, "exit_code": 0}

    done = ue_build.run_queue(
        queue_dir,
        toolchain_exec_fn=should_not_run,
        editor_running_fn=lambda: False,
        pid_alive_fn=lambda _pid: False,
    )
    assert called is False
    assert len(done) == 1
    assert done[0]["ok"] is False
    assert done[0]["reason"] == "preparation-not-supported"
    assert done[0]["prepare"] == "export"
    assert done[0]["run_dir"] == ""
    assert not (queue_dir / "runs").exists()


# ── AC-002: unconfirmed tree exit blocks the queue (no success, no successor) ─

def test_unconfirmed_tree_cleanup_blocks_queue(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    broker = tmp_path / "broker"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker))
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})

    r = ue_build.submit_build(ctrl, "key-a", "build_editor", timeout_sec=1, no_spawn=True)

    def unconfirmed(*_args, **_kwargs):
        return {
            "ok": False,
            "exit_code": 124,
            "error_line_count": 0,
            "run_dir": "",
            "errors_file": None,
            "seconds": 1.0,
            "reason": "timeout-cleanup-unconfirmed",
            "timed_out": True,
            "cleanup_confirmed": False,
        }

    done = ue_build.run_queue(
        pathlib.Path(r["queue_dir"]),
        toolchain_exec_fn=unconfirmed,
        editor_running_fn=lambda: False,
        pid_alive_fn=lambda _pid: False,
    )
    assert len(done) == 1
    assert done[0]["ok"] is False
    assert done[0]["reason"] == "process-tree-exit-unconfirmed"
    assert done[0]["timed_out"] is True

    st = ue_build.get_status(ctrl, "build_editor")
    assert st["blocked"]["reason"] == "process-tree-exit-unconfirmed"
    with pytest.raises(ue_build.UeBuildError) as excinfo:
        ue_build.submit_build(ctrl, "key-b", "build_editor", timeout_sec=1, no_spawn=True)
    assert "queue blocked" in str(excinfo.value)


def test_deadline_forwarded_to_toolchain_exec(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    broker = tmp_path / "broker"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker))
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})
    r = ue_build.submit_build(ctrl, "key-a", "build_editor", timeout_sec=2.5, no_spawn=True)
    seen: dict = {}

    def record(project, toolchain, runs_dir, extra_args, watch, timeout_sec=None):
        seen["timeout_sec"] = timeout_sec
        return {"ok": True, "exit_code": 0, "error_line_count": 0, "run_dir": "",
                "errors_file": None, "seconds": 0.0, "reason": None,
                "timed_out": False, "cleanup_confirmed": True}

    done = ue_build.run_queue(
        pathlib.Path(r["queue_dir"]),
        toolchain_exec_fn=record,
        editor_running_fn=lambda: False,
        pid_alive_fn=lambda _pid: False,
    )
    assert seen["timeout_sec"] == 2.5
    assert done[0]["timeout_sec"] == 2.5
    assert done[0]["ok"] is True


# ── real CLI: ue-toolchain run --timeout-sec ────────────────────────────────

def _runs(ctrl: pathlib.Path) -> list[pathlib.Path]:
    parent = ctrl / ".mw" / "toolchain-runs"
    return [d for d in parent.iterdir() if d.is_dir()] if parent.is_dir() else []


def test_cli_toolchain_ok_and_nonzero_exit_codes(tmp_path: pathlib.Path) -> None:
    ctrl = _write_control(
        tmp_path,
        {"ok": _py("print('toolchain-ok')"), "fail": _py("import sys; sys.exit(3)")},
    )
    env = _cli_env(tmp_path / "broker")

    ok = _run_cli(["ue-toolchain", "run", "ok", "--project", str(ctrl), "--timeout-sec", "30", "--json"], env)
    assert ok.returncode == 0, ok.stderr
    ok_dir = _runs(ctrl)[0]
    ok_meta = json.loads((ok_dir / "meta.json").read_text(encoding="utf-8"))
    assert ok_meta["ok"] is True
    assert ok_meta["exit_code"] == 0
    assert ok_meta["timeout_sec"] == 30.0
    assert ok_meta["timed_out"] is False
    assert ok_meta["cleanup_confirmed"] is True
    assert (ok_dir / "exit.txt").read_text(encoding="utf-8").strip() == "0"
    assert "toolchain-ok" in (ok_dir / "run.log").read_text(encoding="utf-8")

    # Legacy unbounded call keeps working too (no --timeout-sec at all).
    legacy = _run_cli(["ue-toolchain", "run", "ok", "--project", str(ctrl)], env)
    assert legacy.returncode == 0, legacy.stderr

    fail = _run_cli(["ue-toolchain", "run", "fail", "--project", str(ctrl), "--timeout-sec", "30", "--json"], env)
    assert fail.returncode == 1
    fail_dir = [d for d in _runs(ctrl) if d.name.endswith("-fail")][0]
    fail_meta = json.loads((fail_dir / "meta.json").read_text(encoding="utf-8"))
    assert fail_meta["ok"] is False
    assert fail_meta["exit_code"] == 3  # the real toolchain exit code is preserved
    assert fail_meta["timed_out"] is False
    assert (fail_dir / "exit.txt").read_text(encoding="utf-8").strip() == "3"


def test_cli_invalid_deadline_rejected_pre_start(tmp_path: pathlib.Path) -> None:
    ctrl = _write_control(tmp_path, {"ok": _py("print('toolchain-ok')")})
    env = _cli_env(tmp_path / "broker")
    for bad in ("0", "-5", "nan", "inf"):
        res = _run_cli(
            ["ue-toolchain", "run", "ok", "--project", str(ctrl), "--timeout-sec", bad], env
        )
        assert res.returncode != 0, f"--timeout-sec {bad} was accepted"
        assert "--timeout-sec" in (res.stderr or ""), res.stderr
    # Refused before start: no run directory and no evidence artifacts exist.
    assert _runs(ctrl) == []


def test_cli_prepare_refused_pre_start(tmp_path: pathlib.Path) -> None:
    sentinel = tmp_path / "toolchain-prep.sentinel"
    ctrl = _write_control(tmp_path, {"ok": _sentinel_command(sentinel)})
    env = _cli_env(tmp_path / "broker")
    res = _run_cli(
        ["ue-toolchain", "run", "ok", "--project", str(ctrl), "--prepare", "export"], env
    )
    assert res.returncode != 0
    assert "not supported" in (res.stderr or "")
    assert "preparation-not-supported" in (res.stderr or "")
    # Nothing ran and nothing was created: the refusal precedes run dir and spawn.
    assert sentinel.exists() is False
    assert _runs(ctrl) == []


def test_cli_deadline_terminates_own_tree_only(tmp_path: pathlib.Path) -> None:
    """Early-exit parent + live grandchild: the deadline must kill and confirm
    exactly this run's tree, and must not touch an unrelated process."""
    tree_script = tmp_path / "fake_tree.py"
    tree_script.write_text(
        "import pathlib, subprocess, sys\n"
        "marker = pathlib.Path(sys.argv[1])\n"
        "child = ([sys.executable, '-c',\n"
        "          'import os, pathlib, sys, time; '\n"
        "          'pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); '\n"
        "          'time.sleep(45)', str(marker)])\n"
        "subprocess.Popen(child)\n"
        "print('parent-exited-early')\n",
        encoding="utf-8",
    )
    marker = tmp_path / "grandchild.pid"
    cmd = f'"{PY}" "{tree_script}" "{marker}"'
    ctrl = _write_control(tmp_path, {"tree": cmd})
    env = _cli_env(tmp_path / "broker")

    unrelated = subprocess.Popen([PY, "-c", "import time; time.sleep(40)"])
    try:
        started = time.monotonic()
        res = _run_cli(
            ["ue-toolchain", "run", "tree", "--project", str(ctrl), "--timeout-sec", "2", "--json"],
            env,
            timeout=120,
        )
        elapsed = time.monotonic() - started
        assert res.returncode == 1, res.stdout + res.stderr
        run_dir = _runs(ctrl)[0]
        meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
        assert meta["timed_out"] is True
        assert meta["exit_code"] == ue_build_process.TIMEOUT_EXIT_CODE
        assert meta["cleanup_confirmed"] is True
        assert meta["ok"] is False
        assert meta["reason"] == "timeout"
        assert meta["tree_cleanup"]["method"] == "job-object-terminate"
        assert meta["tree_cleanup"]["active_processes"] == 0
        assert elapsed < 60, f"deadline did not bound the run: {elapsed:.1f}s"
        # The grandchild really did start (so it existed to be killed) and is gone.
        assert marker.is_file(), "grandchild never started; the test proves nothing"
        grandchild_pid = int(marker.read_text(encoding="utf-8").strip())
        assert ue_build_process.is_pid_alive(grandchild_pid) is False
        # Unrelated process untouched.
        assert unrelated.poll() is None
    finally:
        unrelated.kill()
        unrelated.wait(timeout=10)


# ── real CLI: ue-build submit identity + deadline through the runner ────────

def test_cli_submit_conflict_blocks_slot_and_same_identity_coalesces(tmp_path: pathlib.Path) -> None:
    gate = tmp_path / "gate.txt"
    wait_script = tmp_path / "fake_build.py"
    wait_script.write_text(
        "import pathlib, sys, time\n"
        "gate = pathlib.Path(sys.argv[1])\n"
        "deadline = time.monotonic() + 60\n"
        "while not gate.exists() and time.monotonic() < deadline:\n"
        "    time.sleep(0.1)\n"
        "print('build-finished')\n",
        encoding="utf-8",
    )
    ctrl = _write_control(tmp_path, {"build_editor": f'"{PY}" "{wait_script}" "{gate}"'})
    env = _cli_env(tmp_path / "broker")

    first = _run_cli(
        ["ue-build", "submit", "--project", str(ctrl), "--key", "key-a",
         "--toolchain", "build_editor", "--args=-Foo", "--timeout-sec", "60", "--json"],
        env,
    )
    assert first.returncode == 0, first.stderr
    first_data = json.loads(first.stdout)
    assert first_data["slot"] == "active"
    assert first_data["timeout_sec"] == 60.0

    assert _wait_until(lambda: _status(ctrl, env)["active_alive"], timeout=30), "runner never started"
    queue_file = pathlib.Path(first_data["queue_dir"]) / "queue.json"
    before = queue_file.read_bytes()

    # Different deadline while the batch is live: explicit conflict, queue unchanged.
    conflict = _run_cli(
        ["ue-build", "submit", "--project", str(ctrl), "--key", "key-b",
         "--toolchain", "build_editor", "--args=-Foo", "--timeout-sec", "5", "--json"],
        env,
    )
    assert conflict.returncode != 0
    conflict_data = json.loads(conflict.stdout)
    assert conflict_data["reason"] == "execution-identity-conflict"
    assert conflict_data["conflict"]["fields"] == ["timeout_sec"]
    assert queue_file.read_bytes() == before

    # Different args while the batch is live: also a conflict.
    conflict2 = _run_cli(
        ["ue-build", "submit", "--project", str(ctrl), "--key", "key-b",
         "--toolchain", "build_editor", "--args=-Bar", "--timeout-sec", "60"],
        env,
    )
    assert conflict2.returncode != 0
    assert "execution-identity-conflict" in (conflict2.stderr or "")
    assert queue_file.read_bytes() == before

    # Same identity merges into the single next slot.
    same = _run_cli(
        ["ue-build", "submit", "--project", str(ctrl), "--key", "key-b",
         "--toolchain", "build_editor", "--args=-Foo", "--timeout-sec", "60", "--json"],
        env,
    )
    assert same.returncode == 0, same.stderr
    assert json.loads(same.stdout)["slot"] == "next"

    gate.write_text("go\n", encoding="utf-8")
    wait = _run_cli(
        ["ue-build", "wait", "--project", str(ctrl), "--toolchain", "build_editor",
         "--batch", first_data["batch_id"], "--timeout", "60", "--json"],
        env,
    )
    assert wait.returncode == 0, wait.stderr
    receipt = json.loads(wait.stdout)
    assert receipt["ok"] is True
    assert receipt["exit_code"] == 0
    assert receipt["timeout_sec"] == 60.0
    assert receipt["cleanup_confirmed"] is True
    assert receipt["timed_out"] is False


def test_cli_submit_deadline_times_out_batch(tmp_path: pathlib.Path) -> None:
    ctrl = _write_control(tmp_path, {"build_editor": _py("import time; time.sleep(45)")})
    env = _cli_env(tmp_path / "broker")

    sub = _run_cli(
        ["ue-build", "submit", "--project", str(ctrl), "--key", "key-timeout",
         "--toolchain", "build_editor", "--timeout-sec", "2", "--json"],
        env,
    )
    assert sub.returncode == 0, sub.stderr
    batch_id = json.loads(sub.stdout)["batch_id"]

    wait = _run_cli(
        ["ue-build", "wait", "--project", str(ctrl), "--toolchain", "build_editor",
         "--batch", batch_id, "--timeout", "120", "--json"],
        env,
        timeout=180,
    )
    assert wait.returncode == 1, wait.stdout + wait.stderr
    receipt = json.loads(wait.stdout)
    assert receipt["ok"] is False
    assert receipt["timed_out"] is True
    assert receipt["exit_code"] == ue_build_process.TIMEOUT_EXIT_CODE
    assert receipt["cleanup_confirmed"] is True
    assert receipt["reason"] == "timeout"
    # The batch is released only after the tree was confirmed gone: the queue is idle.
    st = _status(ctrl, env)
    assert st["active"] is None
    assert st["blocked"] is None


def test_cli_submit_invalid_deadline_rejected_pre_start(tmp_path: pathlib.Path) -> None:
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})
    env = _cli_env(tmp_path / "broker")
    for bad in ("0", "-3", "nan", "inf"):
        res = _run_cli(
            ["ue-build", "submit", "--project", str(ctrl), "--key", "key-bad",
             "--toolchain", "build_editor", "--timeout-sec", bad, "--json"],
            env,
        )
        assert res.returncode != 0, f"--timeout-sec {bad} was accepted"
        payload = json.loads(res.stdout)
        assert payload["ok"] is False
        assert "--timeout-sec" in payload["error"]
    assert not list((tmp_path / "broker").glob("*/queue.json"))


# ── T-005: deadline / completion ordering (AC-002, VC-002) ──────────────────

def _short_child_env(tmp_path: pathlib.Path) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    local_tmp = tmp_path / "child-temp"
    local_tmp.mkdir(parents=True, exist_ok=True)
    for name in ("TEMP", "TMP", "TMPDIR"):
        env[name] = str(local_tmp)
    return env


def _run_short(code: str, tmp_path: pathlib.Path, *, timeout_sec: float, poll_sec: float) -> dict:
    return ue_build_process.run_bounded(
        [PY, "-B", "-c", code],
        timeout_sec=timeout_sec,
        poll_sec=poll_sec,
        env=_short_child_env(tmp_path),
        log_path=tmp_path / "short.run.log",
    )


def test_pm_deadline_probe_is_not_a_false_success(tmp_path: pathlib.Path) -> None:
    """The PM-owned probe, converted to a product regression: a child that sleeps
    0.02s (more than the 0.015s authorization) under a 0.2s observation cadence must
    be reported as a timeout, never as exit 0 success."""
    res = _run_short("import time; time.sleep(0.02)", tmp_path, timeout_sec=0.015, poll_sec=0.2)
    assert res["exit_code"] == ue_build_process.TIMEOUT_EXIT_CODE
    assert res["timed_out"] is True
    assert res["cleanup_confirmed"] is True
    assert res["cleanup_detail"]["method"] == "job-object-terminate"


def test_wait_timeout_never_promotes_a_late_exit_to_success(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PM-owned probe converted to a product regression (the delay is INJECTED, this
    is not a default-CLI timing claim): deadline 0.3s, real owned child sleeping
    0.5s, and a 0.8s scheduler delay injected *after* a real `Popen.wait`
    `TimeoutExpired`.

    Without the deadline latch the next `poll()` already sees the late exit and the
    run was reported as `exit_code=0 / timed_out=false / seconds=1.11` (PM evidence:
    `.agenticdoc/mw-ue-build-preparation-safety/evidence/pm-t004-readback/probe-result.json`).
    A budgeted wait that ran out of time is evidence that the exit did NOT happen
    inside the window, so the run must stay a timeout with its own tree confirmed
    gone.
    """
    real_wait = subprocess.Popen.wait
    injected: list[dict] = []

    def delayed_wait(self, timeout=None):
        try:
            return real_wait(self, timeout=timeout)
        except subprocess.TimeoutExpired:
            if not injected:
                injected.append(
                    {"kind": "scheduler-delay-after-real-TimeoutExpired", "seconds": 0.8}
                )
                time.sleep(0.8)
            raise

    monkeypatch.setattr(subprocess.Popen, "wait", delayed_wait)
    res = _run_short("import time; time.sleep(0.5)", tmp_path, timeout_sec=0.3, poll_sec=0.05)
    monkeypatch.setattr(subprocess.Popen, "wait", real_wait)

    assert injected, "the wait-boundary injection never fired; this regression proves nothing"
    assert res["deadline_sec"] == 0.3
    assert res["timed_out"] is True
    assert res["exit_code"] == ue_build_process.TIMEOUT_EXIT_CODE
    assert res["cleanup_confirmed"] is True
    assert res["cleanup_detail"]["active_processes"] == 0
    assert ue_build_process.is_pid_alive(res["pid"]) is False


def test_late_descendant_completion_is_not_parent_budget_success(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real owned parent exits early; descendant sleeps 0.6s on a 0.3s budget.
    Inject 0.9s at the first tree-poll sleep, exactly the PM T007 probe. This is
    injected observation delay, NOT a claim about default CLI scheduling.
    """
    real_sleep = time.sleep
    injected: list[dict] = []

    def delayed_tree_poll(pause):
        if not injected:
            injected.append({"requested_pause_sec": pause, "injected_sleep_sec": 0.9})
            real_sleep(0.9)
        else:
            real_sleep(pause)

    monkeypatch.setattr(ue_build_process.time, "sleep", delayed_tree_poll)
    res = _run_short(
        "import subprocess,sys; "
        "p=subprocess.Popen([sys.executable,'-B','-c','import time; time.sleep(0.6)']); "
        "print(p.pid,flush=True)",
        tmp_path, timeout_sec=0.3, poll_sec=0.05,
    )
    child_pid = int((tmp_path / "short.run.log").read_text(encoding="utf-8").strip())
    (tmp_path / "result.json").write_text(
        json.dumps({"injection": injected, "result": res, "child_pid": child_pid}, indent=2),
        encoding="utf-8",
    )
    assert injected, "first tree-poll delay never fired; the probe proves nothing"
    assert not ue_build_process.is_pid_alive(res["pid"])
    assert not ue_build_process.is_pid_alive(child_pid)
    assert res["timed_out"] is True
    assert res["exit_code"] == ue_build_process.TIMEOUT_EXIT_CODE
    assert res["cleanup_confirmed"] is True
    assert res["cleanup_detail"]["active_processes"] == 0


@pytest.mark.parametrize("delay_position", ["before-query", "after-query"])
def test_tree_observation_uses_time_after_accounting(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, delay_position: str
) -> None:
    """Do not time a new tree-empty fact with a stale pre-query clock reading.
    Inject delay on the first real Job query, either side of the OS observation;
    even an empty result obtained earlier cannot prove in-budget completion when
    the observation interval ends late. Only owned local subprocesses are used.
    """
    real_accounting = ue_build_process._job_accounting
    injected: list[str] = []

    def delayed_accounting(kernel32, job):
        first = not injected
        if first:
            injected.append(delay_position)
            if delay_position == "before-query":
                time.sleep(0.9)
        result = real_accounting(kernel32, job)
        if first and delay_position == "after-query":
            time.sleep(0.9)
        return result

    monkeypatch.setattr(ue_build_process, "_job_accounting", delayed_accounting)
    res = _run_short("pass", tmp_path, timeout_sec=0.3, poll_sec=0.05)
    assert injected
    assert res["timed_out"] is True
    assert res["exit_code"] == ue_build_process.TIMEOUT_EXIT_CODE
    assert res["cleanup_confirmed"] is True
    assert not ue_build_process.is_pid_alive(res["pid"])


@pytest.mark.parametrize("parent_exit", [0, 7])
def test_early_parent_and_descendant_finish_inside_tree_budget(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, parent_exit: int
) -> None:
    """Genuine early parent + live owned descendant, both drained in budget.
    Record real Job counts to ensure this is a tree test, not a direct-child-only
    success. Keep the parent's nonzero exit rather than making all trees timeout.
    """
    real_accounting = ue_build_process._job_accounting
    counts: list[tuple[int, int, int]] = []

    def accounting(kernel32, job):
        result = real_accounting(kernel32, job)
        counts.append(result)
        return result

    monkeypatch.setattr(ue_build_process, "_job_accounting", accounting)
    res = _run_short(
        "import subprocess,sys; "
        "p=subprocess.Popen([sys.executable,'-B','-c','import time; time.sleep(0.3)']); "
        f"print(p.pid,flush=True); sys.exit({parent_exit})",
        tmp_path, timeout_sec=3.0, poll_sec=0.05,
    )
    child_pid = int((tmp_path / "short.run.log").read_text(encoding="utf-8").strip())
    (tmp_path / "result.json").write_text(
        json.dumps({"result": res, "child_pid": child_pid, "job_counts": counts}, indent=2),
        encoding="utf-8",
    )
    assert any(active > 0 and total >= 2 for active, total, _ in counts)
    assert counts[-1][0] == 0
    assert res["timed_out"] is False
    assert res["exit_code"] == parent_exit
    assert res["cleanup_confirmed"] is True
    assert res["cleanup_detail"]["method"] == "tree-exited-on-its-own"
    assert not ue_build_process.is_pid_alive(res["pid"])
    assert not ue_build_process.is_pid_alive(child_pid)


def test_in_budget_completion_survives_a_long_observation_delay(tmp_path: pathlib.Path) -> None:
    """Observation cadence must not create a false timeout either: a child that
    finishes well inside its deadline is a success even when poll_sec is larger
    than the deadline."""
    fast = _run_short("import time; time.sleep(0.01)", tmp_path, timeout_sec=1.0, poll_sec=1.5)
    assert fast["timed_out"] is False
    assert fast["exit_code"] == 0
    assert fast["cleanup_confirmed"] is True

    slower = _run_short("import time; time.sleep(0.05)", tmp_path, timeout_sec=5.0, poll_sec=0.5)
    assert slower["timed_out"] is False
    assert slower["exit_code"] == 0


def test_deadline_boundary_pair(tmp_path: pathlib.Path) -> None:
    """Boundary pair: a child whose own sleep is longer than the authorization is a
    timeout, a child that finishes well inside it is a success - with the same wide
    observation cadence in both directions."""
    over = _run_short("import time; time.sleep(0.5)", tmp_path, timeout_sec=0.2, poll_sec=0.5)
    assert over["timed_out"] is True
    assert over["exit_code"] == ue_build_process.TIMEOUT_EXIT_CODE

    under = _run_short("import time; time.sleep(0.02)", tmp_path, timeout_sec=5.0, poll_sec=0.5)
    assert under["timed_out"] is False
    assert under["exit_code"] == 0


def test_nonzero_exit_still_preserved_under_a_deadline(tmp_path: pathlib.Path) -> None:
    res = _run_short("import sys; sys.exit(7)", tmp_path, timeout_sec=5.0, poll_sec=0.2)
    assert res["timed_out"] is False
    assert res["exit_code"] == 7
    assert res["cleanup_confirmed"] is True


# ── T-005: frozen deadline representation / identity (AC-001, VC-001) ───────

def test_frozen_deadline_round_trips_losslessly_through_the_queue(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A non-round frozen deadline must reach meta.json unchanged: the previous
    `:g` (6 significant digits) rendering silently rewrote it."""
    broker = tmp_path / "broker"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker))
    env = _cli_env(broker)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})
    requested = 30.0001234567
    assert float(format(requested, "g")) != requested  # `:g` would have lost it

    r = ue_build.submit_build(ctrl, "key-prec", "build_editor", timeout_sec=requested, no_spawn=True)
    assert r["timeout_sec"] == requested
    done = ue_build.run_queue(
        pathlib.Path(r["queue_dir"]),
        editor_running_fn=lambda: False,
        editor_wait_sec=0.0,
        pid_alive_fn=lambda _pid: False,
    )
    assert len(done) == 1
    receipt = done[0]
    assert receipt["ok"] is True
    assert receipt["timeout_sec"] == requested
    meta = json.loads((pathlib.Path(receipt["run_dir"]) / "meta.json").read_text(encoding="utf-8"))
    assert meta["timeout_sec"] == requested
    assert meta["timed_out"] is False
    assert ue_build._format_identity_field("timeout_sec", requested) == f"--timeout-sec={requested!r}"


def test_close_positive_deadlines_are_distinct_identities(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two different positive deadlines closer than 1e-9 must not merge; an exact
    repeat still coalesces."""
    broker = tmp_path / "broker"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker))
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})

    r1 = ue_build.submit_build(
        ctrl, "key-a", "build_editor", timeout_sec=1.0,
        pid_alive_fn=lambda pid: pid == 99999, spawn_fn=lambda _q: 99999,
    )
    queue_file = pathlib.Path(r1["queue_dir"]) / "queue.json"
    before = queue_file.read_bytes()

    with pytest.raises(ue_build.UeBuildConflict) as excinfo:
        ue_build.submit_build(
            ctrl, "key-b", "build_editor", timeout_sec=1.0000000001,
            pid_alive_fn=lambda pid: pid == 99999, spawn_fn=lambda _q: 88888,
        )
    assert excinfo.value.conflict["fields"] == ["timeout_sec"]
    assert queue_file.read_bytes() == before

    # Same exact value still coalesces (identity preserved, not weakened).
    r2 = ue_build.submit_build(
        ctrl, "key-c", "build_editor", timeout_sec=1.0,
        pid_alive_fn=lambda pid: pid == 99999, spawn_fn=lambda _q: 88888,
    )
    assert r2["slot"] == "next"
    assert r2["timeout_sec"] == 1.0


# ── T-005: unknown own-tree exit vs proven zero start (AC-002, VC-002) ──────

def test_missing_supervisor_receipt_is_unknown_and_blocks_the_successor(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The production default exec saw a spawned tree but no meta.json: that is an
    *unknown* exit state, so `next` must not be released (the old code only blocked
    an explicit False). No automatic clear and no override API is added."""
    broker = tmp_path / "broker"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker))
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})
    r = ue_build.submit_build(ctrl, "key-a", "build_editor", timeout_sec=5, no_spawn=True)
    queue_dir = pathlib.Path(r["queue_dir"])
    runs_dir = queue_dir / "runs"
    real_run = ue_build.subprocess.run

    def fake_run(cmd, **_kwargs):
        # The supervisor writes cmd.txt immediately before spawning and meta.json
        # only after confirming the tree; here the tree started and the receipt
        # never arrived, and no other receipt can be produced.
        run_dir = runs_dir / "20260101-000000-build_editor"
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "cmd.txt").write_text("fake\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="supervisor-lost")

    monkeypatch.setattr(ue_build.subprocess, "run", fake_run)
    try:
        done = ue_build.run_queue(
            queue_dir,
            editor_running_fn=lambda: False,
            editor_wait_sec=0.0,
            pid_alive_fn=lambda _pid: False,
        )
    finally:
        monkeypatch.setattr(ue_build.subprocess, "run", real_run)

    assert len(done) == 1
    receipt = done[0]
    assert receipt["ok"] is False
    assert receipt["cleanup_confirmed"] is None
    assert receipt["tree_exit_state"] == ue_build.TREE_EXIT_UNKNOWN
    assert receipt["reason"] == "process-tree-exit-unknown"

    st = ue_build.get_status(ctrl, "build_editor")
    assert st["blocked"]["reason"] == "process-tree-exit-unknown"
    # The batch slot was not released and next was not promoted.
    queue_state = json.loads((queue_dir / "queue.json").read_text(encoding="utf-8"))
    assert queue_state["active"]["batch_id"] == receipt["batch_id"]
    assert queue_state["next"] is None
    with pytest.raises(ue_build.UeBuildError) as excinfo:
        ue_build.submit_build(ctrl, "key-b", "build_editor", timeout_sec=5, no_spawn=True)
    assert "queue blocked" in str(excinfo.value)


def test_proven_zero_start_rejection_is_distinguishable_and_does_not_block(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rejection that started nothing needs no exit confirmation and must not be
    reported as an unknown tree state (legacy queue entry carrying `prepare`)."""
    ctrl, queue_dir = _legacy_prepare_queue(tmp_path, monkeypatch)
    assert pathlib.Path(ue_build.resolve_dual_target(ctrl, "build_editor")["queue_dir"]) == queue_dir
    done = ue_build.run_queue(
        queue_dir,
        editor_running_fn=lambda: False,
        editor_wait_sec=0.0,
        pid_alive_fn=lambda _pid: False,
    )
    assert len(done) == 1
    assert done[0]["ok"] is False
    assert done[0]["reason"] == "preparation-not-supported"
    assert done[0]["tree_exit_state"] == ue_build.TREE_EXIT_NOT_STARTED
    assert done[0]["cleanup_confirmed"] is None

    st = ue_build.get_status(ctrl, "build_editor")
    assert st["blocked"] is None
    # The queue is released and a normal request may still be submitted: nothing is
    # left unconfirmed (the refusal started no tree of its own).
    again = ue_build.submit_build(
        ctrl, "key-b", "build_editor", extra_args="-Foo", timeout_sec=30, no_spawn=True
    )
    assert again["slot"] == "active"
    assert again["prepare"] is None


def test_config_drift_refusal_is_proven_zero_start_through_the_real_cli(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real supervisor, real CLI: when the toolchain name no longer resolves, the
    supervisor states its pre-launch refusal (`--json` -> `started: false`) and
    creates no run dir, so the run is provable zero-start (not an unknown tree) and
    the queue keeps working. The classification rests on that explicit statement, not
    on the absence of a directory."""
    broker = tmp_path / "broker"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker))
    env = _cli_env(broker)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})
    r = ue_build.submit_build(ctrl, "key-a", "build_editor", timeout_sec=5, no_spawn=True)

    # Drop the toolchain from the config the runner resolves at execution time.
    target = ctrl / ".agenticdoc" / "target.yml"
    target.write_text(
        target.read_text(encoding="utf-8").replace("  build_editor:", "  other_name:"),
        encoding="utf-8",
        newline="\n",
    )
    done = ue_build.run_queue(
        pathlib.Path(r["queue_dir"]),
        editor_running_fn=lambda: False,
        editor_wait_sec=0.0,
        pid_alive_fn=lambda _pid: False,
    )
    assert len(done) == 1
    receipt = done[0]
    assert receipt["ok"] is False
    assert receipt["tree_exit_state"] == ue_build.TREE_EXIT_NOT_STARTED
    assert receipt["reason"] == "toolchain-refused-before-start"
    assert receipt["cleanup_confirmed"] is None
    assert not list((pathlib.Path(r["queue_dir"]) / "runs").glob("*/cmd.txt"))
    queue_state = json.loads((pathlib.Path(r["queue_dir"]) / "queue.json").read_text(encoding="utf-8"))
    assert queue_state.get("blocked") is None
    assert queue_state.get("active") is None


def test_cli_prelaunch_refusals_state_the_zero_start_marker(tmp_path: pathlib.Path) -> None:
    """The only positive zero-start fact the runner accepts is the supervisor's own
    `started: false`. Real CLI, pre-launch refusals only: `--prepare`, an unknown
    toolchain name and an export flag each print that object with `--json`, keep the
    human stderr line, and create neither a run dir nor a sentinel write."""
    sentinel = tmp_path / "marker.sentinel"
    ctrl = _write_control(tmp_path, {"build_editor": _sentinel_command(sentinel)})
    env = _cli_env(tmp_path / "broker")

    prelaunch = [
        (["--prepare", "export"], "preparation-not-supported"),
        (["--args=-XGEExport"], "preparation-not-supported"),
    ]
    for extra, reason in prelaunch:
        res = _run_cli(
            ["ue-toolchain", "run", "build_editor", "--project", str(ctrl), *extra, "--json"],
            env,
        )
        assert res.returncode == 1, res.stdout + res.stderr
        payload = json.loads(res.stdout)
        assert payload["ok"] is False
        assert payload["started"] is False, "the zero-start marker is missing"
        assert payload["reason"] == reason
        assert "not supported" in res.stderr
        assert sentinel.exists() is False
        assert _runs(ctrl) == []

    # A malformed deadline is refused before start through the same channel.
    bad = _run_cli(
        ["ue-toolchain", "run", "build_editor", "--project", str(ctrl),
         "--timeout-sec", "0", "--json"],
        env,
    )
    assert bad.returncode == 1
    bad_payload = json.loads(bad.stdout)
    assert bad_payload["started"] is False
    assert bad_payload["reason"] == "execution-deadline-rejected"
    assert "--timeout-sec" in bad.stderr
    assert _runs(ctrl) == []

    # Without --json the direct entry keeps its stderr-only contract (no JSON).
    plain = _run_cli(
        ["ue-toolchain", "run", "build_editor", "--project", str(ctrl), "--prepare", "export"],
        env,
    )
    assert plain.returncode == 1
    assert plain.stdout.strip() == ""
    assert "preparation-not-supported" in plain.stderr
    assert sentinel.exists() is False
    assert _runs(ctrl) == []


# ── T-006: no meta/receipt is unknown, never an inferred zero start ──────────

def _unknown_exec_case(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_run,
) -> tuple[dict, dict, pathlib.Path]:
    """Submit one batch, run it through the production exec with `fake_run` injected
    in place of the supervisor call, and return (receipt, queue_state, queue_dir)."""
    broker = tmp_path / "broker"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker))
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})
    r = ue_build.submit_build(ctrl, "key-a", "build_editor", timeout_sec=5, no_spawn=True)
    queue_dir = pathlib.Path(r["queue_dir"])
    real_run = ue_build.subprocess.run
    monkeypatch.setattr(ue_build.subprocess, "run", fake_run)
    try:
        done = ue_build.run_queue(
            queue_dir,
            editor_running_fn=lambda: False,
            editor_wait_sec=0.0,
            pid_alive_fn=lambda _pid: False,
        )
    finally:
        monkeypatch.setattr(ue_build.subprocess, "run", real_run)
    assert len(done) == 1
    state = json.loads((queue_dir / "queue.json").read_text(encoding="utf-8"))
    return done[0], state, queue_dir


def test_unreadable_runs_dir_is_unknown_and_not_a_zero_start(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A runs dir that cannot be enumerated (`OSError`) must never be read as "no run
    dir was created". With no meta and no explicit pre-launch refusal the own-tree
    state is unknown: no success, `next` not promoted, queue blocked."""
    def fake_run(cmd, **_kwargs):
        # The supervisor call happened but produced no receipt at all.
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="supervisor-lost")

    broker = tmp_path / "broker"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker))
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})
    r = ue_build.submit_build(ctrl, "key-a", "build_editor", timeout_sec=5, no_spawn=True)
    queue_dir = pathlib.Path(r["queue_dir"])
    runs_dir = queue_dir / "runs"
    real_iterdir = pathlib.Path.iterdir

    def failing_iterdir(self):
        if self == runs_dir:
            raise PermissionError(13, "permission denied", str(self))
        return real_iterdir(self)

    real_run = ue_build.subprocess.run
    monkeypatch.setattr(pathlib.Path, "iterdir", failing_iterdir)
    monkeypatch.setattr(ue_build.subprocess, "run", fake_run)
    try:
        done = ue_build.run_queue(
            queue_dir,
            editor_running_fn=lambda: False,
            editor_wait_sec=0.0,
            pid_alive_fn=lambda _pid: False,
        )
    finally:
        monkeypatch.setattr(pathlib.Path, "iterdir", real_iterdir)
        monkeypatch.setattr(ue_build.subprocess, "run", real_run)

    assert len(done) == 1
    receipt = done[0]
    assert receipt["ok"] is False
    assert receipt["cleanup_confirmed"] is None
    assert receipt["tree_exit_state"] == ue_build.TREE_EXIT_UNKNOWN
    # The receipt reason is the queue-facing blocking reason (the exec-level reason
    # `toolchain-receipt-missing` is what made it unknown in the first place).
    assert receipt["reason"] == "process-tree-exit-unknown"
    state = json.loads((queue_dir / "queue.json").read_text(encoding="utf-8"))
    assert state["blocked"]["reason"] == "process-tree-exit-unknown"
    assert state["active"]["batch_id"] == receipt["batch_id"]
    assert state["next"] is None


def test_supervisor_spawn_failure_is_unknown_and_blocks(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`OSError` from the supervisor call is not proof that nothing was launched, and
    it must not crash the runner either: the exec result is unknown and carries the
    failure text as `detail`."""

    def fake_run(_cmd, **_kwargs):
        raise OSError(2, "cannot spawn supervisor")

    real_run = ue_build.subprocess.run
    monkeypatch.setattr(ue_build.subprocess, "run", fake_run)
    try:
        exec_result = ue_build._default_toolchain_exec(
            str(tmp_path), "build_editor", tmp_path / "runs", None
        )
    finally:
        monkeypatch.setattr(ue_build.subprocess, "run", real_run)
    assert exec_result.get("cleanup_unknown") is True
    assert ue_build.tree_exit_state(exec_result) == ue_build.TREE_EXIT_UNKNOWN
    assert exec_result["reason"] == ue_build.TOOLCHAIN_RECEIPT_UNKNOWN_REASON
    assert "cannot spawn supervisor" in exec_result["detail"]
    assert "tree_started" not in exec_result, "an unprovable launch may not claim a start fact"

    receipt, state, _queue_dir = _unknown_exec_case(tmp_path, monkeypatch, fake_run)
    assert receipt["ok"] is False
    assert receipt["tree_exit_state"] == ue_build.TREE_EXIT_UNKNOWN
    assert receipt["reason"] == "process-tree-exit-unknown"
    assert state["blocked"]["reason"] == "process-tree-exit-unknown"
    assert state["next"] is None


@pytest.mark.parametrize(
    "meta",
    [
        pytest.param({"ok": True, "exit_code": 0, "reason": None}, id="no-cleanup-fact"),
        pytest.param(
            {"ok": True, "exit_code": "abc", "cleanup_confirmed": "yes", "seconds": "slow"},
            id="malformed-fields",
        ),
    ],
)
def test_meta_without_a_usable_tree_fact_is_unknown_not_no_claim(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, meta: dict
) -> None:
    """A meta.json exists (so the run reached supervision) but carries no usable
    `cleanup_confirmed`: that is *unknown* and blocks - it must never fall through to
    `no-claim` (which releases) and never crash on a malformed field."""
    runs_dir = tmp_path / "broker_runs"
    runs_dir.mkdir(parents=True, exist_ok=True)

    def fake_run(cmd, **_kwargs):
        payload = dict(meta)
        payload["run_dir"] = str(runs_dir)
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")

    receipt, state, _queue_dir = _unknown_exec_case(tmp_path, monkeypatch, fake_run)
    assert receipt["ok"] is False
    assert receipt["cleanup_confirmed"] is None
    assert receipt["tree_exit_state"] == ue_build.TREE_EXIT_UNKNOWN
    assert state["blocked"]["reason"] == "process-tree-exit-unknown"
    assert state["next"] is None


def test_cli_unknown_exit_is_blocked_by_the_real_runner(tmp_path: pathlib.Path) -> None:
    """Real CLI unknown-exit negative (no product/host modification): the queue's
    `runs` path is a plain file, so the production exec cannot even prepare its runs
    dir and cannot produce a receipt. The runner must exit without a crash, record an
    *unknown* tree state, block the queue and refuse the successor - with no override
    surface to clear it."""
    broker = tmp_path / "broker"
    env = _cli_env(broker)
    ctrl = _write_control(tmp_path, {"build_editor": _py("print('ok')")})
    sub = _run_cli(
        ["ue-build", "submit", "--project", str(ctrl), "--key", "key-unknown",
         "--toolchain", "build_editor", "--timeout-sec", "30", "--no-spawn", "--json"],
        env,
    )
    assert sub.returncode == 0, sub.stderr
    submitted = json.loads(sub.stdout)
    queue_dir = pathlib.Path(submitted["queue_dir"])
    (queue_dir / "runs").write_text("not-a-directory", encoding="utf-8")

    run = _run_cli(["ue-build", "_run", "--queue-dir", str(queue_dir)], env, timeout=120)
    assert run.returncode == 0, run.stdout + run.stderr

    receipt = json.loads(
        (queue_dir / "done" / f"{submitted['batch_id']}.json").read_text(encoding="utf-8")
    )
    assert receipt["ok"] is False
    assert receipt["cleanup_confirmed"] is None
    assert receipt["tree_exit_state"] == ue_build.TREE_EXIT_UNKNOWN
    assert receipt["reason"] == "process-tree-exit-unknown"

    state = json.loads((queue_dir / "queue.json").read_text(encoding="utf-8"))
    assert state["blocked"]["reason"] == "process-tree-exit-unknown"
    assert state["active"]["batch_id"] == submitted["batch_id"]
    assert state["next"] is None

    refused = _run_cli(
        ["ue-build", "submit", "--project", str(ctrl), "--key", "key-successor",
         "--toolchain", "build_editor", "--timeout-sec", "30", "--no-spawn", "--json"],
        env,
    )
    assert refused.returncode == 1, refused.stdout + refused.stderr
    assert json.loads(refused.stdout)["error"].startswith("queue blocked")
    # No blocked-clearing/override entry point is exposed by the CLI.
    help_out = _run_cli(["ue-build", "--help"], env)
    assert "--unblock" not in help_out.stdout
    assert "--override" not in help_out.stdout


# ── T-005: unbounded (no --timeout-sec) runs stay honest (AC-002) ───────────

def test_unbounded_run_with_lingering_own_tree_is_not_a_clean_success(tmp_path: pathlib.Path) -> None:
    """Legacy unbounded semantics are kept (no deadline is imposed on the command),
    but a parent that exits while its own descendants still run is not reported as
    success - the old path returned the parent's 0 after silently killing them."""
    tree_script = tmp_path / "lingering_tree.py"
    tree_script.write_text(
        "import pathlib, subprocess, sys, time\n"
        "marker = pathlib.Path(sys.argv[1])\n"
        "subprocess.Popen([sys.executable, '-B', '-c',\n"
        "    'import os, pathlib, sys, time; '\n"
        "    'pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); '\n"
        "    'time.sleep(30)', str(marker)])\n"
        "print('parent-exited')\n",
        encoding="utf-8",
    )
    marker = tmp_path / "lingering.pid"
    ctrl = _write_control(tmp_path, {"lingering": f'"{PY}" "{tree_script}" "{marker}"'})
    env = _cli_env(tmp_path / "broker")

    started = time.monotonic()
    res = _run_cli(["ue-toolchain", "run", "lingering", "--project", str(ctrl), "--json"], env, timeout=180)
    elapsed = time.monotonic() - started

    assert res.returncode == 1, res.stdout + res.stderr
    run_dir = max(_runs(ctrl), key=lambda p: p.stat().st_mtime_ns)
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    assert meta["ok"] is False
    assert meta["timed_out"] is False
    assert meta["timeout_sec"] is None  # still an unbounded (deadline-free) run
    assert meta["tree_terminated_after_exit"] is True
    assert meta["cleanup_confirmed"] is True
    assert meta["reason"] == "residual-tree-terminated-after-parent-exit"
    pid = int(marker.read_text(encoding="utf-8").strip())
    assert ue_build_process.is_pid_alive(pid) is False
    assert 1.5 <= elapsed < 60, f"residual grace did not bound the cleanup: {elapsed:.1f}s"


# ── T-003: preparation admission through both real CLI entries (AC-003/AC-004) ──

def test_cli_prepare_submit_refused_before_the_broker_is_created(tmp_path: pathlib.Path) -> None:
    """Real `ue-build submit --prepare`: non-zero, the queue broker is never created,
    the toolchain sentinel is never written and no UBT could be reached."""
    sentinel = tmp_path / "submit-prep.sentinel"
    ctrl = _write_control(tmp_path, {"build_editor": _sentinel_command(sentinel)})
    broker = tmp_path / "broker"
    env = _cli_env(broker)

    res = _run_cli(
        ["ue-build", "submit", "--project", str(ctrl), "--key", "key-prep",
         "--toolchain", "build_editor", "--timeout-sec", "30", "--prepare", "export", "--json"],
        env,
    )
    assert res.returncode != 0, res.stdout + res.stderr
    payload = json.loads(res.stdout)
    assert payload["ok"] is False
    assert payload["reason"] == "preparation-not-supported"
    assert payload["prepare"] == "export"
    assert "not supported" in payload["error"]
    assert "no queue change" in payload["error"]
    assert sentinel.exists() is False
    assert broker.exists() is False, "the queue broker must not even be created"
    assert _runs(ctrl) == []


def test_cli_prepare_submit_preserves_an_existing_test_queue_byte_for_byte(
    tmp_path: pathlib.Path,
) -> None:
    """A preparation request never merges into an existing normal slot: with the same
    --args/--timeout-sec it is still refused, the queue stays byte-identical and the
    queued slot keeps `prepare: null` (the restriction is not lost either way)."""
    sentinel = tmp_path / "queue-prep.sentinel"
    ctrl = _write_control(tmp_path, {"build_editor": _sentinel_command(sentinel)})
    broker = tmp_path / "broker"
    env = _cli_env(broker)

    first = _run_cli(
        ["ue-build", "submit", "--project", str(ctrl), "--key", "key-a",
         "--toolchain", "build_editor", "--args=-Foo", "--timeout-sec", "30",
         "--no-spawn", "--json"],
        env,
    )
    assert first.returncode == 0, first.stderr
    queue_file = pathlib.Path(json.loads(first.stdout)["queue_dir"]) / "queue.json"
    before = queue_file.read_bytes()

    attempts = [
        ["--prepare", "export"],
        ["--prepare", "export", "--args=-Foo", "--timeout-sec", "30"],
        ["--prepare", "actions-graph", "--args=-Foo", "--timeout-sec", "30"],
    ]
    for extra in attempts:
        res = _run_cli(
            ["ue-build", "submit", "--project", str(ctrl), "--key", "key-prep",
             "--toolchain", "build_editor", *extra, "--json"],
            env,
        )
        assert res.returncode != 0, f"accepted preparation request: {extra}"
        payload = json.loads(res.stdout)
        assert payload["reason"] == "preparation-not-supported"
        assert queue_file.read_bytes() == before, "the existing queue slot was changed"

    status = _status(ctrl, env)
    assert status["active"]["args"] == "-Foo"
    assert status["active"]["timeout_sec"] == 30.0
    assert status["active"]["prepare"] is None
    assert status["next"] is None
    assert status["blocked"] is None
    assert sentinel.exists() is False
    assert _runs(ctrl) == []


def test_cli_export_flag_in_args_is_refused_before_start_both_entries(
    tmp_path: pathlib.Path,
) -> None:
    """An action-graph export flag carried in the command string is a
    preparation-shaped request: the ordinary build path is not a bypass. The flags
    are named by the frozen UE5.9 source review, and no fake support is added."""
    sentinel = tmp_path / "export-flag.sentinel"
    ctrl = _write_control(tmp_path, {"build_editor": _sentinel_command(sentinel)})
    broker = tmp_path / "broker"
    env = _cli_env(broker)

    submit = _run_cli(
        ["ue-build", "submit", "--project", str(ctrl), "--key", "key-export",
         "--toolchain", "build_editor", "--args=-WriteOutdatedActions=out.json",
         "--timeout-sec", "30", "--json"],
        env,
    )
    assert submit.returncode != 0, submit.stdout + submit.stderr
    payload = json.loads(submit.stdout)
    assert payload["reason"] == "preparation-not-supported"
    assert payload["prepare"] == "-WriteOutdatedActions"
    assert broker.exists() is False

    toolchain = _run_cli(
        ["ue-toolchain", "run", "build_editor", "--project", str(ctrl),
         "--args=-XGEExport", "--timeout-sec", "30"],
        env,
    )
    assert toolchain.returncode != 0, toolchain.stdout + toolchain.stderr
    assert "not supported" in (toolchain.stderr or "")
    assert sentinel.exists() is False
    assert _runs(ctrl) == []

    # A normal build request for the same fixture still runs exactly once: the
    # refusal list is bounded to the export-mode flags, it does not block builds.
    normal = _run_cli(
        ["ue-toolchain", "run", "build_editor", "--project", str(ctrl),
         "--args=-MaxParallelActions=4", "--timeout-sec", "30", "--json"],
        env,
    )
    assert normal.returncode == 0, normal.stdout + normal.stderr
    assert sentinel.exists() is True
    normal_meta = json.loads((_runs(ctrl)[0] / "meta.json").read_text(encoding="utf-8"))
    assert normal_meta["ok"] is True
    assert normal_meta["command"].endswith("-MaxParallelActions=4")


# ── T-006: export-flag recognition sits on the parameter boundary ───────────

def test_export_flag_boundary_is_the_switch_not_a_substring() -> None:
    """Refusal is decided per command token, on the *switch name* (`=`/`:` cut off,
    case-insensitive, quotes stripped) - not on any substring of the command text.
    Every legal spelling of the two named switches is still refused; ordinary
    argument values that merely contain the same text are preserved."""
    refused = {
        "-XGEExport": "-XGEExport",
        "-xgeexport": "-XGEExport",
        "-XGEExport=out.json": "-XGEExport",
        "-XGEExport:out.json": "-XGEExport",
        "-WriteOutdatedActions=out.json": "-WriteOutdatedActions",
        "-writeoutdatedactions:out.json": "-WriteOutdatedActions",
        '"-XGEExport"': "-XGEExport",
        "-Foo=1 -XGEExport": "-XGEExport",
        "-Foo=1 -XGEExport out.json": "-XGEExport",
        "-Foo -WriteOutdatedActions=C:/tmp/a.json": "-WriteOutdatedActions",
    }
    for text, expected in refused.items():
        assert ue_build.preparation_flag_in(text) == expected, text

    preserved = [
        "-Log=E:/temp/-XGEExport/session.log",
        "-Label=not-WriteOutdatedActions-backup",
        "-Label=not-WriteOutdatedActions-backup/路径",
        "-Log=E:/temp/-XGEExport/session.log -MaxParallelActions=4",
        "-NotWriteOutdatedActions",
        "-MaxParallelActions=16",
        "-Foo=-XGEExport",
        "",
        None,
    ]
    for text in preserved:
        assert ue_build.preparation_flag_in(text) is None, text


def test_cli_ordinary_argument_values_with_flag_text_still_run(tmp_path: pathlib.Path) -> None:
    """Same boundary through both real CLI entries: an ordinary build request whose
    argument VALUE contains the flag text is accepted before the queue, keeps the
    verbatim args in the slot and (direct entry) really runs the toolchain command."""
    sentinel = tmp_path / "ordinary-values.sentinel"
    ctrl = _write_control(tmp_path, {"build_editor": _sentinel_command(sentinel)})
    broker = tmp_path / "broker"
    env = _cli_env(broker)
    ordinary = (
        "-Log=E:/temp/-XGEExport/session.log "
        "-Label=not-WriteOutdatedActions-backup "
        "-MaxParallelActions=4"
    )

    direct = _run_cli(
        ["ue-toolchain", "run", "build_editor", "--project", str(ctrl),
         f"--args={ordinary}", "--timeout-sec", "30", "--json"],
        env,
    )
    assert direct.returncode == 0, direct.stdout + direct.stderr
    assert sentinel.exists() is True
    meta = json.loads((_runs(ctrl)[0] / "meta.json").read_text(encoding="utf-8"))
    assert meta["ok"] is True
    assert meta["command"].endswith(ordinary)

    submit = _run_cli(
        ["ue-build", "submit", "--project", str(ctrl), "--key", "key-values",
         "--toolchain", "build_editor", f"--args={ordinary}",
         "--timeout-sec", "30", "--no-spawn", "--json"],
        env,
    )
    assert submit.returncode == 0, submit.stdout + submit.stderr
    submitted = json.loads(submit.stdout)
    assert submitted["slot"] == "active"
    assert submitted["args"] == ordinary
    assert submitted["prepare"] is None
