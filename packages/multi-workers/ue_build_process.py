"""ue_build_process.py — bounded execution of one command's *own* process tree.

Added for mw-ue-build-preparation-safety T-001: `mw ue-toolchain run --timeout-sec`
needs a hard wall-clock deadline that reaches the real execution tree (UBT spawns
cmd.exe/cl.exe/link.exe children) and needs proof that the tree is gone before the
build queue releases its batch.

Why not the existing helpers:
  * ue_verify._kill_process_tree() shells out to `taskkill /F /T` and returns as
    soon as taskkill exits — success there is not an exit proof, and /T walks the
    live parent chain, so an orphaned descendant of an early-exit parent is missed.
  * console_run._kill_tree() has the same shape (same taskkill + a single
    child.wait(10) that is allowed to time out) and writes `timed_out` even when
    the tree was not confirmed gone.

win32 (the only platform this card exercises): one Job Object per run with
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE. The command is spawned CREATE_SUSPENDED,
assigned to the job *before its first instruction*, then resumed through
ntdll!NtResumeProcess, so every descendant is born inside the job and nothing can
slip out between spawn and assignment. Teardown = TerminateJobObject + poll
JOBOBJECT_BASIC_ACCOUNTING_INFORMATION.ActiveProcesses until 0 (and the direct
child reaped). Only this run's own tree lives in that job, so unrelated processes
are never candidates and no PID is ever used as a kill identity.

posix: start_new_session=True gives the child its own process group; teardown is
killpg(SIGKILL) polled with killpg(pgid, 0) until ESRCH.

Public API
  validate_timeout_sec(raw, flag="--timeout-sec") -> float | None
  run_bounded(command, ...) -> dict
"""
from __future__ import annotations

import ctypes
import math
import os
import signal
import subprocess
import sys
import time
from typing import Any


#: exit code recorded for a run that was killed by its deadline (matches the
#: `mw run-detached` marker convention rc=124).
TIMEOUT_EXIT_CODE = 124

_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
_JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION_CLASS = 1

#: subprocess creation flags (not re-exported by every Python build).
_CREATE_SUSPENDED = 0x00000004
_CREATE_NO_WINDOW = 0x08000000


class ExecutionDeadlineError(ValueError):
    """Raised for an invalid --timeout-sec value (rejected before any start)."""


class ProcessSupervisionError(RuntimeError):
    """Raised when the tree can no longer be supervised/confirmed (fail closed)."""


def validate_timeout_sec(raw: Any, *, flag: str = "--timeout-sec") -> float | None:
    """Normalize an execution deadline.

    None/"" -> None (legacy unbounded behaviour). Otherwise the value must be a
    finite number strictly greater than zero: 0, negative, NaN and +/-Inf are
    rejected *before* anything is started.
    """
    if raw is None:
        return None
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            value = float(text)
        except ValueError:
            raise ExecutionDeadlineError(f"{flag} must be a number, got {text!r}") from None
    else:
        try:
            value = float(raw)
        except (TypeError, ValueError):
            raise ExecutionDeadlineError(f"{flag} must be a number, got {raw!r}") from None
    if not math.isfinite(value):  # NaN-safe: inf/NaN are not finite
        raise ExecutionDeadlineError(f"{flag} must be finite, got {value!r}")
    if not value > 0:  # NaN-safe
        raise ExecutionDeadlineError(f"{flag} must be > 0, got {value:g}")
    return value


# ── win32 job object plumbing ───────────────────────────────────────────────


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", ctypes.c_int64),
        ("TotalKernelTime", ctypes.c_int64),
        ("ThisPeriodTotalUserTime", ctypes.c_int64),
        ("ThisPeriodTotalKernelTime", ctypes.c_int64),
        ("TotalPageFaultCount", ctypes.c_uint32),
        ("TotalProcesses", ctypes.c_uint32),
        ("ActiveProcesses", ctypes.c_uint32),
        ("TotalTerminatedProcesses", ctypes.c_uint32),
    ]


def _load_kernel32() -> Any:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    kernel32.SetInformationJobObject.restype = ctypes.c_int
    kernel32.SetInformationJobObject.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32,
    ]
    kernel32.AssignProcessToJobObject.restype = ctypes.c_int
    kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel32.TerminateJobObject.restype = ctypes.c_int
    kernel32.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.QueryInformationJobObject.restype = ctypes.c_int
    kernel32.QueryInformationJobObject.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
    ]
    kernel32.CloseHandle.restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    return kernel32


