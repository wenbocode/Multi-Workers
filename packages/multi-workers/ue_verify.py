"""Dual-mode UE verification runner (`mw ue-verify`).

Provides standardized, non-Computer-Use verification primitives for dual UE
workspaces:
  - `automation`: headless `UnrealEditor-Cmd.exe` Automation Test runner with
    `index.json` report parsing, error signature scanning, and `--watch`
    source drift detection.
  - `editor`: headed `UnrealEditor.exe` driver using `-ExecCmds="PY <driver>"`
    (never `-ExecutePythonScript`), single-instance serialization, `Cmd: PY`
    self-proof, `0xC0000142` DLL-init crash detection, optional Win32
    `WM_CLOSE` modal watchdog, and `--expect-verify` log contract checks.
  - `status`: inspect physical-target coordination state (active verify slot,
    live Editor processes, active `ue-build` batches).
"""
from __future__ import annotations

import ctypes
from datetime import datetime, timezone
import hashlib
import json
import os
import pathlib
import re
import shlex
import subprocess
import sys
import threading
import time
from typing import Any, Callable
import uuid

import mw_common
import ue_build


DLL_INIT_FAILED_CODES = frozenset((-1073741502, 0xC0000142))
LOCK_DEADLINE_S = 10.0
DEFAULT_AUTOMATION_TIMEOUT_SEC = 600.0
DEFAULT_EDITOR_TIMEOUT_SEC = 900.0
DEFAULT_IDLE_TIMEOUT_SEC = 240.0
IDLE_POLL_INTERVAL_SEC = 0.25

_UE_ERROR_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"LogWindows:\s*Error:", re.IGNORECASE),
    re.compile(r"Assertion failed:", re.IGNORECASE),
    re.compile(r"Ensure condition failed:", re.IGNORECASE),
    re.compile(r"Fatal error:", re.IGNORECASE),
    re.compile(r"Unhandled Exception", re.IGNORECASE),
    re.compile(r"LogAutomationController:\s*Error:", re.IGNORECASE),
)


