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
import ue_build_process


ENV_UE_BUILD_DIR = "MW_UE_BUILD_DIR"
ENV_UE_PHYS_DIR = "MW_UE_PHYS_DIR"
ENV_EDITOR_WAIT_SEC = "MW_UE_BUILD_EDITOR_WAIT_SEC"
DEFAULT_EDITOR_WAIT_SEC = 600.0
DEFAULT_WAIT_POLL_SEC = 0.5
LOCK_DEADLINE_S = 10.0


class UeBuildError(RuntimeError):
    """Structured error raised by ue_build operations."""


class UeBuildConflict(UeBuildError):
    """Raised when a submit's execution identity differs from the pinned slot.

    The queue is left byte-identical: nothing is enqueued, nothing is overwritten.
    """

    def __init__(self, message: str, conflict: dict[str, Any]) -> None:
        super().__init__(message)
        self.conflict = conflict


class UeBuildPreparationUnsupported(UeBuildError):
    """Raised when a preparation-only request is refused before any side effect.

    The refusal happens before the queue is resolved, created, mutated or spawned,
    so the shared queue slot keeps its original parameters byte for byte.
    """

    def __init__(self, message: str, requested: str | None = None) -> None:
        super().__init__(message)
        self.requested = requested


#: Frozen per-batch execution identity. A request may only share a physical-target
#: queue slot with a request whose whole identity matches; anything else is a
#: conflict (never a silent parameter overwrite).
IDENTITY_FIELDS: tuple[str, ...] = ("args", "timeout_sec", "prepare")

#: Own-tree exit evidence carried by one toolchain result / batch receipt.
TREE_EXIT_CONFIRMED = "confirmed"
TREE_EXIT_UNCONFIRMED = "unconfirmed"
TREE_EXIT_UNKNOWN = "unknown"
TREE_EXIT_NOT_STARTED = "not-started"
TREE_EXIT_NO_CLAIM = "no-claim"
#: Exit evidence states that forbid releasing the batch to `next`.
TREE_EXIT_BLOCKING: tuple[str, ...] = (TREE_EXIT_UNCONFIRMED, TREE_EXIT_UNKNOWN)

#: Receipt reason for a preparation-only request that was refused before start.
PREPARATION_UNSUPPORTED_REASON = "preparation-not-supported"

#: Receipt reasons for the two production-chain outcomes that carry no meta.json.
#: `TOOLCHAIN_REFUSED_BEFORE_START_REASON` requires the supervisor's own machine-readable
#: pre-launch refusal (`--json` -> `started: false`); everything else is
#: `TOOLCHAIN_RECEIPT_UNKNOWN_REASON` and blocks the successor batch.
TOOLCHAIN_REFUSED_BEFORE_START_REASON = "toolchain-refused-before-start"
TOOLCHAIN_RECEIPT_UNKNOWN_REASON = "toolchain-receipt-missing"

#: The one frozen preparation admission policy (evidence: UE5.9 read-only source
#: review of UnrealBuildTool BuildMode/-WriteOutdatedActions). No native entry point
#: is proven to limit its side effects to a declared scope, so every
#: preparation-only request is refused before a queue change or a process start.
#: Matching on export text inside `--args`, or observing that a watch did not drift
#: after the run, is NOT a safety proof and must never turn this into support.
PREPARATION_UNSUPPORTED_MESSAGE = (
    "preparation-only requests are not supported: no native UE5.9 entry point is "
    "proven to bound its side effects. BuildMode -WriteOutdatedActions (and "
    "-XGEExport) still runs GatherModuleDependencies preprocess actions, "
    "DeleteOutdatedProducedItems, ActionHistory.Save and "
    "CreateDirectoriesForProducedItems before it exports; -SkipBuild skips the "
    "export entirely; the default JsonExport and GenerateClangDatabase produce a "
    "different artifact. Refusing before start: no queue change, no run dir, no "
    "UBT/Editor launched, and preparation is NOT reported complete."
)

#: The two UBT BuildMode flags the frozen review proved unsafe to admit: they switch
#: the command into "write/export the action graph" mode and are never part of an
#: ordinary build. A command string carrying one of them is a preparation-shaped
#: request, so the ordinary build path must not act as a silent bypass of the
#: refusal above. This is a named, evidence-bounded refusal list - not a generic
#: sandbox, whitelist-signature platform or arg sanitizer.
PREPARATION_FLAG_TOKENS: tuple[str, ...] = ("-WriteOutdatedActions", "-XGEExport")

