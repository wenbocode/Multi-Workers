"""Tests for packages/multi-workers/ue_build.py and `mw ue-build` CLI."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

MW_DIR = pathlib.Path(__file__).resolve().parent
if str(MW_DIR) not in sys.path:
    sys.path.insert(0, str(MW_DIR))

import ue_build  # noqa: E402


def _make_dual_project(tmp_path: pathlib.Path, *, name: str = "ctrl", build_cmd: str | None = None) -> tuple[pathlib.Path, pathlib.Path, pathlib.Path]:
    ctrl = tmp_path / name
    game = tmp_path / "Game"
    engine = tmp_path / "Engine"
    (ctrl / ".agenticdoc").mkdir(parents=True, exist_ok=True)
    game.mkdir(parents=True, exist_ok=True)
    engine.mkdir(parents=True, exist_ok=True)
    cmd = build_cmd or f'"{sys.executable}" -c "print(123)"'
    target_yml = (
        "active: dual\n"
        "dual:\n"
        f"  game: '{game}'\n"
        f"  engine: '{engine}'\n"
        "  toolchain:\n"
        f"    build_editor: '{cmd}'\n"
    )
    (ctrl / ".agenticdoc" / "target.yml").write_text(target_yml, encoding="utf-8", newline="\n")
    return ctrl, game, engine


def test_coalescing_active_and_single_next_slot(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(tmp_path / "broker"))
    ctrl_a, _, _ = _make_dual_project(tmp_path, name="ctrl-a")
    ctrl_b, _, _ = _make_dual_project(tmp_path, name="ctrl-b")

    # 1. First submit claims `active`.
    r1 = ue_build.submit_build(
        ctrl_a, "key-a", "build_editor",
        pid_alive_fn=lambda pid: pid == 99999,
        spawn_fn=lambda _q: 99999,
    )
    assert r1["slot"] == "active"
    assert r1["keys"] == ["key-a"]
    assert r1["spawned"] is True

    # 2. While `active` is alive, submits from other keys (even from another control workspace
    #    pointing to the same physical game+engine) coalesce into the single `next` slot.
    r2 = ue_build.submit_build(
        ctrl_b, "key-b", "build_editor",
        pid_alive_fn=lambda pid: pid == 99999,
        spawn_fn=lambda _q: 88888,
    )
    assert r2["slot"] == "next"
    assert r2["target_id"] == r1["target_id"]
    assert r2["next_keys"] == ["key-b"]
    assert r2["spawned"] is False

    r3 = ue_build.submit_build(
        ctrl_a, "key-c", "build_editor",
        pid_alive_fn=lambda pid: pid == 99999,
        spawn_fn=lambda _q: 88888,
    )
    assert r3["slot"] == "next"
    assert r3["next_keys"] == ["key-b", "key-c"]

    # 3. Duplicate submit for key-b does not create duplicate entries or a third slot.
    r4 = ue_build.submit_build(
        ctrl_b, "key-b", "build_editor",
        pid_alive_fn=lambda pid: pid == 99999,
        spawn_fn=lambda _q: 88888,
    )
    assert r4["next_keys"] == ["key-b", "key-c"]

    # 4. Running the queue drains `active` first, then promotes `next` once, then clears.
    calls: list[str] = []

    def fake_exec(project: str, toolchain: str, runs_dir: pathlib.Path, extra_args: str | None) -> dict:
        calls.append(toolchain)
        rd = runs_dir / f"run-{len(calls)}"
        rd.mkdir(parents=True, exist_ok=True)
        return {
            "ok": True,
            "exit_code": 0,
            "error_line_count": 0,
            "run_dir": str(rd),
            "errors_file": str(rd / "errors.txt"),
            "seconds": 0.1,
            "reason": None,
        }

    done = ue_build.run_queue(
        pathlib.Path(r1["queue_dir"]),
        toolchain_exec_fn=fake_exec,
        editor_running_fn=lambda: False,
        pid_alive_fn=lambda _pid: False,
    )
    assert len(calls) == 2
    assert len(done) == 2
    assert done[0]["keys"] == ["key-a"]
    assert done[1]["keys"] == ["key-b", "key-c"]
    assert done[0]["ok"] is True
    assert done[1]["ok"] is True

    st = ue_build.get_status(ctrl_a, "build_editor")
    assert st["active"] is None
    assert st["next"] is None
    assert len(st["recent_done"]) == 2


def test_dead_active_runner_reclaimed_without_losing_keys(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(tmp_path / "broker"))
    ctrl, _, _ = _make_dual_project(tmp_path)

    ue_build.submit_build(
        ctrl, "key-a", "build_editor",
        pid_alive_fn=lambda _pid: False,
        spawn_fn=lambda _q: 11111,
    )
    # Simulate runner 11111 dying: next submit reclaims key-a + adds key-b into new active.
    r2 = ue_build.submit_build(
        ctrl, "key-b", "build_editor",
        pid_alive_fn=lambda _pid: False,
        spawn_fn=lambda _q: 22222,
    )
    assert r2["slot"] == "active"
    assert r2["keys"] == ["key-a", "key-b"]
    assert r2["runner_pid"] == 22222


def test_editor_running_blocks_until_timeout_and_fails_honestly(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(tmp_path / "broker"))
    ctrl, _, _ = _make_dual_project(tmp_path)

    r = ue_build.submit_build(ctrl, "key-a", "build_editor", no_spawn=True)
    executed = False

    def should_not_run(*_args, **_kwargs) -> dict:
        nonlocal executed
        executed = True
        return {"ok": True, "exit_code": 0}

    done = ue_build.run_queue(
        pathlib.Path(r["queue_dir"]),
        toolchain_exec_fn=should_not_run,
        editor_running_fn=lambda: True,
        editor_wait_sec=0.05,
        editor_poll_sec=0.01,
    )
    assert executed is False
    assert len(done) == 1
    assert done[0]["ok"] is False
    assert done[0]["reason"] == "editor-running"


def test_cli_submit_wait_and_status_end_to_end(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    broker_dir = tmp_path / "broker"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker_dir))
    ctrl, _, _ = _make_dual_project(tmp_path)

    env = dict(os.environ)
    env[ue_build.ENV_UE_BUILD_DIR] = str(broker_dir)
    env[ue_build.ENV_EDITOR_WAIT_SEC] = "0"
    mw_py = MW_DIR / "mw.py"

    sub = subprocess.run(
        [sys.executable, str(mw_py), "ue-build", "submit", "--project", str(ctrl), "--key", "key-e2e", "--toolchain", "build_editor", "--json"],
        capture_output=True, text=True, env=env, check=False,
    )
    assert sub.returncode == 0, sub.stderr
    sub_data = json.loads(sub.stdout)
    assert sub_data["slot"] == "active"

    wait = subprocess.run(
        [sys.executable, str(mw_py), "ue-build", "wait", "--project", str(ctrl), "--toolchain", "build_editor", "--batch", sub_data["batch_id"], "--timeout", "30", "--json"],
        capture_output=True, text=True, env=env, check=False,
    )
    assert wait.returncode == 0, wait.stderr
    wait_data = json.loads(wait.stdout)
    assert wait_data["ok"] is True
    assert wait_data["keys"] == ["key-e2e"]
    assert pathlib.Path(wait_data["run_dir"]).is_dir()

    st = subprocess.run(
        [sys.executable, str(mw_py), "ue-build", "status", "--project", str(ctrl), "--toolchain", "build_editor", "--key", "key-e2e", "--json"],
        capture_output=True, text=True, env=env, check=False,
    )
    assert st.returncode == 0, st.stderr
    st_data = json.loads(st.stdout)
    assert st_data["active"] is None
    assert len(st_data["recent_done"]) == 1


def test_watch_coalesced_and_forwarded_to_toolchain(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    broker_dir = tmp_path / "broker-watch"
    monkeypatch.setenv(ue_build.ENV_UE_BUILD_DIR, str(broker_dir))
    ctrl, _, _ = _make_dual_project(tmp_path)
    f1 = ctrl / "a.cpp"
    f2 = ctrl / "b.cpp"
    f1.write_text("int a = 1;\n", encoding="utf-8")
    f2.write_text("int b = 2;\n", encoding="utf-8")

    # 1) Coalescing merges and deduplicates watch lists across next-slot submits.
    r1 = ue_build.submit_build(
        ctrl, "k1", "build_editor", watch=[str(f1)],
        pid_alive_fn=lambda pid: pid == 99999,
        spawn_fn=lambda _q: 99999,
    )
    assert r1["watch"] == [str(f1)]
    r2 = ue_build.submit_build(
        ctrl, "k2", "build_editor", watch=[str(f1), str(f2)],
        pid_alive_fn=lambda pid: pid == 99999,
        spawn_fn=lambda _q: 88888,
    )
    assert r2["slot"] == "next"
    assert r2["next_watch"] == [str(f1), str(f2)]

    # 2) End-to-end CLI submit --watch populates meta.json `watched` in ue-toolchain run.
    broker_e2e = tmp_path / "broker-watch-e2e"
    env = dict(os.environ)
    env[ue_build.ENV_UE_BUILD_DIR] = str(broker_e2e)
    env[ue_build.ENV_EDITOR_WAIT_SEC] = "0"
    mw_py = MW_DIR / "mw.py"

    sub = subprocess.run(
        [
            sys.executable, str(mw_py), "ue-build", "submit",
            "--project", str(ctrl), "--key", "key-watch", "--toolchain", "build_editor",
            "--watch", str(f1), "--watch", str(f2), "--json",
        ],
        capture_output=True, text=True, env=env, check=False,
    )
    assert sub.returncode == 0, sub.stderr
    sub_data = json.loads(sub.stdout)
    assert sub_data["watch"] == [str(f1), str(f2)]

    wait = subprocess.run(
        [
            sys.executable, str(mw_py), "ue-build", "wait",
            "--project", str(ctrl), "--toolchain", "build_editor",
            "--batch", sub_data["batch_id"], "--timeout", "30", "--json",
        ],
        capture_output=True, text=True, env=env, check=False,
    )
    assert wait.returncode == 0, wait.stderr
    wait_data = json.loads(wait.stdout)
    assert wait_data["ok"] is True
    assert wait_data["watch"] == [str(f1), str(f2)]
    meta = json.loads((pathlib.Path(wait_data["run_dir"]) / "meta.json").read_text(encoding="utf-8"))
    assert len(meta.get("watched") or []) == 2