class UeVerifyError(RuntimeError):
    """Structured error raised by ue_verify operations."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json_atomic(path: pathlib.Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{uuid.uuid4().hex[:6]}")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _eol_sha256(path: pathlib.Path) -> str:
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()


def _snapshot_watch_files(paths: list[str] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in paths or []:
        p = pathlib.Path(raw).resolve()
        if not p.is_file():
            raise UeVerifyError(f"--watch path is not a file: {raw}")
        out[str(p)] = _eol_sha256(p)
    return out


def _check_watch_drift(before: dict[str, str]) -> list[str]:
    drifted: list[str] = []
    for path_str, expected in before.items():
        p = pathlib.Path(path_str)
        if not p.is_file() or _eol_sha256(p) != expected:
            drifted.append(path_str)
    return drifted


def _split_extra_args(raw: str | None) -> list[str]:
    if not raw or not raw.strip():
        return []
    return shlex.split(raw.strip(), posix=False)


def _format_cmd(argv: list[str]) -> str:
    parts: list[str] = []
    for arg in argv:
        if not arg or any(ch in arg for ch in (" ", "\t", '"')):
            parts.append('"' + arg.replace('"', '\\"') + '"')
        else:
            parts.append(arg)
    return " ".join(parts)


def resolve_verify_target(project_dir: pathlib.Path) -> dict[str, Any]:
    """Load dual target.yml and derive UE binaries and physical target lock dir."""
    project = project_dir.resolve()
    try:
        config = mw_common.load_target_config(project)
    except mw_common.TargetConfigError as exc:
        raise UeVerifyError(f"target config {exc.kind}: {exc}") from exc
    if config.get("mode") != "dual":
        raise UeVerifyError(f"mw ue-verify requires dual mode (got mode={config.get('mode')!r})")
    game_root = config.get("game_root")
    engine_root = config.get("engine_root")
    uproject = config.get("uproject")
    if not game_root:
        raise UeVerifyError("dual mode requires game_root")
    if not engine_root:
        raise UeVerifyError("dual mode requires engine_root")
    if not uproject:
        raise UeVerifyError("dual mode requires uproject")
    engine_path = pathlib.Path(engine_root)
    bin_dir = engine_path / "Engine" / "Binaries" / "Win64"
    phys_id = ue_build.compute_phys_id(str(game_root), str(engine_root))
    phys_dir = ue_build.phys_dir_for(str(game_root), str(engine_root))
    return {
        "control_root": str(pathlib.Path(config["control_root"]).resolve()),
        "game_root": str(game_root),
        "engine_root": str(engine_root),
        "uproject": str(uproject),
        "editor_exe": str(bin_dir / "UnrealEditor.exe"),
        "editor_cmd_exe": str(bin_dir / "UnrealEditor-Cmd.exe"),
        "phys_id": phys_id,
        "phys_dir": phys_dir,
    }


def _acquire_verify_slot(
    phys_dir: pathlib.Path,
    *,
    mode: str,
    key: str | None,
    run_dir: pathlib.Path,
    pid_alive_fn: Callable[[int | None], bool] = ue_build.is_pid_alive,
) -> tuple[bool, dict[str, Any] | None]:
    phys_dir.mkdir(parents=True, exist_ok=True)
    lock = phys_dir / "verify.lock"
    slot_file = phys_dir / "verify.json"
    mw_common.acquire_lock(lock, deadline_s=LOCK_DEADLINE_S)
    try:
        existing = ue_build._read_json(slot_file)
        if isinstance(existing, dict) and pid_alive_fn(existing.get("pid")):
            return False, existing
        holder = {
            "pid": os.getpid(),
            "mode": mode,
            "key": key or "",
            "run_dir": str(run_dir),
            "started_at": _utc_now(),
        }
        _write_json_atomic(slot_file, holder)
        return True, holder
    finally:
        mw_common.release_lock(lock)


def _release_verify_slot(phys_dir: pathlib.Path) -> None:
    lock = phys_dir / "verify.lock"
    slot_file = phys_dir / "verify.json"
    if not phys_dir.is_dir():
        return
    try:
        mw_common.acquire_lock(lock, deadline_s=LOCK_DEADLINE_S)
    except Exception:
        return
    try:
        existing = ue_build._read_json(slot_file)
        if isinstance(existing, dict) and existing.get("pid") == os.getpid():
            try:
                slot_file.unlink()
            except FileNotFoundError:
                pass
    finally:
        mw_common.release_lock(lock)


def _wait_build_if_requested(
    project_dir: pathlib.Path,
    wait_build: str | None,
    *,
    key: str | None,
    build_batch: str | None,
    build_timeout: float,
    wait_build_fn: Callable[..., dict[str, Any]] = ue_build.wait_for_build,
) -> tuple[dict[str, Any] | None, str | None]:
    if not wait_build:
        return None, None
    try:
        receipt = wait_build_fn(
            project_dir,
            wait_build,
            key=key,
            batch_id=build_batch,
            timeout_sec=build_timeout,
        )
    except ue_build.UeBuildError as exc:
        return None, f"build-wait-failed: {exc}"
    if not receipt.get("ok"):
        return receipt, f"build-failed: batch={receipt.get('batch_id')} exit={receipt.get('exit_code')}"
    return receipt, None


def scan_ue_errors(log_text: str) -> list[str]:
    hits: list[str] = []
    for idx, line in enumerate(log_text.splitlines(), start=1):
        if any(pat.search(line) for pat in _UE_ERROR_PATTERNS):
            hits.append(f"L{idx}: {line}")
    return hits


def parse_automation_report(report_dir: pathlib.Path) -> dict[str, Any]:
    """Parse UE Automation index.json report if present."""
    index_path = report_dir / "index.json"
    if not index_path.is_file():
        return {
            "report_parsed": False,
            "report_path": str(index_path),
            "succeeded": 0,
            "succeeded_with_warnings": 0,
            "failed": 0,
            "not_run": 0,
            "total": 0,
            "failed_tests": [],
        }
    try:
        raw = index_path.read_text(encoding="utf-8-sig", errors="replace")
        data = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "report_parsed": False,
            "report_path": str(index_path),
            "parse_error": str(exc),
            "succeeded": 0,
            "succeeded_with_warnings": 0,
            "failed": 0,
            "not_run": 0,
            "total": 0,
            "failed_tests": [],
        }
    succeeded = int(data.get("succeeded", 0) or 0)
    warn = int(data.get("succeededWithWarnings", 0) or 0)
    failed = int(data.get("failed", 0) or 0)
    not_run = int(data.get("notRun", 0) or 0)
    tests = data.get("tests") if isinstance(data.get("tests"), list) else []
    failed_tests: list[str] = []
    for item in tests:
        if not isinstance(item, dict):
            continue
        state = str(item.get("state") or "")
        if state.lower() == "fail":
            name = str(item.get("fullTestPath") or item.get("testDisplayName") or "unknown")
            failed_tests.append(name)
    total = succeeded + warn + failed + not_run
    if total == 0 and tests:
        total = len(tests)
    return {
        "report_parsed": True,
        "report_path": str(index_path),
        "succeeded": succeeded,
        "succeeded_with_warnings": warn,
        "failed": failed,
        "not_run": not_run,
        "total": total,
        "failed_tests": failed_tests,
    }


def _kill_process_tree(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            capture_output=True,
            text=True,
            check=False,
        )
        return
    try:
        os.kill(pid, 9)
    except OSError:
        pass


def _start_modal_watchdog(
    pid: int,
    titles: list[str],
    watcher_log: pathlib.Path,
    stop_event: threading.Event,
) -> threading.Thread:
    """Poll Win32 top-level windows belonging to `pid` and send WM_CLOSE on exact title match."""
    wanted = {t for t in titles if t}
    lines: list[str] = []
    closed_count = 0

    def _run() -> None:
        nonlocal closed_count
        if os.name != "nt" or not wanted:
            return
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        WM_CLOSE = 0x0010
        EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        seen_hwnds: set[int] = set()

        while not stop_event.is_set():
            current_hwnds: set[int] = set()

            def _cb(hwnd: int, _lparam: int) -> bool:
                nonlocal closed_count
                if not user32.IsWindowVisible(hwnd):
                    return True
                proc_id = ctypes.c_ulong(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc_id))
                if proc_id.value != pid:
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value
                if title in wanted:
                    current_hwnds.add(hwnd)
                    if hwnd not in seen_hwnds:
                        seen_hwnds.add(hwnd)
                        lines.append(f"{_utc_now()} WINDOW_SEEN pid={pid} hwnd={hwnd} title={title!r}")
                        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
                        closed_count += 1
                return True

            try:
                user32.EnumWindows(EnumWindowsProc(_cb), 0)
            except Exception as exc:
                lines.append(f"{_utc_now()} WATCHER_ERROR {exc}")
            for gone in list(seen_hwnds - current_hwnds):
                seen_hwnds.discard(gone)
                lines.append(f"{_utc_now()} WINDOW_GONE pid={pid} hwnd={gone}")
            stop_event.wait(0.2)

        lines.append(f"{_utc_now()} WATCHER_DONE closed={closed_count}")
        watcher_log.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    return thread


def _stat_signature(path: pathlib.Path | None) -> tuple[int, int] | None:
    if path is None:
        return None
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns)


def _default_spawn_and_wait(
    argv: list[str],
    cwd: str,
    timeout_sec: float,
    modal_titles: list[str] | None,
    watcher_log: pathlib.Path | None,
    *,
    idle_timeout_sec: float | None = None,
    abslog_path: pathlib.Path | None = None,
    poll_interval_sec: float = IDLE_POLL_INTERVAL_SEC,
) -> dict[str, Any]:
    t0 = time.monotonic()
    effective_wall = max(0.05, float(timeout_sec))
    effective_idle = float(idle_timeout_sec) if (idle_timeout_sec is not None and float(idle_timeout_sec) > 0) else None
    poll_step = max(0.01, min(float(poll_interval_sec), 0.25))

    proc = subprocess.Popen(
        argv,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    stop_event = threading.Event()
    watcher_thread: threading.Thread | None = None
    if modal_titles and watcher_log is not None:
        watcher_thread = _start_modal_watchdog(proc.pid, modal_titles, watcher_log, stop_event)

    activity_lock = threading.Lock()
    last_activity = [t0]
    stdout_chunks: list[str] = []

    def _drain_stdout() -> None:
        stream = proc.stdout
        if stream is None:
            return
        try:
            while True:
                chunk = stream.read(4096)
                if not chunk:
                    break
                stdout_chunks.append(chunk)
                with activity_lock:
                    last_activity[0] = time.monotonic()
        except Exception:
            pass
        finally:
            try:
                stream.close()
            except Exception:
                pass

    reader_thread = threading.Thread(target=_drain_stdout, daemon=True)
    reader_thread.start()

    last_log_sig = _stat_signature(abslog_path)
    timed_out = False
    timeout_kind: str | None = None
    try:
        while True:
            rc = proc.poll()
            if rc is not None:
                exit_code = int(rc)
                break
            now = time.monotonic()
            sig = _stat_signature(abslog_path)
            if sig != last_log_sig:
                last_log_sig = sig
                with activity_lock:
                    if now > last_activity[0]:
                        last_activity[0] = now

            elapsed_wall = now - t0
            if elapsed_wall >= effective_wall:
                timed_out = True
                timeout_kind = "wall"
                _kill_process_tree(proc.pid)
                if proc.poll() is None:
                    try:
                        proc.kill()
                    except OSError:
                        pass
                exit_code = -1
                break

            if effective_idle is not None:
                with activity_lock:
                    idle_for = now - last_activity[0]
                if idle_for >= effective_idle:
                    timed_out = True
                    timeout_kind = "idle"
                    _kill_process_tree(proc.pid)
                    if proc.poll() is None:
                        try:
                            proc.kill()
                        except OSError:
                            pass
                    exit_code = -1
                    break
                remaining = min(effective_wall - elapsed_wall, effective_idle - idle_for)
            else:
                remaining = effective_wall - elapsed_wall

            time.sleep(max(0.01, min(poll_step, remaining)))

        if timed_out:
            try:
                proc.wait(timeout=5.0)
            except Exception:
                pass
        reader_thread.join(timeout=5.0)
    finally:
        stop_event.set()
        if watcher_thread is not None:
            watcher_thread.join(timeout=2.0)

    return {
        "pid": proc.pid,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "timeout_kind": timeout_kind,
        "seconds": round(time.monotonic() - t0, 2),
        "stdout": "".join(stdout_chunks),
    }


def _read_run_log(abslog_path: pathlib.Path, fallback_stdout: str) -> tuple[str, bool]:
    if abslog_path.is_file():
        return abslog_path.read_text(encoding="utf-8", errors="replace"), True
    return fallback_stdout, False


def _write_standard_artifacts(
    run_dir: pathlib.Path,
    *,
    argv: list[str],
    log_text: str,
    abslog_path: pathlib.Path,
    exit_code: int,
    errors: list[str],
    verdict: dict[str, Any],
) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "cmd.txt").write_text(_format_cmd(argv) + "\n", encoding="utf-8", newline="\n")
    if not abslog_path.is_file():
        abslog_path.write_text(log_text, encoding="utf-8", newline="\n")
    (run_dir / "exit.txt").write_text(f"{exit_code}\n", encoding="utf-8", newline="\n")
    (run_dir / "errors.txt").write_text(
        ("\n".join(errors) + "\n") if errors else "",
        encoding="utf-8",
        newline="\n",
    )
    _write_json_atomic(run_dir / "verdict.json", verdict)


def run_automation(
    project_dir: pathlib.Path,
    test_filter: str,
    out_dir: pathlib.Path,
    *,
    key: str | None = None,
    wait_build: str | None = None,
    build_batch: str | None = None,
    build_timeout: float = 3600.0,
    null_rhi: bool = True,
    timeout_sec: float = DEFAULT_AUTOMATION_TIMEOUT_SEC,
    idle_timeout_sec: float | None = DEFAULT_IDLE_TIMEOUT_SEC,
    watch: list[str] | None = None,
    extra_args: str | None = None,
    exec_fn: Callable[[list[str], str, float, list[str] | None, pathlib.Path | None], dict[str, Any]] = _default_spawn_and_wait,
    editor_running_fn: Callable[[], bool] = ue_build.is_editor_running,
    active_build_fn: Callable[..., dict[str, Any] | None] = ue_build.has_active_build_for_phys,
    wait_build_fn: Callable[..., dict[str, Any]] = ue_build.wait_for_build,
    pid_alive_fn: Callable[[int | None], bool] = ue_build.is_pid_alive,
    check_binary_exists: bool = True,
) -> dict[str, Any]:
    clean_filter = test_filter.strip()
    if not clean_filter:
        raise UeVerifyError("--filter must be non-empty")
    meta = resolve_verify_target(project_dir)
    run_dir = out_dir.resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "run.log"
    report_dir = run_dir / "report"

    before_watch = _snapshot_watch_files(watch)

    build_receipt, build_err = _wait_build_if_requested(
        project_dir,
        wait_build,
        key=key,
        build_batch=build_batch,
        build_timeout=build_timeout,
        wait_build_fn=wait_build_fn,
    )
    if build_err is not None:
        verdict = {
            "schema_version": 1,
            "mode": "automation",
            "ok": False,
            "reason": build_err,
            "phys_id": meta["phys_id"],
            "filter": clean_filter,
            "build_batch_id": build_receipt.get("batch_id") if build_receipt else build_batch,
            "build_run_dir": build_receipt.get("run_dir") if build_receipt else None,
            "run_dir": str(run_dir),
            "timestamp": _utc_now(),
        }
        _write_json_atomic(run_dir / "verdict.json", verdict)
        return verdict

    active_build = active_build_fn(meta["game_root"], meta["engine_root"], pid_alive_fn=pid_alive_fn)
    if active_build is not None:
        verdict = {
            "schema_version": 1,
            "mode": "automation",
            "ok": False,
            "reason": f"build-running: toolchain={active_build.get('toolchain')} batch={active_build.get('batch_id')}",
            "phys_id": meta["phys_id"],
            "filter": clean_filter,
            "active_build": active_build,
            "run_dir": str(run_dir),
            "timestamp": _utc_now(),
        }
        _write_json_atomic(run_dir / "verdict.json", verdict)
        return verdict

    acquired, holder = _acquire_verify_slot(
        meta["phys_dir"],
        mode="automation",
        key=key,
        run_dir=run_dir,
        pid_alive_fn=pid_alive_fn,
    )
    if not acquired:
        verdict = {
            "schema_version": 1,
            "mode": "automation",
            "ok": False,
            "reason": f"verify-slot-busy: pid={holder.get('pid') if holder else 'unknown'}",
            "phys_id": meta["phys_id"],
            "holder": holder,
            "run_dir": str(run_dir),
            "timestamp": _utc_now(),
        }
        _write_json_atomic(run_dir / "verdict.json", verdict)
        return verdict

    try:
        if check_binary_exists and not pathlib.Path(meta["editor_cmd_exe"]).is_file():
            raise UeVerifyError(f"UnrealEditor-Cmd.exe not found: {meta['editor_cmd_exe']}")

        if editor_running_fn():
            verdict = {
                "schema_version": 1,
                "mode": "automation",
                "ok": False,
                "reason": "editor-already-running",
                "phys_id": meta["phys_id"],
                "filter": clean_filter,
                "run_dir": str(run_dir),
                "timestamp": _utc_now(),
            }
            _write_json_atomic(run_dir / "verdict.json", verdict)
            return verdict

        report_dir.mkdir(parents=True, exist_ok=True)
        argv = [
            meta["editor_cmd_exe"],
            meta["uproject"],
            f"-ExecCmds=Automation RunTests {clean_filter}; Quit",
            "-unattended",
            "-nop4",
            "-nosplash",
            "-ini:Engine:[/Script/PythonScriptPlugin.PythonScriptPluginSettings]:bRunPipInstallOnStartup=False",
        ]
        if null_rhi:
            argv.append("-NullRHI")
        argv.extend(
            [
                f"-abslog={log_path}",
                f"-ReportExportPath={report_dir}",
            ]
        )
        argv.extend(_split_extra_args(extra_args))

        if exec_fn is _default_spawn_and_wait:
            exec_res = _default_spawn_and_wait(
                argv,
                meta["control_root"],
                timeout_sec,
                None,
                None,
                idle_timeout_sec=idle_timeout_sec,
                abslog_path=log_path,
            )
        else:
            exec_res = exec_fn(argv, meta["control_root"], timeout_sec, None, None)
        exit_code = int(exec_res.get("exit_code", 1))
        timed_out = bool(exec_res.get("timed_out", False))
        timeout_kind = str(exec_res.get("timeout_kind") or "wall") if timed_out else None
        log_text, abslog_created = _read_run_log(log_path, str(exec_res.get("stdout") or ""))
        errors = scan_ue_errors(log_text)
        report = parse_automation_report(report_dir)
        drifted = _check_watch_drift(before_watch)

        reason: str | None = None
        if timed_out:
            reason = f"timeout:{timeout_kind}"
        elif exit_code in DLL_INIT_FAILED_CODES and not abslog_created:
            reason = "dll-init-failed"
        elif drifted:
            reason = "watch-drift"
        elif exit_code != 0:
            reason = f"nonzero-exit:{exit_code}"
        elif not report["report_parsed"]:
            reason = "report-missing"
        elif report["total"] <= 0:
            reason = "no-tests-matched"
        elif report["failed"] > 0:
            reason = f"tests-failed:{report['failed']}"
        elif errors:
            reason = f"error-signatures:{len(errors)}"

        verdict = {
            "schema_version": 1,
            "mode": "automation",
            "ok": reason is None,
            "reason": reason,
            "phys_id": meta["phys_id"],
            "filter": clean_filter,
            "null_rhi": null_rhi,
            "exit_code": exit_code,
            "timed_out": timed_out,
            "timeout_kind": timeout_kind,
            "timeout_sec": float(timeout_sec),
            "idle_timeout_sec": float(idle_timeout_sec) if (idle_timeout_sec is not None and float(idle_timeout_sec) > 0) else None,
            "seconds": float(exec_res.get("seconds", 0.0)),
            "abslog_created": abslog_created,
            "error_line_count": len(errors),
            "report": report,
            "watch_drifted": drifted,
            "build_batch_id": build_receipt.get("batch_id") if build_receipt else None,
            "build_run_dir": build_receipt.get("run_dir") if build_receipt else None,
            "run_dir": str(run_dir),
            "timestamp": _utc_now(),
        }
        _write_standard_artifacts(
            run_dir,
            argv=argv,
            log_text=log_text,
            abslog_path=log_path,
            exit_code=exit_code,
            errors=errors,
            verdict=verdict,
        )
        return verdict
    finally:
        _release_verify_slot(meta["phys_dir"])


def run_editor(
    project_dir: pathlib.Path,
    driver_path: pathlib.Path,
    out_dir: pathlib.Path,
    *,
    key: str | None = None,
    wait_build: str | None = None,
    build_batch: str | None = None,
    build_timeout: float = 3600.0,
    modal_titles: list[str] | None = None,
    expect_verify: list[str] | None = None,
    timeout_sec: float = DEFAULT_EDITOR_TIMEOUT_SEC,
    idle_timeout_sec: float | None = DEFAULT_IDLE_TIMEOUT_SEC,
    watch: list[str] | None = None,
    extra_args: str | None = None,
    exec_fn: Callable[[list[str], str, float, list[str] | None, pathlib.Path | None], dict[str, Any]] = _default_spawn_and_wait,
    editor_running_fn: Callable[[], bool] = ue_build.is_editor_running,
    active_build_fn: Callable[..., dict[str, Any] | None] = ue_build.has_active_build_for_phys,
    wait_build_fn: Callable[..., dict[str, Any]] = ue_build.wait_for_build,
    pid_alive_fn: Callable[[int | None], bool] = ue_build.is_pid_alive,
    check_binary_exists: bool = True,
) -> dict[str, Any]:
    resolved_driver = driver_path.resolve()
    if not resolved_driver.is_file():
        raise UeVerifyError(f"--driver file not found: {driver_path}")
    extra_argv = _split_extra_args(extra_args)
    if any("executepythonscript" in a.lower() for a in extra_argv):
        raise UeVerifyError("-ExecutePythonScript is forbidden (sets GIsRunningUnattendedScript=true); use --driver")

    meta = resolve_verify_target(project_dir)
    run_dir = out_dir.resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "run.log"
    watcher_log = run_dir / "modal_watcher.log" if modal_titles else None

    before_watch = _snapshot_watch_files(watch)

    build_receipt, build_err = _wait_build_if_requested(
        project_dir,
        wait_build,
        key=key,
        build_batch=build_batch,
        build_timeout=build_timeout,
        wait_build_fn=wait_build_fn,
    )
    if build_err is not None:
        verdict = {
            "schema_version": 1,
            "mode": "editor",
            "ok": False,
            "reason": build_err,
            "phys_id": meta["phys_id"],
            "driver": str(resolved_driver),
            "build_batch_id": build_receipt.get("batch_id") if build_receipt else build_batch,
            "build_run_dir": build_receipt.get("run_dir") if build_receipt else None,
            "run_dir": str(run_dir),
            "timestamp": _utc_now(),
        }
        _write_json_atomic(run_dir / "verdict.json", verdict)
        return verdict

    active_build = active_build_fn(meta["game_root"], meta["engine_root"], pid_alive_fn=pid_alive_fn)
    if active_build is not None:
        verdict = {
            "schema_version": 1,
            "mode": "editor",
            "ok": False,
            "reason": f"build-running: toolchain={active_build.get('toolchain')} batch={active_build.get('batch_id')}",
            "phys_id": meta["phys_id"],
            "driver": str(resolved_driver),
            "active_build": active_build,
            "run_dir": str(run_dir),
            "timestamp": _utc_now(),
        }
        _write_json_atomic(run_dir / "verdict.json", verdict)
        return verdict

    acquired, holder = _acquire_verify_slot(
        meta["phys_dir"],
        mode="editor",
        key=key,
        run_dir=run_dir,
        pid_alive_fn=pid_alive_fn,
    )
    if not acquired:
        verdict = {
            "schema_version": 1,
            "mode": "editor",
            "ok": False,
            "reason": f"verify-slot-busy: pid={holder.get('pid') if holder else 'unknown'}",
            "phys_id": meta["phys_id"],
            "holder": holder,
            "run_dir": str(run_dir),
            "timestamp": _utc_now(),
        }
        _write_json_atomic(run_dir / "verdict.json", verdict)
        return verdict

    try:
        if check_binary_exists and not pathlib.Path(meta["editor_exe"]).is_file():
            raise UeVerifyError(f"UnrealEditor.exe not found: {meta['editor_exe']}")

        if editor_running_fn():
            verdict = {
                "schema_version": 1,
                "mode": "editor",
                "ok": False,
                "reason": "editor-already-running",
                "phys_id": meta["phys_id"],
                "driver": str(resolved_driver),
                "run_dir": str(run_dir),
                "timestamp": _utc_now(),
            }
            _write_json_atomic(run_dir / "verdict.json", verdict)
            return verdict

        argv = [
            meta["editor_exe"],
            meta["uproject"],
            "-EnablePlugins=PythonScriptPlugin",
            "-skipcompile",
            "-ini:Engine:[/Script/PythonScriptPlugin.PythonScriptPluginSettings]:bRunPipInstallOnStartup=False",
            f"-ExecCmds=PY {resolved_driver}",
            f"-abslog={log_path}",
            "-NoSplash",
        ]
        argv.extend(extra_argv)

        if exec_fn is _default_spawn_and_wait:
            exec_res = _default_spawn_and_wait(
                argv,
                meta["control_root"],
                timeout_sec,
                modal_titles,
                watcher_log,
                idle_timeout_sec=idle_timeout_sec,
                abslog_path=log_path,
            )
        else:
            exec_res = exec_fn(argv, meta["control_root"], timeout_sec, modal_titles, watcher_log)
        exit_code = int(exec_res.get("exit_code", 1))
        timed_out = bool(exec_res.get("timed_out", False))
        timeout_kind = str(exec_res.get("timeout_kind") or "wall") if timed_out else None
        log_text, abslog_created = _read_run_log(log_path, str(exec_res.get("stdout") or ""))
        errors = scan_ue_errors(log_text)
        drifted = _check_watch_drift(before_watch)

        cmd_py_count = len(re.findall(r"Cmd:\s*PY\b", log_text))
        missing_tokens = [tok for tok in (expect_verify or []) if tok and tok not in log_text]

        reason: str | None = None
        if timed_out:
            reason = f"timeout:{timeout_kind}"
        elif exit_code in DLL_INIT_FAILED_CODES and not abslog_created:
            reason = "dll-init-failed"
        elif drifted:
            reason = "watch-drift"
        elif cmd_py_count != 1:
            reason = f"driver-not-executed:cmd_py={cmd_py_count}"
        elif exit_code != 0:
            reason = f"nonzero-exit:{exit_code}"
        elif missing_tokens:
            reason = f"missing-verify-token:{','.join(missing_tokens)}"
        elif errors:
            reason = f"error-signatures:{len(errors)}"

        verdict = {
            "schema_version": 1,
            "mode": "editor",
            "ok": reason is None,
            "reason": reason,
            "phys_id": meta["phys_id"],
            "driver": str(resolved_driver),
            "exit_code": exit_code,
            "timed_out": timed_out,
            "timeout_kind": timeout_kind,
            "timeout_sec": float(timeout_sec),
            "idle_timeout_sec": float(idle_timeout_sec) if (idle_timeout_sec is not None and float(idle_timeout_sec) > 0) else None,
            "seconds": float(exec_res.get("seconds", 0.0)),
            "abslog_created": abslog_created,
            "cmd_py_count": cmd_py_count,
            "missing_verify_tokens": missing_tokens,
            "error_line_count": len(errors),
            "modal_watcher_log": str(watcher_log) if watcher_log and watcher_log.is_file() else None,
            "watch_drifted": drifted,
            "build_batch_id": build_receipt.get("batch_id") if build_receipt else None,
            "build_run_dir": build_receipt.get("run_dir") if build_receipt else None,
            "run_dir": str(run_dir),
            "timestamp": _utc_now(),
        }
        _write_standard_artifacts(
            run_dir,
            argv=argv,
            log_text=log_text,
            abslog_path=log_path,
            exit_code=exit_code,
            errors=errors,
            verdict=verdict,
        )
        return verdict
    finally:
        _release_verify_slot(meta["phys_dir"])


def get_verify_status(
    project_dir: pathlib.Path,
    *,
    editor_running_fn: Callable[[], bool] = ue_build.is_editor_running,
    active_build_fn: Callable[..., dict[str, Any] | None] = ue_build.has_active_build_for_phys,
    pid_alive_fn: Callable[[int | None], bool] = ue_build.is_pid_alive,
) -> dict[str, Any]:
    meta = resolve_verify_target(project_dir)
    verify_holder = ue_build.active_verify_holder(meta["game_root"], meta["engine_root"], pid_alive_fn=pid_alive_fn)
    active_build = active_build_fn(meta["game_root"], meta["engine_root"], pid_alive_fn=pid_alive_fn)
    return {
        "phys_id": meta["phys_id"],
        "phys_dir": str(meta["phys_dir"]),
        "game_root": meta["game_root"],
        "engine_root": meta["engine_root"],
        "uproject": meta["uproject"],
        "editor_exe_exists": pathlib.Path(meta["editor_exe"]).is_file(),
        "editor_cmd_exe_exists": pathlib.Path(meta["editor_cmd_exe"]).is_file(),
        "editor_running": bool(editor_running_fn()),
        "verify_holder": verify_holder,
        "active_build": active_build,
    }


def cmd_ue_verify(args: Any) -> int:
    action = args.verify_action
    try:
        if action == "status":
            res = get_verify_status(pathlib.Path(args.project))
            if args.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                print(f"[mw ue-verify] phys_id={res['phys_id']} uproject={res['uproject']}")
                print(
                    f"  binaries: editor={res['editor_exe_exists']} "
                    f"editor_cmd={res['editor_cmd_exe_exists']}"
                )
                print(f"  editor_running: {res['editor_running']}")
                print(f"  verify_holder:  {res['verify_holder'] or 'idle'}")
                print(f"  active_build:   {res['active_build'] or 'idle'}")
            return 0

        if action == "automation":
            res = run_automation(
                pathlib.Path(args.project),
                args.filter,
                pathlib.Path(args.out),
                key=args.key,
                wait_build=args.wait_build,
                build_batch=args.build_batch,
                build_timeout=float(args.build_timeout),
                null_rhi=not bool(args.no_null_rhi),
                timeout_sec=float(args.timeout),
                idle_timeout_sec=float(getattr(args, "idle_timeout", DEFAULT_IDLE_TIMEOUT_SEC)),
                watch=list(args.watch or []),
                extra_args=args.extra_args,
            )
            if args.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                verdict = "PASS" if res.get("ok") else "FAIL"
                rep = res.get("report") or {}
                print(
                    f"[mw ue-verify automation] {verdict} exit={res.get('exit_code')} "
                    f"tests={rep.get('succeeded', 0)}/{rep.get('total', 0)} "
                    f"failed={rep.get('failed', 0)} reason={res.get('reason') or 'none'} "
                    f"dir={res.get('run_dir')}"
                )
            return 0 if res.get("ok") else 1

        if action == "editor":
            res = run_editor(
                pathlib.Path(args.project),
                pathlib.Path(args.driver),
                pathlib.Path(args.out),
                key=args.key,
                wait_build=args.wait_build,
                build_batch=args.build_batch,
                build_timeout=float(args.build_timeout),
                modal_titles=list(args.modal_title or []),
                expect_verify=list(args.expect_verify or []),
                timeout_sec=float(args.timeout),
                idle_timeout_sec=float(getattr(args, "idle_timeout", DEFAULT_IDLE_TIMEOUT_SEC)),
                watch=list(args.watch or []),
                extra_args=args.extra_args,
            )
            if args.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                verdict = "PASS" if res.get("ok") else "FAIL"
                print(
                    f"[mw ue-verify editor] {verdict} exit={res.get('exit_code')} "
                    f"cmd_py={res.get('cmd_py_count', 0)} reason={res.get('reason') or 'none'} "
                    f"dir={res.get('run_dir')}"
                )
            return 0 if res.get("ok") else 1

        print(f"[mw ue-verify] Error: unknown action '{action}'", file=sys.stderr)
        return 2
    except UeVerifyError as exc:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2, ensure_ascii=False))
        else:
            print(f"[mw ue-verify] Error: {exc}", file=sys.stderr)
        return 1
