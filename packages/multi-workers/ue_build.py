"""Dual-mode UE coalescing build queue (active + single next slot).

Shares one physical-target queue across parallel keys / control workspaces:
  <base>/<target_id>/
    queue.lock          -- O_CREAT|O_EXCL short critical section
    queue.json          -- {active, next}
    done/<batch_id>.json -- immutable terminal batch receipt
    runs/               -- mw ue-toolchain run evidence directories

No persistent daemon: the first submit spawns a detached one-shot runner that
drains `active` and any coalesced `next`, then exits cleanly.
"""
from __future__ import annotations

import ctypes
from datetime import datetime, timezone
import hashlib
import inspect
import json
import os
import pathlib
import subprocess
import sys
import time
from typing import Any, Callable
import uuid

import mw_common


ENV_UE_BUILD_DIR = "MW_UE_BUILD_DIR"
ENV_UE_PHYS_DIR = "MW_UE_PHYS_DIR"
ENV_EDITOR_WAIT_SEC = "MW_UE_BUILD_EDITOR_WAIT_SEC"
DEFAULT_EDITOR_WAIT_SEC = 600.0
DEFAULT_WAIT_POLL_SEC = 0.5
LOCK_DEADLINE_S = 10.0


class UeBuildError(RuntimeError):
    """Structured error raised by ue_build operations."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm_target_path(raw: str | None) -> str:
    if not raw:
        return ""
    resolved = os.path.realpath(raw).replace("\\", "/").rstrip("/")
    if os.name == "nt" or (len(resolved) >= 2 and resolved[1] == ":"):
        resolved = resolved.lower()
    return resolved


def compute_phys_id(game_root: str, engine_root: str | None) -> str:
    """Deterministic 16-hex physical target id shared across build and verify."""
    payload = f"{_norm_target_path(game_root)}|{_norm_target_path(engine_root)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def ue_phys_base_dir() -> pathlib.Path:
    override = os.environ.get(ENV_UE_PHYS_DIR, "").strip()
    if override:
        return pathlib.Path(override)
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        return pathlib.Path(local_app) / "mw" / "ue-phys"
    return pathlib.Path.home() / ".mw" / "ue-phys"


def phys_dir_for(game_root: str, engine_root: str | None) -> pathlib.Path:
    return ue_phys_base_dir() / compute_phys_id(game_root, engine_root)


def compute_target_id(game_root: str, engine_root: str | None, toolchain: str) -> str:
    """Deterministic 16-hex target id shared verbatim with the TS extension."""
    payload = f"{_norm_target_path(game_root)}|{_norm_target_path(engine_root)}|{toolchain.strip()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def ue_build_base_dir() -> pathlib.Path:
    override = os.environ.get(ENV_UE_BUILD_DIR, "").strip()
    if override:
        return pathlib.Path(override)
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        return pathlib.Path(local_app) / "mw" / "ue-build"
    return pathlib.Path.home() / ".mw" / "ue-build"


def resolve_dual_target(project_dir: pathlib.Path, toolchain: str) -> dict[str, Any]:
    """Load dual target.yml and verify the requested toolchain exists."""
    project = project_dir.resolve()
    try:
        config = mw_common.load_target_config(project)
    except mw_common.TargetConfigError as exc:
        raise UeBuildError(f"target config {exc.kind}: {exc}") from exc
    if config.get("mode") != "dual":
        raise UeBuildError(f"mw ue-build requires dual mode (got mode={config.get('mode')!r})")
    game_root = config.get("game_root")
    if not game_root:
        raise UeBuildError("dual mode requires game_root")
    tc_map = config.get("toolchain") or {}
    if toolchain not in tc_map:
        configured = ", ".join(sorted(tc_map)) or "none"
        raise UeBuildError(f"no toolchain command named '{toolchain}' (configured: {configured})")
    engine_root = config.get("engine_root")
    tid = compute_target_id(game_root, engine_root, toolchain)
    return {
        "control_root": str(pathlib.Path(config["control_root"]).resolve()),
        "game_root": str(game_root),
        "engine_root": str(engine_root) if engine_root else None,
        "toolchain": toolchain,
        "target_id": tid,
        "queue_dir": ue_build_base_dir() / tid,
    }


def is_pid_alive(pid: int | None) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong(0)
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def is_editor_running() -> bool:
    """Detect whether any UnrealEditor.exe or UnrealEditor-Cmd.exe process is currently running."""
    if os.name != "nt":
        return False
    targets = {"unrealeditor.exe", "unrealeditor-cmd.exe"}
    try:
        TH32CS_SNAPPROCESS = 0x00000002
        INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", ctypes.c_uint32),
                ("cntUsage", ctypes.c_uint32),
                ("th32ProcessID", ctypes.c_uint32),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                ("th32ModuleID", ctypes.c_uint32),
                ("cntThreads", ctypes.c_uint32),
                ("th32ParentProcessID", ctypes.c_uint32),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", ctypes.c_uint32),
                ("szExeFile", ctypes.c_wchar * 260),
            ]

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == INVALID_HANDLE_VALUE:
            return False
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            if not kernel32.Process32FirstW(snap, ctypes.byref(entry)):
                return False
            while True:
                if entry.szExeFile.lower() in targets:
                    return True
                if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                    break
            return False
        finally:
            kernel32.CloseHandle(snap)
    except Exception:
        return False


def active_verify_holder(
    game_root: str | None,
    engine_root: str | None,
    *,
    pid_alive_fn: Callable[[int | None], bool] = is_pid_alive,
) -> dict[str, Any] | None:
    """Return the active ue-verify slot holder for this physical target if its PID is alive."""
    if not game_root:
        return None
    holder = _read_json(phys_dir_for(game_root, engine_root) / "verify.json")
    if not isinstance(holder, dict):
        return None
    if pid_alive_fn(holder.get("pid")):
        return holder
    return None


def has_active_build_for_phys(
    game_root: str,
    engine_root: str | None,
    *,
    pid_alive_fn: Callable[[int | None], bool] = is_pid_alive,
) -> dict[str, Any] | None:
    """Return an active ue-build batch targeting the same physical (game, engine) pair."""
    base = ue_build_base_dir()
    if not base.is_dir():
        return None
    want_game = _norm_target_path(game_root)
    want_engine = _norm_target_path(engine_root)
    for child in base.iterdir():
        if not child.is_dir():
            continue
        state = _read_json(_queue_file(child))
        if not isinstance(state, dict):
            continue
        if _norm_target_path(state.get("game_root")) != want_game:
            continue
        if _norm_target_path(state.get("engine_root")) != want_engine:
            continue
        active = state.get("active")
        if isinstance(active, dict) and pid_alive_fn(active.get("pid")):
            return {
                "target_id": str(state.get("target_id") or child.name),
                "toolchain": str(state.get("toolchain") or ""),
                "batch_id": str(active.get("batch_id") or ""),
                "pid": active.get("pid"),
                "keys": list(active.get("keys") or []),
            }
    return None


def _new_batch_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"{stamp}-{uuid.uuid4().hex[:6]}"


def _read_json(path: pathlib.Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _write_json_atomic(path: pathlib.Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{uuid.uuid4().hex[:6]}")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _queue_file(queue_dir: pathlib.Path) -> pathlib.Path:
    return queue_dir / "queue.json"


def _lock_file(queue_dir: pathlib.Path) -> pathlib.Path:
    return queue_dir / "queue.lock"


def _done_dir(queue_dir: pathlib.Path) -> pathlib.Path:
    return queue_dir / "done"


def _empty_queue(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "target_id": meta["target_id"],
        "game_root": meta["game_root"],
        "engine_root": meta["engine_root"],
        "toolchain": meta["toolchain"],
        "active": None,
        "next": None,
    }


def _dedup_append(keys: list[str], key: str) -> list[str]:
    out = list(keys)
    if key not in out:
        out.append(key)
    return out


def _spawn_runner_process(queue_dir: pathlib.Path) -> int:
    mw_py = pathlib.Path(__file__).resolve().parent / "mw.py"
    cmd = [sys.executable, str(mw_py), "ue-build", "_run", "--queue-dir", str(queue_dir)]
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        DETACHED_PROCESS = 0x00000008
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        CREATE_NO_WINDOW = 0x08000000
        kwargs["creationflags"] = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, **kwargs)
    return proc.pid


def _dedup_extend(items: list[str], extra: list[str] | None) -> list[str]:
    out = list(items)
    for raw in extra or []:
        if isinstance(raw, str):
            val = raw.strip()
            if val and val not in out:
                out.append(val)
    return out


def submit_build(
    project_dir: pathlib.Path,
    key: str,
    toolchain: str,
    *,
    extra_args: str | None = None,
    watch: list[str] | None = None,
    no_spawn: bool = False,
    pid_alive_fn: Callable[[int | None], bool] = is_pid_alive,
    spawn_fn: Callable[[pathlib.Path], int] = _spawn_runner_process,
) -> dict[str, Any]:
    """Enqueue `key` into active (if idle/dead) or coalesce into the single next slot."""
    clean_key = key.strip()
    if not clean_key:
        raise UeBuildError("--key must be non-empty")
    clean_watch = _dedup_extend([], watch)
    meta = resolve_dual_target(project_dir, toolchain)
    queue_dir: pathlib.Path = meta["queue_dir"]
    queue_dir.mkdir(parents=True, exist_ok=True)
    lock = _lock_file(queue_dir)
    mw_common.acquire_lock(lock, deadline_s=LOCK_DEADLINE_S)
    spawned = False
    try:
        state = _read_json(_queue_file(queue_dir)) or _empty_queue(meta)
        active = state.get("active")
        active_alive = isinstance(active, dict) and pid_alive_fn(active.get("pid"))

        if not active_alive:
            # Reclaim dead active batch's keys and watches into the new active batch so no waiter is lost.
            carried_keys: list[str] = []
            carried_watch: list[str] = []
            if isinstance(active, dict):
                for k in active.get("keys") or []:
                    if isinstance(k, str) and k:
                        carried_keys = _dedup_append(carried_keys, k)
                carried_watch = _dedup_extend(carried_watch, active.get("watch"))
            next_slot = state.get("next")
            if isinstance(next_slot, dict):
                for k in next_slot.get("keys") or []:
                    if isinstance(k, str) and k:
                        carried_keys = _dedup_append(carried_keys, k)
                carried_watch = _dedup_extend(carried_watch, next_slot.get("watch"))
            carried_keys = _dedup_append(carried_keys, clean_key)
            carried_watch = _dedup_extend(carried_watch, clean_watch)

            batch_id = _new_batch_id()
            state["active"] = {
                "batch_id": batch_id,
                "pid": None,
                "keys": carried_keys,
                "project": meta["control_root"],
                "args": extra_args,
                "watch": carried_watch,
                "started_at": _utc_now(),
            }
            state["next"] = None
            slot = "active"
            _write_json_atomic(_queue_file(queue_dir), state)
            if not no_spawn:
                runner_pid = spawn_fn(queue_dir)
                state["active"]["pid"] = runner_pid
                _write_json_atomic(_queue_file(queue_dir), state)
                spawned = True
            return {
                "ok": True,
                "slot": slot,
                "batch_id": batch_id,
                "keys": carried_keys,
                "watch": carried_watch,
                "target_id": meta["target_id"],
                "toolchain": toolchain,
                "queue_dir": str(queue_dir),
                "spawned": spawned,
                "runner_pid": state["active"]["pid"],
            }

        # Active build is running: coalesce into the single `next` slot.
        next_slot = state.get("next")
        if not isinstance(next_slot, dict):
            next_slot = {"keys": [], "project": meta["control_root"], "args": extra_args, "watch": []}
        next_keys = _dedup_append(
            [k for k in (next_slot.get("keys") or []) if isinstance(k, str) and k],
            clean_key,
        )
        next_watch = _dedup_extend(next_slot.get("watch") or [], clean_watch)
        next_slot["keys"] = next_keys
        next_slot["watch"] = next_watch
        if not next_slot.get("project"):
            next_slot["project"] = meta["control_root"]
        if extra_args and not next_slot.get("args"):
            next_slot["args"] = extra_args
        state["next"] = next_slot
        _write_json_atomic(_queue_file(queue_dir), state)
        return {
            "ok": True,
            "slot": "next",
            "batch_id": None,
            "active_batch_id": active.get("batch_id"),
            "active_keys": active.get("keys") or [],
            "next_keys": next_keys,
            "next_watch": next_watch,
            "target_id": meta["target_id"],
            "toolchain": toolchain,
            "queue_dir": str(queue_dir),
            "spawned": False,
        }
    finally:
        mw_common.release_lock(lock)


def _default_toolchain_exec(
    project: str,
    toolchain: str,
    runs_dir: pathlib.Path,
    extra_args: str | None,
    watch: list[str] | None = None,
) -> dict[str, Any]:
    mw_py = pathlib.Path(__file__).resolve().parent / "mw.py"
    runs_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        str(mw_py),
        "ue-toolchain",
        "run",
        toolchain,
        "--project",
        project,
        "--out",
        str(runs_dir),
        "--json",
    ]
    if extra_args and extra_args.strip():
        cmd.append(f"--args={extra_args.strip()}")
    for w in _dedup_extend([], watch):
        cmd.extend(["--watch", w])
    started = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    seconds = round(time.time() - started, 2)
    # Locate the newest meta.json produced under runs_dir or parse JSON tail from stdout.
    meta: dict[str, Any] | None = None
    stdout = proc.stdout or ""
    brace = stdout.rfind("\n{")
    if brace == -1 and stdout.lstrip().startswith("{"):
        brace = 0
    if brace != -1:
        try:
            parsed = json.loads(stdout[brace:])
            if isinstance(parsed, dict) and "run_dir" in parsed:
                meta = parsed
        except json.JSONDecodeError:
            meta = None
    if meta is not None:
        return {
            "ok": bool(meta.get("ok")) and proc.returncode == 0,
            "exit_code": int(meta.get("exit_code", proc.returncode)),
            "error_line_count": int(meta.get("error_line_count", 0)),
            "run_dir": str(meta.get("run_dir") or ""),
            "errors_file": str(pathlib.Path(meta["run_dir"]) / "errors.txt") if meta.get("run_dir") else None,
            "seconds": float(meta.get("seconds", seconds)),
            "reason": None if (bool(meta.get("ok")) and proc.returncode == 0) else "toolchain-failed",
        }
    return {
        "ok": False,
        "exit_code": proc.returncode,
        "error_line_count": 0,
        "run_dir": str(runs_dir),
        "errors_file": None,
        "seconds": seconds,
        "reason": (proc.stderr or proc.stdout or "toolchain-failed").strip()[:400],
    }


def _wait_for_editor_clear(
    editor_running_fn: Callable[[], bool],
    max_wait_sec: float,
    poll_sec: float = DEFAULT_WAIT_POLL_SEC,
) -> bool:
    if not editor_running_fn():
        return True
    deadline = time.monotonic() + max(0.0, max_wait_sec)
    while time.monotonic() < deadline:
        time.sleep(min(poll_sec, max(0.01, deadline - time.monotonic())))
        if not editor_running_fn():
            return True
    return not editor_running_fn()


def run_queue(
    queue_dir: pathlib.Path,
    *,
    toolchain_exec_fn: Callable[[str, str, pathlib.Path, str | None], dict[str, Any]] = _default_toolchain_exec,
    editor_running_fn: Callable[[], bool] = is_editor_running,
    editor_wait_sec: float | None = None,
    editor_poll_sec: float = DEFAULT_WAIT_POLL_SEC,
    pid_alive_fn: Callable[[int | None], bool] = is_pid_alive,
) -> list[dict[str, Any]]:
    """Drain `active` and any coalesced `next` batches, writing `done/<batch_id>.json`."""
    if editor_wait_sec is None:
        raw_wait = os.environ.get(ENV_EDITOR_WAIT_SEC, "").strip()
        try:
            editor_wait_sec = float(raw_wait) if raw_wait else DEFAULT_EDITOR_WAIT_SEC
        except ValueError:
            editor_wait_sec = DEFAULT_EDITOR_WAIT_SEC

    lock = _lock_file(queue_dir)
    done_dir = _done_dir(queue_dir)
    runs_dir = queue_dir / "runs"
    done_dir.mkdir(parents=True, exist_ok=True)
    completed: list[dict[str, Any]] = []
    my_pid = os.getpid()

    while True:
        mw_common.acquire_lock(lock, deadline_s=LOCK_DEADLINE_S)
        try:
            state = _read_json(_queue_file(queue_dir))
            if not state:
                return completed
            active = state.get("active")
            if not isinstance(active, dict):
                return completed
            existing_pid = active.get("pid")
            if existing_pid is not None and existing_pid != my_pid and pid_alive_fn(existing_pid):
                # Another live runner already owns this queue.
                return completed
            active["pid"] = my_pid
            _write_json_atomic(_queue_file(queue_dir), state)
            batch = dict(active)
            target_id = str(state.get("target_id") or queue_dir.name)
            toolchain = str(state.get("toolchain") or "")
            phys_game = state.get("game_root")
            phys_engine = state.get("engine_root")
        finally:
            mw_common.release_lock(lock)

        started_at = str(batch.get("started_at") or _utc_now())
        t0 = time.monotonic()

        def _editor_or_verify_busy() -> bool:
            if editor_running_fn():
                return True
            return active_verify_holder(phys_game, phys_engine, pid_alive_fn=pid_alive_fn) is not None

        if not _wait_for_editor_clear(_editor_or_verify_busy, editor_wait_sec, editor_poll_sec):
            busy_reason = (
                "verify-running"
                if active_verify_holder(phys_game, phys_engine, pid_alive_fn=pid_alive_fn) is not None
                and not editor_running_fn()
                else "editor-running"
            )
            result = {
                "ok": False,
                "exit_code": 1,
                "error_line_count": 0,
                "run_dir": "",
                "errors_file": None,
                "seconds": round(time.monotonic() - t0, 2),
                "reason": busy_reason,
            }
        else:
            batch_watch = _dedup_extend([], batch.get("watch"))
            exec_params = inspect.signature(toolchain_exec_fn).parameters
            if len(exec_params) >= 5 or any(
                p.kind == inspect.Parameter.VAR_POSITIONAL for p in exec_params.values()
            ):
                result = toolchain_exec_fn(
                    str(batch.get("project") or ""),
                    toolchain,
                    runs_dir,
                    batch.get("args"),
                    batch_watch,
                )
            else:
                result = toolchain_exec_fn(
                    str(batch.get("project") or ""),
                    toolchain,
                    runs_dir,
                    batch.get("args"),
                )

        receipt = {
            "batch_id": batch["batch_id"],
            "target_id": target_id,
            "toolchain": toolchain,
            "keys": list(batch.get("keys") or []),
            "watch": _dedup_extend([], batch.get("watch")),
            "ok": bool(result.get("ok")),
            "exit_code": int(result.get("exit_code", 1)),
            "error_line_count": int(result.get("error_line_count", 0)),
            "errors_file": result.get("errors_file"),
            "run_dir": str(result.get("run_dir") or ""),
            "reason": result.get("reason"),
            "started_at": started_at,
            "finished_at": _utc_now(),
            "seconds": float(result.get("seconds", round(time.monotonic() - t0, 2))),
        }
        _write_json_atomic(done_dir / f"{batch['batch_id']}.json", receipt)
        completed.append(receipt)

        # Promote `next` -> `active` if present, otherwise clear `active` and exit.
        mw_common.acquire_lock(lock, deadline_s=LOCK_DEADLINE_S)
        try:
            state = _read_json(_queue_file(queue_dir))
            if not state:
                return completed
            next_slot = state.get("next")
            next_keys = [k for k in (next_slot.get("keys") or []) if isinstance(k, str) and k] if isinstance(next_slot, dict) else []
            if next_keys:
                state["active"] = {
                    "batch_id": _new_batch_id(),
                    "pid": my_pid,
                    "keys": next_keys,
                    "project": next_slot.get("project") or batch.get("project"),
                    "args": next_slot.get("args"),
                    "watch": _dedup_extend([], next_slot.get("watch")),
                    "started_at": _utc_now(),
                }
                state["next"] = None
                _write_json_atomic(_queue_file(queue_dir), state)
            else:
                state["active"] = None
                state["next"] = None
                _write_json_atomic(_queue_file(queue_dir), state)
                return completed
        finally:
            mw_common.release_lock(lock)


def _list_done_receipts(queue_dir: pathlib.Path) -> list[dict[str, Any]]:
    done_dir = _done_dir(queue_dir)
    if not done_dir.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for p in done_dir.glob("*.json"):
        data = _read_json(p)
        if data and isinstance(data.get("batch_id"), str):
            rows.append(data)
    rows.sort(key=lambda r: (str(r.get("finished_at") or ""), str(r.get("batch_id") or "")))
    return rows


def get_status(
    project_dir: pathlib.Path,
    toolchain: str,
    *,
    key: str | None = None,
    limit: int = 5,
    pid_alive_fn: Callable[[int | None], bool] = is_pid_alive,
) -> dict[str, Any]:
    meta = resolve_dual_target(project_dir, toolchain)
    queue_dir: pathlib.Path = meta["queue_dir"]
    state = _read_json(_queue_file(queue_dir)) or _empty_queue(meta)
    active = state.get("active")
    active_alive = isinstance(active, dict) and pid_alive_fn(active.get("pid"))
    done = _list_done_receipts(queue_dir)
    if key:
        done = [r for r in done if key in (r.get("keys") or [])]
    recent = done[-limit:] if limit > 0 else []
    return {
        "target_id": meta["target_id"],
        "toolchain": toolchain,
        "queue_dir": str(queue_dir),
        "active": active,
        "active_alive": active_alive,
        "next": state.get("next"),
        "recent_done": recent,
    }


def wait_for_build(
    project_dir: pathlib.Path,
    toolchain: str,
    *,
    key: str | None = None,
    batch_id: str | None = None,
    timeout_sec: float = 3600.0,
    poll_sec: float = DEFAULT_WAIT_POLL_SEC,
    pid_alive_fn: Callable[[int | None], bool] = is_pid_alive,
) -> dict[str, Any]:
    """Wait for a batch receipt matching `batch_id` or containing `key`."""
    if not key and not batch_id:
        raise UeBuildError("wait requires --key or --batch")
    meta = resolve_dual_target(project_dir, toolchain)
    queue_dir: pathlib.Path = meta["queue_dir"]
    deadline = time.monotonic() + max(0.0, timeout_sec)

    while True:
        if batch_id:
            found = _read_json(_done_dir(queue_dir) / f"{batch_id}.json")
            if found:
                return found
        else:
            state = _read_json(_queue_file(queue_dir)) or {}
            active = state.get("active")
            next_slot = state.get("next")
            in_active = isinstance(active, dict) and key in (active.get("keys") or [])
            in_next = isinstance(next_slot, dict) and key in (next_slot.get("keys") or [])
            if not in_active and not in_next:
                done = [r for r in _list_done_receipts(queue_dir) if key in (r.get("keys") or [])]
                if done:
                    return done[-1]
                raise UeBuildError(f"no queued or completed build found for key '{key}'")
            if in_active and not pid_alive_fn(active.get("pid")):
                raise UeBuildError(f"active build runner pid={active.get('pid')} died before producing a receipt")

        if time.monotonic() >= deadline:
            raise UeBuildError(f"timed out after {timeout_sec:g}s waiting for build")
        time.sleep(min(poll_sec, max(0.01, deadline - time.monotonic())))


def cmd_ue_build(args: Any) -> int:
    action = args.build_action
    try:
        if action == "submit":
            res = submit_build(
                pathlib.Path(args.project),
                args.key,
                args.toolchain,
                extra_args=args.args,
                watch=list(getattr(args, "watch", None) or []),
                no_spawn=bool(getattr(args, "no_spawn", False)),
            )
            if args.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                if res["slot"] == "active":
                    print(
                        f"[mw ue-build] started active batch={res['batch_id']} "
                        f"keys={','.join(res['keys'])} target={res['target_id']}"
                    )
                else:
                    print(
                        f"[mw ue-build] coalesced into next (active={res['active_batch_id']}) "
                        f"next_keys={','.join(res['next_keys'])} target={res['target_id']}"
                    )
            return 0

        if action == "status":
            res = get_status(pathlib.Path(args.project), args.toolchain, key=args.key)
            if args.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                active = res["active"]
                nxt = res["next"]
                print(f"[mw ue-build] target={res['target_id']} toolchain={res['toolchain']}")
                if active:
                    print(
                        f"  active: batch={active.get('batch_id')} pid={active.get('pid')} "
                        f"alive={res['active_alive']} keys={','.join(active.get('keys') or [])}"
                    )
                else:
                    print("  active: idle")
                if nxt and nxt.get("keys"):
                    print(f"  next:   keys={','.join(nxt.get('keys') or [])}")
                else:
                    print("  next:   empty")
                for row in res["recent_done"]:
                    verdict = "PASS" if row.get("ok") else "FAIL"
                    print(
                        f"  done:   batch={row.get('batch_id')} {verdict} exit={row.get('exit_code')} "
                        f"keys={','.join(row.get('keys') or [])} run_dir={row.get('run_dir')}"
                    )
            return 0

        if action == "wait":
            receipt = wait_for_build(
                pathlib.Path(args.project),
                args.toolchain,
                key=args.key,
                batch_id=args.batch,
                timeout_sec=float(args.timeout),
            )
            if args.json:
                print(json.dumps(receipt, indent=2, ensure_ascii=False))
            else:
                verdict = "PASS" if receipt.get("ok") else "FAIL"
                print(
                    f"[mw ue-build] batch={receipt.get('batch_id')} {verdict} "
                    f"exit={receipt.get('exit_code')} run_dir={receipt.get('run_dir')}"
                )
            return 0 if receipt.get("ok") else 1

        if action == "_run":
            run_queue(pathlib.Path(args.queue_dir))
            return 0

        print(f"[mw ue-build] Error: unknown action '{action}'", file=sys.stderr)
        return 2
    except UeBuildError as exc:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2, ensure_ascii=False))
        else:
            print(f"[mw ue-build] Error: {exc}", file=sys.stderr)
        return 1