#: Characters that end a switch *name*: `-Name=value` / `-Name:value` carry their
#: value after the name, everything after this point is data, not a switch.
_SWITCH_NAME_DELIMITERS = ("=", ":")


def _command_tokens(text: str) -> list[str]:
    """Split a command string into whitespace-separated tokens, honouring quotes.

    Quote characters are removed, so one token is exactly what the shell layer would
    hand to the command as one argument. Unterminated quotes are not silently
    dropped: the remaining text still becomes a token (a refused flag can never hide
    in an unbalanced quote).
    """
    tokens: list[str] = []
    current: list[str] = []
    quote: str | None = None
    for ch in text:
        if quote is not None:
            if ch == quote:
                quote = None
            else:
                current.append(ch)
            continue
        if ch in ("'", '"'):
            quote = ch
            continue
        if ch.isspace():
            if current:
                tokens.append("".join(current))
                current = []
            continue
        current.append(ch)
    if current:
        tokens.append("".join(current))
    return tokens


def _switch_name(token: str) -> str | None:
    """The lower-cased name of one `-Switch[=value]` token, or None if not a switch."""
    body = token.lstrip("-")
    if body == token or not body:
        return None
    cut = len(body)
    for delim in _SWITCH_NAME_DELIMITERS:
        idx = body.find(delim)
        if idx != -1 and idx < cut:
            cut = idx
    return body[:cut].lower()


def preparation_flag_in(text: str | None) -> str | None:
    """The export/preparation mode flag present in one command text, if any.

    Matching is on the command's *parameter boundary*: a token must be a switch
    (`-Name`, `-Name=value`, `-Name:value`, in any case, quoted or not) whose name is
    one of `PREPARATION_FLAG_TOKENS`. Ordinary arguments that merely contain the
    same text as a value or a path fragment (`-Log=E:/tmp/-XGEExport/session.log`,
    `-Label=not-WriteOutdatedActions-backup`) are values and stay untouched. This is
    argument-boundary matching for the two named flags, not a general shell parser
    or a growing UE flag list.
    """
    if not isinstance(text, str) or not text.strip():
        return None
    banned = {flag.lstrip("-").lower(): flag for flag in PREPARATION_FLAG_TOKENS}
    for token in _command_tokens(text):
        name = _switch_name(token)
        if name is not None and name in banned:
            return banned[name]
    return None


def refuse_unsupported_preparation(
    prepare: str | None, command_text: str | None = None
) -> None:
    """Refuse a preparation-only request before any side effect (raises).

    Both callers run this before the queue is resolved/created/mutated/spawned
    (`submit_build`) and before the toolchain run dir/cmd.txt/spawn
    (`mw ue-toolchain run`), so neither entry can reach a "prepare" UBT call.
    """
    mode = prepare.strip() if isinstance(prepare, str) and prepare.strip() else None
    if mode:
        raise UeBuildPreparationUnsupported(
            f"{PREPARATION_UNSUPPORTED_MESSAGE} (--prepare={mode!r})", requested=mode
        )
    flag = preparation_flag_in(command_text)
    if flag:
        raise UeBuildPreparationUnsupported(
            f"{PREPARATION_UNSUPPORTED_MESSAGE} (the command carries {flag}, an "
            "export/preparation mode flag that cannot be part of an ordinary build)",
            requested=flag,
        )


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


def normalize_request_identity(
    *, extra_args: str | None, timeout_sec: Any, prepare: str | None
) -> dict[str, Any]:
    """Freeze a request's full execution identity (canonical + validated).

    Refuses an invalid execution deadline (0 / negative / NaN / Inf / non-numeric)
    before anything is written or spawned.
    """
    args_text = extra_args.strip() if isinstance(extra_args, str) and extra_args.strip() else None
    prep_text = prepare.strip() if isinstance(prepare, str) and prepare.strip() else None
    try:
        deadline = ue_build_process.validate_timeout_sec(timeout_sec)
    except ue_build_process.ExecutionDeadlineError as exc:
        raise UeBuildError(str(exc)) from exc
    return {"args": args_text, "timeout_sec": deadline, "prepare": prep_text}