def _create_kill_on_close_job(kernel32: Any) -> int:
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise ProcessSupervisionError(
            f"CreateJobObjectW failed (win32 error {ctypes.get_last_error()})"
        )
    info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not kernel32.SetInformationJobObject(
        ctypes.c_void_p(job),
        _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
        ctypes.byref(info),
        ctypes.sizeof(info),
    ):
        err = ctypes.get_last_error()
        kernel32.CloseHandle(ctypes.c_void_p(job))
        raise ProcessSupervisionError(
            f"SetInformationJobObject(KILL_ON_JOB_CLOSE) failed (win32 error {err})"
        )
    return int(job)


def _job_accounting(kernel32: Any, job: int) -> tuple[int, int, int]:
    """(active_processes, total_processes, total_terminated)."""
    info = _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION()
    if not kernel32.QueryInformationJobObject(
        ctypes.c_void_p(job),
        _JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION_CLASS,
        ctypes.byref(info),
        ctypes.sizeof(info),
        None,
    ):
        raise ProcessSupervisionError(
            f"QueryInformationJobObject failed (win32 error {ctypes.get_last_error()})"
        )
    return int(info.ActiveProcesses), int(info.TotalProcesses), int(info.TotalTerminatedProcesses)


def _resume_process(proc: subprocess.Popen) -> None:
    """Resume a CREATE_SUSPENDED child. Popen exposes no thread handle, so use
    ntdll!NtResumeProcess on the process handle (NTSTATUS 0 == success)."""
    handle = ctypes.c_void_p(int(proc._handle))  # type: ignore[attr-defined]
    ntdll = ctypes.WinDLL("ntdll")  # type: ignore[attr-defined]
    ntdll.NtResumeProcess.restype = ctypes.c_long
    ntdll.NtResumeProcess.argtypes = [ctypes.c_void_p]
    status = ntdll.NtResumeProcess(handle)
    if status != 0:
        raise ProcessSupervisionError(f"NtResumeProcess failed (NTSTATUS 0x{status & 0xFFFFFFFF:X})")