def _slot_identity(slot: dict[str, Any] | None) -> dict[str, Any]:
    data = slot if isinstance(slot, dict) else {}
    raw_deadline = data.get("timeout_sec")
    if raw_deadline is not None:
        try:
            raw_deadline = float(raw_deadline)
        except (TypeError, ValueError):
            raw_deadline = None
    return {
        "args": data.get("args") or None,
        "timeout_sec": raw_deadline,
        "prepare": data.get("prepare") or None,
    }


def _identity_diff(queued: dict[str, Any], requested: dict[str, Any]) -> list[str]:
    """Fields whose frozen value differs (a legacy slot lacking a field = None)."""
    diffs: list[str] = []
    for field in IDENTITY_FIELDS:
        a = queued.get(field)
        b = requested.get(field)
        if field == "timeout_sec":
            a_num = None if a is None else float(a)
            b_num = None if b is None else float(b)
            if (a_num is None) != (b_num is None):
                diffs.append(field)
            elif a_num is not None and b_num is not None and a_num != b_num:
                # Exact comparison: a frozen deadline is an identity value, so two
                # different positive deadlines must never merge through a tolerance.
                diffs.append(field)
        elif (a or None) != (b or None):
            diffs.append(field)
    return diffs


def _format_identity_field(field: str, value: Any) -> str:
    if value is None:
        return "<none>"
    if field == "timeout_sec":
        # repr(float) is the shortest lossless round-trip form (never a `:g`
        # 6-significant-digit rendering that would misquote the frozen deadline).
        return f"--timeout-sec={float(value)!r}"
    if field == "prepare":
        return f"--prepare={value}"
    return f"--args={value!r}"


def identity_conflict(
    slot: str, slot_data: dict[str, Any] | None, requested: dict[str, Any]
) -> UeBuildConflict:
    """Build the explicit conflict error for one queue slot (never mutates it)."""
    queued = _slot_identity(slot_data)
    diffs = _identity_diff(queued, requested)
    batch_id = (slot_data or {}).get("batch_id")
    parts = [
        f"{f}: queued {_format_identity_field(f, queued.get(f))} "
        f"!= requested {_format_identity_field(f, requested.get(f))}"
        for f in diffs
    ]
    conflict = {
        "slot": slot,
        "batch_id": batch_id,
        "fields": diffs,
        "queued": {f: queued.get(f) for f in diffs},
        "requested": {f: requested.get(f) for f in diffs},
    }
    message = (
        f"execution-identity-conflict in {slot} slot (batch={batch_id or 'n/a'}): "
        + "; ".join(parts)
        + " - the existing slot keeps its original parameters; nothing was enqueued"
    )
    return UeBuildConflict(message, conflict)


def submit_build(
    project_dir: pathlib.Path,
    key: str,
    toolchain: str,
    *,
    extra_args: str | None = None,
    watch: list[str] | None = None,
    timeout_sec: float | None = None,
    prepare: str | None = None,
    no_spawn: bool = False,
    pid_alive_fn: Callable[[int | None], bool] = is_pid_alive,
    spawn_fn: Callable[[pathlib.Path], int] = _spawn_runner_process,
) -> dict[str, Any]:
    """Enqueue `key` into active (if idle/dead) or coalesce into the single next slot.

    The request's whole execution identity (original --args, the hard execution
    deadline and any preparation restriction) is frozen inside the queue lock and
    compared against the existing slot. Equal identity merges; anything else is a
    explicit conflict and the queue file stays untouched.

    A preparation-only request is refused earlier still - before the queue is
    resolved/created/read/spawned - because no native, provably bounded preparation
    entry point exists (raises `UeBuildPreparationUnsupported`).
    """
    clean_key = key.strip()
    if not clean_key:
        raise UeBuildError("--key must be non-empty")
    clean_watch = _dedup_extend([], watch)
    identity = normalize_request_identity(
        extra_args=extra_args, timeout_sec=timeout_sec, prepare=prepare
    )
    # Refused here, i.e. before resolve_dual_target()/mkdir/queue read/lock/write/
    # spawn: a preparation intent can never be silently queued as a normal build,
    # and the existing slot (if any) is not even read, let alone changed.
    refuse_unsupported_preparation(identity["prepare"], identity["args"])
    meta = resolve_dual_target(project_dir, toolchain)
    queue_dir: pathlib.Path = meta["queue_dir"]
    queue_dir.mkdir(parents=True, exist_ok=True)
    lock = _lock_file(queue_dir)
    mw_common.acquire_lock(lock, deadline_s=LOCK_DEADLINE_S)
    spawned = False
    try:
        state = _read_json(_queue_file(queue_dir)) or _empty_queue(meta)
        blocked = state.get("blocked")
        if isinstance(blocked, dict):
            raise UeBuildError(
                "queue blocked: process-tree exit was never confirmed for batch "
                f"{blocked.get('batch_id')} (reason={blocked.get('reason')}); refusing "
                "to start a successor batch until that is reconciled"
            )
        active = state.get("active")
        active_alive = isinstance(active, dict) and pid_alive_fn(active.get("pid"))

        if not active_alive:
            # Taking the idle (or stale) slot: the pinned identity of a dead batch
            # and of a pending next request must match, otherwise their waiters
            # would silently run with different parameters.
            if isinstance(active, dict) and _identity_diff(_slot_identity(active), identity):
                raise identity_conflict("active(stale)", active, identity)
            next_slot = state.get("next")
            if isinstance(next_slot, dict) and _identity_diff(_slot_identity(next_slot), identity):
                raise identity_conflict("next", next_slot, identity)

            # Reclaim dead active batch's keys and watches into the new active batch so no waiter is lost.
            carried_keys: list[str] = []
            carried_watch: list[str] = []
            if isinstance(active, dict):
                for k in active.get("keys") or []:
                    if isinstance(k, str) and k:
                        carried_keys = _dedup_append(carried_keys, k)
                carried_watch = _dedup_extend(carried_watch, active.get("watch"))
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
                "args": identity["args"],
                "timeout_sec": identity["timeout_sec"],
                "prepare": identity["prepare"],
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
                "args": identity["args"],
                "timeout_sec": identity["timeout_sec"],
                "prepare": identity["prepare"],
                "target_id": meta["target_id"],
                "toolchain": toolchain,
                "queue_dir": str(queue_dir),
                "spawned": spawned,
                "runner_pid": state["active"]["pid"],
            }

        # Active build is running: the new request may only coalesce into `next`
        # when its execution identity is identical to the running batch.
        if _identity_diff(_slot_identity(active), identity):
            raise identity_conflict("active", active, identity)
        next_slot = state.get("next")
        if isinstance(next_slot, dict) and _identity_diff(_slot_identity(next_slot), identity):
            raise identity_conflict("next", next_slot, identity)
        if not isinstance(next_slot, dict):
            next_slot = {"keys": [], "project": meta["control_root"], "watch": []}
        next_keys = _dedup_append(
            [k for k in (next_slot.get("keys") or []) if isinstance(k, str) and k],
            clean_key,
        )
        next_watch = _dedup_extend(next_slot.get("watch") or [], clean_watch)
        next_slot["keys"] = next_keys
        next_slot["watch"] = next_watch
        next_slot["args"] = identity["args"]
        next_slot["timeout_sec"] = identity["timeout_sec"]
        next_slot["prepare"] = identity["prepare"]
        if not next_slot.get("project"):
            next_slot["project"] = meta["control_root"]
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
            "args": identity["args"],
            "timeout_sec": identity["timeout_sec"],
            "prepare": identity["prepare"],
            "target_id": meta["target_id"],
            "toolchain": toolchain,
            "queue_dir": str(queue_dir),
            "spawned": False,
        }
    finally:
        mw_common.release_lock(lock)


def _run_dir_names(root: pathlib.Path) -> set[str] | None:
    """Run-directory names directly under `root`, or None when they cannot be read.

    None is deliberately *not* an empty set: an unreadable runs dir (permissions,
    transient os error) is unknown evidence and must never be read as "no run dir
    was created".
    """
    try:
        return {p.name for p in root.iterdir() if p.is_dir()}
    except OSError:
        return None