def is_pid_alive(pid: int | None) -> bool:
    """Local liveness probe used by tests/evidence (Windows + posix)."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        kernel32 = _load_kernel32()
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong(0)
            if not kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


# ── teardown ────────────────────────────────────────────────────────────────


def _confirm_gone_win32(
    kernel32: Any, job: int, proc: subprocess.Popen, confirm_sec: float
) -> tuple[bool, dict[str, Any]]:
    """Terminate the job and poll until ActiveProcesses == 0 and the direct child
    is reaped. Returns (confirmed, detail)."""
    kernel32.TerminateJobObject(ctypes.c_void_p(job), 1)
    deadline = time.monotonic() + max(0.0, confirm_sec)
    active = -1
    total = -1
    terminated = -1
    while True:
        try:
            active, total, terminated = _job_accounting(kernel32, job)
        except ProcessSupervisionError as exc:
            return False, {"error": str(exc), "confirm_sec": confirm_sec}
        proc.poll()
        if active == 0 and proc.returncode is not None:
            return True, {
                "method": "job-object-terminate",
                "active_processes": active,
                "total_processes": total,
                "total_terminated": terminated,
                "confirm_sec": confirm_sec,
            }
        if time.monotonic() >= deadline:
            return False, {
                "method": "job-object-terminate",
                "active_processes": active,
                "total_processes": total,
                "total_terminated": terminated,
                "confirm_sec": confirm_sec,
                "error": "job still has live processes at the confirmation deadline",
            }
        time.sleep(0.05)


def _pgroup_empty(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
        return False
    except ProcessLookupError:
        return True
    except PermissionError:
        return False


def _confirm_gone_posix(
    proc: subprocess.Popen, confirm_sec: float
) -> tuple[bool, dict[str, Any]]:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        pass
    deadline = time.monotonic() + max(0.0, confirm_sec)
    while True:
        proc.poll()
        if _pgroup_empty(proc.pid) and proc.returncode is not None:
            return True, {"method": "process-group-kill", "confirm_sec": confirm_sec}
        if time.monotonic() >= deadline:
            return False, {
                "method": "process-group-kill",
                "confirm_sec": confirm_sec,
                "error": "process group still non-empty at the confirmation deadline",
            }
        time.sleep(0.05)


def run_bounded(
    command: Any,
    *,
    cwd: str | os.PathLike[str] | None = None,
    shell: bool = False,
    timeout_sec: float | None = None,
    env: dict[str, str] | None = None,
    log_path: os.PathLike[str] | str | None = None,
    poll_sec: float = 0.05,
    residual_grace_sec: float = 2.0,
    cleanup_confirm_sec: float = 15.0,
) -> dict[str, Any]:
    """Run `command` and never release it before its own tree is confirmed gone.

    Completion rules (deadline ordering)
      * direct child exited AND its tree observed empty inside the deadline
                                                   -> normal completion, its exit code
      * deadline reached while anything is alive, OR a completion only observed
        after the deadline with no proof it happened inside it
                                                   -> timed_out, exit_code=124,
                                                      own tree terminated+confirmed
      * (no deadline) direct child exited but descendants linger -> the tree is
        terminated after `residual_grace_sec` and recorded through
        `tree_terminated_after_exit=True`; callers MUST NOT report that as a
        success (the intentional unbounded path stays unbounded: no deadline is
        imposed on the command itself, only its leftover descendants are cleaned)
      * teardown not confirmed                     -> cleanup_confirmed=False

    A completion is only accepted with evidence that the whole tree finished
    inside the authorization window. The direct child is waited on only up to the
    remaining deadline, but its exit alone proves nothing about descendants. Tree
    accounting must also finish inside the deadline, timed with a fresh clock read
    after the observation. A budgeted wait that itself expires (`TimeoutExpired`)
    *latches* the deadline: neither a late parent exit nor a late empty-tree query
    can restore success. `poll_sec` is the tree observation cadence, not a promise
    of real-time scheduling; late observation without whole-tree budget proof is
    conservatively a timeout.

    The caller MUST treat cleanup_confirmed=False as a hard failure (never as
    success/ready) and must not start a successor batch.
    """
    deadline_sec = validate_timeout_sec(timeout_sec)
    log_file = open(log_path, "wb") if log_path is not None else None
    stdout_target: Any = log_file if log_file is not None else subprocess.PIPE
    stderr_target: Any = (
        subprocess.STDOUT if log_file is not None else subprocess.PIPE
    )

    started = time.monotonic()
    kernel32: Any = None
    job: int | None = None
    proc: subprocess.Popen | None = None
    timed_out = False
    tree_terminated_after_exit = False
    cleanup_confirmed = True
    cleanup_detail: dict[str, Any] = {"method": "not-needed"}
    exit_code = 1
    pid = 0
    try:
        if os.name == "nt":
            kernel32 = _load_kernel32()
            job = _create_kill_on_close_job(kernel32)
            proc = subprocess.Popen(  # noqa: S603
                command,
                cwd=None if cwd is None else str(cwd),
                shell=shell,
                stdout=stdout_target,
                stderr=stderr_target,
                env=env,
                creationflags=_CREATE_SUSPENDED | _CREATE_NO_WINDOW,
            )
            pid = int(proc.pid)
            # Assign *before* the first instruction executes: descendants inherit
            # the job, so an early-exiting parent cannot orphan an escapee.
            if not kernel32.AssignProcessToJobObject(
                ctypes.c_void_p(job), ctypes.c_void_p(int(proc._handle))  # type: ignore[attr-defined]
            ):
                err = ctypes.get_last_error()
                kernel32.TerminateJobObject(ctypes.c_void_p(job), 1)
                try:
                    proc.kill()
                    proc.wait(timeout=10)
                except Exception:
                    pass
                raise ProcessSupervisionError(
                    "AssignProcessToJobObject failed (win32 error "
                    f"{err}) — cannot guarantee tree cleanup, refusing to run"
                )
            _resume_process(proc)
        else:
            proc = subprocess.Popen(  # noqa: S603
                command,
                cwd=None if cwd is None else str(cwd),
                shell=shell,
                stdout=stdout_target,
                stderr=stderr_target,
                env=env,
                start_new_session=True,
            )
            pid = int(proc.pid)

        deadline = started + deadline_sec if deadline_sec is not None else None
        grace_start: float | None = None
        #: Latched once the budgeted wait itself ran out of time. It stays set for
        #: the rest of the run: after a real `TimeoutExpired` there is no evidence
        #: the child exited inside the window, even when a later `poll()` reports a
        #: return code (the deadline is already reached).
        wait_expired = False
        while True:
            now = time.monotonic()
            child_done = proc.poll() is not None
            if not child_done and deadline is not None and now < deadline:
                # Wait on the direct child only up to the remaining budget: this
                # observes the real exit instant instead of inferring it from a
                # later poll (an over-budget child must never look completed).
                try:
                    proc.wait(timeout=deadline - now)
                except subprocess.TimeoutExpired:
                    # The wait consumed the whole remaining budget: the exit did not
                    # happen inside the window. Never let the `poll()` below turn the
                    # late completion into an in-budget one.
                    wait_expired = True
                child_done = proc.poll() is not None
            active = 0
            if job is not None and kernel32 is not None:
                active, _total, _term = _job_accounting(kernel32, job)
            else:
                active = 0 if _pgroup_empty(pid) else 1

            # A parent's budgeted wait is not a whole-tree completion proof.
            # Timestamp AFTER accounting: it may itself be delayed, and a stale
            # pre-query clock must not authorize a newly observed empty tree.
            now = time.monotonic()
            if (
                child_done and active == 0 and not wait_expired
                and (deadline is None or now <= deadline)
            ):
                exit_code = int(proc.returncode if proc.returncode is not None else 1)
                break

            if deadline is not None and (wait_expired or now >= deadline):
                # A latched expired wait means the deadline is reached even if a
                # repeated clock read lands marginally before it (timer granularity).
                timed_out = True
                if job is not None and kernel32 is not None:
                    cleanup_confirmed, cleanup_detail = _confirm_gone_win32(
                        kernel32, job, proc, cleanup_confirm_sec
                    )
                else:
                    cleanup_confirmed, cleanup_detail = _confirm_gone_posix(
                        proc, cleanup_confirm_sec
                    )
                exit_code = TIMEOUT_EXIT_CODE
                break

            if child_done and deadline is None:
                # Legacy unbounded call whose parent already exited: give the rest
                # of the tree a short grace, then terminate it so the caller is
                # never told "done" while its own descendants are still alive.
                if grace_start is None:
                    grace_start = now
                elif now - grace_start >= max(0.0, residual_grace_sec):
                    tree_terminated_after_exit = True
                    if job is not None and kernel32 is not None:
                        cleanup_confirmed, cleanup_detail = _confirm_gone_win32(
                            kernel32, job, proc, cleanup_confirm_sec
                        )
                    else:
                        cleanup_confirmed, cleanup_detail = _confirm_gone_posix(
                            proc, cleanup_confirm_sec
                        )
                    exit_code = int(proc.returncode if proc.returncode is not None else 1)
                    break

            # `poll_sec` is only the tree-accounting observation cadence; never let
            # it sleep past the deadline (that would hide the expiry instant).
            pause = max(0.005, poll_sec)
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if 0.0 < remaining < pause:
                    pause = remaining
            if pause > 0:
                time.sleep(pause)

        if not timed_out and not tree_terminated_after_exit:
            cleanup_detail = {"method": "tree-exited-on-its-own"}

        out_bytes = b""
        if log_file is None and proc is not None:
            try:
                out_bytes, _ = proc.communicate(timeout=10)
            except Exception:
                out_bytes = b""
        return {
            "pid": pid,
            "exit_code": exit_code,
            "timed_out": timed_out,
            "seconds": round(time.monotonic() - started, 2),
            "deadline_sec": deadline_sec,
            "tree_terminated_after_exit": tree_terminated_after_exit,
            "cleanup_confirmed": cleanup_confirmed,
            "cleanup_detail": cleanup_detail,
            "output": (out_bytes or b"").decode("utf-8", errors="replace"),
            "log_path": None if log_path is None else str(log_path),
        }
    finally:
        if log_file is not None:
            try:
                log_file.flush()
            finally:
                log_file.close()
        if job is not None and kernel32 is not None:
            # KILL_ON_JOB_CLOSE: anything left in the job dies with this handle.
            kernel32.CloseHandle(ctypes.c_void_p(job))
        if proc is not None:
            try:
                proc.poll()
            except Exception:
                pass