def _json_object_tail(stdout: str | None) -> dict[str, Any] | None:
    """The last JSON object printed on stdout (the supervisor's receipt), if any."""
    text = stdout or ""
    brace = text.rfind("\n{")
    if brace == -1 and text.lstrip().startswith("{"):
        brace = 0
    if brace == -1:
        return None
    try:
        parsed = json.loads(text[brace:])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _int_or(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _float_or(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _default_toolchain_exec(
    project: str,
    toolchain: str,
    runs_dir: pathlib.Path,
    extra_args: str | None,
    watch: list[str] | None = None,
    timeout_sec: float | None = None,
) -> dict[str, Any]:
    mw_py = pathlib.Path(__file__).resolve().parent / "mw.py"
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
    if timeout_sec is not None:
        # `repr(float)` is the shortest lossless round-trip form: the frozen deadline
        # must reach the toolchain unchanged, never as a `:g` 6-digit rendering.
        cmd.append(f"--timeout-sec={float(timeout_sec)!r}")
    for w in _dedup_extend([], watch):
        cmd.extend(["--watch", w])
    started = time.time()

    def _best_effort_run_dir() -> str:
        # Report-only: an unreadable runs dir is not classified by this at all.
        names = _run_dir_names(runs_dir)
        if not names:
            return str(runs_dir)
        return str(runs_dir / sorted(names)[-1])

    def _unknown(detail: str) -> dict[str, Any]:
        """A receipt that cannot state the own-tree state: unknown, never a release."""
        return {
            "ok": False,
            "exit_code": 1,
            "error_line_count": 0,
            "run_dir": _best_effort_run_dir(),
            "errors_file": None,
            "seconds": round(time.time() - started, 2),
            "timed_out": False,
            "cleanup_confirmed": None,
            "cleanup_unknown": True,
            "tree_terminated_after_exit": False,
            "reason": TOOLCHAIN_RECEIPT_UNKNOWN_REASON,
            "detail": detail[:400],
        }

    try:
        runs_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        # No runs dir means no receipt is possible; that is not proof of no start.
        return _unknown(f"runs dir unusable: {exc}")
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
        )
    except OSError as exc:
        # The supervisor could not even be started. That is not proof that nothing
        # was launched (and not proof that something was): unknown, never a release.
        return _unknown(f"supervisor spawn failed: {exc}")
    seconds = round(time.time() - started, 2)
    stdout = proc.stdout or ""
    parsed = _json_object_tail(stdout)
    meta = parsed if isinstance(parsed, dict) and "run_dir" in parsed else None
    if meta is not None:
        # A supervisor meta.json exists only after the run dir was created, so the run
        # definitively reached supervision; only its *tree* fact can be missing. A meta
        # without a usable `cleanup_confirmed` boolean is unknown - never a no-claim
        # release (`no-claim` is reserved for in-memory exec stubs, not a receipt).
        cleanup_known = isinstance(meta.get("cleanup_confirmed"), bool)
        meta_run_dir = meta.get("run_dir")
        meta_run_dir = str(meta_run_dir) if isinstance(meta_run_dir, str) and meta_run_dir else ""
        ok_reported = bool(meta.get("ok")) and proc.returncode == 0
        return {
            "ok": ok_reported,
            "exit_code": _int_or(meta.get("exit_code"), int(proc.returncode)),
            "error_line_count": _int_or(meta.get("error_line_count"), 0),
            "run_dir": meta_run_dir,
            "errors_file": str(pathlib.Path(meta_run_dir) / "errors.txt") if meta_run_dir else None,
            "seconds": _float_or(meta.get("seconds"), seconds),
            "timed_out": bool(meta.get("timed_out")),
            "cleanup_confirmed": meta.get("cleanup_confirmed") if cleanup_known else None,
            "cleanup_unknown": not cleanup_known,
            "tree_started": True,
            "tree_terminated_after_exit": bool(meta.get("tree_terminated_after_exit")),
            "reason": meta.get("reason") or (None if ok_reported else "toolchain-failed"),
        }
    if isinstance(parsed, dict) and parsed.get("started") is False:
        # The supervisor itself stated (`--json`) that it refused the request before
        # creating a run dir, writing cmd.txt or spawning anything. That explicit
        # machine-readable statement is the only positive zero-start evidence the
        # production chain accepts; a merely missing dir/cmd.txt/meta is not proof.
        return {
            "ok": False,
            "exit_code": _int_or(proc.returncode, 1),
            "error_line_count": 0,
            "run_dir": "",
            "errors_file": None,
            "seconds": seconds,
            "timed_out": False,
            "cleanup_confirmed": None,
            "tree_started": False,
            "tree_terminated_after_exit": False,
            "reason": TOOLCHAIN_REFUSED_BEFORE_START_REASON,
            "detail": (parsed.get("error") or proc.stderr or "")[:400],
        }
    # No trustworthy receipt at all (no meta, no explicit pre-launch refusal): the
    # own-tree state is *unknown*. Missing/absent/renamed/unreadable run dirs, a
    # missing cmd.txt or a run-dir name collision prove nothing about a spawn (the
    # supervisor writes cmd.txt just before spawning, so absence is a race, not a
    # fact), so this may never be reported as not-started and never releases `next`.
    return _unknown((proc.stderr or proc.stdout or "").strip())


def _invoke_toolchain_exec(
    toolchain_exec_fn: Callable[..., dict[str, Any]],
    project: str,
    toolchain: str,
    runs_dir: pathlib.Path,
    extra_args: str | None,
    watch: list[str],
    timeout_sec: float | None,
) -> dict[str, Any]:
    """Call the injected exec fn at the widest arity it actually supports."""
    params = inspect.signature(toolchain_exec_fn).parameters
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    has_var_pos = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params.values())
    if "timeout_sec" in params or has_var_kw:
        return toolchain_exec_fn(
            project, toolchain, runs_dir, extra_args, watch, timeout_sec=timeout_sec
        )
    if has_var_pos or len(params) >= 6:
        return toolchain_exec_fn(project, toolchain, runs_dir, extra_args, watch, timeout_sec)
    if len(params) >= 5:
        return toolchain_exec_fn(project, toolchain, runs_dir, extra_args, watch)
    return toolchain_exec_fn(project, toolchain, runs_dir, extra_args)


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


def tree_exit_state(result: dict[str, Any]) -> str:
    """Classify the own-tree exit evidence carried by one toolchain result.

    Only `cleanup_confirmed is True` is a confirmation that the command's own
    process tree is gone. An explicit `False` is a failed confirmation, and a
    production receipt that could not report its tree state at all (no meta.json,
    a meta.json without a usable `cleanup_confirmed`, or a supervisor that never
    answered - all marked `cleanup_unknown`) is *unknown* - never a confirmation
    merely because it is not explicit False. `tree_started is False` is positive
    proof that nothing was started (the supervisor stated its pre-launch refusal
    without creating a run dir or spawning), so nothing needs confirming; a merely
    missing run dir/cmd.txt/meta.json is NOT such proof. A receipt carrying no tree
    fact at all (an in-memory exec stub) makes no claim and is not read as unknown;
    the production exec always states one of the four above.
    """
    if result.get("cleanup_confirmed") is False:
        return TREE_EXIT_UNCONFIRMED
    if result.get("cleanup_confirmed") is True:
        return TREE_EXIT_CONFIRMED
    if result.get("tree_started") is False:
        return TREE_EXIT_NOT_STARTED
    if result.get("cleanup_unknown") is True:
        return TREE_EXIT_UNKNOWN
    return TREE_EXIT_NO_CLAIM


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

        prepare_mode = (batch.get("prepare") or "").strip() if isinstance(batch.get("prepare"), str) else ""

        def _editor_or_verify_busy() -> bool:
            if editor_running_fn():
                return True
            return active_verify_holder(phys_game, phys_engine, pid_alive_fn=pid_alive_fn) is not None

        if prepare_mode:
            # Second, defence-in-depth gate for the same frozen policy: `submit_build`
            # already refuses a preparation request before the queue is touched, so
            # this branch only sees a queue.json written by an older/foreign writer.
            # It still refuses BEFORE starting anything (no toolchain call, no run
            # dir, no UBT/Editor) and reports a non-success receipt instead of
            # claiming preparation succeeded.
            result = {
                "ok": False,
                "exit_code": 1,
                "error_line_count": 0,
                "run_dir": "",
                "errors_file": None,
                "seconds": round(time.monotonic() - t0, 2),
                "reason": PREPARATION_UNSUPPORTED_REASON,
                # Positive proof that this rejection started nothing: no tree
                # exists to confirm, so it stays distinguishable from an unknown.
                "tree_started": False,
            }
        elif not _wait_for_editor_clear(_editor_or_verify_busy, editor_wait_sec, editor_poll_sec):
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
                "tree_started": False,
            }
        else:
            batch_watch = _dedup_extend([], batch.get("watch"))
            try:
                result = _invoke_toolchain_exec(
                    toolchain_exec_fn,
                    str(batch.get("project") or ""),
                    toolchain,
                    runs_dir,
                    batch.get("args"),
                    batch_watch,
                    batch.get("timeout_sec"),
                )
            except Exception as exc:  # noqa: BLE001 - fail closed, never release
                # An exec that raised (e.g. an unreadable/colliding runs dir) cannot
                # state whether a tree was started: unknown. It must neither crash the
                # runner (no receipt at all) nor release the successor.
                result = {
                    "ok": False,
                    "exit_code": 1,
                    "error_line_count": 0,
                    "run_dir": "",
                    "errors_file": None,
                    "seconds": round(time.monotonic() - t0, 2),
                    "timed_out": False,
                    "cleanup_confirmed": None,
                    "cleanup_unknown": True,
                    "tree_terminated_after_exit": False,
                    "reason": "toolchain-exec-failed",
                    "detail": str(exc)[:400],
                }

        # A batch may only be released once its own process tree is confirmed gone.
        # `cleanup_confirmed is True` is the only confirmation; an explicit False is a
        # failed confirmation and a missing/unknown tree fact (e.g. no meta.json after
        # a spawn) is unknown. Both block the successor; a proven zero-start rejection
        # does not.
        tree_state = tree_exit_state(result)
        tree_blocking = tree_state in TREE_EXIT_BLOCKING
        blocking_reason = (
            "process-tree-exit-unconfirmed"
            if tree_state == TREE_EXIT_UNCONFIRMED
            else "process-tree-exit-unknown"
            if tree_state == TREE_EXIT_UNKNOWN
            else None
        )
        receipt = {
            "batch_id": batch["batch_id"],
            "target_id": target_id,
            "toolchain": toolchain,
            "keys": list(batch.get("keys") or []),
            "watch": _dedup_extend([], batch.get("watch")),
            "args": batch.get("args"),
            "timeout_sec": batch.get("timeout_sec"),
            "prepare": batch.get("prepare"),
            "ok": bool(result.get("ok")) and not tree_blocking,
            "exit_code": int(result.get("exit_code", 1)),
            "error_line_count": int(result.get("error_line_count", 0)),
            "errors_file": result.get("errors_file"),
            "run_dir": str(result.get("run_dir") or ""),
            "timed_out": bool(result.get("timed_out")),
            "cleanup_confirmed": result.get("cleanup_confirmed"),
            "tree_exit_state": tree_state,
            "tree_terminated_after_exit": bool(result.get("tree_terminated_after_exit")),
            "reason": blocking_reason or result.get("reason"),
            "started_at": started_at,
            "finished_at": _utc_now(),
            "seconds": float(result.get("seconds", round(time.monotonic() - t0, 2))),
        }
        _write_json_atomic(done_dir / f"{batch['batch_id']}.json", receipt)
        completed.append(receipt)

        if tree_blocking:
            # Keep `next` queued but block the queue: a successor batch must not
            # start while the previous tree's exit is unproven. There is deliberately
            # no automatic clear and no manual override surface here.
            mw_common.acquire_lock(lock, deadline_s=LOCK_DEADLINE_S)
            try:
                state = _read_json(_queue_file(queue_dir))
                if state:
                    state["blocked"] = {
                        "reason": blocking_reason,
                        "batch_id": batch["batch_id"],
                        "at": _utc_now(),
                    }
                    _write_json_atomic(_queue_file(queue_dir), state)
            finally:
                mw_common.release_lock(lock)
            return completed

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
                    "timeout_sec": next_slot.get("timeout_sec"),
                    "prepare": next_slot.get("prepare"),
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
        "blocked": state.get("blocked"),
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
                timeout_sec=getattr(args, "timeout_sec", None),
                prepare=getattr(args, "prepare", None),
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
                if res.get("blocked"):
                    print(
                        f"  blocked: reason={res['blocked'].get('reason')} "
                        f"batch={res['blocked'].get('batch_id')} (reconcile before resubmitting)"
                    )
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
    except UeBuildPreparationUnsupported as exc:
        if getattr(args, "json", False):
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": str(exc),
                        "reason": PREPARATION_UNSUPPORTED_REASON,
                        "prepare": exc.requested,
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
        else:
            print(f"[mw ue-build] Error: {exc}", file=sys.stderr)
        return 1
    except UeBuildConflict as exc:
        if getattr(args, "json", False):
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": str(exc),
                        "reason": "execution-identity-conflict",
                        "conflict": exc.conflict,
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
        else:
            print(f"[mw ue-build] Error: {exc}", file=sys.stderr)
        return 1
    except UeBuildError as exc:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2, ensure_ascii=False))
        else:
            print(f"[mw ue-build] Error: {exc}", file=sys.stderr)
        return 1
