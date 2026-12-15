"""
mw.py — Multi-Workers service manager.

Subcommands:
  serve  — foreground: start launcher + conductor (proxy only when proxy-routed credentials exist), block until Ctrl-C/SIGTERM
  start  — background: detach and run serve
  stop   — send SIGTERM to running mw serve
  status — check if mw serve is running
  init   — install Extension bundle + AgenticTask framework into project
  pull-agentictask — clone/update the AgenticTask framework repo into .tmp/
  push-agentictask — commit+push local framework changes back to the remote repo
  setup  — one-time machine bootstrap: clone framework + install extension globally
  bootstrap — fresh-machine one-shot: prereqs → npm ci → build → link pi → setup → init → start → doctor
  update-env — incremental self-check over the update anchors (UPDATE.md); --apply runs the safe fixes
  ue-toolchain — dual-mode UE toolchain discipline (UE game dev: game repo + engine source repo, MSVC/UBT): run a configured command with evidence, discover UE targets, EOL-normalized hashing
  run-detached — detached background command runner: hidden-console supervisor + heartbeat/marker evidence
  pm-state — preview or apply complete-SDD PM handoff compaction
"""

from __future__ import annotations

import argparse
import copy
from collections.abc import Mapping
import csv
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
import json
import os
import pathlib
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import webbrowser

sys.path.insert(0, str(pathlib.Path(__file__).parent))

import console_run
import decide_archive
import decide_signoff
import decision_book
import decision
import decision_backends
import decision_blocked
import decision_context
import decision_drafts
import decision_file_evidence
import decision_lifecycle
import decision_monitor
import decision_points
import decision_policy
import decision_prepare
import decision_receipts
import decision_signoff_result
import decision_wire
import dual_skills
import mw_common
import operator_authority
import operator_host
import pm_state
import rag_templates
import replan_tasks
import thinking_config
import ue_build
import ue_build_process
import ue_deploy
import ue_verify
import usage
import worktree_cmd
from mw_common import (
    check_pid as _check_pid,
    port_is_bound as _port_is_bound,
)
from autopilot import active_projection as _ap_projection
from autopilot import dispatch as dispatch_module
from autopilot import config as _ap_config
from autopilot import conductor as _ap_conductor
from autopilot import decision_recovery as _ap_recovery
from autopilot import contract_guard
from autopilot import gates
from autopilot import review_split as _review_split_module
from autopilot import roadmap as _ap_roadmap
from autopilot import state as mw_state
from autopilot import timeline as _ap_timeline

_SCRIPT_DIR = pathlib.Path(__file__).parent
_LAUNCHER_PY = _SCRIPT_DIR / "launcher.py"
_PROXY_MULTI_PY = _SCRIPT_DIR / "proxy_multi.py"
_CONDUCTOR_PY = _SCRIPT_DIR / "autopilot" / "conductor.py"

# Local, gitignored clone of the AgenticTask framework repo — the bootstrap
# fallback for `init` on machines without a live framework checkout.
# `pull-agentictask` clones it from the remote once (then fast-forward-updates
# it). Because it is a real git clone, `push-agentictask` can commit+push
# framework changes straight back to the remote — Multi-Workers only records
# the remote URL, not any local path. `.tmp/` stays gitignored here; the
# nested `.git` is an independent repo. `init` source priority (see
# _resolve_framework_source): --sync-agentictask > the mw checkout's own
# .agents/skills/agentic-task (dev machine: the live working repo) > this cache.
_TMP_AGENTICTASK = _SCRIPT_DIR / ".tmp" / "agentic-task"
_DEFAULT_AGENTICTASK_REMOTE = "https://github.com/wenbocode/AgenticTask.git"
_DEFAULT_AGENTICTASK_BRANCH = "master"
_AGENTICTASK_IGNORE = {".git", "__pycache__"}


def _is_git_url(s: str) -> bool:
    """Heuristic: does `s` name a git remote (vs. a local source directory)?"""
    return s.startswith(("http://", "https://", "git@", "ssh://")) or s.endswith(".git")


# ── Port helpers ─────────────────────────────────────────────────────────────
# _port_is_bound / _check_pid live in mw_common (shared with doctor).


def _source_desc(source: dict) -> str:
    return mw_common._source_desc(source)  # noqa: SLF001 - re-export for serve logging


# ── PID helpers ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _pid_path(project_dir: pathlib.Path) -> pathlib.Path:
    return mw_common.pid_file(project_dir)


def _write_pid(pid_path: pathlib.Path) -> None:
    pid_path.parent.mkdir(parents=True, exist_ok=True)
    pid_path.write_text(str(os.getpid()), encoding="utf-8")


def _remove_pid(pid_path: pathlib.Path) -> None:
    try:
        pid_path.unlink()
    except FileNotFoundError:
        pass


def _stop_request_path(project_dir: pathlib.Path) -> pathlib.Path:
    return project_dir / ".mw" / "mw.stop"


def _write_stop_request(project_dir: pathlib.Path) -> None:
    p = _stop_request_path(project_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("stop", encoding="utf-8")


def _clear_stop_request(project_dir: pathlib.Path) -> None:
    try:
        _stop_request_path(project_dir).unlink()
    except FileNotFoundError:
        pass


# ── serve code identity (T-13 / AC-005: "is the serve running current code?") ─
# Identity schema version. Bump whenever the field set or its semantics change:
# a serve whose meta lacks (or predates) the current schema cannot be carrying
# the current drift self-check, so `mw status` / `mw doctor` report "must
# restart". A legacy meta (no `schema` key) reads as 0.
SERVE_META_SCHEMA = 1
# FS-timestamp slack for the legacy (pre-`code_digest`) mtime fallback — kept
# from the original stale-serve fix (FS mtime granularity vs the wall stamp).
_SERVE_META_MTIME_SLACK_MS = 2000
# Serve-loop drift re-check interval. A module constant, not a config key
# (AC-011); the comparison is a pure stat + one sha256 (~8 ms on this repo).
_SERVE_DRIFT_CHECK_SEC = 60.0
_RUNTIME_CODE_SUFFIXES = (".py", ".json")
_GIT_TIMEOUT_SEC = 3


def _serve_meta_path(project_dir: pathlib.Path) -> pathlib.Path:
    """Serve stamp for extension-side staleness detection (stale-serve fix):
    the agent-team-loop extension compares `started_at_ms` (and, since T-13,
    the recorded `commit`/`code_digest`) against the mw source tree. Removed on
    serve exit alongside the PID file."""
    return project_dir / ".mw" / "serve.meta"


def _serve_meta_identity(code_dir: pathlib.Path | None = None) -> dict:
    """Collect the running code's identity for `serve.meta` (fail-open).

    Every field degrades to None/"" — a missing git binary, a hung subprocess
    (3 s timeout), an unreadable tree, or no runtime files at all are never a
    reason to alert. Collection is pure file reads plus at most one git call
    (`dirty`); the digest walk is ~8 ms on this repo.
    """
    tree = pathlib.Path(code_dir) if code_dir is not None else _SCRIPT_DIR
    dirty = _git_dirty_counts(tree)
    newest = _mw_code_newest_mtime(tree)
    return {
        "schema": SERVE_META_SCHEMA,
        "commit": _git_head_oid(tree),
        "dirty_tracked": None if dirty is None else dirty[0],
        "dirty_untracked": None if dirty is None else dirty[1],
        "code_mtime_ms": None if newest is None else int(newest * 1000),
        "code_digest": _runtime_digest(tree),
        "version": _framework_version(),
    }


def _write_serve_meta(project_dir: pathlib.Path, identity: dict | None = None) -> None:
    """Atomically write the serve stamp (temp + os.replace, same volume).

    `identity` is collected by the caller BEFORE `_write_pid`, so a slow or
    hung git can never leave "PID file present, service not really up"; when
    omitted (unit tests) it is collected here.
    """
    meta = {
        "pid": os.getpid(),
        "started_at_ms": int(time.time() * 1000),
        "code_dir": str(_SCRIPT_DIR),
    }
    meta.update(identity if identity is not None else _serve_meta_identity())
    meta["written_at_ms"] = int(time.time() * 1000)
    p = _serve_meta_path(project_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(meta), encoding="utf-8")
    os.replace(tmp, p)


def _remove_serve_meta(project_dir: pathlib.Path) -> None:
    for p in (
        _serve_meta_path(project_dir),
        _serve_meta_path(project_dir).with_name("serve.meta.tmp"),
    ):
        try:
            p.unlink()
        except FileNotFoundError:
            pass


# ── Conductor supervision (D-101: conductor = mw serve third child) ─────────

def _conductor_decision(enabled: bool, pid_alive: bool) -> str:
    """Pure supervision decision: spawn | terminate | none.

    serve's 1s loop applies this each iteration: enabled + no live conductor
    → spawn; disabled + live conductor → terminate; conductor death is
    detected via the pid file within 1s and healed by respawn (存活自愈)."""
    if enabled and not pid_alive:
        return "spawn"
    if (not enabled) and pid_alive:
        return "terminate"
    return "none"


def _conductor_supervise_step(
    project_dir: pathlib.Path,
    proc: subprocess.Popen[bytes] | None,
    spawn_kwargs: dict,
    log_handle: object,
) -> subprocess.Popen[bytes] | None:
    """One serve-loop supervision step for the conductor (config mtime-cached
    via cached_load). Returns the (possibly new) conductor proc.

    A present-but-partial config.json only carries the keys a human actually
    wrote (see config.load_config), so every key read here goes through
    ``.get(name, DEFAULT_CONFIG[name])``: a missing ``enabled`` means "not
    enabled", never a KeyError that would take the whole serve loop down."""
    enabled = _ap_config.cached_load(project_dir).get(
        "enabled", _ap_config.DEFAULT_CONFIG["enabled"]
    )
    pid_alive = (
        _check_pid(_ap_conductor.conductor_pid_file(project_dir)) is not None
        or (proc is not None and proc.poll() is None)
    )
    decision = _conductor_decision(enabled, pid_alive)
    if decision == "spawn":
        proc = subprocess.Popen(  # noqa: S603
            [sys.executable, str(_CONDUCTOR_PY), f"--project={project_dir}"],
            stdout=log_handle,
            stderr=log_handle,
            **spawn_kwargs,
        )
        print(f"[mw serve] conductor spawned (PID {proc.pid})", flush=True)
    elif decision == "terminate":
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            except Exception:
                pass
        try:
            _ap_conductor.conductor_pid_file(project_dir).unlink()
        except FileNotFoundError:
            pass
        proc = None
        print("[mw serve] conductor terminated (autopilot disabled)", flush=True)
    return proc


# ── Subcommand: serve ────────────────────────────────────────────────────────

def _agent_guide_startup_note(project_dir: pathlib.Path) -> str:
    """One log line for serve start: the guide refresh `mw init` performs, so a
    backend restarted on a new MW release also brings the project's AGENTS.md
    up to date without a manual init. Never fatal."""
    try:
        guide, status = _install_project_agent_guide(project_dir)
    except (OSError, ValueError, RuntimeError) as exc:
        return f"[mw serve] Warning: project agent guide not refreshed: {exc}"
    if status == "refreshed":
        return f"[mw serve] project agent guide updated to the shipped template: {guide}"
    if status == "kept":
        return f"[mw serve] project agent guide has project edits; left as-is: {guide}"
    return ""


def cmd_serve(args: argparse.Namespace) -> int:
    import threading

    project_dir = pathlib.Path(args.project).resolve()
    pid_path = _pid_path(project_dir)
    mw_dir = project_dir / ".mw"
    mw_dir.mkdir(parents=True, exist_ok=True)

    existing = _check_pid(pid_path)
    if existing is not None:
        print(
            f"[mw serve] already running (PID {existing}). Use 'mw stop' first.",
            file=sys.stderr,
        )
        return 1

    _clear_stop_request(project_dir)

    # ── Logging: redirect own stdout/stderr to mw.log ──
    mw_log = open(mw_dir / "mw.log", "a", encoding="utf-8")
    proxy_log = open(mw_dir / "proxy.log", "a", encoding="utf-8")
    # launcher.log is truncated per serve session: it belongs to the launcher
    # child of THIS serve instance, and stale FATAL lines from previous
    # (pre-fix) sessions would otherwise keep doctor reporting a false issue.
    launcher_log = open(mw_dir / "launcher.log", "w", encoding="utf-8")
    # Same per-session truncate pattern as launcher.log; respawns within one
    # serve session share the handle, so their output appends (D-101).
    conductor_log = open(mw_dir / "conductor.log", "w", encoding="utf-8")
    real_stdout, real_stderr = sys.stdout, sys.stderr
    sys.stdout = mw_log
    sys.stderr = mw_log

    intentional_stop = threading.Event()
    exit_code = 1  # default: unexpected/error exit
    proxy_proc: subprocess.Popen[bytes] | None = None
    launcher_proc: subprocess.Popen[bytes] | None = None
    conductor_proc: subprocess.Popen[bytes] | None = None
    wrote_pid = False

    try:
        guide_note = _agent_guide_startup_note(project_dir)
        if guide_note:
            print(guide_note, flush=True)

        # ── Route precheck (design D-002 / AC-002, AC-003) ──
        # Runs BEFORE the PID file is written, so "PID file exists" implies
        # "service actually started" (the PM stable-window relies on it).
        # Default: the providers.json shipped next to mw.py (the package copy),
        # NOT the in-memory defaults — the file is the source of truth.
        providers_path = (
            pathlib.Path(args.providers)
            if args.providers
            else pathlib.Path(__file__).parent / "providers.json"
        )
        config = mw_common.load_providers(providers_path)
        precheck = mw_common.route_precheck(config, os.environ)
        for st in precheck["routes"]:
            if st["available"]:
                print(
                    f"[mw serve] route {st['route']}: available ({_source_desc(st['source'])})",
                    flush=True,
                )
            else:
                print(f"[mw serve] route {st['route']}: missing ({st['missing']})", flush=True)
        if precheck["all_missing"]:
            msg = "[mw serve] FATAL: no route has credentials; refusing to start. Set at least one credential (env or configured file source) before mw serve."
            print(msg, flush=True)
            print(msg, file=real_stderr, flush=True)
            exit_code = 1
            return 1

        # Identity collection is deliberately BEFORE the PID file (T-13): a git
        # call that hangs here would otherwise leave "mw.pid exists" true while
        # launcher/conductor never spawn — the stale-serve failure shape.
        identity = _serve_meta_identity()
        _write_pid(pid_path)
        wrote_pid = True
        _write_serve_meta(project_dir, identity)
        print(f"[mw serve] code identity: {_format_serve_identity(identity)}", flush=True)
        # Build spawn kwargs: hide console window on Windows
        spawn_kwargs: dict = {}
        if sys.platform == "win32":
            spawn_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]

        proxy_cmd = [
            sys.executable,
            str(_PROXY_MULTI_PY),
            f"--pi-port={args.pi_port}",
            f"--claude-port={args.claude_port}",
        ]
        if args.deepseek_port:
            proxy_cmd.append(f"--deepseek-port={args.deepseek_port}")
        # The LLM proxy only serves port-routed providers (claude / claude-cli /
        # deepseek legacy bridge) and needs the private timi-proxy-cli package.
        # Native pi DeepSeek is direct: its shared credential alone must not
        # enable the bridge. Explicit --deepseek-port still opts into it.
        # Direct routes (timi, zai-coding-cn, codex-native) never touch it. With no
        # proxy-routed credential available, skip it entirely instead of dying
        # on the optional dependency — fresh machines without that package hit
        # ModuleNotFoundError at import and used to take the whole service down.
        proxy_routes = [
            st["route"]
            for st in precheck["routes"]
            if st["available"]
            and (config.get("providers", {}).get(st["route"]) or {}).get("port")
            and (
                (config["providers"][st["route"]].get("proxy_autostart") is not False)
                or (st["route"] == "deepseek" and args.deepseek_port is not None)
            )
        ]
        if "deepseek" in proxy_routes and not args.deepseek_port:
            proxy_cmd.append(f"--deepseek-port={config['providers']['deepseek']['port']}")
        # If another mw instance already has the proxy running on these ports,
        # share it instead of starting a second one (supports multiple pi windows).
        proxy_already_running = _port_is_bound(args.pi_port) and _port_is_bound(args.claude_port)
        if not proxy_routes:
            proxy_proc = None
            print(
                "[mw serve] no enabled proxy-routed credentials (claude/claude-cli/deepseek legacy)"
                " - proxy disabled; direct routes only (timi / zai-coding-cn / codex-native / pi deepseek)",
                flush=True,
            )
        elif proxy_already_running:
            proxy_proc = None
            print(
                f"[mw serve] ports {args.pi_port}/{args.claude_port} already bound"
                " — sharing existing proxy",
                flush=True,
            )
        else:
            proxy_proc = subprocess.Popen(proxy_cmd, stdout=proxy_log, stderr=proxy_log, **spawn_kwargs)  # noqa: S603

        launcher_cmd = [
            sys.executable,
            str(_LAUNCHER_PY),
            f"--project={project_dir}",
            f"--poll-interval={args.poll_interval}",
            f"--pi-port={args.pi_port}",
            f"--claude-port={args.claude_port}",
        ]
        if args.deepseek_port:
            launcher_cmd.append(f"--deepseek-port={args.deepseek_port}")
        if args.max_workers:
            launcher_cmd.append(f"--max-workers={args.max_workers}")
        if args.providers:
            launcher_cmd.append(f"--providers={args.providers}")

        launcher_proc = subprocess.Popen(launcher_cmd, stdout=launcher_log, stderr=launcher_log, **spawn_kwargs)  # noqa: S603

        if proxy_proc is not None:
            proxy_info = f"proxy={proxy_proc.pid}"
        elif proxy_routes:
            proxy_info = "proxy=shared"
        else:
            proxy_info = "proxy=disabled"
        print(
            f"[mw serve] started (PID {os.getpid()}) — {proxy_info} launcher={launcher_proc.pid}",
            flush=True,
        )

        if sys.platform != "win32":
            def _on_sigterm(signum: int, frame: object) -> None:  # noqa: ARG001
                intentional_stop.set()
            signal.signal(signal.SIGTERM, _on_sigterm)

        drift_seen: set[tuple] = set()
        drift_last = 0.0  # first iteration = the startup comparison
        try:
            while True:
                if intentional_stop.is_set():
                    break
                if _stop_request_path(project_dir).exists():
                    _clear_stop_request(project_dir)
                    intentional_stop.set()
                    break
                if launcher_proc.poll() is not None:
                    break
                if proxy_proc is not None and proxy_proc.poll() is not None:
                    print(
                        f"[mw serve] FATAL: proxy exited (code {proxy_proc.returncode});"
                        " .mw/proxy.log tail:",
                        flush=True,
                    )
                    for tail_line in mw_common.read_log_tail(mw_dir / "proxy.log", 15):
                        print(f"  {tail_line}", flush=True)
                    break
                # Conductor supervision (D-101): config-driven spawn/terminate,
                # respawn within 1s on death. A dead conductor does NOT stop serve.
                conductor_proc = _conductor_supervise_step(
                    project_dir, conductor_proc, spawn_kwargs, conductor_log
                )
                # Code drift self-check (T-13/AC-005), throttled to 60 s. Only
                # warns (stderr -> mw.log + timeline `config`); it never restarts
                # (AC-006: TS owns interactive restart).
                now_mono = time.monotonic()
                if now_mono - drift_last >= _SERVE_DRIFT_CHECK_SEC:
                    drift_last = now_mono
                    _report_serve_code_drift(project_dir, drift_seen)
                time.sleep(1)
        except KeyboardInterrupt:
            intentional_stop.set()

        exit_code = 0 if intentional_stop.is_set() else 1

    finally:
        for proc in (conductor_proc, launcher_proc, proxy_proc):
            if proc is not None:
                try:
                    proc.terminate()
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    try:
                        proc.wait(timeout=5)
                    except Exception:
                        pass
                except Exception:
                    pass
        if wrote_pid:
            _remove_pid(pid_path)
            _remove_serve_meta(project_dir)
        _clear_stop_request(project_dir)
        print("[mw serve] stopped", flush=True)
        # Restore the real streams (in-process callers like tests keep working)
        sys.stdout = real_stdout
        sys.stderr = real_stderr
        # Close log files
        mw_log.close()
        proxy_log.close()
        launcher_log.close()
        conductor_log.close()

    return exit_code


# ── Subcommand: start ────────────────────────────────────────────────────────

def cmd_start(args: argparse.Namespace) -> int:
    """Detach and run mw serve in the background."""
    cmd = [sys.executable, str(pathlib.Path(__file__).resolve()), "serve"]
    # Forward serve-relevant args
    cmd += [
        f"--project={args.project}",
        f"--pi-port={args.pi_port}",
        f"--claude-port={args.claude_port}",
        f"--poll-interval={args.poll_interval}",
    ]
    if args.max_workers:
        cmd.append(f"--max-workers={args.max_workers}")
    if args.providers:
        cmd.append(f"--providers={args.providers}")
    if args.deepseek_port:
        cmd.append(f"--deepseek-port={args.deepseek_port}")

    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")

    if sys.platform == "win32":
        # Design M1 (evidence/research/design-win32-console-semantics-20261015.md):
        # with a console-less parent, CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
        # gives the child a *hidden* console (GetConsoleProcessList > 0) that
        # every descendant inherits — the whole serve tree is covered
        # structurally, even for future spawn sites that forget a flag.
        # No DETACHED_PROCESS: it leaves the tree console-less (M3: NO_WINDOW is
        # ignored in the DETACHED combo) and grandchildren pop windows (M2).

        # Redirect serve's own stdio to .mw/serve-console.log (append): under
        # the old DETACHED mode this output vanished without a trace.
        serve_log_dir = pathlib.Path(args.project) / ".mw"
        serve_log_dir.mkdir(parents=True, exist_ok=True)
        serve_log_fh = open(serve_log_dir / "serve-console.log", "ab")
        try:
            proc = subprocess.Popen(  # noqa: S603
                cmd,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW,
                close_fds=True,
                env=env,
                stdout=serve_log_fh,
                stderr=serve_log_fh,
            )
        finally:
            # The child owns its duplicated handles; close ours even on spawn
            # failure so a repeated `mw start` cannot leak file handles.
            serve_log_fh.close()
    else:
        proc = subprocess.Popen(  # noqa: S603
            cmd,
            start_new_session=True,
            close_fds=True,
            env=env,
        )

    print(f"[mw start] background PID: {proc.pid}")
    return 0


# ── Subcommand: stop ─────────────────────────────────────────────────────────

def _stop_serve(project_dir: pathlib.Path) -> bool:
    """Graceful stop: stop-request, then wait up to 30s for serve to exit.
    True when stopped (or not running in the first place). Shared by cmd_stop
    and update-env --apply."""
    pid_path = _pid_path(project_dir)
    pid = _check_pid(pid_path)
    if pid is None:
        return True
    _write_stop_request(project_dir)
    # Wait up to 30s for serve to exit (no force-kill)
    for _ in range(60):
        time.sleep(0.5)
        if _check_pid(pid_path) is None:
            return True
    return False


def cmd_stop(args: argparse.Namespace) -> int:
    project_dir = pathlib.Path(args.project).resolve()
    pid = _check_pid(_pid_path(project_dir))
    if pid is None:
        print("[mw stop] not running (no PID or process not found)")
        return 0
    if _stop_serve(project_dir):
        print(f"[mw stop] stopped PID {pid}")
        return 0
    print(f"[mw stop] warning: process {pid} did not exit in 30s")
    return 1


# ── Subcommand: status ───────────────────────────────────────────────────────

def cmd_status(args: argparse.Namespace) -> int:
    project_dir = pathlib.Path(args.project).resolve()
    pid_path = _pid_path(project_dir)
    pid = _check_pid(pid_path)
    if pid is not None:
        print(f"[mw status] running (PID {pid})")
    else:
        print("[mw status] not running")
    # Conductor row (D-101): PID, alive, last tick watermark (timeline tail).
    cstat = _ap_conductor.conductor_status(project_dir)
    if cstat["running"]:
        print(
            f"[mw status] conductor: running (PID {cstat['pid']}, "
            f"last tick seq={cstat['last_seq']} ts={cstat['last_ts']})"
        )
    else:
        print("[mw status] conductor: not running")
    # Serve code identity (T-13/AC-005): the smallest fresh-process-side entry —
    # a new `mw status` process reads serve.meta + the code tree, so it sees a
    # stale serve that could never see itself. Exit code is unchanged (a stale
    # serve is still a valid status read; `mw doctor` is the gating entry).
    if pid is None:
        print("[mw status] serve code: n/a (not running)")
    else:
        print(f"[mw status] serve code: {serve_code_verdict(project_dir)['detail']}")
        mismatch = _serve_identity_mismatch(project_dir, pid)
        if mismatch:
            print(f"[mw status] {mismatch}")
    return 0 if pid is not None else 1


# ── Subcommand: doctor ───────────────────────────────────────────────────────

def cmd_doctor(args: argparse.Namespace) -> int:
    """One-shot full-chain diagnostic (service/proxy/orphan/log/queue/credentials/bundle).

    Exit 0 = healthy, 1 = issues found. --fix auto-fixes stale entries + stale
    PID; --json emits the machine-readable report (consumed by /mw doctor)."""
    project_dir = pathlib.Path(args.project).resolve()
    providers_path = (
        pathlib.Path(args.providers)
        if args.providers
        else pathlib.Path(__file__).parent / "providers.json"
    )
    config = mw_common.load_providers(providers_path)
    raw_scan_roots = getattr(args, "worktree_scan_roots", None)
    worktree_scan_roots = (
        [part for part in str(raw_scan_roots).split(";") if part.strip()]
        if raw_scan_roots
        else None
    )
    report = mw_common.doctor_report(
        project_dir,
        fix=args.fix,
        config=config,
        stale_after_sec=args.stale_after,
        worktree_scan_roots=worktree_scan_roots,
    )
    # Conductor section (D-101): informational like worker_liveness — a not
    # running conductor (autopilot disabled) is not an issue.
    report["conductor"] = _ap_conductor.conductor_status(project_dir)
    # RAG section (mw-rag-integration D-010): informational — a broken config
    # or an unreachable server never flips the healthy verdict.
    report["rag"] = _doctor_rag(project_dir)
    # Write-face refusal surface (mw-write-face-guard W-15, AC-006): purely
    # informational — a refusal is normal gate behaviour, so neither 0 nor N
    # refusals may flip the healthy verdict (it never enters `issues`).
    report["write_face"] = _doctor_write_face(project_dir)
    # Serve code identity (T-13/AC-005): drift is an ISSUE (exit 1); the TS
    # `doctorMw` caller tolerates exit 1 and still parses the JSON. Missing
    # baseline fields are only a suggestion (never alert on absence).
    serve_code = _serve_code_doctor_section(project_dir)
    report["serve_code"] = serve_code
    if serve_code["verdict"] == "drift":
        report["summary"]["issues"].append(serve_code["detail"])
        report["summary"]["healthy"] = False
    elif serve_code["verdict"] == "undecidable":
        report["summary"]["suggestions"].append(serve_code["detail"])
    if serve_code.get("identity_mismatch"):
        report["summary"]["suggestions"].append(serve_code["identity_mismatch"])
    if args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        print(mw_common.format_doctor_text(report))
        rag = report.get("rag") or {}
        if rag.get("exists") or rag.get("enabled"):
            print(_format_rag_doctor_line(rag))
        print(_format_write_face_doctor_line(report["write_face"]))
        print(f"serve code: {serve_code['detail']}")
    return 0 if report["summary"]["healthy"] else 1


# ── Subcommand: decide (mw-jev-provider-integration T-02, design D-001/D-003/D-007)

#: `mw decide set` key -> value type. Covers the design D-007 fields plus the
#: W1 transport knobs that ride through ``DecisionConfig.extras``. Anything
#: else is an argument error (exit 2) and is never written to disk.
_DECIDE_SET_KEYS: dict[str, str] = {
    "enabled": "bool",
    "transport": "str",
    "model": "str",
    "timeout_s": "number",
    "max_retries": "int",
    "max_questions": "int",
    "max_state_bytes": "int",
    "max_total_tokens": "int",
    "max_state_plus_question_tokens": "int",
    "max_tokens": "int",
    "backoff_base_s": "number",
    "evidence_path": "str",
    "triage_notify_on_unavailable": "bool",
    "base_url": "str",
    "api_key": "str",
    "entry_probe": "bool",
    "systemone_url": "str",
    "jev_model": "str",
}
_DECIDE_POINT_KEYS: dict[str, str] = {"enabled": "bool", "alert_on_disagreement": "bool"}


def _decide_read_request(args: argparse.Namespace) -> tuple[dict | None, str | None]:
    """Read the `run` request JSON from --request-file or stdin.

    ``state`` is deliberately never accepted on the command line (design D-003):
    it is large, free-form and belongs on a pipe/file.
    """
    source = getattr(args, "request_file", None)
    if source:
        path = pathlib.Path(source)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            return None, f"cannot read request file {path}: {exc}"
    else:
        try:
            text = sys.stdin.read()
        except Exception as exc:  # noqa: BLE001 - CLI boundary, never traceback
            return None, f"cannot read request from stdin: {exc}"
    try:
        payload = json.loads(text)
    except ValueError as exc:
        return None, f"request is not valid JSON: {exc}"
    if not isinstance(payload, dict):
        return None, "request must be a JSON object with 'state' and optional 'questions'"
    # `questions` is optional here: a structured request lets the registry be the
    # single question authority and names the point with --dp (design D-027).
    # Resolution and the ambiguity checks live in `_decide_resolve_dp_questions`.
    missing = [key for key in ("state",) if key not in payload]
    if missing:
        return None, f"request is missing {', '.join(missing)}"
    return payload, None


def _decide_coerce(key: str, value: str, kind: str) -> tuple[object, str | None]:
    """Coerce one textual KEY=VALUE into the declared JSON type (exit-2 errors)."""
    if kind == "bool":
        low = value.strip().lower()
        if low in ("true", "1", "yes", "on"):
            return True, None
        if low in ("false", "0", "no", "off"):
            return False, None
        return None, f"{key} must be true/false"
    if kind == "int":
        try:
            return int(value.strip()), None
        except ValueError:
            return None, f"{key} must be an integer"
    if kind == "number":
        try:
            return float(value.strip()), None
        except ValueError:
            return None, f"{key} must be a number"
    return value, None


def _decide_pairs_to_updates(pairs: list[str]) -> tuple[dict | None, str | None]:
    """Parse `key=value` pairs; unknown keys are refused (None, message)."""
    updates: dict = {}
    for raw in pairs:
        if "=" not in raw:
            return None, f"expected KEY=VALUE, got {raw!r}"
        key, _, value = raw.partition("=")
        key = key.strip()
        if key.startswith("points."):
            point, _, leaf = key[len("points."):].rpartition(".")
            if not point or leaf not in _DECIDE_POINT_KEYS:
                return None, f"unknown config key {key!r}"
            typed, err = _decide_coerce(key, value, _DECIDE_POINT_KEYS[leaf])
            if err:
                return None, err
            points = updates.setdefault("points", {})
            points.setdefault(point, {})[leaf] = typed
            continue
        if key not in _DECIDE_SET_KEYS:
            return None, f"unknown config key {key!r}"
        typed, err = _decide_coerce(key, value, _DECIDE_SET_KEYS[key])
        if err:
            return None, err
        updates[key] = typed
    return updates, None


def _decide_write_config(path: pathlib.Path, data: dict, *, lock: bool = True) -> None:
    """P-003 atomic write: temp file + os.replace, utf-8, '\\n' newlines.

    A read-modify-write of a shared file, so the O_CREAT|O_EXCL lock protocol
    (mw_common.acquire_lock) guards the whole replace; the temp file never
    survives a successful call. ``lock=False`` is for a caller that already
    holds ``<path>.lock`` and must keep ONE critical section around the table
    write plus its `authority-change` append (`dp apply`, T-09/design Q4).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if not lock:
        _decide_replace_file(path, data)
        return
    lock_path = path.with_name(path.name + ".lock")
    mw_common.acquire_lock(lock_path)
    try:
        _decide_replace_file(path, data)
    finally:
        mw_common.release_lock(lock_path)


def _decide_replace_file(path: pathlib.Path, data: dict) -> None:
    """The lock-free half of the P-003 protocol (caller owns the lock)."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(tmp, path)


def _decide_resolve_dp_questions(
    args: argparse.Namespace, payload: dict
) -> tuple[dict | None, str | None, str | None]:
    """Resolve ``(questions, dp)`` for `decide run` (design D-027).

    Legacy requests carry their own ``questions`` object: that path is kept
    byte-identical (the ``--dp`` label still defaults to ``dp1``). Structured
    requests omit ``questions`` because ``decision_points.DP_REGISTRY`` is the
    single authority (spec DS-10); they name the point with ``--dp`` and get the
    registered question set. Anything ambiguous is refused (exit 2) instead of
    guessing: no questions and no dp, an unknown dp id, or a ``--dp`` that
    disagrees with ``state.decision_point``.
    """
    questions = payload.get("questions")
    dp = getattr(args, "dp", None)
    if questions:
        return questions, dp or "dp1", None
    if not dp:
        return (
            None,
            None,
            "request is missing questions and no --dp was given "
            "(pass --dp <dp-id>, or a legacy request carrying 'questions')",
        )
    try:
        point = decision_points.get_decision_point(dp)
    except decision.DecisionInputError as exc:
        return None, None, str(exc)
    state = payload.get("state")
    state_dp = state.get("decision_point") if isinstance(state, dict) else None
    if isinstance(state_dp, str) and state_dp and state_dp != dp:
        return None, None, f"--dp {dp!r} disagrees with state.decision_point {state_dp!r}; refusing the ambiguity"
    return decision_points.questions_map(point), dp, None


#: `decide_for` escalated_reason -> the legacy `mw decide run` reason vocabulary
#: (`decision.REASON_CODES`). The CLI JSON is parsed by `triage-client.ts`, which
#: dispatches on `available` and prints `reason`; an escalated decision therefore
#: always maps back into the frozen transport set instead of leaking a decision
#: vocabulary the TS side does not know.
_DECIDE_RUN_REASON_MAP: dict[str, str] = {
    "disabled": decision.REASON_DISABLED,
    # A P0 point is human-only by construction: for the answer face that is the
    # same "no automatic authority" signal as a disabled point.
    "p0": decision.REASON_DISABLED,
    "input-incomplete": decision.REASON_BAD_RESPONSE,
    "input-oversize": decision.REASON_BUDGET_EXHAUSTED,
    "low-confidence": decision.REASON_BAD_RESPONSE,
    "over-authority": decision.REASON_BAD_RESPONSE,
}


def _decide_run_reason(outcome: decision_points.DecisionOutcome) -> str:
    """Legacy `reason` for one escalated outcome (always a `REASON_CODES` value)."""
    if outcome.escalated_reason == "unavailable":
        reason = outcome.transport_reason
        return reason if reason in decision.REASON_CODES else decision.REASON_UPSTREAM_ERROR
    return _DECIDE_RUN_REASON_MAP.get(
        outcome.escalated_reason or "", decision.REASON_UPSTREAM_ERROR
    )


def _decide_run_payload(outcome: decision_points.DecisionOutcome) -> dict:
    """`mw decide run` JSON = the pre-T-02b key set + the authority keys.

    The legacy keys (`available`/`answers`/`reason`/`confidence_source`/
    `latency_ms`/`transport`/`model`/`attempts`) are what `triage-client.ts`
    parses. The additive keys (`decision_id`/`mode`/`acted`/`escalated_reason`/
    `state_digest`) carry the authorization verdict so the TS side never mirrors
    `.mw/decide-points.json` again (design D-036).
    """
    response = dict(outcome.response or {})
    available = outcome.status in ("acted", "suggested")
    return {
        # -- legacy keys (unchanged contract) --
        "available": available,
        "transport": response.get("transport") or "none",
        "model": response.get("model"),
        "confidence_source": outcome.confidence_source
        or decision.CONFIDENCE_SOURCE_UNKNOWN,
        "attempts": int(response.get("attempts") or 0),
        "latency_ms": int(outcome.latency_ms or 0),
        "answers": dict(outcome.answer) if available and outcome.answer else None,
        "reason": None if available else _decide_run_reason(outcome),
        # -- additive authority keys (T-02b) --
        "decision_id": outcome.decision_id,
        "mode": outcome.mode,
        "acted": outcome.status == "acted",
        "escalated_reason": outcome.escalated_reason,
        "state_digest": outcome.state_digest,
    }


def _decide_control_root(project_dir: pathlib.Path) -> pathlib.Path:
    """The control root that owns ``.mw/decide.json`` and ``.agenticdoc``."""
    path = pathlib.Path(project_dir)
    if path.name == ".agenticdoc":
        agenticdoc = path
    elif path.parent.name == ".agenticdoc":
        agenticdoc = path.parent
    else:
        agenticdoc = path / ".agenticdoc"
    return agenticdoc.parent


def _decide_read_envelope_json(args: argparse.Namespace) -> tuple[dict | None, str | None]:
    """Read a JSON object from ``--request-file`` or stdin (no argv state)."""
    source = getattr(args, "request_file", None)
    if source:
        try:
            text = pathlib.Path(source).read_text(encoding="utf-8")
        except OSError as exc:
            return None, f"cannot read request file: {exc}"
    else:
        try:
            text = sys.stdin.read()
        except Exception as exc:  # noqa: BLE001 - CLI boundary, never traceback
            return None, f"cannot read request from stdin: {exc}"
    try:
        payload = json.loads(text)
    except ValueError:
        return None, "request is not valid JSON"
    if not isinstance(payload, dict):
        return None, "request must be a JSON object"
    return payload, None


#: The production (T11/T23) prepared-request envelope: exactly these keys.
_DECIDE_PREPARED_KEYS: tuple[str, ...] = (
    "material",
    "preparation",
    "meta",
    "context",
    "parent_decision_ref",
    "evidence_refs",
)


#: The lifecycle records a Worker's own card type; the protocol entry gate uses
#: the coarse ``worker`` role. The mapping is eligibility-only (never a grant).
_WORKER_CARD_ROLES: tuple[str, ...] = ("coding", "research", "review")


def _decide_protocol_actor_role(initiator_role: object) -> object:
    """Map the real initiating role onto the entry protocol's actor role."""
    if initiator_role == "pm":
        return "pm"
    if initiator_role in _WORKER_CARD_ROLES:
        return "worker"
    return initiator_role


def _decide_worker_card_role(card_type: object) -> str | None:
    """Normalise one card header type onto the lifecycle role vocabulary.

    The three lifecycle card roles stay as-is. A registered autopilot dispatch
    type (``autopilot.dispatch.REGISTRY``) mirrors the TS ``dp3TaskType`` /
    ``hasWriteTools`` mapping: any ``write``/``edit`` tool means ``coding``,
    otherwise ``research``. Unknown, ``fallback``, ``pm`` and retired/renamed
    types resolve to ``None`` (no fallback bucket, no alias).
    """
    if not isinstance(card_type, str):
        return None
    if card_type in _WORKER_CARD_ROLES:
        return card_type
    entry = dispatch_module.REGISTRY.get(card_type)
    if entry is None:
        return None
    tools = entry.tools
    return "coding" if "write" in tools or "edit" in tools else "research"


def _decide_parent_pid(pid: int) -> int | None:
    """Best-effort OS parent of one PID (``None`` when it cannot be proven)."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return None
    if os.name != "nt":
        try:
            stat = pathlib.Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        close = stat.rfind(")")
        if close < 0:
            return None
        fields = stat[close + 1:].split()
        if len(fields) < 2:
            return None
        try:
            parent = int(fields[1])
        except ValueError:
            return None
        return parent if parent > 0 else None

    class _ProcessEntry32(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        kernel32.Process32FirstW.restype = wintypes.BOOL
        kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32)]
        kernel32.Process32NextW.restype = wintypes.BOOL
        kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32)]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
        if snapshot in (None, wintypes.HANDLE(-1).value):
            return None
        try:
            entry = _ProcessEntry32()
            entry.dwSize = ctypes.sizeof(_ProcessEntry32)
            if not kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
                return None
            while True:
                if entry.th32ProcessID == pid:
                    parent = int(entry.th32ParentProcessID)
                    return parent if parent > 0 else None
                if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    return None
        finally:
            kernel32.CloseHandle(snapshot)
    except (OSError, AttributeError):
        return None


def _decide_process_chain(pid: int, limit: int = 8) -> list[int]:
    """The PID plus its live parent chain (bounded; never loops)."""
    chain = [pid]
    current = pid
    for _ in range(limit):
        parent = _decide_parent_pid(current)
        if parent is None or parent in chain:
            break
        chain.append(parent)
        current = parent
    return chain


def _decide_worker_binding(
    project_dir: pathlib.Path, meta: object, *, terminal_reachability_id: str | None = None,
) -> tuple[str | None, str | None, str | None]:
    """Prove a Worker caller from its real run, queue row and task card.

    ``PI_WORKER_TASK`` only locates the card: the owner key/task key must match
    the submitted meta, the card's header type must be the submitted role, the
    worker-written ``run.json`` must belong to this exact live process (or an
    ancestor) and the production queue row must agree. Any missing or foreign
    fact refuses; the environment value alone never grants a role.
    """
    raw = os.environ.get("PI_WORKER_TASK") or ""
    if not raw.strip():
        return None, "actor-unbound", "the caller has no worker task binding"
    task_md = pathlib.Path(raw.strip())
    try:
        task_md = task_md.resolve()
    except OSError:
        return None, "actor-unbound", "PI_WORKER_TASK cannot be resolved"
    root = pathlib.Path(project_dir).resolve()
    agenticdoc = root / ".agenticdoc"
    if (
        task_md.name != "task.md"
        or not task_md.is_file()
        or task_md.parent.parent.name != "workers"
        or not task_md.is_relative_to(agenticdoc)
    ):
        return None, "actor-unbound", (
            "PI_WORKER_TASK does not name .agenticdoc/<key>/workers/<task>/task.md "
            "inside this project"
        )
    task_dir = task_md.parent
    task_key = task_dir.name
    owner_key = task_dir.parent.parent.name
    meta_key = getattr(meta, "key", None)
    meta_task = getattr(meta, "task_key", None)
    if meta_key != owner_key or meta_task != task_key:
        return None, "actor-unbound", (
            "the submitted key/task does not belong to the real worker run "
            "(owner/task mismatch)"
        )
    try:
        reading = mw_common.read_task_type(task_md.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None, "actor-unbound", "the worker task card is unreadable"
    if reading.source != "header":
        return None, "actor-unbound", "the worker task card has no header type"
    role = _decide_worker_card_role(reading.type)
    if role is None:
        return None, "actor-unbound", (
            "the worker task card header type is not a lifecycle role or a "
            "registered framework dispatch type"
        )
    try:
        run = json.loads((task_dir / "run.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, "actor-unbound", "the worker run.json is missing or unreadable"
    if not isinstance(run, dict):
        return None, "actor-unbound", "the worker run.json is not an object"
    if run.get("owner_key") != owner_key or run.get("task_key") != task_key:
        return None, "actor-unbound", "the worker run.json names another key/task"
    status = run.get("status")
    reachability = run.get("reachability")
    terminal_receipt = (
        terminal_reachability_id is not None and status == "failed" and run.get("exit") == 1
        and not run.get("aborted") and isinstance(reachability, dict)
        and reachability.get("choice") == "terminate"
        and reachability.get("decision_id") == terminal_reachability_id
    )
    if status != "running" and not terminal_receipt:
        return None, "actor-unbound", (
            "the worker run is not running (run.json status is not 'running')"
        )
    pid = run.get("pid")
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return None, "actor-unbound", "the worker run.json has no real process identity"
    chain = _decide_process_chain(os.getpid())
    if pid not in chain:
        return None, "actor-unbound", (
            "the worker run PID is neither this process nor one of its live ancestors"
        )
    if not mw_common._is_alive(pid):  # noqa: SLF001 - the shared liveness probe
        return None, "actor-unbound", "the worker run PID is not alive"
    if terminal_receipt:
        run_id = run.get("run_id")
        try:
            with (task_dir / "output.md").open(encoding="utf-8") as report:
                marker = report.readline(4096).strip()
        except (OSError, UnicodeError):
            marker = ""
        if not isinstance(run_id, str) or not run_id or marker != f"<!-- mw-run: {run_id} status=failed -->":
            return None, "actor-unbound", "the terminal worker report does not bind to this run"
    rows = mw_common.parse_workers_file(mw_common.workers_path(project_dir))
    expected = os.path.normcase(os.path.normpath(str(task_md)))
    matching = [
        row
        for row in rows
        if row.get("task_key") == task_key
        and (row.get("status") == "running" or (terminal_receipt and row.get("status") == "failed"))
        and os.path.normcase(
            os.path.normpath(str(pathlib.Path(str(row.get("task_path") or "")).resolve()))
        )
        == expected
    ]
    if not matching:
        return None, "actor-unbound", (
            "the production worker queue has no running row for this exact task"
        )
    return role, None, None


def _decide_pm_binding(
    project_dir: pathlib.Path, meta: object
) -> tuple[str | None, str | None, str | None]:
    """Prove the PM caller from one active key row and its live claim."""
    key = getattr(meta, "key", None)
    if not isinstance(key, str) or not key:
        return None, "actor-unbound", "the submitted meta has no key"
    rows = [row for row in mw_state.read_index(project_dir) if row.get("key") == key]
    if len(rows) != 1:
        return None, "actor-unbound", "the key is not unique in _index.parallel"
    if rows[0].get("status") != "active":
        return None, "actor-unbound", "the key row is not active"
    claim_id = rows[0].get("claim_id") or ""
    synthetic = mw_common.parse_synthetic_claim(claim_id)
    identity = f"{synthetic[0]}:{synthetic[1]}" if synthetic else claim_id
    host = socket.gethostname()
    local = {f"{host}:{os.getpid()}", f"{host}:{os.getppid()}"}
    if identity not in local:
        return None, "actor-unbound", (
            "the live claim does not belong to this process or its direct parent bridge"
        )
    if mw_state.claim_state(claim_id) != mw_state.CLAIM_LIVE:
        return None, "actor-unbound", "the key claim is not live on this host"
    return "pm", None, None


def _decide_actor_binding(
    project_dir: pathlib.Path, meta: object, *, terminal_reachability_id: str | None = None,
) -> tuple[str | None, str | None, str | None]:
    """Identify the real initiating role of this process, never from JSON.

    A present ``PI_WORKER_TASK`` is a worker context claim: if it does not
    prove the worker, dropping the flag is not a way to become the PM. Without
    it, the PM must own the unique active key claim itself or through its
    direct parent bridge. The returned role is compared with the submitted
    meta by the caller; a mismatch is a refusal, never a grant.
    """
    if (os.environ.get("PI_WORKER_TASK") or "").strip():
        role, reason, detail = _decide_worker_binding(project_dir, meta, terminal_reachability_id=terminal_reachability_id)
    else:
        role, reason, detail = _decide_pm_binding(project_dir, meta)
    if role is None:
        return None, reason, detail
    submitted = getattr(meta, "initiator_role", None)
    if submitted != role:
        return None, "role-forbidden", (
            f"the submitted initiator_role {submitted!r} does not match the real "
            f"process role {role!r}"
        )
    return role, None, None


def _decide_meta_from_payload(raw: object) -> tuple[object | None, str | None]:
    """Validate the local meta of one versioned record (no defaulting to PM).

    A known role is case-normalised (``PM`` -> ``pm``); anything else becomes
    ``unknown`` instead of inventing ``pm``. An empty ``task_key`` is an explicit
    null (a PM decision without a task), never an inferred link.
    """
    if not isinstance(raw, dict):
        return None, "envelope.meta must be a JSON object"
    unknown = [name for name in raw if name not in decision_lifecycle.META_ALLOWED_KEYS]
    if unknown:
        return None, f"envelope.meta carries {len(unknown)} unknown key(s)"
    role = raw.get("initiator_role", "unknown")
    if not isinstance(role, str):
        return None, "envelope.meta initiator_role is not valid"
    normalised = role.strip().lower()
    if normalised not in decision_lifecycle.INITIATOR_ROLES:
        normalised = "unknown"
    meta = dict(raw)
    meta["initiator_role"] = normalised
    if meta.get("task_key") in (None, ""):
        meta["task_key"] = None
    if meta.get("retry_of") in (None, ""):
        meta["retry_of"] = None
    try:
        return (
            decision_lifecycle.DecisionMeta.from_envelope({"meta": meta}),
            None,
        )
    except decision_lifecycle.LifecycleInputError as exc:
        return None, f"envelope.meta is not valid: {exc}"


def _decide_envelope(
    payload: dict,
) -> tuple[dict | None, object | None, str | None]:
    """Read ``{material, meta}`` exactly; unknown envelope keys are refused."""
    unknown = [name for name in payload if name not in ("material", "meta")]
    if unknown:
        return None, None, f"envelope carries {len(unknown)} unknown key(s)"
    if "material" not in payload or "meta" not in payload:
        return None, None, "envelope requires both 'material' and 'meta'"
    material = payload["material"]
    if not isinstance(material, dict):
        return None, None, "envelope.material must be a JSON object"
    meta, err = _decide_meta_from_payload(payload["meta"])
    if err:
        return None, None, err
    return dict(material), meta, None


def _decide_prepared_envelope(
    payload: dict,
) -> tuple[
    dict | None,
    dict | None,
    object | None,
    dict | None,
    str | None,
    str | None,
]:
    """Read the T11/T23 ``{material, preparation, meta, context?, parent}`` envelope.

    The prepared request has three sendable layers (business material, PM
    preparation) plus two local-only facts (meta, parent reference) and the
    optional engineered context. Unknown keys are refused instead of ignored,
    so an extra path cannot ride along as a second business surface.
    """
    unknown = [name for name in payload if name not in _DECIDE_PREPARED_KEYS]
    if unknown:
        return None, None, None, None, None, f"envelope carries {len(unknown)} unknown key(s)"
    missing = [name for name in ("material", "preparation", "meta") if name not in payload]
    if missing:
        return None, None, None, None, None, (
            f"envelope requires {', '.join(missing)} (a prepared request carries "
            "material, preparation and meta)"
        )
    material = payload["material"]
    if not isinstance(material, dict):
        return None, None, None, None, None, "envelope.material must be a JSON object"
    preparation = payload["preparation"]
    if not isinstance(preparation, dict):
        return None, None, None, None, None, "envelope.preparation must be a JSON object"
    meta, err = _decide_meta_from_payload(payload["meta"])
    if err:
        return None, None, None, None, None, err
    context = payload.get("context")
    if context is not None and not isinstance(context, dict):
        return None, None, None, None, None, "envelope.context must be a JSON object"
    parent_ref = payload.get("parent_decision_ref")
    if parent_ref is not None:
        if not isinstance(parent_ref, str) or not parent_ref.strip():
            return None, None, None, None, None, (
                "envelope.parent_decision_ref must be a non-empty string"
            )
        if any(char in parent_ref for char in "\r\n\x00"):
            return None, None, None, None, None, (
                "envelope.parent_decision_ref carries a control character"
            )
        parent_ref = parent_ref.strip()
    return dict(material), dict(preparation), meta, context, parent_ref, None


def _decide_meta_from_book_local(
    local: object,
) -> tuple[object | None, str | None]:
    """Map the book's local ``meta`` (actor_role) onto the lifecycle meta.

    The book's meta is optional in the file format, but a real request needs the
    logical id/key/role: without them the CLI cannot mint a versioned record and
    must refuse instead of inventing an identity for the PM.
    """
    if not isinstance(local, dict):
        return None, "book meta must be a JSON object to submit a real request"
    role = local.get("actor_role") or "unknown"
    if role == "worker":
        return None, (
            "book meta actor_role 'worker' cannot prove the worker's own card "
            "type; a Worker submits the host envelope with its real "
            "coding/research/review role"
        )
    raw = {
        "record_version": decision_lifecycle.RECORD_VERSION,
        "logical_id": local.get("logical_id"),
        "key": local.get("key"),
        "task_key": local.get("task_key"),
        "initiator_role": role,
        "retry_of": None,
    }
    missing = [name for name in ("logical_id", "key") if not raw[name]]
    if missing:
        return None, (
            f"book meta is missing {', '.join(missing)}; a prepared request needs "
            "the real local identity (logical_id/key/actor_role)"
        )
    return _decide_meta_from_payload(raw)


def _decide_request_failure(
    dp: str | None,
    logical_id: str | None,
    reason: str,
    *,
    escalated_reason: str | None = None,
    issues: tuple[tuple[str, str], ...] = (),
    detail: str = "",
    record_start: str = "not-recorded",
) -> dict:
    """A blocked request result: zero model calls, zero business decisions."""
    return {
        "available": False,
        "transport": "none",
        "model": None,
        "confidence_source": decision.CONFIDENCE_SOURCE_UNKNOWN,
        "attempts": 0,
        "latency_ms": 0,
        "answers": None,
        "reason": reason,
        "decision_id": None,
        "mode": None,
        "acted": False,
        "escalated_reason": escalated_reason or reason,
        "state_digest": None,
        "logical_id": logical_id,
        "dp": dp,
        "replayed": False,
        "record_start": record_start,
        "business_decisions": 0,
        "transport_attempts": 0,
        "issues": [{"field": path, "issue": text} for path, text in issues],
        "detail": detail,
    }


def _decide_policy_grants(project_dir: pathlib.Path, token: str) -> bool:
    """Read-only: does the side-car policy grant this action scope?

    This is request *eligibility* only. It never mints a grant, enables the old
    config or performs a release: the gate effect consumer still re-evaluates
    ``decision_policy.evaluate_gate`` with enablement, hard checks and the
    read-only authority source. A missing/invalid policy grants nothing.
    """
    try:
        load = decision_policy.load_policy(project_dir)
    except Exception:  # noqa: BLE001 - an unreadable policy is not a grant
        return False
    if not load.usable or load.policy is None:
        return False
    for granted in load.policy.scope:
        if granted == token:
            return True
        if granted.endswith(":*") and token.startswith(granted[:-1]):
            return True
    return False


def _decide_entry_mode(
    project_dir: pathlib.Path, point: decision_points.DecisionPoint
) -> tuple[str, str | None, str | None]:
    """Read the current authorization row for one prepared request.

    This is a read of the live table (never a write): a disabled point or a P0
    point keeps the request blocked before any contract evaluation or model
    call. The returned mode is only the row's declared ``auto|suggest`` value;
    it never claims that the request acted.
    """
    try:
        points = decision_points.load_points_config(project_dir)
        row = points.effective(point)
    except Exception:  # noqa: BLE001 - a broken table must not authorise
        return "suggest", "disabled", "disabled"
    mode = row.mode if row.mode in ("auto", "suggest") else point.default_mode
    if not row.enabled:
        return mode, "disabled", "disabled"
    if point.tier == "P0":
        # The consolidated P0 gate entry is not the retired dp15 label. A real
        # current PM request may still be judged when a usable side-car policy
        # grants its action scope; the answer is only a judgment, never a
        # release (evaluate_gate still owns enablement/authority/hard checks),
        # and every other P0 point stays human-only.
        if point.id == "dp-gate-approve" and _decide_policy_grants(
            project_dir, "action:gate-approve"
        ):
            return mode, None, None
        return mode, "disabled", "p0"
    return mode, None, None


def _decide_parent_ref_issue(
    events: list[dict],
    meta: object,
    parent_ref: str | None,
) -> str | None:
    """Verify a host-supplied parent reference against the real ledger.

    The stdin value is never trusted by itself: the parent must be a recorded
    decision of the same key (and the same task when one is associated), and its
    own request row must carry one real business decision. A fabricated,
    cross-key, task-mismatched or non-request parent is refused before the model
    call. Deeper matter/version binding is owned by the gate note (T19/T26).
    """
    if parent_ref is None:
        return None
    if not isinstance(parent_ref, str) or ":" not in parent_ref or len(parent_ref) > 256:
        return "parent_decision_ref must be a recorded '<dp>:<logical_id>' decision id"
    rows = [row for row in events if row.get("decision_id") == parent_ref]
    if not rows:
        return "parent_decision_ref must name a decision already recorded in this ledger"
    key = getattr(meta, "key", None)
    keys = {row.get("key") for row in rows if isinstance(row.get("key"), str)}
    if key is not None and keys and key not in keys:
        return "parent_decision_ref must belong to the same key as this request"
    task_key = getattr(meta, "task_key", None)
    if task_key is not None:
        tasks = {row.get("task_key") for row in rows if isinstance(row.get("task_key"), str)}
        if tasks and task_key not in tasks:
            return "parent_decision_ref must belong to the same task as this request"
    requests = [
        row
        for row in rows
        if row.get("kind") == "request"
        and row.get("business_decisions") == 1
        and isinstance(row.get("choice"), str)
        and row.get("choice")
    ]
    if not requests:
        return "parent_decision_ref must name a recorded business request, not only a start row"
    parent = requests[-1]
    parent_dp = parent.get("dp")
    try:
        decision_points.require_active_dp(str(parent_dp))
    except decision.DecisionInputError:
        return "parent_decision_ref names a decision point that is not an active entry"
    try:
        legal = tuple(decision_points.resolve_entry_choices(str(parent_dp), None))
    except Exception:  # noqa: BLE001 - dynamic candidates need the parent material
        legal = ()
    if legal and parent.get("choice") not in legal:
        return "parent_decision_ref does not carry a legal business branch"
    return None


def _decide_lifecycle_store(
    control_root: pathlib.Path,
    cfg: decision.DecisionConfig | None,
    credential_snapshot: object,
) -> decision_lifecycle.LifecycleStore:
    """The one managed lifecycle store for this command (no bare append).

    The filter must be a *capture* filter: the ledger sanitizer calls ``redact``
    and ``scrub_tail_prefix`` on it, so the gate-shaped
    ``known_secret_redactor`` (no boundary scrub) makes every record carrying a
    nested snapshot raise inside the transport - which the transport swallows,
    so the call reports success while the ledger stores zero rows. Inject the
    wire-compatible wrapper instead, and refuse loudly when it cannot be built:
    an unproven filter must never degrade into an unredacted ledger.
    """
    redactor = decision.credential_redactor(cfg, snapshot=credential_snapshot)
    if redactor is None:
        raise decision_lifecycle.LifecycleInputError(
            "the capture filter is unavailable (decision_wire or the credential "
            "snapshot could not be read); refusing to write an unproven lifecycle ledger"
        )
    return decision_lifecycle.LifecycleStore.production(
        control_root, redact=redactor
    )


def _decide_lifecycle_facts(
    store: decision_lifecycle.LifecycleStore, logical_id: str
) -> dict:
    """Existing lifecycle facts of one ``logical_id`` (never matched by key)."""
    read = decision_lifecycle.read_lifecycle(store)
    start = None
    linked: list[dict] = []
    for event in read.events:
        if event.get("logical_id") != logical_id:
            continue
        if event.get("kind") == "record-start":
            start = event
        elif event.get("kind") in ("lifecycle", "request") and isinstance(
            event.get("decision_id"), str
        ):
            linked.append(event)
    return {"start": start, "linked": linked, "stats": read.stats}


def _decide_event_id(logical_id: str, stage: str) -> str:
    """Deterministic feedback event id: a repeat is a duplicate, never a new fact."""
    digest = hashlib.sha256(f"{logical_id}|{stage}".encode("utf-8")).hexdigest()
    return f"{stage}-{digest[:32]}"


def _decide_feedback_fields(results: list) -> dict:
    """Aggregate ``LifecycleResult`` values into the feedback_status contract."""
    attempted = [result for result in results if result is not None]
    recorded = [result for result in attempted if getattr(result, "recorded", False)]
    failed = [result for result in attempted if not getattr(result, "recorded", False)]
    if not attempted:
        status = "not-recorded"
    elif failed and recorded:
        status = "partial"
    elif failed:
        status = "failed"
    else:
        status = "recorded"
    first = failed[0] if failed else None
    return {
        "feedback_status": status,
        "feedback_error_class": getattr(first, "error_class", None),
        "feedback_error_recorded": getattr(first, "error_recorded", None),
        "feedback_stages": [
            {
                "stage": getattr(result, "stage", None),
                "status": getattr(result, "status", None),
                "event_id": getattr(result, "event_id", None),
            }
            for result in attempted
        ],
    }


def _decide_replay_file_dependencies(
    control_root: pathlib.Path, decision_id: str,
) -> list[dict[str, object]] | None:
    """Read the original saved source contract, never rehydrate newer files."""
    snapshots = decision_wire.read_events(decision_wire.production_wire_sink(control_root))
    dependencies = None
    for event in snapshots.events:
        if event.get("kind") != "book-snapshot" or event.get("decision_id") != decision_id:
            continue
        captured = event.get("book")
        if not isinstance(captured, Mapping) or not isinstance(captured.get("text"), str):
            raise decision_file_evidence.FileEvidenceError("original source snapshot is not readable")
        if any(captured.get(flag) for flag in (
            "truncated", "read_capped", "text_omitted", "decode_errors", "boundary_scrubbed",
        )):
            raise decision_file_evidence.FileEvidenceError("original source snapshot is incomplete")
        text = captured["text"]
        digest = captured.get("captured_redacted_sha256")
        if isinstance(digest, str) and hashlib.sha256(text.encode("utf-8")).hexdigest() != digest:
            raise decision_file_evidence.FileEvidenceError("original source snapshot digest does not match")
        try:
            document = json.loads(text)
        except (ValueError, RecursionError):
            raise decision_file_evidence.FileEvidenceError("original source snapshot is not valid JSON") from None
        if not isinstance(document, Mapping) or document.get("decision_id") != decision_id:
            raise decision_file_evidence.FileEvidenceError("original source snapshot identity does not match")
        parsed = decision_file_evidence.parse_file_evidence(document)
        if parsed is None:
            state = document.get("state")
            if isinstance(state, Mapping) and state.get("evidence_sources"):
                raise decision_file_evidence.FileEvidenceError("original source dependencies are missing")
            continue
        if dependencies is not None and dependencies != parsed:
            raise decision_file_evidence.FileEvidenceError("original source snapshots disagree")
        dependencies = parsed
    return dependencies


def _decide_replayed_payload(
    dp: str, logical_id: str, linked: list, *, mode: str | None = None,
    control_root: pathlib.Path | None = None,
    material: Mapping | None = None,
    preparation: Mapping | None = None,
    source_references: Mapping | None = None,
    evidence_refs: list[dict] | None = None,
    replay_block: dict | None = None,
) -> dict:
    """The honest response for an already-started logical id (no model call)."""
    last = next((event for event in reversed(linked) if event.get("kind") == "request"), linked[-1] if linked else {})
    choice = last.get("choice")
    basis_id = last.get("basis_id")
    answers = None
    if linked and isinstance(choice, str) and choice:
        try:
            question_id = str(decision_points.get_decision_point(dp).questions[0]["id"])
        except (decision.DecisionInputError, IndexError, KeyError):
            question_id = None
        if question_id is not None:
            answers = {
                question_id: {"value": choice, "type": "choice", "choice": choice, "confidence": None},
                "basis_id": {"value": basis_id, "type": "choice", "choice": basis_id, "confidence": None},
            }
    result = {
        "available": bool(linked),
        "transport": "none",
        "model": None,
        "confidence_source": decision.CONFIDENCE_SOURCE_UNKNOWN,
        "attempts": 0,
        "latency_ms": 0,
        "answers": answers,
        "reason": None if linked else "duplicate-logical-id",
        "decision_id": last.get("decision_id") if linked else None,
        "mode": mode if linked else None,
        "acted": False,
        "escalated_reason": None if linked else "duplicate-logical-id",
        "state_digest": None,
        "logical_id": logical_id,
        "dp": dp,
        "replayed": True,
        "record_start": "duplicate",
        "choice": last.get("choice"),
        "basis_id": basis_id,
        "basis_text": last.get("basis_text"),
        "finding_ids": last.get("finding_ids"),
        "remaining_ids": last.get("remaining_ids"),
        "basis_source": last.get("basis_source"),
        "business_decisions": int(last.get("business_decisions") or 0),
    }
    result.update(_decide_feedback_fields([]))
    if not linked and replay_block is not None:
        result.update({
            "reason": replay_block["reason"],
            "escalated_reason": replay_block["escalated_reason"],
            "detail": replay_block.get("detail"),
            "original_blocked_event_id": replay_block["event_id"],
        })
        if "input_diagnostics" in replay_block:
            result["input_diagnostics"] = replay_block["input_diagnostics"]
        if dp == "dp-QG" and "ballot_notice" in replay_block:
            result["ballot_notice"] = replay_block["ballot_notice"]
    if linked and control_root is not None and isinstance(last.get("decision_id"), str):
        try:
            source_required = bool(evidence_refs) if evidence_refs is not None else bool(
                decision_points.decision_material_sources._references(material, source_references, preparation)
            )
            dependencies = _decide_replay_file_dependencies(control_root, last["decision_id"])
            if source_required and not dependencies:
                raise decision_file_evidence.FileEvidenceError("original source dependency snapshot is missing")
            changed = dependencies is not None and decision_file_evidence.check_file_evidence(dependencies).changed
        except (ValueError, OSError):
            dependencies = None
            changed = True
        if changed:
            result.update({
                "available": False,
                "answers": None,
                "reason": "input-incomplete",
                "escalated_reason": "stale-file-evidence",
                "choice": None,
                "basis_id": None,
                "basis_text": None,
                "basis_source": None,
                "business_decisions": 0,
                "detail": "original cited file evidence is stale or unprovable; prepare a new logical_id for a new judgment; no request sent",
                "issues": [{"field": "file_evidence", "issue": "original source snapshot no longer matches current files"}],
            })
        if dependencies is not None:
            result["file_evidence"] = dependencies
    return result


def _decide_qg_review(key_dir: pathlib.Path, key: str, preparation: object) -> tuple[frozenset[str], dict | None]:
    context = preparation.get("model_context") if isinstance(preparation, Mapping) else None
    review = context.get("review") if isinstance(context, Mapping) else None
    if not isinstance(review, Mapping) or not all(
        isinstance(item, Mapping) and item.get("status") == "met" for item in review.values()
    ):
        return frozenset(), None
    scope = frozenset(review)
    return scope, decision_signoff_result.current_scoped_qg_binding(key_dir, key, scope)


def _decide_run_prepared(
    args: argparse.Namespace,
    project_dir: pathlib.Path,
    *,
    dp: str,
    material: dict,
    preparation: dict,
    context: dict | None,
    meta: object,
    parent_ref: str | None,
    book_meta: dict | None = None,
    book_state: dict | None = None,
    book_cfg: decision.DecisionConfig | None = None,
    book_credential_snapshot: object = None,
    evidence_refs: list[dict] | None = None,
) -> int:
    """One prepared (T11/T23) request: active id -> contract -> replay -> send.

    The order is the contract: a retired/unknown id is refused before the
    lifecycle ledger, the replay lookup, the credential snapshot or a model
    call; material/preparation/context are validated next; an existing
    ``logical_id`` answers from its recorded fact without a second send; and a
    host-supplied parent reference is verified against the real ledger before it
    is written. Nothing here executes, releases or signs the decision.
    """
    as_json = bool(getattr(args, "json", False))
    logical_id = getattr(meta, "logical_id", None)
    control_root = _decide_control_root(project_dir)
    stage = "registry-check"
    cfg = book_cfg
    credential_snapshot = book_credential_snapshot
    if book_meta is not None and "evidence_refs" in book_meta:
        evidence_refs = book_meta["evidence_refs"]

    def emit(result: dict) -> None:
        if "input_diagnostics" in result:
            diagnostic = result["input_diagnostics"]
            redactor = decision.known_secret_redactor(cfg, snapshot=credential_snapshot)
            for issue in diagnostic["issues"]:
                name = issue.get("path")
                if name is not None and (not isinstance(name, str) or redactor.redact(name).text != name):
                    issue.pop("path")
            if "allowed_fields" in diagnostic:
                fields = diagnostic["allowed_fields"]
                diagnostic["allowed_fields"] = [
                    field for field in fields if isinstance(field, str) and not decision.secret_hit(field, redactor)
                ] if isinstance(fields, list) else []
        if result.get("available") is False:
            _decide_audit_block(
                control_root, stage, result, meta=meta,
                config=cfg, snapshot=credential_snapshot,
            )
        _decide_print(result, as_json)

    def refuse(reason: str, *, issues=(), detail: str = "", escalated: str | None = None) -> int:
        issues = tuple(issues)
        result = _decide_request_failure(
            dp,
            logical_id,
            reason,
            escalated_reason=escalated,
            issues=issues,
            detail=detail,
        )
        if dp == "dp-auto" and reason == "input-incomplete":
            status = decision_points.decision_model_context.auto_preparation_status(issues)
            if status is not None:
                result["preparation_status"] = status
        emit(result)
        return 2

    # 1. Active identity first. A retired id is history, never an alias.
    try:
        point = decision_points.require_active_dp(dp)
    except decision.DecisionInputError as exc:
        return refuse("entry-unavailable", detail=str(exc))
    # 2. Real process identity before authorization, contract, replay, ledger
    #    write, credential read or send. The meta declaration is only compared
    #    with this independently identified role; it is never a permission source.
    stage = "identity-check"
    verified_role, actor_reason, actor_detail = _decide_actor_binding(project_dir, meta)
    if verified_role is None:
        return refuse(
            actor_reason or "actor-unbound",
            detail=actor_detail or "the caller has no provable role for this request",
        )
    # 3. Current authorization row (read only): disabled/P0 makes no request.
    stage = "authorization"
    mode, blocked_reason, blocked_escalated = _decide_entry_mode(project_dir, point)
    if blocked_reason is not None:
        emit(
            _decide_request_failure(
                dp,
                logical_id,
                blocked_reason,
                escalated_reason=blocked_escalated,
                detail=(
                    "P0 requires a usable policy granting the decision action scope"
                    if blocked_escalated == "p0"
                    else "the current decision-point configuration disables this entry or could not be read"
                ),
            ),
        )
        return 0
    # 4. Validate the draft before the ledger. The request preparation combines
    #    candidate coverage with hydrated evidence diagnostics before transport.
    stage = "input-validation"
    try:
        issues = tuple(
            decision_points.prepared_request_issues(
                dp,
                material,
                preparation,
                actor_role=_decide_protocol_actor_role(verified_role),
            )
        )
    except decision.DecisionInputError as exc:
        return refuse("entry-unavailable", detail=str(exc))
    if context is not None:
        context_problems = tuple(decision_context.validate_context(context, dp))
        if context_problems:
            return refuse(
                "input-incomplete",
                issues=tuple(("context", problem) for problem in context_problems),
                detail="the engineered context does not satisfy the entry's slots; no request sent",
            )
    if issues and not decision_points.only_candidate_coverage_issues(issues):
        return refuse(
            "input-incomplete",
            issues=issues,
            detail=f"{len(issues)} blocking material/preparation issue(s); no request sent",
        )

    if book_meta is not None:
        cfg = book_cfg
        credential_snapshot = book_credential_snapshot
    else:
        cfg = _decide_config_snapshot(project_dir)
        credential_snapshot = decision.credential_snapshot(cfg)
    stage = "lifecycle"
    try:
        store = _decide_lifecycle_store(control_root, cfg, credential_snapshot)
        read = decision_lifecycle.read_lifecycle(store)
    except (decision_lifecycle.LifecycleInputError, OSError) as exc:
        return refuse("entry-unavailable", detail=f"lifecycle ledger is not readable: {exc}")
    events = list(read.events)
    start = next(
        (event for event in events if event.get("logical_id") == logical_id and event.get("kind") == "record-start"),
        None,
    )
    linked = [
        event
        for event in events
        if event.get("logical_id") == logical_id
        and event.get("kind") in ("lifecycle", "request")
        and isinstance(event.get("decision_id"), str)
    ]
    # 5. The parent reference is a host claim, never stdin authority.
    stage = "parent-reference"
    parent_issue = _decide_parent_ref_issue(events, meta, parent_ref)
    if parent_issue is not None:
        return refuse("input-incomplete", issues=(("parent_decision_ref", parent_issue),), detail=parent_issue)

    if start is not None:
        # Same logical id: answer from the recorded fact, never a new send.
        stage = "replay"
        if not decision_points.decision_material_sources.evidence_binding(
            control_root, dp, str(logical_id), evidence_refs,
        ):
            return refuse("input-incomplete", issues=(("evidence_refs", "original selectors differ or cannot be verified"),))
        emit(
            _decide_replayed_payload(
                dp, str(logical_id), linked, mode=mode, control_root=control_root,
                material=material, preparation=preparation,
                source_references=book_meta.get("evidence") if isinstance(book_meta, Mapping) else None,
                evidence_refs=evidence_refs,
                replay_block=decision_blocked.recall_prepared_block(
                    control_root, str(logical_id), dp, meta.key, meta.task_key,
                ),
            ),
        )
        return 0

    stage = "record-start"
    decision_id = f"{point.id}:{logical_id}"
    try:
        start_result = decision_lifecycle.record_start(store, meta, decision_id=decision_id)
    except decision_lifecycle.LifecycleInputError as exc:
        return refuse("record-start-failed", detail=f"the creation fact was refused: {exc}")
    if start_result.duplicate:
        try:
            linked = _decide_lifecycle_facts(store, str(logical_id))["linked"]
        except OSError:
            linked = []
        stage = "replay"
        if not decision_points.decision_material_sources.evidence_binding(
            control_root, dp, str(logical_id), evidence_refs,
        ):
            return refuse("input-incomplete", issues=(("evidence_refs", "original selectors differ or cannot be verified"),))
        emit(
            _decide_replayed_payload(
                dp, str(logical_id), linked, mode=mode, control_root=control_root,
                material=material, preparation=preparation,
                source_references=book_meta.get("evidence") if isinstance(book_meta, Mapping) else None,
                evidence_refs=evidence_refs,
                replay_block=decision_blocked.recall_prepared_block(
                    control_root, str(logical_id), dp, meta.key, meta.task_key,
                ),
            ),
        )
        return 0
    if not start_result.recorded:
        result = _decide_request_failure(
            dp,
            str(logical_id),
            "record-start-failed",
            escalated_reason="record-start-failed",
            detail="the creation fact could not be recorded; no request sent",
            record_start=start_result.status,
        )
        result.update(
            {
                "recorded": False,
                "error_class": start_result.error_class,
                "error_recorded": start_result.error_recorded,
            }
        )
        emit(result)
        return 2
    if evidence_refs is not None and not decision_points.decision_material_sources.evidence_binding(
        control_root, dp, str(logical_id), evidence_refs, record=True,
    ):
        return refuse("record-start-failed", detail="could not record file evidence selectors; no request sent")

    trigger = decision_points.Trigger.from_mapping(
        material, trigger_id=str(logical_id), key=meta.key, task_key=meta.task_key
    )
    capture = decision_points._DecisionCapture(observation=None, intent="answer")
    scope, _channel = decision_points._capture_scope(
        capture, project=project_dir, cfg=cfg, client=None,
        dp_point=point, decision_id=decision_id, trigger=trigger,
        snapshot=credential_snapshot,
    )
    capture.attach(
        scope, _channel, dp_id=point.id, decision_id=decision_id,
        questions_version=point.questions_version,
    )
    client = decision.DecisionClient(
        cfg, project_root=project_dir, credential_snapshot=credential_snapshot,
        wire_scope=scope,
    )
    key_dir = control_root / ".agenticdoc" / meta.key
    qg_binding = _decide_qg_review(key_dir, meta.key, preparation) if dp == "dp-QG" else None
    stage = "request"
    try:
        request_result = client.request_prepared(
            dp,
            material,
            preparation,
            actor_role=_decide_protocol_actor_role(verified_role),
            logical_id=str(logical_id),
            **({"contract_root": control_root} if project_dir != control_root else {}),
            **({"source_references": book_meta.get("evidence")} if book_meta is not None else {}),
            **({"evidence_refs": evidence_refs} if evidence_refs is not None else {}),
            **({"qg_review": qg_binding} if qg_binding is not None else {}),
            **({"expected_snapshot": args.prepared_snapshot} if getattr(args, "prepared_snapshot", None) else {}),
        )
    except decision.DecisionInputError as exc:
        return refuse(
            "entry-unavailable",
            detail=str(exc),
            escalated="entry-unavailable",
        )
    except Exception as exc:  # noqa: BLE001 - the CLI boundary reports, never tracebacks
        return refuse(
            "upstream-error",
            detail=f"prepared request failed ({type(exc).__name__}); no decision result",
            escalated="upstream-error",
        )
    if not isinstance(request_result, dict):
        return refuse("bad-response", detail="the transport returned no prepared result")

    if qg_binding is not None and request_result.get("choice") == "pass":
        qg_scope, qg_review = qg_binding
        referenced_criteria = decision_points.decision_model_context.reviewed_criterion_ids(client.last_prepared_state or {})
        if qg_review is None or referenced_criteria != qg_scope or (
            decision_signoff_result.current_scoped_qg_binding(key_dir, meta.key, qg_scope) != qg_review
        ):
            request_result = {
                **request_result, "available": False, "answers": None, "choice": None,
                "basis_id": None, "basis_text": None, "finding_ids": [], "remaining_ids": [],
                "business_decisions": 0, "reason": "input-incomplete", "preparation_status": "needs-review",
                "issues": [{"field": "review_evidence", "issue": "pass requires current independently verified AC/VC evidence"}],
                "detail": "the model returned pass without a current independently verified review bound to the same key",
            }
    capture_fields = decision_points.capture_prepared_result(
        capture, client, point, trigger, request_result, mode
    )

    feedback: list = []
    if request_result.get("business_decisions") == 1 and request_result.get("prepared_at"):
        try:
            feedback.append(
                decision_lifecycle.record_request(
                    store,
                    meta,
                    decision_id=decision_id,
                    result=request_result,
                    material=material,
                    preparation=preparation,
                    parent_ref=parent_ref,
                    task_before=getattr(meta, "task_before", None),
                )
            )
        except decision_lifecycle.LifecycleInputError as exc:
            # The request really happened; the fact could not be stored. Report
            # the failure instead of pretending the request row exists.
            feedback_error = {
                "feedback_status": "failed",
                "feedback_error_class": "input",
                "feedback_error_recorded": None,
                "feedback_stages": [],
                "feedback_error": str(exc),
            }
        else:
            feedback_error = None
    else:
        feedback_error = None

    available = bool(request_result.get("available"))
    result = {
        "available": available,
        "transport": request_result.get("transport") or "none",
        "model": request_result.get("model"),
        "confidence_source": request_result.get("confidence_source")
        or decision.CONFIDENCE_SOURCE_UNKNOWN,
        "attempts": int(request_result.get("attempts") or 0),
        "latency_ms": int(request_result.get("latency_ms") or 0),
        "answers": dict(request_result.get("answers"))
        if available and isinstance(request_result.get("answers"), Mapping)
        else None,
        "reason": None if available else request_result.get("reason"),
        "decision_id": decision_id,
        "mode": mode,
        "acted": False,
        "escalated_reason": None if available else request_result.get("reason"),
        "state_digest": None,
        "logical_id": logical_id,
        "dp": dp,
        "replayed": False,
        "record_start": start_result.status,
        "choice": request_result.get("choice"),
        "basis_id": request_result.get("basis_id"),
        "basis_text": request_result.get("basis_text"),
        "finding_ids": request_result.get("finding_ids"),
        "remaining_ids": request_result.get("remaining_ids"),
        "desc_measurement": request_result.get("desc_measurement"),
        "basis_source": request_result.get("basis_source"),
        "business_decisions": int(request_result.get("business_decisions") or 0),
        "transport_attempts": int(request_result.get("transport_attempts") or 0),
        "issues": request_result.get("issues") or [],
        "detail": request_result.get("detail"),
        "prepared_at": request_result.get("prepared_at"),
    }
    result.update(capture_fields)
    if "preparation_status" in request_result:
        result["preparation_status"] = request_result["preparation_status"]
    if "input_diagnostics" in request_result:
        result["input_diagnostics"] = request_result["input_diagnostics"]
    if request_result.get("ballot_notice") is not None:
        # dp-QG withheld a conclusion; report the concrete reason with the
        # answer instead of silently sending a one-option ballot.
        result["ballot_notice"] = request_result["ballot_notice"]
    file_evidence = getattr(client, "last_file_evidence", None)
    result["file_evidence"] = [dict(dependency) for dependency in (file_evidence or [])]
    if book_meta is not None:
        result["book"] = {
            "path": book_meta.get("path"),
            "file_sha256": book_meta.get("file_sha256"),
            "evidence": dict(book_meta.get("evidence") or {}),
        }
    if feedback_error is not None:
        result.update(feedback_error)
    else:
        result.update(_decide_feedback_fields(feedback))
    emit(result)
    if book_meta is not None and book_state is not None:
        _book_receipt(
            project_dir,
            book_meta,
            book_state,
            preparation=preparation,
            redactor=_book_secret_redactor(cfg, credential_snapshot),
            available=available,
            reason=None if available else request_result.get("reason"),
            decision_id=decision_id,
            transport=result["transport"],
        )
    return 0


def _decide_audit_block(
    project: pathlib.Path, stage: str, result: dict, *, meta: object = None,
    config: object = None, snapshot: decision.CredentialSnapshot | None = None,
) -> None:
    event_id = decision_blocked.record(
        project, source="mw-decide-run", stage=stage, result=result,
        key=getattr(meta, "key", None), task_key=getattr(meta, "task_key", None),
        config=config, snapshot=snapshot,
    )
    if event_id is not None:
        result["blocked_event_id"] = event_id


def _decide_print_refusal(
    project: pathlib.Path, result: dict, as_json: bool, *, stage: str = "input-validation",
) -> None:
    _decide_audit_block(_decide_control_root(project), stage, result)
    _decide_print(result, as_json)


def _decide_run_versioned(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw decide run <dp> --stdin`: one exact prepared (T11/T23) decision.

    The envelope is the production one: ``{material, preparation, meta,
    context?, parent_decision_ref?}``. The active id and the complete contract
    are checked before the replay lookup and before any send.
    """
    as_json = bool(getattr(args, "json", False))
    positional = getattr(args, "dp_id", None)
    labelled = getattr(args, "dp", None)
    if positional and labelled and positional != labelled:
        print(
            "[mw decide run] positional dp disagrees with --dp; refusing the ambiguity",
            file=sys.stderr,
        )
        return 2
    dp = positional or labelled
    if not dp:
        print("[mw decide run] --stdin requires a decision point id", file=sys.stderr)
        return 2
    if getattr(args, "request_file", None):
        print(
            "[mw decide run] --stdin and --request-file are mutually exclusive",
            file=sys.stderr,
        )
        return 2
    # Active identity before the envelope shape: an old id must be refused as
    # retired even when the caller sends the pre-consolidation {material, meta}
    # envelope (otherwise a shape error would hide the real refusal).
    try:
        decision_points.require_active_dp(dp)
    except decision.DecisionInputError as exc:
        _decide_print_refusal(
            project_dir,
            _decide_request_failure(dp, None, "entry-unavailable", detail=str(exc)),
            as_json,
            stage="registry-check",
        )
        return 2
    payload, err = _decide_read_envelope_json(args)
    if err:
        _decide_audit_block(
            _decide_control_root(project_dir), "input-validation",
            _decide_request_failure(dp, None, "input-incomplete", detail=err),
        )
        print(f"[mw decide run] {err}", file=sys.stderr)
        return 2
    assert payload is not None
    material, preparation, meta, context, parent_ref, err = _decide_prepared_envelope(payload)
    if err:
        _decide_print_refusal(
            project_dir,
            _decide_request_failure(dp, None, "input-incomplete", detail=err), as_json
        )
        return 2
    assert material is not None and preparation is not None and meta is not None
    evidence_refs = payload.get("evidence_refs")
    if "evidence_refs" in payload and not isinstance(evidence_refs, list):
        failure = _decide_request_failure(dp, getattr(meta, "logical_id", None), "input-incomplete",
                                         detail="evidence_refs must be an array")
        failure["input_diagnostics"] = {
            "stage": "evidence-preparation", "transport": "not-sent",
            "issues": [{"field": "evidence_refs", "code": "invalid-evidence-reference"}],
            "truncated": False,
        }
        _decide_print_refusal(project_dir, failure, as_json)
        return 2
    return _decide_run_prepared(
        args,
        project_dir,
        dp=dp,
        material=material,
        preparation=preparation,
        context=context,
        meta=meta,
        parent_ref=parent_ref,
        evidence_refs=evidence_refs,
    )


def _decide_print(payload: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))


def _decide_run(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw decide run`: one decision through the single authority.

    Active entries require the prepared stdin envelope or a decision book.
    Authorization, paired choices, file evidence and lifecycle association use
    the same prepared request path; an old structured state cannot bypass it.

    A legacy request carrying its own `questions` is a human-only isolated
    query, not a pre-T-02b direct send: it names no registry dp (the default
    label is `dp1`, which is not a registered id), so it freezes the exact
    questions/state and submits them to the registered operator host. Only that
    host, after human confirmation, reaches the original backend; the ordinary
    run process never builds a backend for this branch.
    """
    payload: dict | None = None
    err: str | None = None
    if getattr(args, "stdin", False):
        return _decide_run_versioned(args, project_dir)
    # T05g: one config snapshot for the whole command. The book gate's
    # known-secret set and the client that resolves and sends the Authorization
    # value must come from this same read (T05e review N2); a new command reads
    # again, so a rotation is never half-applied inside one decision.
    cfg = _decide_config_snapshot(project_dir)
    # T05j: one credential snapshot for this command, taken *before* the book
    # gate. The gate's known set, the capture redactor of the decision and the
    # client that sends the Authorization value are all built from this object,
    # so a rotation cannot produce gate=A / capture=A / Authorization=B inside
    # one command. The next command resolves a fresh one (T05i granularity).
    credential_snapshot = decision.credential_snapshot(cfg)
    book_source = getattr(args, "book", None)
    book_meta = None
    book_state_obj: dict | None = None
    book_local_meta: dict | None = None
    book_preparation: dict | None = None
    if book_source:
        if getattr(args, "request_file", None):
            print(
                "[mw decide run] --book is mutually exclusive with --request-file",
                file=sys.stderr,
            )
            return 2
        (
            book_state_obj,
            book_meta,
            book_preparation,
            book_local_meta,
            err,
        ) = _book_gate(
            book_source,
            project_dir,
            flag="mw decide run",
            cfg=cfg,
            credential_snapshot=credential_snapshot,
        )
        if err:
            _decide_audit_block(
                _decide_control_root(project_dir), "book-validation",
                _decide_request_failure(
                    getattr(args, "dp", None), None, "input-incomplete",
                    detail=err,
                ),
                config=cfg, snapshot=credential_snapshot,
            )
            return 2
        assert book_meta is not None and book_state_obj is not None
        assert book_preparation is not None
        book_dp = str(book_meta.get("decision_point") or "")
        labelled = getattr(args, "dp", None)
        if labelled and labelled != book_dp:
            print(
                f"[mw decide run] --dp {labelled!r} disagrees with the book "
                f"decision_point {book_dp!r}; refusing the ambiguity",
                file=sys.stderr,
            )
            return 2
        meta, meta_err = _decide_meta_from_book_local(book_local_meta)
        if meta_err:
            _decide_audit_block(
                _decide_control_root(project_dir), "book-validation",
                _decide_request_failure(book_dp, None, "input-incomplete", detail=meta_err),
                config=cfg, snapshot=credential_snapshot,
            )
            print(f"[mw decide run] {meta_err}", file=sys.stderr)
            return 2
        assert meta is not None
        context = book_state_obj.get(decision_context.CONTEXT_KEY)
        material = {
            key: value
            for key, value in book_state_obj.items()
            if key != decision_context.CONTEXT_KEY
        }
        return _decide_run_prepared(
            args,
            project_dir,
            dp=book_dp,
            material=material,
            preparation=book_preparation,
            context=context if isinstance(context, dict) else None,
            meta=meta,
            parent_ref=None,
            book_meta=book_meta,
            book_state=book_state_obj,
            book_cfg=cfg,
            book_credential_snapshot=credential_snapshot,
        )
    payload, err = _decide_read_request(args)
    if err:
        print(f"[mw decide run] {err}", file=sys.stderr)
        return 2
    assert payload is not None
    questions, dp, err = _decide_resolve_dp_questions(args, payload)
    if err:
        print(f"[mw decide run] {err}", file=sys.stderr)
        return 2
    if payload.get("questions"):
        # Legacy free-form query face (design F-11): it is not a decision point
        # submission. It may not name an active entry (that would let caller
        # questions replace the registered contract) and it may not name a
        # retired id (old ids are read-only history, never an alias).
        if decision_points.is_retired_dp(dp):
            _decide_print_refusal(
                project_dir,
                _decide_request_failure(
                    dp,
                    None,
                    "entry-unavailable",
                    detail=(
                        f"retired decision point id {dp!r}: not callable; old ids "
                        "are read-only history, not aliases"
                    ),
                ),
                getattr(args, "json", False),
                stage="registry-check",
            )
            return 2
        try:
            decision_points.require_active_dp(dp)
        except decision.DecisionInputError:
            pass  # a non-DP label (the legacy default `dp1`)
        else:
            _decide_print_refusal(
                project_dir,
                _decide_request_failure(
                    dp,
                    None,
                    "input-incomplete",
                    detail=(
                        f"{dp} is an active entry: caller-supplied questions cannot "
                        "replace its registered contract; use a prepared book/stdin request"
                    ),
                ),
                getattr(args, "json", False),
            )
            return 2
        # Legacy free-form queries are human-only isolated queries too: the
        # ordinary run process never builds a backend for them. The exact same
        # frozen draft and operator host as `decide ask` is used, so an agent,
        # worker, RPC caller, arbitrary label or the old bare `dp1` cannot turn
        # caller questions into a model request. Only the returned pending id is
        # shown here; `mw decide ask --result <id>` reads the confirmed answer.
        state = payload["state"]
        if not isinstance(state, str) or not state.strip():
            print(
                "[mw decide run] legacy questions require a non-empty string state",
                file=sys.stderr,
            )
            return 2
        if cfg is None or cfg.config_error:
            print(
                "[mw decide run] the decision config is not usable for an isolated "
                "legacy query (fix .mw/decide.json); zero send",
                file=sys.stderr,
            )
            return 2
        if cfg.unconfigured or not cfg.enabled:
            print(
                "[mw decide run] the decision transport is not configured/enabled "
                "for this project; zero send",
                file=sys.stderr,
            )
            return 2
        model = str(getattr(args, "model", None) or "").strip() or cfg.model
        try:
            reply, frozen, problem = _operator_ask_submit(
                project_dir, cfg, questions, state, model
            )
        except Exception as exc:  # noqa: BLE001 - an unbound draft is refused
            print(
                f"[mw decide run] cannot freeze the legacy query: {exc}",
                file=sys.stderr,
            )
            return 2
        if problem is not None:
            print(
                "[mw decide run] the legacy query is not displayable/sendable: "
                f"{problem}",
                file=sys.stderr,
            )
            return 2
        assert reply is not None
        if not reply.get("ok"):
            reason = str(reply.get("reason") or "host-unavailable")
            print(
                "[mw decide run] the registered operator host is not available "
                f"({reason}); nothing was sent and no direct fallback is used",
                file=sys.stderr,
            )
            return 2
        pending_id = reply.get("id")
        if (
            not isinstance(pending_id, str)
            or _OPERATOR_ASK_RESULT_ID_RE.fullmatch(pending_id) is None
        ):
            print(
                "[mw decide run] the host returned an invalid pending id; "
                "refusing to report a submission",
                file=sys.stderr,
            )
            return 2
        payload = {
            "ok": True,
            "purpose": "ask",
            "state": "pending",
            "id": pending_id,
            "sha256": reply.get("sha256"),
            "project_id": _operator_ask_project_id(project_dir),
            "frozen_bytes": len(frozen),
            "next": f"mw decide ask --project <dir> --result {pending_id}",
        }
        _decide_print(payload, getattr(args, "json", False))
        return 0
    # Active entries require the prepared envelope. A legacy structured state
    # has no timestamped basis or verified local metadata, so it must not bypass
    # the paired question, source-content preparation or actor binding.
    try:
        decision_points.require_active_dp(dp)
    except decision.DecisionInputError as exc:
        _decide_print_refusal(
            project_dir,
            _decide_request_failure(dp, None, "entry-unavailable", detail=str(exc)),
            getattr(args, "json", False),
            stage="registry-check",
        )
        return 2
    _decide_print_refusal(
        project_dir,
        _decide_request_failure(
            dp, None, "input-incomplete",
            issues=(("preparation", "active decision points require a prepared material/preparation/meta envelope"),),
            detail="submit the prepared envelope or a decision book; no request sent",
        ),
        getattr(args, "json", False),
    )
    return 2


def _decide_probe(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    cfg, cfg_err = decision.DecisionConfig.from_project(project_dir)
    rows = decision_backends.probe_matrix(cfg)
    if getattr(args, "json", False):
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    if cfg_err:
        print(f"probe: WARN — {cfg_err} (using defaults)")
    print(f"probe: {len(rows)} target(s)")
    for row in rows:
        status = row.get("status")
        print(
            f"  {row.get('method')} {row.get('path')} {row.get('target')} -> "
            f"{status if status is not None else 'n/a'} {row.get('verdict')}"
        )
    return 0


def _decide_redact_secrets(raw: dict) -> dict:
    """Copy of a config dict with credential values masked (design D-008).

    `set --json` echoes what it wrote; without this a plaintext `api_key` would
    land in terminal scrollback even though `show` masks it.
    """
    out = dict(raw)
    if out.get("api_key"):
        out["api_key"] = "<redacted>"
    return out


def _decide_show_payload(
    project_dir: pathlib.Path,
    cfg: object,
    cfg_err: str | None,
    last: tuple[int, dict] | None,
) -> dict:
    """Machine view for `mw decide show`; api_key is redacted (design D-008)."""
    config_path = decision.decide_config_path(project_dir)
    extras = {
        key: ("<redacted>" if key == "api_key" and value else value)
        for key, value in (getattr(cfg, "extras", None) or {}).items()
    }
    return {
        "config_path": str(config_path),
        "exists": config_path.exists(),
        "error": cfg_err,
        "enabled": bool(getattr(cfg, "enabled", False)),
        "transport": getattr(cfg, "transport", None),
        "model": getattr(cfg, "model", None),
        "timeout_s": getattr(cfg, "timeout_s", None),
        "max_retries": getattr(cfg, "max_retries", None),
        "max_questions": getattr(cfg, "max_questions", None),
        "max_state_bytes": getattr(cfg, "max_state_bytes", None),
        "max_total_tokens": getattr(cfg, "max_total_tokens", None),
        "max_state_plus_question_tokens": getattr(cfg, "max_state_plus_question_tokens", None),
        "max_tokens": getattr(cfg, "max_tokens", None),
        "points": getattr(cfg, "points", None) or {},
        # AC-016: the effective per-dp policy next to the raw config, so
        # `decide show --json` can answer "which value did the decision use?".
        "policy": _dp_policy_view(project_dir, decision_points.load_points_config(project_dir)),
        "triage_notify_on_unavailable": bool(
            getattr(cfg, "triage_notify_on_unavailable", False)
        ),
        # Spec §15 AC-023: the sign-off mode rides the config view so a reader
        # can see who signs this project (`signoff_error` explains a typo).
        "signoff": getattr(cfg, "signoff", decision.SIGNOFF_AUTO),
        "signoff_error": getattr(cfg, "signoff_error", None),
        "extras": extras,
        "evidence_path": str(mw_common.decide_evidence_path(project_dir, cfg)),
        "last_seq": last[0] if last else None,
        "last": last[1] if last else None,
    }


def _decide_show(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    cfg, cfg_err = decision.DecisionConfig.from_project(project_dir)
    config_path = decision.decide_config_path(project_dir)
    last = mw_common.decide_last_evidence(mw_common.decide_evidence_path(project_dir, cfg))
    if getattr(args, "json", False):
        print(json.dumps(_decide_show_payload(project_dir, cfg, cfg_err, last), ensure_ascii=False, indent=2))
        return 0
    if cfg_err:
        print(f"decide: ERROR — {cfg_err}")
    elif not config_path.exists():
        print("decide: disabled (.mw/decide.json not present)")
    else:
        print(f"decide: {'enabled' if cfg.enabled else 'disabled'}")
    print(f"config: {config_path}")
    print(f"transport: {cfg.transport}")
    print(f"model: {cfg.model}")
    print(
        f"timeout_s: {cfg.timeout_s:g} max_retries: {cfg.max_retries} "
        f"max_questions: {cfg.max_questions} max_state_bytes: {cfg.max_state_bytes} "
        f"max_tokens: {cfg.max_tokens}"
    )
    print(
        f"max_total_tokens: {cfg.max_total_tokens} "
        f"max_state_plus_question_tokens: {cfg.max_state_plus_question_tokens}"
    )
    print(f"triage_notify_on_unavailable: {cfg.triage_notify_on_unavailable}")
    print(f"signoff: {cfg.signoff}" + (f" (invalid: {cfg.signoff_error})" if cfg.signoff_error else ""))
    point_pairs: list[str] = []
    for point, fields in sorted((cfg.points or {}).items()):
        if isinstance(fields, dict):
            point_pairs.extend(f"{point}.{name}={fields[name]}" for name in sorted(fields))
    print("points: " + ("; ".join(point_pairs) if point_pairs else "none"))
    if last is None:
        print("last: none")
    else:
        print(f"last: seq={last[0]} {json.dumps(last[1], ensure_ascii=False)}")
    return 0


def _decide_set(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    pairs = list(getattr(args, "pairs", None) or [])
    if not pairs:
        print("[mw decide set] no KEY=VALUE pairs given", file=sys.stderr)
        return 2
    updates, err = _decide_pairs_to_updates(pairs)
    if err:
        print(f"[mw decide set] {err}", file=sys.stderr)
        return 2
    config_path = decision.decide_config_path(project_dir)
    raw: dict = {}
    if config_path.exists():
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"[mw decide set] existing {config_path} is not usable: {exc}", file=sys.stderr)
            return 2
        if not isinstance(loaded, dict):
            print(f"[mw decide set] existing {config_path} is not a JSON object", file=sys.stderr)
            return 2
        raw = loaded
    for key, value in updates.items():
        if key != "points":
            raw[key] = value
            continue
        existing_points = raw.get("points") if isinstance(raw.get("points"), dict) else {}
        merged = {point: dict(fields) if isinstance(fields, dict) else fields
                  for point, fields in existing_points.items()}
        for point, fields in value.items():
            base = merged.get(point) if isinstance(merged.get(point), dict) else {}
            base.update(fields)
            merged[point] = base
        raw["points"] = merged
    # Validate through the same parser the client uses: a bad value must be
    # refused *before* the file is touched (fail-soft reads, strict writes).
    _cfg, validation_error = decision.DecisionConfig.from_dict(raw, project_root=project_dir)
    if validation_error:
        print(f"[mw decide set] {validation_error}", file=sys.stderr)
        return 2
    try:
        _decide_write_config(config_path, raw)
    except (OSError, RuntimeError) as exc:
        print(f"[mw decide set] cannot write {config_path}: {exc}", file=sys.stderr)
        return 2
    if getattr(args, "json", False):
        print(json.dumps(
            {"path": str(config_path), "config": _decide_redact_secrets(raw)},
            ensure_ascii=False,
            indent=2,
        ))
    else:
        print(f"wrote {config_path}")
    return 0


# ── Subcommand: decide ask (FIX-M: the human face of timi/jev-latest)
#
# `decide ask` is the opposite of `decide run`: a human types the state and the
# questions on the command line, so there is no dp id, no registry lookup and no
# authorization verdict -- the human *is* the authority. Like the `decide run`
# legacy free-form query, it never sends from the ordinary CLI process: the
# complete draft is frozen and submitted to the registered operator host, and
# only a confirmed host callback reaches `DecisionClient.decide(state,
# questions)` (the dp label there is `dp-human-ask`).

_ASK_QID_RE = re.compile(r"[A-Za-z0-9_.-]+")
_ASK_CHOICE_KEY_RE = re.compile(r"[A-Za-z0-9_-]+")
_ASK_SCORE_MIN_LEVELS = 2
_ASK_SCORE_MAX_LEVELS = 10
_ASK_DP = "dp-human-ask"
#: Column widths of the human table: `[choice]` is the widest type tag.
_ASK_TYPE_WIDTH = 9
_ASK_VALUE_WIDTH = 13
_ASK_USAGE = (
    "usage: mw decide ask (--state <text|@path> | --state-file <path>) "
    "[--noul QID=TEXT ...] [--choice QID=KEY[:TEXT][,KEY[:TEXT]...] ...] "
    "[--score QID=LOW,MID,HIGH ...] [--noul-criteria QID=true:TEXT;false:TEXT ...] "
    "[--model MODEL] [--json] [--project DIR]\n"
    "   or: mw decide ask --result <pending-id> [--json] [--project DIR]\n"
    "at least one --noul/--choice/--score is required to submit a draft"
)


def _ask_split(raw: str, flag: str) -> tuple[str | None, str | None, str | None]:
    """Split one ``QID=REST`` argv value (exit-2 message instead of guessing)."""
    qid, sep, rest = raw.partition("=")
    qid = qid.strip()
    if not sep or not _ASK_QID_RE.fullmatch(qid):
        return None, None, (
            f"{flag} expects QID=... with QID matching [A-Za-z0-9_.-]+, got {raw!r}"
        )
    return qid, rest, None


def _ask_noul_question(rest: str) -> tuple[dict | None, str | None]:
    instructions = rest.strip()
    if not instructions:
        return None, "--noul requires question text (QID=TEXT)"
    # `criteria` stays absent unless --noul-criteria supplies it: the documented
    # optional field must not be sent empty (jev接入.md: noul criteria is optional).
    return {"type": "noul", "instructions": instructions}, None


def _ask_choice_question(rest: str) -> tuple[dict | None, str | None]:
    criteria: dict[str, str | None] = {}
    for token in rest.split(","):
        token = token.strip()
        if not token:
            return None, "--choice has an empty entry (QID=KEY[:TEXT][,KEY[:TEXT]...])"
        key, sep, label = token.partition(":")
        key = key.strip()
        if not _ASK_CHOICE_KEY_RE.fullmatch(key):
            return None, f"--choice key {key!r} must match [A-Za-z0-9_-]+ and precede ':'"
        if key in criteria:
            return None, f"--choice has duplicate key {key!r}"
        criteria[key] = (label.strip() or None) if sep else None
    # `criteria` is the documented wire field; `choices`/`labels` are how the
    # client declares the same vocabulary (it validates `choices`, the backend
    # renders `criteria` from them).
    return {
        "type": "choice",
        "criteria": criteria,
        "choices": list(criteria),
        "labels": dict(criteria),
    }, None


def _ask_score_question(rest: str) -> tuple[dict | None, str | None]:
    levels = [level.strip() for level in rest.split(",")]
    if any(not level for level in levels):
        return None, "--score levels must be non-empty (QID=LOW,MID,HIGH)"
    if not _ASK_SCORE_MIN_LEVELS <= len(levels) <= _ASK_SCORE_MAX_LEVELS:
        return None, (
            f"--score needs {_ASK_SCORE_MIN_LEVELS}..{_ASK_SCORE_MAX_LEVELS} levels "
            f"(low -> high), got {len(levels)}"
        )
    return {"type": "score", "criteria": levels, "min": 0, "max": len(levels) - 1}, None


def _ask_noul_criteria(rest: str) -> tuple[dict | None, str | None]:
    criteria: dict[str, str] = {}
    for token in rest.split(";"):
        token = token.strip()
        if not token:
            continue
        key, sep, text = token.partition(":")
        key = key.strip()
        text = text.strip()
        if not sep or key not in ("true", "false") or not text:
            return None, "--noul-criteria expects true:TEXT;false:TEXT"
        if key in criteria:
            return None, f"--noul-criteria has duplicate key {key!r}"
        criteria[key] = text
    if not criteria:
        return None, "--noul-criteria expects true:TEXT;false:TEXT"
    return criteria, None


def _ask_questions(args: argparse.Namespace) -> tuple[dict | None, str | None]:
    """Assemble ``{qid: {type, instructions, criteria?}}`` from the argv flags."""
    questions: dict[str, dict] = {}
    criteria_by_qid: dict[str, dict] = {}
    for raw in getattr(args, "noul_criteria", None) or []:
        qid, rest, err = _ask_split(raw, "--noul-criteria")
        if err:
            return None, err
        criteria, err = _ask_noul_criteria(rest)
        if err:
            return None, err
        if qid in criteria_by_qid:
            return None, f"--noul-criteria repeats question {qid!r}"
        criteria_by_qid[qid] = criteria
    for attr, flag, builder in (
        ("noul", "--noul", _ask_noul_question),
        ("choice", "--choice", _ask_choice_question),
        ("score", "--score", _ask_score_question),
    ):
        for raw in getattr(args, attr, None) or []:
            qid, rest, err = _ask_split(raw, flag)
            if err:
                return None, err
            if qid in questions:
                return None, f"question {qid!r} is declared more than once"
            question, err = builder(rest)
            if err:
                return None, err
            questions[qid] = question
    for qid, criteria in criteria_by_qid.items():
        question = questions.get(qid)
        if question is None or question.get("type") != "noul":
            return None, f"--noul-criteria {qid!r} needs a matching --noul {qid}=TEXT"
        question["criteria"] = criteria
    if not questions:
        return None, _ASK_USAGE
    return questions, None


def _ask_state(args: argparse.Namespace) -> tuple[str | None, str | None]:
    """Resolve ``--state <text|@path>`` / ``--state-file <path>`` (UTF-8)."""
    state_arg = getattr(args, "state", None)
    state_file = getattr(args, "state_file", None)
    if state_arg is not None and state_file is not None:
        return None, "--state and --state-file are mutually exclusive"
    if state_file is not None:
        source = pathlib.Path(state_file)
    elif state_arg is not None:
        if not state_arg.startswith("@"):
            if not state_arg.strip():
                return None, "--state must not be empty"
            return state_arg, None
        source = pathlib.Path(state_arg[1:])
    else:
        return None, "one of --state or --state-file is required"
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        return None, f"cannot read state file {source}: {exc}"
    if not text.strip():
        return None, f"state file {source} is empty"
    return text, None


class _AskDecisionClient(decision.DecisionClient):
    """Human face of the client: wider answers plus the failure detail.

    The machine face narrows every answer to ``{value, confidence}`` and drops
    the backend's ``detail`` on an ``available=false`` response. A human reading
    `mw decide ask` needs both: `probabilities`/`legend` to read a choice/score
    answer, and the reason text to act on a failure. Only those two accessors
    are widened -- validation, retries, reason normalisation and the evidence
    row stay exactly the client's.
    """

    ask_detail: str = ""

    def _normalize_answers(self, answers: object, questions: Mapping) -> dict | None:
        normalized = super()._normalize_answers(answers, questions)
        if not isinstance(normalized, dict) or not isinstance(answers, Mapping):
            return normalized
        for qid, answer in normalized.items():
            raw = answers.get(qid)
            if not isinstance(raw, Mapping):
                continue
            for key in ("probabilities", "legend"):
                extra = raw.get(key)
                if isinstance(extra, Mapping):
                    answer[key] = dict(extra)
        return normalized

    def _emit(
        self,
        dp: str,
        start: float,
        available: bool,
        reason: str | None,
        attempts: int,
        answers: dict | None,
        detail: object,
        transport: str,
        confidence_source: str,
        backend: decision.DecisionBackend | None = None,
    ) -> dict:
        self.ask_detail = "" if available else str(detail or "")
        return super()._emit(
            dp, start, available, reason, attempts, answers, detail, transport, confidence_source, backend
        )


def _ask_number(value: object) -> str:
    """Two decimals for the numbers the endpoint documents as floats."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "n/a" if value is None else str(value)
    return f"{float(value):.2f}"


def _ask_index(raw: object) -> int:
    try:
        return int(str(raw))
    except ValueError:
        return 0


def _ask_legend(answer: Mapping, spec: Mapping | None) -> str:
    """``0=平静, 1=不满`` -- the server legend, else the requested levels."""
    legend = answer.get("legend")
    if isinstance(legend, Mapping) and legend:
        items = sorted(legend.items(), key=lambda item: _ask_index(item[0]))
        return ", ".join(f"{level}={label}" for level, label in items)
    criteria = (spec or {}).get("criteria")
    if isinstance(criteria, list) and criteria:
        return ", ".join(f"{index}={label}" for index, label in enumerate(criteria))
    return "n/a"


def _ask_probabilities(probabilities: object) -> str:
    if not isinstance(probabilities, Mapping) or not probabilities:
        return "n/a"

    def _weight(item: tuple[object, object]) -> tuple[float, str]:
        value = item[1]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return (0.0, str(item[0]))
        return (-float(value), str(item[0]))

    items = sorted(probabilities.items(), key=_weight)
    return ", ".join(f"{key} {_ask_number(value)}" for key, value in items)


def _ask_rows(answers: Mapping, questions: Mapping) -> list[str]:
    """Human table: key column, fixed-width type column, value, details."""
    key_width = max((len(str(qid)) for qid in answers), default=0)
    rows: list[str] = []
    for qid, answer in answers.items():
        spec = questions.get(qid) if isinstance(questions.get(qid), Mapping) else {}
        qtype = str(spec.get("type") or "")
        answer = answer if isinstance(answer, Mapping) else {}
        if qtype == "choice":
            value = str(answer.get("value"))
            details = [
                f"confidence {_ask_number(answer.get('confidence'))}",
                f"probs: {_ask_probabilities(answer.get('probabilities'))}",
            ]
        elif qtype == "noul":
            value = _ask_number(answer.get("value"))
            details = ['(probability of "yes")']
        else:  # score
            value = _ask_number(answer.get("value"))
            details = [
                f"confidence {_ask_number(answer.get('confidence'))}",
                f"legend: {_ask_legend(answer, spec)}",
            ]
        head = (
            f"{str(qid).ljust(key_width)} "
            f"{('[' + qtype + ']').ljust(_ASK_TYPE_WIDTH)} "
            f"{value.ljust(_ASK_VALUE_WIDTH)}"
        )
        rows.append(f"{head} {'   '.join(details)}")
    return rows


def _ask_header(payload: Mapping) -> str:
    answers = payload.get("answers")
    count = len(answers) if isinstance(answers, Mapping) else 0
    questions = "question" if count == 1 else "questions"
    model = payload.get("model") or "unknown-model"
    # The client's frozen response carries no token usage (it is dropped with
    # the backend's raw body), so the header never invents token counts.
    return f"{model} · {count} {questions} · {int(payload.get('latency_ms') or 0)} ms"


def _ask_print(text: str) -> None:
    """Human output that survives a legacy code page (criteria can be Chinese)."""
    _rag_safe_print(text)


# ── Isolated human ask: shared frozen draft, host guard and host sender ─────
#
# `mw decide ask` no longer sends from the ordinary CLI process. It freezes the
# complete draft (schema/purpose/project/transport/model/destination/questions
# /state) to exact UTF-8 bytes and submits those bytes to the registered
# operator host. The host displays the same bytes to the operator, and only a
# confirmed WebAuthn assertion reaches `operator_ask_frozen`; the ordinary CLI
# can never derive a human from `--role`/token/TTY. `operator_ask_validate` is
# the read-only guard the host calls before display and again before send.

_OPERATOR_ASK_SCHEMA = 1
_OPERATOR_ASK_KEYS = frozenset(
    {
        "schema",
        "purpose",
        "project_id",
        "transport",
        "model",
        "destination",
        "questions",
        "state",
    }
)
_OPERATOR_ASK_RESULT_ID_RE = re.compile(r"[0-9a-f]{32}\Z")
_OPERATOR_ASK_QUESTION_TYPES = frozenset({"noul", "choice", "score"})


class _OperatorAskError(ValueError):
    """A frozen ask draft violates the shared schema (fail closed)."""


def _operator_ask_project_id(root: pathlib.Path | str) -> str:
    return decision_wire.project_id_for(pathlib.Path(root).resolve())


def _operator_ask_destination(cfg: decision.DecisionConfig) -> str:
    """The one live decisions endpoint this draft would reach."""
    extras = getattr(cfg, "extras", {}) or {}
    base = (
        (extras.get("base_url") if isinstance(extras, Mapping) else None)
        or os.environ.get("TIMI_BASE_URL")
        or decision_backends.TIMI_BASE_URL
    )
    return str(base).rstrip("/") + decision_backends.DECISIONS_PATH


def _operator_ask_config(root: pathlib.Path | str):
    """One config + credential snapshot for this ask unit (zero writes)."""
    cfg = _decide_config_snapshot(pathlib.Path(root).resolve())
    if cfg is None:
        raise _OperatorAskError("the decision config could not be read")
    if cfg.config_error:
        raise _OperatorAskError(f".mw/decide.json: {cfg.config_error}")
    if cfg.unconfigured or not cfg.enabled:
        raise _OperatorAskError(
            "the decision transport is not configured/enabled for this project"
        )
    return cfg, decision.credential_snapshot(cfg)


def _operator_ask_unique_object(raw: bytes) -> dict:
    """Parse one object, refusing duplicate keys and non-finite numbers."""
    if not isinstance(raw, (bytes, bytearray)) or not 0 < len(raw) <= operator_authority.MAX_PAYLOAD:
        raise _OperatorAskError("frozen draft has an invalid size")

    def unique(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise _OperatorAskError("frozen draft carries a duplicate key")
        return value

    try:
        text = bytes(raw).decode("utf-8", errors="strict")
        value = json.loads(
            text,
            object_pairs_hook=unique,
            parse_constant=lambda _: (_ for _ in ()).throw(
                _OperatorAskError("frozen draft carries a non-finite number")
            ),
        )
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except _OperatorAskError:
        raise
    except (ValueError, UnicodeError, RecursionError, OverflowError):
        raise _OperatorAskError("frozen draft is not valid UTF-8 JSON") from None
    if not isinstance(value, dict):
        raise _OperatorAskError("frozen draft must be a JSON object")
    return value


def _operator_ask_question_issues(qid: object, spec: object) -> list[str]:
    """The original CLI parameter constraints, re-applied to the frozen spec."""
    issues: list[str] = []
    if not isinstance(qid, str) or _ASK_QID_RE.fullmatch(qid) is None:
        return ["a question id must match [A-Za-z0-9_.-]+"]
    if not isinstance(spec, Mapping):
        return [f"question {qid} must be an object"]
    kind = spec.get("type")
    if kind not in _OPERATOR_ASK_QUESTION_TYPES:
        return [f"question {qid} has an unsupported type"]
    instructions = spec.get("instructions")
    if instructions is not None and (
        not isinstance(instructions, str) or not instructions.strip()
    ):
        issues.append(f"question {qid} instructions must be non-empty text")
    if kind == "noul":
        allowed = {"type", "instructions", "criteria"}
        criteria = spec.get("criteria")
        if criteria is not None:
            if not isinstance(criteria, Mapping) or set(criteria) != {"true", "false"}:
                issues.append(f"question {qid} noul criteria must be exactly {{true, false}}")
            else:
                for value in criteria.values():
                    if not isinstance(value, str) or not value.strip():
                        issues.append(f"question {qid} noul criteria needs text")
    elif kind == "choice":
        # Two legal shapes reach this guard: the ask CLI's criteria-first shape
        # and the pre-existing legacy free-form shape (choices/dynamic_choices).
        # The latter is preserved verbatim; the host still shows it to the human.
        allowed = {"type", "instructions", "criteria", "choices", "labels", "dynamic_choices"}
        criteria = spec.get("criteria")
        choices = spec.get("choices")
        dynamic = spec.get("dynamic_choices")
        if dynamic is not None:
            if not isinstance(dynamic, str) or not dynamic.strip():
                issues.append(f"question {qid} dynamic_choices must be a non-empty state key")
            if choices is not None or "labels" in spec:
                issues.append(
                    f"question {qid} cannot declare dynamic_choices together with choices/labels"
                )
        elif choices is not None:
            if not isinstance(choices, list) or not choices:
                issues.append(f"question {qid} choice choices must be a non-empty list")
            elif criteria is not None and list(choices) != list(criteria):
                issues.append(f"question {qid} choices disagree with criteria order")
        elif criteria is None:
            issues.append(f"question {qid} choice needs criteria, choices or dynamic_choices")
        if criteria is not None:
            if not isinstance(criteria, Mapping) or not criteria:
                issues.append(f"question {qid} choice criteria must be a non-empty object")
            else:
                keys = list(criteria)
                for key in keys:
                    if not isinstance(key, str) or _ASK_CHOICE_KEY_RE.fullmatch(key) is None:
                        issues.append(f"question {qid} choice key must match [A-Za-z0-9_-]+")
                    value = criteria[key]
                    if value is not None and (not isinstance(value, str) or not value.strip()):
                        issues.append(f"question {qid} choice label must be text or null")
        labels = spec.get("labels")
        if labels is not None:
            if not isinstance(labels, Mapping):
                issues.append(f"question {qid} choice labels must be an object")
            elif criteria is not None and dict(labels) != dict(criteria):
                issues.append(f"question {qid} labels disagree with criteria")
            elif choices is not None and set(labels) != set(choices):
                issues.append(f"question {qid} labels disagree with choices")
    else:  # score
        allowed = {"type", "instructions", "criteria", "min", "max"}
        levels = spec.get("criteria")
        if levels is None:
            low, high = spec.get("min"), spec.get("max")
            if (
                isinstance(low, bool)
                or isinstance(high, bool)
                or not isinstance(low, int)
                or not isinstance(high, int)
                or low > high
            ):
                issues.append(f"question {qid} score needs integer min <= max")
        elif (
            not isinstance(levels, list)
            or not _ASK_SCORE_MIN_LEVELS <= len(levels) <= _ASK_SCORE_MAX_LEVELS
        ):
            issues.append(
                f"question {qid} score needs {_ASK_SCORE_MIN_LEVELS}.."
                f"{_ASK_SCORE_MAX_LEVELS} ordered levels"
            )
        else:
            if any(not isinstance(level, str) or not level.strip() for level in levels):
                issues.append(f"question {qid} score levels must be non-empty text")
            if spec.get("min") != 0 or spec.get("max") != len(levels) - 1:
                issues.append(f"question {qid} score min/max disagree with its levels")
    unknown = set(spec) - allowed
    if unknown:
        issues.append(f"question {qid} carries unknown field(s)")
    return issues


def _operator_ask_validation(root: pathlib.Path | str, raw: bytes) -> str | None:
    """Read-only validation shared by the host guard and the sender."""
    draft = _operator_ask_unique_object(raw)
    if set(draft) != _OPERATOR_ASK_KEYS:
        raise _OperatorAskError("frozen draft must carry exactly the v1 key set")
    if type(draft.get("schema")) is not int or draft["schema"] != _OPERATOR_ASK_SCHEMA:
        raise _OperatorAskError("frozen draft schema is not 1")
    if draft.get("purpose") != "ask":
        raise _OperatorAskError("frozen draft purpose is not ask")
    try:
        project_id = _operator_ask_project_id(root)
    except Exception:  # noqa: BLE001 - an unbound project cannot be validated
        return "the project root has no wire project id"
    if draft.get("project_id") != project_id:
        return "frozen draft is bound to a different project"
    cfg, credential_snapshot = _operator_ask_config(root)
    transport = draft.get("transport")
    model = draft.get("model")
    destination = draft.get("destination")
    if not isinstance(transport, str) or not transport.strip():
        return "frozen draft transport is missing"
    if transport != cfg.transport:
        return "frozen draft transport drifted from the current config"
    if not isinstance(model, str) or not model.strip() or len(model) > 200:
        return "frozen draft model is missing or malformed"
    if not isinstance(destination, str) or not destination.strip():
        return "frozen draft destination is missing"
    if destination != _operator_ask_destination(cfg):
        return "frozen draft destination drifted from the current config"
    questions = draft.get("questions")
    if not isinstance(questions, Mapping) or not questions:
        return "frozen draft needs at least one question"
    if len(questions) > cfg.max_questions:
        return f"frozen draft has more than max_questions={cfg.max_questions}"
    issues: list[str] = []
    for qid, spec in questions.items():
        issues.extend(_operator_ask_question_issues(qid, spec))
    state = draft.get("state")
    if not isinstance(state, str) or not state.strip():
        issues.append("frozen draft state must be a non-empty string")
    if issues:
        return "; ".join(issues)
    assert isinstance(state, str)
    state_bytes = state.encode("utf-8")
    if cfg.max_state_bytes > 0 and len(state_bytes) > cfg.max_state_bytes:
        return f"state is {len(state_bytes)} bytes > max_state_bytes={cfg.max_state_bytes}"
    state_tokens = decision._estimate_tokens(state)
    question_tokens = [
        decision._estimate_tokens(json.dumps(spec, ensure_ascii=False, default=str))
        for spec in questions.values()
    ]
    longest = max(question_tokens)
    if state_tokens + longest > cfg.max_state_plus_question_tokens:
        return "state + longest question exceeds max_state_plus_question_tokens"
    if state_tokens + sum(question_tokens) > cfg.max_total_tokens:
        return "the whole request exceeds max_total_tokens"
    redactor = decision_points.command_known_secret_redactor(
        cfg, snapshot=credential_snapshot
    )
    if redactor is None:
        return "the known-secret set could not be proven for this project"
    for text in _operator_ask_texts(draft):
        if decision.secret_hit(text, redactor):
            return "the frozen draft carries credential-looking text"
    return None


def _operator_ask_texts(value: object):
    """Every string leaf of the draft (state/questions/labels included)."""
    if isinstance(value, str):
        if value:
            yield value
    elif isinstance(value, Mapping):
        for key, child in value.items():
            if isinstance(key, str) and key:
                yield key
            yield from _operator_ask_texts(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _operator_ask_texts(child)


def operator_ask_validate(root: pathlib.Path | str, frozen: bytes) -> bool:
    """Read-only host guard for one frozen ask draft.

    The host calls this before display and again before a confirmed send. It
    re-applies the original CLI constraints (size, question/menu shape, state,
    byte/token budget, known-secret set) and the current transport/destination
    binding. It never writes, never calls a model and never returns a decision.
    """
    try:
        return _operator_ask_validation(root, frozen) is None
    except Exception:  # noqa: BLE001 - an unprovable draft is never displayed
        return False


def operator_ask_frozen(root: pathlib.Path | str, frozen: bytes) -> dict:
    """The host's isolated ask sender: exact frozen bytes -> one real query.

    It first proves it is running inside the registered operator host's guarded
    callback (``operator_host.authorized_callback`` re-checks the SCM service
    identity/SID/PID and the exact frozen bytes). A forged ContextVar, a
    self-built ``OperatorHost`` or an ordinary CLI call cannot pass that check,
    so it can never reach a credential or a provider. The returned mapping is
    only the original Ask answer shape; it is not an execution or completion.
    """
    resolved = pathlib.Path(root).resolve()
    raw = bytes(frozen) if isinstance(frozen, (bytes, bytearray)) else b""
    if not operator_host.authorized_callback(resolved, "ask", raw):
        raise _OperatorAskError(
            "the ask sender is not the authorized operator-host callback"
        )
    try:
        problem = _operator_ask_validation(resolved, raw)
    except _OperatorAskError:
        raise
    except Exception:  # noqa: BLE001 - an unprovable draft never sends
        problem = "the frozen draft is not provable"
    if problem is not None:
        raise _OperatorAskError(problem)
    draft = _operator_ask_unique_object(raw)
    cfg, credential_snapshot = _operator_ask_config(resolved)
    cfg.model = str(draft["model"])
    client = _AskDecisionClient(
        cfg, project_root=resolved, credential_snapshot=credential_snapshot
    )
    try:
        response = client.decide(
            draft["state"], draft["questions"], dp=_ASK_DP
        )
    except decision.DecisionInputError as exc:
        raise _OperatorAskError(str(exc)) from None
    answers = response.get("answers")
    if not response.get("available") or not isinstance(answers, Mapping):
        raise _OperatorAskError(
            str(response.get("reason") or decision.REASON_UPSTREAM_ERROR)
        )
    return {
        "model": response.get("model"),
        "usage": None,
        "latency_ms": int(response.get("latency_ms") or 0),
        "answers": dict(answers),
    }


def _operator_ask_frozen_draft(
    project_dir: pathlib.Path,
    cfg: decision.DecisionConfig,
    questions: Mapping,
    state: str,
    model: str,
) -> bytes:
    """Freeze the whole confirmed request to exact, stable UTF-8 bytes."""
    draft = {
        "schema": _OPERATOR_ASK_SCHEMA,
        "purpose": "ask",
        "project_id": _operator_ask_project_id(project_dir),
        "transport": cfg.transport,
        "model": model,
        "destination": _operator_ask_destination(cfg),
        "questions": questions,
        "state": state,
    }
    return json.dumps(
        draft,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")


def _operator_ask_submit(
    project_dir: pathlib.Path,
    cfg: decision.DecisionConfig,
    questions: Mapping,
    state: str,
    model: str,
) -> tuple[dict | None, bytes, str | None]:
    """Freeze, validate and hand one query to the registered operator host.

    No provider is built here: an unavailable host is returned as a concrete
    refusal and never falls back to a direct model call. ``reply`` is None only
    when the draft itself is not displayable/sendable.
    """
    frozen = _operator_ask_frozen_draft(project_dir, cfg, questions, state, model)
    try:
        problem = _operator_ask_validation(project_dir, frozen)
    except _OperatorAskError as exc:
        problem = str(exc)
    if problem is not None:
        return None, frozen, problem
    reply = operator_authority.submit_ask(
        _operator_ask_project_id(project_dir), frozen
    )
    return reply, frozen, None


def _operator_ask_result_questions(answers: Mapping) -> dict:
    """Display-only question types inferred from the answer shape (no business use)."""
    questions: dict = {}
    for qid, answer in answers.items():
        spec: dict = {}
        if isinstance(answer, Mapping):
            if isinstance(answer.get("probabilities"), Mapping):
                spec["type"] = "choice"
            elif isinstance(answer.get("legend"), Mapping):
                spec["type"] = "score"
            else:
                spec["type"] = "noul"
        questions[qid] = spec
    return questions


def _book_eprint(text: str) -> None:
    """stderr 输出，legacy code page 下不炸（与 `_rag_safe_print` 同理）。"""
    encoding = getattr(sys.stderr, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        text = text.encode(encoding, "replace").decode(encoding, "replace")
    print(text, file=sys.stderr)


def _book_print_issues(issues, *, flag: str, source: object) -> None:
    """失败表：一行总述 + 每条 issue 一行（`book check` 用同一个 `format()`）。"""
    _book_eprint(
        f"[{flag}] book {source} rejected: {len(issues)} issue(s); nothing was sent (zero HTTP)"
    )
    for issue in issues:
        _book_eprint(f"  FAIL {issue.format()}")


def _decide_config_snapshot(
    project_dir: pathlib.Path,
) -> decision.DecisionConfig | None:
    """Read ``.mw/decide.json`` exactly once for this command (T05g).

    The book gate's known-secret set and the client that resolves the
    Authorization value must come from one config read: two independent reads
    open a rotation window where a value rotated in between them is sent while
    the gate set still holds the old one (T05e review N2). Every command reads
    once, so the next command picks the rotation up.

    Fail-soft, like the gate it serves: a raising read yields ``None`` so the
    gate keeps the env/``Bearer``/``sk-`` layers (a broken config never skips
    the gate) and the caller falls back to an unconfigured transport, which
    sends nothing.
    """
    try:
        cfg, _error = decision.DecisionConfig.from_project(project_dir)
    except Exception:  # noqa: BLE001 - the gate must still run on a broken config
        return None
    return cfg


def _book_secret_redactor(cfg: object = None, credential_snapshot: object = None):
    """The known-secret set of *this* command for the book gate (T05e F1/T05g/T05j).

    ``cfg`` is the caller's single :class:`decision.DecisionConfig` snapshot
    (:func:`_decide_config_snapshot`) - the same object the transport client is
    built on, so the gate set and the sent Authorization value cannot come from
    two different config reads. ``credential_snapshot`` is the command's single
    :func:`decision.credential_snapshot` object (T05j): it pins the timi leg, so
    the gate cannot resolve a second, later value while the client sends the
    first one. Discovery stays in
    :func:`decision_points.command_known_secret_redactor` (``cfg.api_key`` /
    ``cfg.extras["api_key"]``, the pinned timi credential, the legacy timi leg
    and the env heuristics) - the same set this decision's own gates and capture
    redactor use - and does not require the optional wire module (a disabled
    capture must not downgrade the gate). ``cfg=None`` keeps the env/Bearer/
    ``sk-`` layers instead of skipping the gate. Values stay in memory; nothing
    is logged.
    """
    return decision_points.command_known_secret_redactor(
        cfg, snapshot=credential_snapshot
    )


def _book_gate(
    source: str,
    project_dir: pathlib.Path,
    *,
    flag: str,
    dp: str | None = None,
    cfg: decision.DecisionConfig | None = None,
    credential_snapshot: object = None,
) -> tuple[dict | None, dict | None, dict | None, dict | None, str | None]:
    """先验后发：装载 + `check_book` + 组发送用的 state。

    返回 ``(state, meta, error)``；``error`` 非空时 ``state`` 为 ``None``，调用方
    必须立即 exit 2 —— 检查失败绝不落到 `DecisionClient`（零 HTTP/零 spawn）。
    密钥门用**当次项目配置的实际 known 集合**（T05e F1），不只看 env 启发式；
    ``cfg`` 是调用方逐命令读取的唯一快照（T05g），门与发送因此不会来自两次读。
    ``credential_snapshot`` 是同一命令唯一的凭证快照（T05j），门集合里的 timi
    凭证与客户端当次 Authorization 是同一个冻结值。
    """
    try:
        book = decision_book.load_book(source, redactor=_book_secret_redactor(cfg, credential_snapshot))
    except decision_book.BookError as exc:
        _book_print_issues([exc.issue], flag=flag, source=source)
        return None, None, None, None, exc.issue.format()
    issues = decision_book.check_book(
        book,
        project_dir=project_dir,
        redactor=_book_secret_redactor(cfg, credential_snapshot),
    )
    if dp is not None and book.get("decision_point") != dp:
        issues.insert(
            0,
            decision_book.Issue(
                "book-schema",
                "decision_point",
                f"book is for {book.get('decision_point')!r}, not {dp!r}",
            ),
        )
    if issues:
        _book_print_issues(issues, flag=flag, source=source)
        summary = ", ".join(f"{issue.code} at {issue.path}" for issue in issues[:4])
        return None, None, None, None, f"book rejected ({len(issues)} issue(s)): {summary}"
    meta = decision_book.book_meta(
        book, source, root=decision_book.resolve_repo_root(project_dir)
    )
    return (
        decision_book.book_state(book),
        meta,
        decision_book.book_preparation(book),
        decision_book.book_meta_dict(book),
        None,
    )


def _book_receipt(
    project_dir: pathlib.Path,
    meta: Mapping | None,
    state: object,
    *,
    preparation: Mapping | None = None,
    redactor: object = None,
    available: bool,
    reason: str | None = None,
    decision_id: str | None = None,
    transport: str | None = None,
) -> None:
    """落一条 book 回执（`book_path` + `file_sha256` + `notes.evidence`）。

    回执是 best-effort：写失败只提示，不改决策结果（与证据行同一语义）。
    """
    if not meta:
        return
    try:
        decision_book.append_book_receipt(
            project_dir,
            meta=meta,
            state=state,
            preparation=preparation,
            redactor=redactor,
            available=available,
            reason=reason,
            decision_id=decision_id,
            transport=transport,
        )
    except OSError as exc:
        _book_eprint(f"[mw decide] cannot write the book receipt: {exc}")


def _decide_book_new(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw decide book new <dp-id> [--out FILE] [--json]`：只读注册表生成骨架。"""
    dp_id = str(getattr(args, "dp", "") or "").strip()
    try:
        book = decision_book.scaffold_book(dp_id)
    except decision_book.BookError as exc:
        _book_eprint(f"[mw decide book new] {exc}")
        return 2
    text = json.dumps(book, ensure_ascii=False, indent=2) + "\n"
    out = getattr(args, "out", None)
    if not out:
        if getattr(args, "json", False):
            print(json.dumps(book, ensure_ascii=False))
        else:
            print(text, end="")
        return 0
    path = pathlib.Path(out)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    except OSError as exc:
        _book_eprint(f"[mw decide book new] cannot write {path}: {exc}")
        return 2
    sha = decision_book.book_sha256(path)
    size = len(text.encode("utf-8"))
    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    "dp": book["decision_point"],
                    "out": str(path),
                    "file_sha256": sha,
                    "bytes": size,
                },
                ensure_ascii=False,
            )
        )
    else:
        _rag_safe_print(f"wrote {path} ({size} bytes, sha256 {str(sha)[:12]})")
    return 0


def _decide_book_check(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw decide book check <file> [--json]`：只报告不修，失败 exit 2。"""
    source = getattr(args, "file", None)
    # One snapshot for the command; ``check`` never constructs a client, so the
    # gate's known set is the only consumer of the config read here (T05g).
    cfg = _decide_config_snapshot(project_dir)
    # T05j: the gate resolves the credential exactly once, from the same pinned
    # snapshot the send path would use (no second discovery for the same book).
    credential_snapshot = decision.credential_snapshot(cfg)
    report = decision_book.check_book_file(
        source,
        project_dir=project_dir,
        redactor=_book_secret_redactor(cfg, credential_snapshot),
    )
    if getattr(args, "json", False):
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    else:
        for issue in report.issues:
            _rag_safe_print(f"FAIL {issue.format()}")
        sha = str(report.sha256 or "unreadable")[:12]
        if report.ok:
            _rag_safe_print(f"PASS {report.path} ({len(report.books)} book(s), sha256 {sha})")
        else:
            _rag_safe_print(f"FAIL {report.path}: {len(report.issues)} issue(s), sha256 {sha}")
    return 0 if report.ok else 2


def _decide_book(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw decide book <new|check>`：决策本的生成面与验收面。"""
    action = getattr(args, "book_action", None)
    if action == "new":
        return _decide_book_new(args, project_dir)
    if action == "check":
        return _decide_book_check(args, project_dir)
    _book_eprint(f"[mw decide book] unknown action {action!r}")
    return 2


def _decide_ask(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw decide ask`: one isolated human-authored request (submit or observe).

    The ordinary CLI never sends to the model. It freezes the complete request
    (the same questions/state the operator will see) to exact UTF-8 bytes and
    submits them to the registered operator host, which returns a pending id.
    The operator confirms in that protected host; `mw decide ask --result <id>`
    then reads the original Ask shape. Failure is exit 2 with a concrete reason
    on stderr and no made-up answer; an unavailable host never falls back to the
    old direct send, and no `--role`/token/TTY value is treated as a human.
    """
    result_id = getattr(args, "result", None)
    if result_id is not None:
        return _decide_ask_result(args, project_dir, result_id)
    questions, err = _ask_questions(args)
    if err:
        print(f"[mw decide ask] {err}", file=sys.stderr)
        return 2
    # T05g/T05j: one config and one credential snapshot for the book gate and
    # the frozen draft (no second read, no rotation window, zero writes).
    cfg = _decide_config_snapshot(project_dir)
    credential_snapshot = decision.credential_snapshot(cfg)
    book_source = getattr(args, "book", None)
    book_meta = None
    if book_source:
        if getattr(args, "state", None) is not None or getattr(args, "state_file", None) is not None:
            print(
                "[mw decide ask] --book is mutually exclusive with --state/--state-file",
                file=sys.stderr,
            )
            return 2
        state, book_meta, _book_preparation, _book_local_meta, err = _book_gate(
            book_source,
            project_dir,
            flag="mw decide ask",
            cfg=cfg,
            credential_snapshot=credential_snapshot,
        )
        if err:
            return 2
    else:
        state, err = _ask_state(args)
        if err:
            print(f"[mw decide ask] {err}", file=sys.stderr)
            return 2
    if cfg is None or cfg.config_error:
        print(
            "[mw decide ask] the decision config is not usable for an isolated "
            "ask (fix .mw/decide.json); zero send",
            file=sys.stderr,
        )
        return 2
    if cfg.unconfigured or not cfg.enabled:
        print(
            "[mw decide ask] the decision transport is not configured/enabled "
            "for this project; zero send",
            file=sys.stderr,
        )
        return 2
    model = str(getattr(args, "model", None) or "").strip() or cfg.model
    try:
        reply, frozen, problem = _operator_ask_submit(
            project_dir, cfg, questions, state, model
        )
    except Exception as exc:  # noqa: BLE001 - an unbound draft is refused
        print(f"[mw decide ask] cannot freeze the draft: {exc}", file=sys.stderr)
        return 2
    if problem is not None:
        print(
            f"[mw decide ask] the draft is not displayable/sendable: {problem}",
            file=sys.stderr,
        )
        return 2
    assert reply is not None
    project_id = _operator_ask_project_id(project_dir)
    if not reply.get("ok"):
        reason = str(reply.get("reason") or "host-unavailable")
        print(
            "[mw decide ask] the registered operator host is not available "
            f"({reason}); nothing was sent and no direct fallback is used",
            file=sys.stderr,
        )
        return 2
    pending_id = reply.get("id")
    if not isinstance(pending_id, str) or _OPERATOR_ASK_RESULT_ID_RE.fullmatch(pending_id) is None:
        print(
            "[mw decide ask] the host returned an invalid pending id; refusing "
            "to report a submission",
            file=sys.stderr,
        )
        return 2
    _book_receipt(
        project_dir,
        book_meta,
        state,
        available=False,
        reason="awaiting-operator-confirmation",
        transport=cfg.transport,
        redactor=_book_secret_redactor(cfg, credential_snapshot),
    )
    payload = {
        "ok": True,
        "purpose": "ask",
        "state": "pending",
        "id": pending_id,
        "sha256": reply.get("sha256"),
        "project_id": project_id,
        "frozen_bytes": len(frozen),
        "next": f"mw decide ask --project <dir> --result {pending_id}",
    }
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    _ask_print(
        "operator confirmation pending "
        f"(id {pending_id}, {len(frozen)} frozen bytes, sha256 {reply.get('sha256')})"
    )
    _ask_print(
        "confirm the exact frozen request in the registered operator host, then run: "
    )
    _ask_print(f"  {payload['next']}")
    return 0


def _decide_ask_result(
    args: argparse.Namespace, project_dir: pathlib.Path, result_id: object
) -> int:
    """`mw decide ask --result <id>`: read the original Ask shape (no send)."""
    for name in ("state", "state_file", "book", "noul", "choice", "score"):
        value = getattr(args, name, None)
        if value:
            print(
                f"[mw decide ask] --result is exclusive with --{name.replace('_', '-')}",
                file=sys.stderr,
            )
            return 2
    if not isinstance(result_id, str) or _OPERATOR_ASK_RESULT_ID_RE.fullmatch(result_id) is None:
        print(
            "[mw decide ask] --result expects the 32-hex pending id returned by "
            "the operator host",
            file=sys.stderr,
        )
        return 2
    try:
        project_id = _operator_ask_project_id(project_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"[mw decide ask] cannot bind the project: {exc}", file=sys.stderr)
        return 2
    reply = operator_authority.ask_result(project_id, result_id)
    if not reply.get("ok"):
        reason = str(reply.get("reason") or "host-unavailable")
        print(
            f"[mw decide ask] the registered operator host is not available ({reason}); "
            "no answer is reported",
            file=sys.stderr,
        )
        return 2
    state = reply.get("state")
    result = reply.get("result")
    if state == "pending":
        payload = {"ok": True, "state": state, "id": result_id, "answers": None}
        if getattr(args, "json", False):
            print(json.dumps(payload, ensure_ascii=False))
        else:
            _ask_print(f"pending operator confirmation (id {result_id}); nothing has been sent")
        return 0
    if state == "applied":
        if not isinstance(result, Mapping):
            print(
                "[mw decide ask] the host reports applied without a result; "
                "refusing to invent one",
                file=sys.stderr,
            )
            return 2
        answers = result.get("answers")
        if not isinstance(answers, Mapping):
            print(
                "[mw decide ask] the host result carries no answers object; "
                "refusing to invent one",
                file=sys.stderr,
            )
            return 2
        payload = {
            "model": result.get("model"),
            "usage": result.get("usage"),
            "latency_ms": int(result.get("latency_ms") or 0),
            "answers": dict(answers),
        }
        if getattr(args, "json", False):
            print(json.dumps(payload, ensure_ascii=False))
            return 0
        _ask_print(_ask_header(payload))
        for row in _ask_rows(
            payload["answers"], _operator_ask_result_questions(payload["answers"])
        ):
            _ask_print(row)
        return 0
    # failed/expired/reserved/unknown: an observation state, never an answer.
    print(
        f"[mw decide ask] the isolated ask is {state}; no answer is reported "
        "(nothing is executed or completed)",
        file=sys.stderr,
    )
    return 2


# ── Subcommand: decide dp (mw-decision-substitution T-02, design §2.5)
#
# `.mw/decide-points.json` is the only authority source (design D-001) and the
# registry in `decision_points.DP_REGISTRY` is the only registration authority
# (design D-002). This family is the *human* write face (AC-010: machines never
# write the table): `list`/`show` read, `on`/`off`/`set` are explicit human
# edits, `refresh` only adds missing rows (never touches `enabled`/`mode`),
# `check` is the doctor face, and `apply` validates + writes a human sign-off in
# one critical section (T-09).

#: `dp set` whitelist (design §2.5): key -> value kind.
_DP_SET_SPEC: dict[str, str] = {
    "tier": "tier",
    "enabled": "bool",
    "mode": "mode",
    "note": "text",
}
#: Column order of a table row (design §2.2 sample).
_DP_ROW_KEYS = ("tier", "enabled", "mode", "note")

#: `dp check` severity per degradation layer (design §2.2 L0..L7). A row that
#: cannot be parsed silently disables its dp, so L1/L2/L3/L5 are errors; L4/L6/L7
#: are advisory because the registry tier already wins over the table column.
_DP_CHECK_LEVELS: dict[str, str] = {
    "L1": "error",
    "L2": "error",
    "L3": "error",
    "L4": "warning",
    "L5": "error",
    "L6": "warning",
    "L7": "warning",
}

#: `dp apply` header keys (research D5-Q4) + the conclusion vocabulary (§7.2).
_DP_SIGN_LIST_KEYS = ("promote", "demote")
_DP_SIGN_CONCLUSIONS = ("continue", "narrow", "revoke")
#: Any of these means an agent session (design D-016): `dp apply`/`sign` refuse.
#: Single source: `decide_signoff.AGENT_SESSION_ENV_VARS`.
_DP_AGENT_ENV_VARS = decide_signoff.AGENT_SESSION_ENV_VARS


def _dp_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _dp_table_path(project_dir: pathlib.Path) -> pathlib.Path:
    return decision_points.decide_points_config_path(project_dir)


def _dp_table_sha(path: pathlib.Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _dp_new_table() -> dict:
    return {"version": 1, "updated_at": _dp_now(), "updated_by": "human", "points": {}}


def _dp_row_for(point: decision_points.DecisionPoint) -> dict:
    """Default row for a registry point (registry defaults, design §2.1)."""
    return {
        "tier": point.tier,
        "enabled": point.default_enabled,
        "mode": point.default_mode,
        "note": "",
    }


def _dp_registry_point(
    dp_id: str,
) -> tuple[decision_points.DecisionPoint | None, str | None]:
    try:
        return decision_points.get_decision_point(dp_id), None
    except decision.DecisionInputError as exc:
        return None, str(exc)


def _dp_load_raw(path: pathlib.Path) -> tuple[dict | None, str | None]:
    """Load the table for a *write* (strict: an unusable file is refused).

    The read side is fail-soft (design §2.2), but a write that cannot see the
    existing rows would silently drop them, so every write command refuses to
    touch an unparsable table and points at `dp check` instead.
    """
    if not path.exists():
        return _dp_new_table(), None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"existing {path} is not usable ({exc}); run `mw decide dp check`"
    if not isinstance(raw, dict):
        return None, f"existing {path} is not a JSON object; run `mw decide dp check`"
    points = raw.get("points")
    if points is None:
        raw["points"] = {}
    elif not isinstance(points, dict):
        return None, f"existing {path} 'points' is not a JSON object; run `mw decide dp check`"
    return raw, None


def _dp_write_raw(path: pathlib.Path, raw: dict, *, lock: bool = True) -> None:
    """Atomic write through the shared `_decide_write_config` protocol.

    ``(st_mtime_ns, st_size)`` is the read-side cache signature, so a same-size
    rewrite inside one timestamp tick must bump the mtime explicitly
    (design D-022); otherwise the next `decide_for` keeps the stale view.
    ``lock=False`` means the caller already holds ``<path>.lock`` (`dp apply`).
    """
    raw.setdefault("version", 1)
    raw.setdefault("updated_by", "human")
    try:
        before: tuple[int, int] | None = (
            int(path.stat().st_mtime_ns),
            int(path.stat().st_size),
        )
    except OSError:
        before = None
    _decide_write_config(path, raw, lock=lock)
    after = (int(path.stat().st_mtime_ns), int(path.stat().st_size))
    if before == after:
        os.utime(path, ns=(after[0] + 1, after[0] + 1))
    decision_points.clear_points_config_cache()


def _dp_append_authority_change(
    project_dir: pathlib.Path,
    dp_id: str,
    *,
    by: str,
    change: str,
    config_sha: str | None,
    key: str = "",
    conclusion: str | None = None,
    trigger_id: str | None = None,
    strict: bool = False,
) -> bool:
    """Append the `authority-change` audit row for one table edit (§2.4).

    The table write is the primary effect and already durable here, so an
    archive failure is reported without rolling it back; the archive layer
    itself stays fail-loud for its own callers. ``strict=True`` (`dp apply`)
    re-raises instead, because there the audit row is written BEFORE the table
    and a missing row must abort the whole apply.
    """
    archive = pathlib.Path(project_dir) / decision_points.DECISIONS_RELATIVE_PATH
    try:
        decide_archive.append_authority_change(
            archive,
            dp=dp_id,
            key=key,
            by=by,
            change=change,
            conclusion=conclusion,
            trigger_id=trigger_id,
            config_sha_after=config_sha[:16] if config_sha else None,
        )
    except (decide_archive.DecisionArchiveError, OSError) as exc:
        if strict:
            raise
        print(
            f"[mw decide dp] warning: authority-change row not written to {archive}: {exc}",
            file=sys.stderr,
        )
        return False
    return True


def _dp_list_entries(config: decision_points.PointsConfig) -> list[dict]:
    """Registry order first (effective rows), then orphaned table rows."""
    entries: list[dict] = []
    for point in decision_points.DP_REGISTRY:
        row = config.effective(point)
        entries.append(
            {
                "id": point.id,
                "tier": point.tier,
                "enabled": bool(row.enabled),
                "mode": row.mode,
                "note": row.note,
                "source": row.source,
                "orphaned": False,
                "p0_on": point.tier == "P0" and bool(row.enabled),
                "issues": list(row.issues),
            }
        )
    for dp_id in config.orphaned_ids():
        row = config.points[dp_id]
        entries.append(
            {
                "id": dp_id,
                "tier": row.tier,
                "enabled": bool(row.enabled),
                "mode": row.mode,
                "note": row.note,
                "source": "config",
                "orphaned": True,
                "p0_on": False,
                "issues": list(row.issues),
            }
        )
    return entries


def _dp_list(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    config = decision_points.load_points_config(project_dir)
    entries = _dp_list_entries(config)
    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    "path": str(config.path) if config.path else None,
                    "exists": config.exists,
                    "layer": config.layer,
                    "warnings": list(config.warnings),
                    "points": entries,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    for entry in entries:
        flags = " P0-ON" if entry["p0_on"] else ""
        if entry["orphaned"]:
            flags += " ORPHANED"
        print(
            f"{entry['id']:<24} {entry['tier']:<3} "
            f"enabled={str(entry['enabled']).lower():<5} "
            f"mode={entry['mode']:<7} source={entry['source']:<7}{flags}"
        )
    for warning in config.warnings:
        print(f"warning: {warning}")
    enabled = sum(1 for entry in entries if entry["enabled"] and not entry["orphaned"])
    orphaned = sum(1 for entry in entries if entry["orphaned"])
    print(
        f"{len(entries)} decision point(s), enabled={enabled}, "
        f"orphaned={orphaned}, layer={config.layer}"
    )
    return 0


def _dp_archive_tail(
    project_dir: pathlib.Path, dp_id: str, limit: int
) -> tuple[pathlib.Path, list[dict], str | None]:
    """Last ``limit`` archive rows for one dp (read-only, never fatal)."""
    path = pathlib.Path(project_dir) / decision_points.DECISIONS_RELATIVE_PATH
    if limit <= 0:
        return path, [], None
    rows: list[dict] = []
    try:
        for _lineno, row in decide_archive.iter_rows(path):
            if row.get("dp") == dp_id:
                rows.append(row)
    except decide_archive.DecisionArchiveError as exc:
        return path, [], str(exc)
    return path, rows[-limit:], None


def _dp_show(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    dp_id = args.dp
    point, err = _dp_registry_point(dp_id)
    if err:
        print(f"[mw decide dp show] {err}", file=sys.stderr)
        return 2
    config = decision_points.load_points_config(project_dir)
    row = config.effective(point)
    table_row = config.row(dp_id)
    policy_entry = _dp_policy_view(project_dir, config)[dp_id]
    limit = getattr(args, "rows", 5)
    archive_path, rows, archive_err = _dp_archive_tail(project_dir, dp_id, limit)
    payload = {
        "id": point.id,
        "tier": point.tier,
        "description": point.description,
        "enabled": bool(row.enabled),
        "mode": row.mode,
        "note": row.note,
        "source": row.source,
        "orphaned": bool(table_row.orphaned) if table_row is not None else False,
        "p0_on": point.tier == "P0" and bool(row.enabled),
        "p0_consequences": point.p0_consequences,
        "executor": "present" if point.executor is not None else "none",
        "questions_version": point.questions_version,
        "questions": [str(question["id"]) for question in point.questions],
        "issues": list(row.issues) + list(config.warnings if table_row is None else ()),
        "policy": policy_entry,
        "config_path": str(config.path) if config.path else None,
        "config_layer": config.layer,
        "archive_path": str(archive_path),
        "archive_error": archive_err,
        "archive_rows": rows,
    }
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    print(f"{payload['id']} ({payload['tier']})")
    print(f"  description: {payload['description']}")
    print(
        f"  enabled={str(payload['enabled']).lower()} mode={payload['mode']} "
        f"source={payload['source']} orphaned={str(payload['orphaned']).lower()}"
    )
    if payload["p0_on"]:
        print("  P0-ON")
    if payload["note"]:
        print(f"  note: {payload['note']}")
    if payload["p0_consequences"]:
        print(f"  p0_consequences: {payload['p0_consequences']}")
    print(f"  executor: {payload['executor']}")
    print(f"  questions: {payload['questions_version']} ({', '.join(payload['questions'])})")
    # AC-016: the effective policy, not the raw row value; `origin` says which
    # layer decided it (a dropped illegal value therefore reads differently).
    policy_payload = payload["policy"]
    policy_origins = policy_payload["origin"]
    print(
        f"  policy: min_confidence={policy_payload['min_confidence']:g}"
        f"({policy_origins['min_confidence']}) "
        f"max_questions={policy_payload['max_questions']}({policy_origins['max_questions']}) "
        f"timeout_s={policy_payload['timeout_s']}({policy_origins['timeout_s']})"
    )
    for issue in payload["issues"]:
        print(f"  issue: {issue}")
    print(f"  config: {payload['config_path']} (layer={payload['config_layer']})")
    if archive_err:
        print(f"  archive: unreadable ({archive_err})")
    elif not rows:
        print(f"  archive: no rows for {dp_id} in {archive_path}")
    else:
        print(f"  archive: last {len(rows)} row(s) of {archive_path}")
        for archive_row in rows:
            print(
                f"    #{archive_row.get('seq')} {archive_row.get('kind')} "
                f"{archive_row.get('decision_id')} outcome={archive_row.get('outcome')}"
            )
    return 0


def _dp_ensure_row(
    raw: dict, point: decision_points.DecisionPoint
) -> tuple[dict | None, str | None]:
    """Return the mutable row for ``point``, creating it when absent."""
    points = raw["points"]
    key = next((name for name in reversed(points) if name.strip() == point.id), None)
    if key is None:
        row = _dp_row_for(point)
        points[point.id] = row
        return row, None
    existing = points[key]
    if not isinstance(existing, dict):
        return None, f"row {point.id!r} is not a JSON object; run `mw decide dp check`"
    return existing, None


def _dp_require_p0_confirmation(
    args: argparse.Namespace, point: decision_points.DecisionPoint
) -> bool:
    """P0 opens need the explicit ``--i-understand-p0`` gate (AC-002 / DS-12)."""
    if point.tier != "P0" or getattr(args, "i_understand_p0", False):
        return True
    print(
        f"[mw decide dp] {point.id} is {point.tier} and cannot be switched on without "
        f"--i-understand-p0",
        file=sys.stderr,
    )
    if point.p0_consequences:
        print(f"[mw decide dp] consequence: {point.p0_consequences}", file=sys.stderr)
    print("[mw decide dp] nothing was written", file=sys.stderr)
    return False


def _dp_set_enabled(args: argparse.Namespace, project_dir: pathlib.Path, *, enabled: bool) -> int:
    point, err = _dp_registry_point(args.dp)
    if err:
        print(f"[mw decide dp] {err}", file=sys.stderr)
        return 2
    if enabled and not _dp_require_p0_confirmation(args, point):
        return 2
    path = _dp_table_path(project_dir)
    raw, err = _dp_load_raw(path)
    if err:
        print(f"[mw decide dp] {err}", file=sys.stderr)
        return 2
    row, err = _dp_ensure_row(raw, point)
    if err:
        print(f"[mw decide dp] {err}", file=sys.stderr)
        return 2
    if row.get("enabled") is enabled:
        print(f"no change: {point.id} already enabled={str(enabled).lower()}")
        return 0
    row["enabled"] = enabled
    by = "human:p0-confirm" if (enabled and point.tier == "P0") else "human"
    raw["updated_by"] = by
    try:
        _dp_write_raw(path, raw)
    except (OSError, RuntimeError) as exc:
        print(f"[mw decide dp] cannot write {path}: {exc}", file=sys.stderr)
        return 2
    _dp_append_authority_change(
        project_dir,
        point.id,
        by=by,
        change=f"{'enable' if enabled else 'disable'} {point.id}",
        config_sha=_dp_table_sha(path),
    )
    print(f"wrote {path}: {point.id} enabled={str(enabled).lower()}")
    return 0


def _dp_on(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    return _dp_set_enabled(args, project_dir, enabled=True)


def _dp_off(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    return _dp_set_enabled(args, project_dir, enabled=False)


def _dp_coerce_set(key: str, value: str) -> tuple[object, str | None]:
    """Coerce one `dp set` value; anything off-spec is an exit-2 argument error."""
    kind = _DP_SET_SPEC[key]
    if kind == "tier":
        if value not in decision_points.TIERS:
            return None, f"{key} must be one of {'|'.join(decision_points.TIERS)}, got {value!r}"
        return value, None
    if kind == "mode":
        if value not in decision_points.MODES:
            return None, f"{key} must be one of {'|'.join(decision_points.MODES)}, got {value!r}"
        return value, None
    if kind == "bool":
        low = value.strip().lower()
        if low in ("true", "1", "yes", "on"):
            return True, None
        if low in ("false", "0", "no", "off"):
            return False, None
        return None, f"{key} must be true/false, got {value!r}"
    if "\n" in value or "\r" in value:
        return None, f"{key} must be a single line"
    return value, None


def _dp_set(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    pairs = list(getattr(args, "pairs", None) or [])
    if not pairs:
        print("[mw decide dp set] no KEY=VALUE pairs given", file=sys.stderr)
        return 2
    point, err = _dp_registry_point(args.dp)
    if err:
        print(f"[mw decide dp set] {err}", file=sys.stderr)
        return 2
    updates: dict[str, object] = {}
    for raw_pair in pairs:
        if "=" not in raw_pair:
            print(f"[mw decide dp set] expected KEY=VALUE, got {raw_pair!r}", file=sys.stderr)
            return 2
        key, _, value = raw_pair.partition("=")
        key = key.strip()
        if key not in _DP_SET_SPEC:
            print(
                f"[mw decide dp set] unknown key {key!r} "
                f"(allowed: {'|'.join(_DP_ROW_KEYS)})",
                file=sys.stderr,
            )
            return 2
        typed, err = _dp_coerce_set(key, value)
        if err:
            print(f"[mw decide dp set] {err}", file=sys.stderr)
            return 2
        updates[key] = typed
    if updates.get("enabled") is True and not _dp_require_p0_confirmation(args, point):
        return 2
    path = _dp_table_path(project_dir)
    raw, err = _dp_load_raw(path)
    if err:
        print(f"[mw decide dp set] {err}", file=sys.stderr)
        return 2
    row, err = _dp_ensure_row(raw, point)
    if err:
        print(f"[mw decide dp set] {err}", file=sys.stderr)
        return 2
    changed = {key: value for key, value in updates.items() if row.get(key) != value}
    if not changed:
        print(f"no change: {point.id} already has the requested value(s)")
        return 0
    row.update(changed)
    by = (
        "human:p0-confirm"
        if changed.get("enabled") is True and point.tier == "P0"
        else "human"
    )
    raw["updated_by"] = by
    raw["updated_at"] = _dp_now()
    try:
        _dp_write_raw(path, raw)
    except (OSError, RuntimeError) as exc:
        print(f"[mw decide dp set] cannot write {path}: {exc}", file=sys.stderr)
        return 2
    _dp_append_authority_change(
        project_dir,
        point.id,
        by=by,
        change="set " + ", ".join(f"{key}={changed[key]!r}" for key in sorted(changed)),
        config_sha=_dp_table_sha(path),
    )
    print(f"wrote {path}: {point.id} " + " ".join(f"{key}={changed[key]!r}" for key in sorted(changed)))
    return 0


def _dp_refresh(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    path = _dp_table_path(project_dir)
    raw, err = _dp_load_raw(path)
    if err:
        print(f"[mw decide dp refresh] {err}", file=sys.stderr)
        return 2
    points = raw["points"]
    registered = {point.id for point in decision_points.DP_REGISTRY}
    present = {dp_id.strip() for dp_id in points}
    added: list[str] = []
    kept = 0
    for point in decision_points.DP_REGISTRY:
        if point.id in present:
            kept += 1
        else:
            points[point.id] = _dp_row_for(point)
            added.append(point.id)
    orphaned = [dp_id for dp_id in points if dp_id.strip() not in registered]
    if added:
        raw["updated_by"] = "refresh"
        # `updated_at` is the table's "last write" stamp: refresh/set keep it
        # truthful instead of leaving the first-created time (QG MINOR-3).
        raw["updated_at"] = _dp_now()
        try:
            _dp_write_raw(path, raw)
        except (OSError, RuntimeError) as exc:
            print(f"[mw decide dp refresh] cannot write {path}: {exc}", file=sys.stderr)
            return 2
        config_sha = _dp_table_sha(path)
        for dp_id in added:
            _dp_append_authority_change(
                project_dir,
                dp_id,
                by="refresh",
                change=f"add missing row {dp_id}",
                config_sha=config_sha,
            )
    summary = {
        "path": str(path),
        "added": added,
        "kept": kept,
        "orphaned": orphaned,
        "written": bool(added),
    }
    if getattr(args, "json", False):
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(
            f"refresh: added={len(added)} kept={kept} orphaned={len(orphaned)} "
            f"{'wrote ' + str(path) if added else 'no changes (file untouched)'}"
        )
        for dp_id in orphaned:
            print(f"  orphaned: {dp_id} (row kept, not deleted)")
    return 0


def _dp_policy_view(
    project_dir: pathlib.Path, config: decision_points.PointsConfig
) -> dict[str, dict]:
    """Effective AC-016 policy for every registered dp (row > decide.json > builtin).

    This is the read-only "did my knob actually apply?" face: each entry carries
    the three effective values plus the layer that decided each one, so an
    illegal row value is visible as `builtin`/`decide.json` rather than as the
    number the human wrote (AC-016).
    """
    cfg, _cfg_err = decision.DecisionConfig.from_project(project_dir)
    view: dict[str, dict] = {}
    for point in sorted(decision_points.DP_REGISTRY, key=lambda entry: entry.id):
        dp_id = point.id
        row = config.effective(point)
        values = decision_points.resolve_policy(dp_id, row, cfg)
        view[dp_id] = {
            "min_confidence": values["min_confidence"],
            "max_questions": values["max_questions"],
            "timeout_s": values["timeout_s"],
            "origin": decision_points.resolve_policy_origins(dp_id, row, cfg),
        }
    return view


def _dp_check_issues(config: decision_points.PointsConfig) -> list[dict]:
    """One issue per degradation (design §2.2), with an exit-code severity."""
    issues: list[dict] = []
    if config.layer == "L1":
        for warning in config.warnings:
            code, _, message = warning.partition(":")
            issues.append(
                {
                    "level": "error",
                    "code": code.strip() or "L1",
                    "dp": None,
                    "message": message.strip() or warning,
                }
            )
        return issues
    for row in config.points.values():
        for issue in row.issues:
            code, _, message = issue.partition(":")
            code = code.strip()
            issues.append(
                {
                    "level": _DP_CHECK_LEVELS.get(code, "warning"),
                    "code": code,
                    "dp": row.id,
                    "message": message.strip() or issue,
                }
            )
    if config.exists and config.version is None:
        issues.append(
            {
                "level": "warning",
                "code": "version",
                "dp": None,
                "message": "version is missing or not an integer (advisory only)",
            }
        )
    return issues


def _dp_check(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    config = decision_points.load_points_config(project_dir)
    issues = _dp_check_issues(config)
    policy_view = _dp_policy_view(project_dir, config)
    errors = [issue for issue in issues if issue["level"] == "error"]
    warnings = [issue for issue in issues if issue["level"] == "warning"]
    code = 2 if errors else 1 if warnings else 0
    payload = {
        "path": str(config.path) if config.path else None,
        "exists": config.exists,
        "layer": config.layer,
        "status": "error" if errors else "warning" if warnings else "ok",
        "exit": code,
        "counts": {"error": len(errors), "warning": len(warnings)},
        "orphaned": list(config.orphaned_ids()),
        "issues": issues,
        "policy": policy_view,
    }
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return code
    print(f"check: {payload['path']} (exists={str(config.exists).lower()} layer={config.layer})")
    if not config.exists:
        print("  info: table absent; every dp is off until a table row enables it")
    for issue in issues:
        label = "ERROR" if issue["level"] == "error" else "WARN "
        where = f" {issue['dp']}" if issue["dp"] else ""
        print(f"  {label} {issue['code']}{where}: {issue['message']}")
    # AC-016: the EFFECTIVE value per row, with the deciding layer in parens. An
    # illegal row value shows up here as its fallback origin, not as the raw one.
    for dp_id, entry in policy_view.items():
        origins = entry["origin"]
        print(
            f"  policy {dp_id}: "
            f"min_confidence={entry['min_confidence']:g}({origins['min_confidence']}) "
            f"max_questions={entry['max_questions']}({origins['max_questions']}) "
            f"timeout_s={entry['timeout_s']}({origins['timeout_s']})"
        )
    print(f"check: {len(errors)} error(s), {len(warnings)} warning(s) -> exit {code}")
    return code


#: Generated registry export (card D-CFG). Sits next to `mw.py`, so the path
#: follows the package and never the `--project` directory.
_DP_EXPORT_NAME = "decide_registry.json"


def _dp_export_path() -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parent / _DP_EXPORT_NAME


def _dp_export_wiring_entry(entry: object) -> dict | None:
    """One wiring entry normalized to the four frozen keys, or ``None``.

    Accepts both shapes this file has had: the per-point v2 shape
    (``wiring_note``) and the legacy top-level ``wiring`` section (``note``), so
    an old file migrates once and every later read sees one shape only. An entry
    that claims ``wired=true`` without a ``<path>:<line>`` location is refused
    (``None``) instead of half-migrated: the drift test would fail it anyway.
    """
    if not isinstance(entry, dict):
        return None
    wired = entry.get("wired")
    if not isinstance(wired, bool):
        return None
    note = entry.get("wiring_note", entry.get("note"))
    if not isinstance(note, str) or not note.strip():
        return None
    trigger = entry.get("trigger")
    adopted_at = entry.get("adopted_at")
    if wired:
        if not isinstance(trigger, str) or not isinstance(adopted_at, str):
            return None
    else:
        trigger = None
        adopted_at = None
    return {
        "wired": wired,
        "trigger": trigger,
        "adopted_at": adopted_at,
        "wiring_note": note,
    }


def _dp_export_wiring(path: pathlib.Path) -> tuple[dict[str, dict], list[str], str | None]:
    """The hand-maintained wiring entries, read back so `--write` keeps them.

    Wiring names TS call sites (``path:line``) that the Python registry cannot
    know, so it is human-maintained and must survive regeneration. The current
    shape carries the four fields on each point; a legacy file keeps them in the
    top-level ``wiring`` section, which is migrated here (and never written
    again). A dp without an entry would otherwise be silently dropped: emit a
    ``wired=false`` placeholder and report the id so the gap is visible. An
    unparsable file is reported instead (``--write`` refuses it): rewriting on
    top of a typo would throw the hand-written section away.
    """
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raw = None
    except (OSError, ValueError) as exc:
        return {}, [], f"{path.name} is not readable ({exc})"
    if raw is not None and not isinstance(raw, dict):
        return {}, [], f"{path.name} is not a JSON object"
    points = raw.get("points") if isinstance(raw, dict) else None
    by_point = (
        {point["id"]: point for point in points if isinstance(point, dict) and "id" in point}
        if isinstance(points, list)
        else {}
    )
    legacy = raw.get("wiring") if isinstance(raw, dict) else None
    wiring: dict[str, dict] = {}
    missing: list[str] = []
    for point in decision_points.DP_REGISTRY:
        entry = _dp_export_wiring_entry(by_point.get(point.id))
        if entry is None and isinstance(legacy, dict):
            entry = _dp_export_wiring_entry(legacy.get(point.id))
        if entry is None:
            wiring[point.id] = dict(decision_points.UNWIRED_SNAPSHOT_WIRING)
            missing.append(point.id)
        else:
            wiring[point.id] = entry
    return wiring, missing, None


def _dp_export_doc() -> tuple[dict, list[str], str | None]:
    """Generated snapshot with the hand-written wiring merged into each point."""
    doc = decision_points.registry_snapshot()
    wiring, missing, error = _dp_export_wiring(_dp_export_path())
    for point in doc["points"]:
        # An unreadable file yields no wiring at all (``--write`` refuses it);
        # the read paths then render the unwired defaults instead of crashing.
        point.update(wiring.get(point["id"], decision_points.UNWIRED_SNAPSHOT_WIRING))
    return doc, missing, error


def _dp_export(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw decide dp export [--json|--write]` (card D-CFG).

    Read-only by default. ``--write`` regenerates ``decide_registry.json`` from
    the registry while keeping the hand-maintained ``wiring`` section. The
    authorization table ``.mw/decide-points.json`` is never read or written
    here (design D-001: it is the human authority source, not a registry
    snapshot), which is why ``--project`` is accepted but unused.
    """
    del project_dir  # the export is package-relative, not project-relative
    doc, missing, error = _dp_export_doc()
    points = doc["points"]
    wired = sum(1 for point in points if point.get("wired") is True)
    if error is not None:
        print(f"[mw decide dp export] {error}", file=sys.stderr)
        if getattr(args, "write", False):
            print("[mw decide dp export] nothing was written", file=sys.stderr)
            return 2
    if getattr(args, "write", False):
        path = _dp_export_path()
        path.write_text(
            decision_points.registry_snapshot_text(doc), encoding="utf-8", newline="\n"
        )
        for dp_id in missing:
            print(
                f"[mw decide dp export] {dp_id}: no wiring entry in {path.name}; "
                "wrote wired=false",
                file=sys.stderr,
            )
        print(f"wrote {path} ({len(points)} points, {wired} wired)")
        return 0
    if getattr(args, "json", False):
        print(decision_points.registry_snapshot_text(doc), end="")
        return 0
    for point in points:
        print(
            f"{point['id']:<24} {point['tier']:<3} "
            f"enabled={str(point['default_enabled']).lower():<5} "
            f"mode={point['default_mode']:<7} "
            f"executor={point['executor']:<7} "
            f"wired={'yes' if point.get('wired') else 'no':<3} "
            f"{point['questions_version']}"
        )
    kinds = {
        kind: sum(1 for point in points if point["executor"] == kind)
        for kind in ("wired", "unwired", "none")
    }
    print(
        f"{len(points)} decision point(s), wired={wired}, "
        f"executor wired={kinds['wired']} unwired={kinds['unwired']} none={kinds['none']}"
    )
    return 0


#: Minimal legal value of each required state path (``mw decide dp verify``).
#: The contract probe fills ONLY the paths a dp lists in
#: ``required_state_fields`` (no invented extras); the per-dp values
#: (``decision_point``, ``authority_tier``, ``task_summary``,
#: ``questions_version``, ``ambiguity.question``) are derived from the entry. A
#: required path missing here is a config gap and fails the probe loudly.
_DP_VERIFY_STATE_VALUES: dict[str, object] = {
    "schema_version": 2,
    "key": "mw-decision-substitution",
    "phase": "EXECUTE",
    "task_type": "coding",
    "requested_type": "coding",
    "risk": "low",
    "risk_source": "machine",
    "scope.write_scope": ["packages/"],
    "scope.file_extensions": [".py"],
    "progress.elapsed_minutes": 1,
    "progress.budget_minutes": 30,
    "progress.phases_done": 1,
    "progress.phases_total": 3,
    "progress.artifact_present": True,
    "ambiguity.kind": "scope",
    "local_candidates": [{"id": "c1", "label": "candidate one"}],
    # dp4-failure-handling: contract probe facts (minimal legal value per declared path).
    "failure.kind": "transient",
    "failure.attempt": 1,
    "failure.limit": 3,
    "failure.artifact_present": False,
    # dp5-test-triage: contract probe facts (minimal legal value per declared path).
    "test.failed_cases": [],
    "test.baseline_cases": [],
    "test.changed_paths": [],
    "test.repro_consistent": False,
    # dp6-qg-verdict: contract probe facts (minimal legal value per declared path).
    "qg.checks_total": 3,
    "qg.checks_failed": ["test_example"],
    "qg.blocking": [],
    "qg.scope": "impl",
    # dp7-gate-failure: contract probe facts (minimal legal value per declared path).
    "gate.name": "probe",
    "gate.missing_items": [],
    "gate.verdict_age_hours": 0,
    "gate.has_config_error": False,
    # dp8-scope-change: contract probe facts (minimal legal value per declared path).
    "scope.requested_paths": [],
    "scope.cross_key_conflicts": [],
    "scope.requirement_delta": "probe",
    # dp9-model-select: contract probe facts (minimal legal value per declared path).
    "model.requested": "probe",
    "model.available": [],
    "model.transport_status": "ok",
    # dp10-dependency: contract probe facts (minimal legal value per declared path).
    "dependency.name": "probe",
    "dependency.current": "probe",
    "dependency.target": "probe",
    "dependency.breaking": False,
    "dependency.reviewed": False,
    # dp11-credential: contract probe facts (minimal legal value per declared path).
    "credential.provider": "probe",
    "credential.kind": "probe",
    "credential.scope": "probe",
    "credential.exposed_to": [],
    # dp12-destructive: contract probe facts (minimal legal value per declared path).
    "action.command": "probe",
    "action.targets": [],
    "action.reversible": False,
    "action.backup_available": False,
    # dp13-commit-release: contract probe facts (minimal legal value per declared path).
    "release.version_current": "probe",
    "release.version_next": "probe",
    "release.staged_paths": [],
    "release.changelog_ready": False,
    "release.ci_green": False,
    # dp14-rule-conflict: contract probe facts (minimal legal value per declared path).
    "conflict.user_instruction": "probe",
    "conflict.rule_ref": "probe",
    "conflict.rule_strength": "hard",
    "conflict.irreversible": False,
    # dp15-autopilot-gate: contract probe facts (minimal legal value per declared path).
    "gate.kind": "stage-confirm",
    "gate.pending_items": [],
    "gate.age_minutes": 0,
    "gate.evidence_refs": [],
    # dp16-goal: contract probe facts (minimal legal value per declared path).
    "goal.current_digest": "probe",
    "goal.proposed_delta": "probe",
    "goal.alignment": "aligned",
    # dp17-spec-lock: contract probe facts (minimal legal value per declared path).
    "spec.ac_ids": ["AC-001"],
    "spec.ac_changed": ["AC-001"],
    "spec.open_questions": [],
    # dp18-claim: contract probe facts (minimal legal value per declared path).
    "claim.key": "probe",
    "claim.owner": "probe",
    "claim.heartbeat_age_min": 0,
    "claim.owner_active": False,
    # dp19-foreign-write: contract probe facts (minimal legal value per declared path).
    "write.target_path": "probe",
    "write.cross_key_owner": "probe",
    "write.write_scope": [],
    "write.foreign_paths": [],
    "write.allow_foreign_write": False,
    # dp20-stage-close: contract probe facts (minimal legal value per declared path).
    "stage.id": "probe",
    "stage.tasks_done": 1,
    "stage.tasks_total": 2,
    "stage.open_blockers": [],
    "stage.evidence_refs": [],
    # dp21-refine: contract probe facts (minimal legal value per declared path).
    "refine.clause": "probe",
    "refine.impact_paths": [],
    "refine.reversible": False,
    # dp22-debug-plan: contract probe facts (minimal legal value per declared path).
    "debug.signal": "probe",
    "debug.last_green_ref": "probe",
    "debug.repro_available": False,
    "debug.change_scope": [],
    # dp23-snapshot: contract probe facts (minimal legal value per declared path).
    "snapshot.size_bytes": 0,
    "snapshot.delta_bytes": -1,
    "snapshot.sections_changed": [],
    # dp24-pi-trust: contract probe facts (minimal legal value per declared path).
    "project.path": "probe",
    "project.trust_state": "untrusted",
    "project.origin": "user",
    "project.pending_changes": False,
    # dp3-worker-clarify: the clarify material (question + background + candidates).
    "question": "which registry file holds the authoritative decision point table?",
    "background.task_goal": "probe the worker's clarifying decision",
    "background.current_state": "probe: the current state is unknown",
    "background.decision_reason": "probe: the decision blocks the next step",
    "background.constraints_impact": "probe: each candidate has a different impact",
    "handling_options": [
        {"id": "c1", "label": "probe option one", "description": "probe description"}
    ],
    # dp1-dispatch-type / dp2-checkpoint-split: the complete task material.
    "task_goal": "probe goal (the task's own goal, verbatim)",
    "task_requirements": "probe requirements (the task's own requirements, verbatim)",
    "task_deliverables": "probe deliverables (the task's own deliverables, verbatim)",
    "pm_decision_background": "probe: why the PM needs this checkpoint now",
    # dp-sign-key: the four-part sign-off material, not archive counts.
    "delivery_goal": "probe delivery goal",
    "actual_completion": "probe actual completion",
    "verification_evidence.verified": [],
    "verification_evidence.unverified": [],
    "unfinished_impact": [],
}


def _dp_verify_set_path(state: dict, dotted: str, value: object) -> None:
    """Set one dotted path, creating intermediate objects (dotted key -> object)."""
    parts = dotted.split(".")
    node = state
    for part in parts[:-1]:
        child = node.get(part)
        if not isinstance(child, dict):
            child = {}
            node[part] = child
        node = child
    node[parts[-1]] = value


def _dp_verify_state(point: Mapping) -> dict:
    """Minimal legal state for one dp: its required paths only, nothing extra.

    The values come from :data:`_DP_VERIFY_STATE_VALUES` (a per-dp override for
    the four identity paths), so the probe exercises exactly the fields the
    registry declares and cannot pass by padding the state.
    """
    dp_id = str(point["id"])
    derived = {
        "decision_point": dp_id,
        "authority_tier": str(point["tier"]),
        "task_summary": f"{dp_id} contract probe",
        "questions_version": str(point["questions_version"]),
        "ambiguity.question": f"{dp_id} probe",
    }
    state: dict = {}
    for field in point.get("required_state_fields") or []:
        path = str(field["name"])
        if path in derived:
            value = derived[path]
        elif path in _DP_VERIFY_STATE_VALUES:
            value = copy.deepcopy(_DP_VERIFY_STATE_VALUES[path])
        else:
            raise ValueError(f"{dp_id}: no probe value for required state path {path!r}")
        _dp_verify_set_path(state, path, value)
    return state


def _dp_verify_answers(questions: Mapping) -> dict:
    """Legal placeholder answer per question (the shape the client normalizes)."""
    answers: dict[str, dict] = {}
    for qid, spec in questions.items():
        qtype = spec.get("type") if isinstance(spec, Mapping) else None
        if qtype == decision.QUESTION_NOUL:
            answers[str(qid)] = {"value": 0.9}
        elif qtype == decision.QUESTION_SCORE:
            answers[str(qid)] = {"value": int(spec.get("min", 0)), "confidence": 0.9}
        else:
            choices = spec.get("choices") if isinstance(spec, Mapping) else None
            value = choices[0] if isinstance(choices, list) and choices else "c1"
            answers[str(qid)] = {"value": value, "confidence": 0.9}
    return answers


def _dp_verify_payload(
    dp_id: str, state: Mapping, questions: Mapping, cfg: decision.DecisionConfig
) -> list[str]:
    """Wire-shape checks on :meth:`TimiDecisionsBackend.build_payload`.

    Asserts the documented body is exactly ``{model, state, questions}``, every
    registry question survives, and each one carries the field its type needs
    (``instructions`` always; ``criteria`` on choice/score, and on ``noul``
    when the registry declares them).
    """
    del dp_id  # failures are already namespaced by the caller's dp row
    failures: list[str] = []
    backend = decision_backends.TimiDecisionsBackend()
    dynamic = decision_points.resolve_dynamic_choices(questions, state)
    if dynamic is None:
        failures.append("dynamic_choices cannot render from the probe state")
    body = backend.build_payload(state, questions, cfg, dynamic or {})
    if set(body) != {"model", "state", "questions"}:
        failures.append(f"payload body keys drifted: {sorted(body)}")
        return failures
    built = body["questions"]
    expected = {str(qid) for qid in questions}
    if set(built) != expected:
        failures.append(
            f"payload questions {sorted(built)} != registry questions {sorted(expected)}"
        )
    for qid, spec in questions.items():
        question = built.get(str(qid))
        if not isinstance(question, dict):
            continue
        qtype = spec.get("type") if isinstance(spec, Mapping) else None
        if not isinstance(question.get("type"), str) or not question["type"]:
            failures.append(f"{qid}: payload question has no type")
        instructions = question.get("instructions")
        if isinstance(instructions, str) and not instructions.strip():
            failures.append(f"{qid}: payload question has empty instructions")
        elif not instructions:
            failures.append(f"{qid}: payload question has no instructions")
        if qtype == decision.QUESTION_CHOICE:
            criteria = question.get("criteria")
            if not isinstance(criteria, dict) or not criteria:
                failures.append(f"{qid}: choice criteria missing or empty")
        elif qtype == decision.QUESTION_SCORE:
            criteria = question.get("criteria")
            if not isinstance(criteria, list) or not criteria:
                failures.append(f"{qid}: score criteria missing or not a non-empty list")
        elif qtype == decision.QUESTION_NOUL and "criteria" in spec:
            criteria = question.get("criteria")
            if not isinstance(criteria, dict) or set(criteria) != {"true", "false"}:
                failures.append(f"{qid}: noul criteria must be exactly {{true, false}}")
    return failures


def _dp_verify_row(point: Mapping) -> dict:
    """Per-dp verdict skeleton shared by the offline and live probes."""
    return {
        "id": str(point["id"]),
        "ok": False,
        "available": False,
        "questions": len(point.get("questions") or []),
        "wired": point.get("wired") is True,
        "model": None,
        "latency_ms": 0,
        "reason": None,
        "answer_ids": [],
        "failures": [],
    }


def _dp_verify_point(point: Mapping) -> dict:
    """Offline contract probe for one dp: no network, no writes.

    The configured question set must reach ``decide`` (no ``DecisionInputError``),
    come back ``available=true`` with an answer for every question, and render
    the documented wire body. ``ok`` is the conjunction of those checks.
    """
    dp_id = str(point["id"])
    row = _dp_verify_row(point)
    failures: list[str] = row["failures"]
    try:
        dp_point = decision_points.get_decision_point(dp_id)
        state = _dp_verify_state(point)
        questions = decision_points.questions_map(dp_point)
    except (KeyError, ValueError) as exc:
        failures.append(f"unusable config: {exc}")
        return row
    row["questions"] = len(questions)
    if point.get("questions_version") != dp_point.questions_version:
        failures.append(
            f"questions_version {point.get('questions_version')!r} != registry "
            f"{dp_point.questions_version!r}"
        )
    cfg = decision.DecisionConfig(enabled=True)
    backend = decision.FakeBackend(
        [
            decision.BackendOutcome(
                available=True,
                reason=None,
                retryable=False,
                answers=_dp_verify_answers(questions),
                latency_ms=0,
                detail="contract probe",
            )
        ],
        name="contract-probe",
        model=cfg.model,
    )
    try:
        response = decision.DecisionClient(cfg, backend=backend).decide(
            state, questions, dp=dp_id
        )
    except decision.DecisionInputError as exc:
        failures.append(f"DecisionInputError: {exc}")
        return row
    row["available"] = bool(response["available"])
    row["model"] = response["model"]
    row["latency_ms"] = int(response["latency_ms"])
    row["reason"] = response["reason"]
    row["answer_ids"] = sorted((response["answers"] or {}).keys())
    if not response["available"]:
        failures.append(f"available=false (reason={response['reason']})")
    elif set(row["answer_ids"]) != {str(qid) for qid in questions}:
        failures.append(
            f"normalized answers {row['answer_ids']} != question ids "
            f"{sorted(str(qid) for qid in questions)}"
        )
    failures.extend(_dp_verify_payload(dp_id, state, questions, cfg))
    row["ok"] = not failures
    return row


def _dp_verify_live_point(point: Mapping, cfg: decision.DecisionConfig) -> dict:
    """Live probe for one dp: the same minimal state over the real backend."""
    dp_id = str(point["id"])
    row = _dp_verify_row(point)
    failures: list[str] = row["failures"]
    try:
        dp_point = decision_points.get_decision_point(dp_id)
        state = _dp_verify_state(point)
        questions = decision_points.questions_map(dp_point)
    except (KeyError, ValueError) as exc:
        failures.append(f"unusable config: {exc}")
        return row
    row["questions"] = len(questions)
    try:
        response = decision.DecisionClient(cfg).decide(state, questions, dp=dp_id)
    except decision.DecisionInputError as exc:
        failures.append(f"DecisionInputError: {exc}")
        return row
    row["available"] = bool(response["available"])
    row["model"] = response["model"]
    row["latency_ms"] = int(response["latency_ms"])
    row["reason"] = response["reason"]
    row["answer_ids"] = sorted((response["answers"] or {}).keys())
    if not response["available"]:
        failures.append(f"available=false (reason={response['reason']})")
    elif set(row["answer_ids"]) != {str(qid) for qid in questions}:
        failures.append(
            f"answers {row['answer_ids']} != question ids "
            f"{sorted(str(qid) for qid in questions)}"
        )
    row["ok"] = not failures
    return row


def _dp_verify(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw decide dp verify [--json|--live|--dp ID]` (offline by default).

    Offline: every exported point is fed a minimal legal state through the real
    ``DecisionClient`` + a fake backend, so a config that cannot be parsed or
    rendered fails here instead of at a live call site. ``--live`` repeats the
    state over the real ``jev-latest`` endpoint one dp at a time (PM-run; any
    ``available=false`` exits 1). A dp that fails exits 1 in both modes; an
    unreadable ``decide_registry.json`` or an unknown ``--dp`` exits 2.
    """
    doc, _missing, error = _dp_export_doc()
    if error is not None:
        print(f"[mw decide dp verify] {error}", file=sys.stderr)
        return 2
    points = doc["points"]
    wanted = list(getattr(args, "dp_filter", None) or [])
    known = {point["id"] for point in points}
    unknown = [dp_id for dp_id in wanted if dp_id not in known]
    if unknown:
        print(
            f"[mw decide dp verify] unknown decision point id: {', '.join(unknown)}",
            file=sys.stderr,
        )
        return 2
    selected = [point for point in points if not wanted or point["id"] in wanted]
    live = bool(getattr(args, "live", False))
    if live:
        cfg, cfg_err = decision.DecisionConfig.from_project(project_dir)
        if cfg_err is not None:
            print(f"[mw decide dp verify] WARN — {cfg_err} (using defaults)", file=sys.stderr)
        rows = [_dp_verify_live_point(point, cfg) for point in selected]
    else:
        rows = [_dp_verify_point(point) for point in selected]
    ok = sum(1 for row in rows if row["ok"])
    failed = len(rows) - ok
    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    "mode": "live" if live else "offline",
                    "ok": ok,
                    "fail": failed,
                    "points": rows,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if failed == 0 else 1
    if live:
        for row in rows:
            answers = ",".join(row["answer_ids"]) or "-"
            print(
                f"{row['id']} | {str(row['available']).lower()} | {row['model'] or '-'} | "
                f"{row['latency_ms']} | {row['reason'] or '-'} | {answers}"
            )
            for failure in row["failures"]:
                print(f"  - {failure}")
    else:
        for row in rows:
            print(
                f"{row['id']}  {'ok' if row['ok'] else 'fail'}  "
                f"questions={row['questions']}  "
                f"wired={'yes' if row['wired'] else 'no'}"
            )
            for failure in row["failures"]:
                print(f"  - {failure}")
    print(f"{ok} ok / {failed} fail")
    return 0 if failed == 0 else 1


def _dp_apply_parse(text: str) -> tuple[dict, list[str]]:
    """Parse the sign-off header (research D5-Q4; gate regex in spec §7.2).

    Only whole-line `key: value` lines are accepted: the done gate matches the
    conclusion line with an anchored single-line regex (spec §7.2), so an
    inline comment would pass `apply` but fail the gate — rejected here instead.
    """
    errors: list[str] = []
    # Typed products are refused explicitly, not silently re-read as an
    # authority change. A dp-sign-key file (product_type: key-signoff) is a
    # different consumer contract; its finalize/continue/user-confirm words are
    # never an enable/disable instruction, even when it also carries a
    # conclusion line from the legacy vocabulary.
    typed = re.search(r"(?m)^product_type:\s*(.*?)\s*$", text)
    if typed is not None:
        product = typed.group(1)
        errors.append(
            f"this file is the typed product {product!r} (key sign-off), not an "
            "authority-change sign-off; `mw decide dp apply` refuses it"
            if product == decision_signoff_result.PRODUCT_TYPE
            else "this file carries a typed product line; `mw decide dp apply` "
            "only consumes an authority-change markdown sign-off"
        )
        return {"conclusion": None, "promote": [], "demote": [], "p0-open": []}, errors
    raw: dict[str, str] = {}
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.rstrip()
        if not stripped:
            continue
        match = re.match(r"^(conclusion|promote|demote|p0-open)(\s*):\s*(.*)$", stripped)
        if match is None:
            continue
        key = match.group(1)
        if match.group(2):
            # The done gate regex is anchored on `key:`, so `key : value` would
            # pass here and fail the gate: refuse it instead.
            errors.append(f"line {lineno}: '{key}:' must not have whitespace before the colon")
            continue
        value = match.group(3).strip()
        if key in raw:
            errors.append(f"line {lineno}: duplicate '{key}:' line")
            continue
        raw[key] = value
    conclusion = raw.get("conclusion")
    if conclusion is None:
        errors.append("missing 'conclusion:' (continue|narrow|revoke)")
    elif conclusion == "finalize":
        errors.append(
            "'finalize' is the dp-sign-key sign-off word, not an authority change; "
            "`mw decide dp apply` accepts only continue|narrow|revoke"
        )
    elif conclusion not in _DP_SIGN_CONCLUSIONS:
        errors.append(f"invalid conclusion {conclusion!r} (continue|narrow|revoke)")
    lists: dict[str, list[str]] = {}
    for key in _DP_SIGN_LIST_KEYS + ("p0-open",):
        value = raw.get(key, "-")
        if value in ("", "-"):
            lists[key] = []
            continue
        ids = [item.strip() for item in value.split(",")]
        if any(not item for item in ids):
            errors.append(f"'{key}:' has an empty dp id (use '-' for none)")
        ids = [item for item in ids if item]
        if len(set(ids)) != len(ids):
            errors.append(f"'{key}:' lists a dp id twice")
        for dp_id in ids:
            point, err = _dp_registry_point(dp_id)
            if err:
                errors.append(f"'{key}:' {err}")
                continue
            if key == "p0-open" and point.tier != "P0":
                errors.append(f"'p0-open:' {dp_id} is {point.tier}, not P0")
        lists[key] = ids
    for dp_id in sorted(set(lists.get("promote", [])) & set(lists.get("demote", []))):
        errors.append(f"{dp_id} cannot be both promoted and demoted")
    return {"conclusion": conclusion, **lists}, errors


def _dp_sign_key(path: pathlib.Path) -> str:
    """Best-effort key from `<key>/evidence/review/sign-final.md` (else "")."""
    parts = path.resolve().parts
    if len(parts) >= 4 and parts[-3:-1] == ("evidence", "review"):
        return parts[-4]
    return ""


def _dp_p0_open_ids(config: decision_points.PointsConfig) -> list[str]:
    """The P0 points that are enabled right now (spec §7.2 / AC-009)."""
    return sorted(
        point.id
        for point in decision_points.DP_REGISTRY
        if point.tier == "P0" and config.effective(point).enabled
    )


def _dp_apply_check_p0_open(
    payload: dict, config: decision_points.PointsConfig
) -> list[str]:
    """`p0-open:` must equal the currently open P0 set exactly (AC-009)."""
    current = _dp_p0_open_ids(config)
    signed = sorted(set(payload["p0-open"]))
    errors: list[str] = []
    missing = [dp_id for dp_id in current if dp_id not in signed]
    extra = [dp_id for dp_id in signed if dp_id not in current]
    if missing:
        errors.append(
            "'p0-open:' is missing open P0 dp(s): "
            f"{', '.join(missing)} (list every open P0, or close it first)"
        )
    if extra:
        errors.append(
            "'p0-open:' lists dp(s) that are not open P0: "
            f"{', '.join(extra)} (current open P0: {', '.join(current) or '-'})"
        )
    return errors


def _dp_apply_plan(
    payload: dict, config: decision_points.PointsConfig
) -> tuple[dict[str, bool], list[str]]:
    """Resolve the signed verdict into `dp id -> target enabled` (pure).

    `continue` applies the signed promote/demote delta; `narrow` only narrows
    (a promote there is a contradiction and is refused, never silently
    dropped); `revoke` disables every currently enabled dp. A P0 dp is never
    opened here — that is the `--i-understand-p0` human confirmation (AC-002).
    """
    conclusion = payload["conclusion"]
    errors: list[str] = []
    if conclusion in ("narrow", "revoke") and payload["promote"]:
        errors.append(
            f"conclusion '{conclusion}' must not promote (widening); "
            "use a 'continue' sign-off for added authority"
        )
    targets: dict[str, bool] = {}
    for dp_id in payload["promote"]:
        point = decision_points.get_decision_point(dp_id)
        if point.tier == "P0":
            errors.append(
                f"sign-off cannot open P0 {dp_id}; run "
                f"`mw decide dp on {dp_id} --i-understand-p0` by hand"
            )
            continue
        targets[dp_id] = True
    for dp_id in payload["demote"]:
        targets[dp_id] = False
    if conclusion == "revoke":
        for point in decision_points.DP_REGISTRY:
            if config.effective(point).enabled:
                targets.setdefault(point.id, False)
    return targets, errors


def _dp_apply_rows(
    payload: dict, config: decision_points.PointsConfig, targets: dict[str, bool]
) -> list[tuple[str, str]]:
    """One `(dp, change)` audit row per affected dp (D-006: expanded per dp).

    A verdict that changes nothing still has to be auditable (AC-009: all three
    conclusions produce `authority-change` rows), so it records the authorities
    it keeps; only an all-off table falls back to the first registered dp.
    """
    rows = [
        (dp_id, f"{'enable' if enabled else 'disable'} {dp_id}")
        for dp_id, enabled in sorted(targets.items())
    ]
    if rows:
        return rows
    for point in decision_points.DP_REGISTRY:
        if config.effective(point).enabled:
            rows.append((point.id, f"keep {point.id} enabled"))
    if not rows:
        anchor = decision_points.DP_REGISTRY[0].id
        rows.append((anchor, f"signoff {payload['conclusion']}: no decision point is enabled"))
    return rows


def _dp_apply(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """Validated sign-off → ONE critical section → atomic table write (Q4).

    Order inside the lock: re-read the table (TOCTOU), re-check the P0 set,
    append the `authority-change` rows, then replace the table through the
    shared P-003 protocol. Nothing is written until every check passed.
    """
    env_hits = [name for name in _DP_AGENT_ENV_VARS if os.environ.get(name)]
    if env_hits:
        print(
            "[mw decide dp apply] refusing inside an agent session "
            f"({', '.join(env_hits)} set); a human must run the sign-off",
            file=sys.stderr,
        )
        return 2
    path = pathlib.Path(args.sign_file)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"[mw decide dp apply] cannot read {path}: {exc}", file=sys.stderr)
        return 2
    payload, errors = _dp_apply_parse(text)
    if errors:
        for error in errors:
            print(f"[mw decide dp apply] {error}", file=sys.stderr)
        print("[mw decide dp apply] nothing was written", file=sys.stderr)
        return 2

    key = _dp_sign_key(path)
    table = _dp_table_path(project_dir)
    by = f"signoff:{payload['conclusion']}"
    decision_points.clear_points_config_cache()
    errors = _dp_apply_check_p0_open(payload, decision_points.load_points_config(project_dir))
    if errors:
        for error in errors:
            print(f"[mw decide dp apply] {error}", file=sys.stderr)
        print("[mw decide dp apply] nothing was written", file=sys.stderr)
        return 2

    table.parent.mkdir(parents=True, exist_ok=True)
    lock_path = table.with_name(table.name + ".lock")
    try:
        mw_common.acquire_lock(lock_path)
    except RuntimeError as exc:
        print(f"[mw decide dp apply] cannot lock {lock_path}: {exc}", file=sys.stderr)
        print("[mw decide dp apply] nothing was written", file=sys.stderr)
        return 2
    try:
        raw, err = _dp_load_raw(table)
        if err:
            print(f"[mw decide dp apply] {err}", file=sys.stderr)
            print("[mw decide dp apply] nothing was written", file=sys.stderr)
            return 2
        # (a) TOCTOU: the pre-check above ran outside the lock — re-read and
        # re-validate the open-P0 set against the state we are about to write.
        decision_points.clear_points_config_cache()
        config = decision_points.load_points_config(project_dir)
        errors = _dp_apply_check_p0_open(payload, config)
        if errors:
            for error in errors:
                print(f"[mw decide dp apply] {error}", file=sys.stderr)
            print("[mw decide dp apply] nothing was written", file=sys.stderr)
            return 2
        targets, errors = _dp_apply_plan(payload, config)
        if errors:
            for error in errors:
                print(f"[mw decide dp apply] {error}", file=sys.stderr)
            print("[mw decide dp apply] nothing was written", file=sys.stderr)
            return 2
        changed: list[str] = []
        for dp_id in sorted(targets):
            point, err = _dp_registry_point(dp_id)
            if point is None:
                print(f"[mw decide dp apply] {err}", file=sys.stderr)
                print("[mw decide dp apply] nothing was written", file=sys.stderr)
                return 2
            row, err = _dp_ensure_row(raw, point)
            if row is None:
                print(f"[mw decide dp apply] {err}", file=sys.stderr)
                print("[mw decide dp apply] nothing was written", file=sys.stderr)
                return 2
            if row.get("enabled") is not targets[dp_id]:
                row["enabled"] = targets[dp_id]
                changed.append(dp_id)
        by = f"signoff:{payload['conclusion']}"
        raw["updated_by"] = by
        raw["updated_at"] = _dp_now()
        config_sha = hashlib.sha256(
            (json.dumps(raw, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        ).hexdigest()
        ts = _dp_now()
        audit_rows = _dp_apply_rows(payload, config, targets)
        # (b) audit rows first (design Q4 step 2b), then (c) the table write.
        try:
            for dp_id, change in audit_rows:
                _dp_append_authority_change(
                    project_dir,
                    dp_id,
                    by=by,
                    change=change,
                    config_sha=config_sha,
                    key=key,
                    conclusion=payload["conclusion"],
                    trigger_id=f"signoff@{key}@{ts}",
                    strict=True,
                )
        except (decide_archive.DecisionArchiveError, OSError) as exc:
            print(
                f"[mw decide dp apply] authority-change append failed ({exc}); "
                "nothing was written",
                file=sys.stderr,
            )
            return 2
        try:
            _dp_write_raw(table, raw, lock=False)
        except (OSError, RuntimeError) as exc:
            print(
                f"[mw decide dp apply] the authority-change rows are written but the "
                f"table write failed: {exc}",
                file=sys.stderr,
            )
            return 2
    finally:
        mw_common.release_lock(lock_path)

    print(f"apply: {path}")
    print(f"  conclusion: {payload['conclusion']} (by={by}, key={key or '-'})")
    print(f"  p0-open: {', '.join(payload['p0-open']) or '-'}")
    print(f"wrote {table}: {len(changed)} row(s) changed (sha256={config_sha[:16]})")
    for dp_id, change in audit_rows:
        print(f"  {change}")
    print(
        f"authority-change: {len(audit_rows)} row(s) -> "
        f"{pathlib.Path(project_dir) / decision_points.DECISIONS_RELATIVE_PATH}"
    )
    return 0


# ── Subcommand: decide report (mw-decision-substitution T-09, D-020/AC-008) ──
#
# The phase review is a pure read of `decisions.jsonl`: fold by decision_id, count
# the outcomes, and render a human table. It is NOT a gate (spec §7.1 `判据表` is
# 参考 only); the done gate only checks that the sign-off file exists.

_REPORT_MIN_N = 5
_REPORT_OVERRIDE_RATE = 0.15
#: Sliding window for the override-rate trigger (spec §7.3).
_REPORT_WINDOW = 30
_REPORT_Z = 1.96
#: Fold notes that are the explicit "cannot correlate" registrations (spec §6.2).
_REPORT_UNLINKED_NOTES = frozenset({"composite", "lost", "deferred-to-human"})
_REPORT_SETTLED = ("ok", "rework", "rollback")
_REPORT_OUTCOMES = ("ok", "rework", "rollback", "inconclusive", "pending")


def _wilson_lower_bound(hits: int, n: int, z: float = _REPORT_Z) -> float | None:
    """Wilson 95% lower bound of a proportion (RQ-5); None for an empty sample.

    `agreement` is a small sample, so the plain ratio overstates confidence;
    the bound is what the report shows next to the raw rate.
    """
    if n <= 0:
        return None
    hits = max(0, min(hits, n))
    phat = hits / n
    denom = 1.0 + (z * z) / n
    centre = phat + (z * z) / (2.0 * n)
    margin = z * ((phat * (1.0 - phat) / n + (z * z) / (4.0 * n * n)) ** 0.5)
    return max(0.0, (centre - margin) / denom)


def _decide_report_groups(
    project_dir: pathlib.Path, key: str | None
) -> tuple[pathlib.Path, decide_archive.FoldResult, list[decide_archive.FoldedDecision]]:
    """Read + fold the archive; optionally keep one key's rows (plus project rows)."""
    path = pathlib.Path(project_dir) / decision_points.DECISIONS_RELATIVE_PATH
    rows = [row for _lineno, row in decide_archive.iter_rows(path)]
    folded = decide_archive.fold(rows)
    groups = list(folded.groups.values())
    if key:
        groups = [group for group in groups if group.key in (key, "", None)]
    groups.sort(key=lambda group: group.decision_id)
    return path, folded, groups


def _decide_report_metrics(
    groups: list[decide_archive.FoldedDecision], stats: decide_archive.FoldStats
) -> dict:
    """Aggregate the fold into the report numbers (pure over the folded view)."""
    outcomes: dict[str, int] = {name: 0 for name in _REPORT_OUTCOMES}
    decided = acted = escalated = overrides = 0
    nc_raw = nc_human = 0
    per_dp: dict[str, dict] = {}
    unlinked: list[str] = []
    for group in groups:
        outcome = group.outcome if group.outcome in outcomes else "pending"
        outcomes[outcome] += 1
        dp_id = str(group.dp)
        bucket = per_dp.setdefault(
            dp_id,
            {"decisions": 0, "settled": 0, "override": 0, "window": []},
        )
        bucket["decisions"] += 1
        if outcome in _REPORT_SETTLED:
            bucket["settled"] += 1
        if group.human_override:
            bucket["override"] += 1
            overrides += 1
        base = group.base
        seq = base.get("seq") if base is not None else None
        bucket["window"].append((seq if isinstance(seq, int) else 0, group.human_override))
        if base is not None:
            decided += 1
            if base.get("acted") is True:
                acted += 1
            escalated_here = base.get("authority") == "human" or bool(base.get("escalated_reason"))
            if escalated_here:
                escalated += 1
            if dp_id == "dp3-worker-clarify":
                nc_raw += 1
                if escalated_here:
                    nc_human += 1
        if base is not None and group.task_key is None and dp_id == "dp1-dispatch-type":
            unlinked.append(f"{group.decision_id}: PM-local decision (task_key=null)")
        if group.note in _REPORT_UNLINKED_NOTES:
            unlinked.append(f"{group.decision_id}: note={group.note}")
    n = sum(outcomes[name] for name in _REPORT_SETTLED)
    agree = n - sum(
        1 for group in groups if group.outcome in _REPORT_SETTLED and group.human_override
    )
    windows: dict[str, dict[str, int]] = {}
    for dp_id, bucket in per_dp.items():
        recent = sorted(bucket.pop("window"))[-_REPORT_WINDOW:]
        windows[dp_id] = {
            "n": len(recent),
            "override": sum(1 for _seq, flipped in recent if flipped),
        }
        bucket["window_n"] = windows[dp_id]["n"]
        bucket["window_override"] = windows[dp_id]["override"]
    return {
        "groups": len(groups),
        "rows": stats.parsed,
        "decided": decided,
        "acted": acted,
        "escalated": escalated,
        "outcomes": outcomes,
        "n": n,
        "override": overrides,
        "override_rate": (overrides / decided) if decided else None,
        "agree_wilson_lb": _wilson_lower_bound(agree, n),
        "nc_raw": nc_raw,
        "nc_human": nc_human,
        "per_dp": per_dp,
        "windows": windows,
        "unlinked": unlinked,
        "chain_breaks": stats.chain_breaks + stats.seq_breaks,
        "skipped_rows": stats.skipped_unparsable + stats.skipped_non_dict,
    }


def _decide_report_suggest(metrics: dict) -> list[str]:
    """The machine-readable `suggest:` line(s), spec §7.3 / design Q3 format.

    One direction per line: `suggest: disable <dp>[, <dp>]*, N=<n> override=<n>`.
    The rate is computed over the dp's last `_REPORT_WINDOW` decisions (spec
    §7.3 sliding window) and below the minimum sample the report refuses to
    conclude (§7.1)."""
    if metrics["n"] < _REPORT_MIN_N:
        return [
            f"suggest: none (N={metrics['n']} < {_REPORT_MIN_N}, 数据不足，不结论)"
        ]
    hits = [
        (dp_id, window["n"], window["override"])
        for dp_id, window in sorted(metrics["windows"].items())
        if window["n"] >= _REPORT_MIN_N
        and window["override"] / window["n"] > _REPORT_OVERRIDE_RATE
    ]
    if not hits:
        return [f"suggest: none (N={metrics['n']}, no threshold hit)"]
    dp_ids = ", ".join(dp_id for dp_id, _n, _override in hits)
    n = sum(n for _dp_id, n, _override in hits)
    override = sum(override for _dp_id, _n, override in hits)
    return [f"suggest: disable {dp_ids}, N={n} override={override}"]


def _decide_report_markdown(
    *,
    key: str,
    phase: str,
    archive: pathlib.Path,
    metrics: dict,
    suggestions: list[str],
    groups: list[decide_archive.FoldedDecision],
    generated_at: str,
) -> str:
    """Render the review markdown (概览/判据表/逐决策/分歧样例/suggest/无法关联)."""
    insufficient = metrics["n"] < _REPORT_MIN_N
    rate = metrics["override_rate"]
    lb = metrics["agree_wilson_lb"]
    lines = [
        f"# Decision Review — {key or 'project'} {phase}",
        "",
        f"> 机器生成（`mw decide report`），数据源 `{archive}`，只读 fold，**不作门控**。",
        f"> generated_at: {generated_at}",
        "",
        "## 概览",
        "",
        "| 指标 | 值 |",
        "| --- | --- |",
        f"| N（有效 settle，剔 inconclusive/pending） | {metrics['n']} |",
        f"| decision groups / 档案行 | {metrics['groups']} / {metrics['rows']} |",
        f"| 已决策 / 自动生效(acted) / 上抛人 | {metrics['decided']} / {metrics['acted']} / {metrics['escalated']} |",
        f"| override | {metrics['override']}（rate={_pct(rate)}） |",
        f"| 一致率 Wilson 95% 下界 | {_pct(lb)} |",
        f"| nc_raw / nc_human（dp3） | {metrics['nc_raw']} / {metrics['nc_human']} |",
        f"| 链断裂 / 跳过行 | {metrics['chain_breaks']} / {metrics['skipped_rows']} |",
        "",
        "outcomes: "
        + ", ".join(f"{name}={count}" for name, count in metrics["outcomes"].items()),
        "",
    ]
    if insufficient:
        lines += [
            f"**数据不足，不结论**（N={metrics['n']} < {_REPORT_MIN_N}）：以下内容仅供观察，不构成调整依据。",
            "",
        ]
    lines += [
        "## 判据表",
        "",
        "| decision_id | dp | answer | confidence | mode | acted | outcome | override |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for group in groups:
        base = group.base
        if base is None:
            lines.append(
                f"| {group.decision_id} | {group.dp} | (无 decide 行) | - | - | - | "
                f"{group.outcome} | {'yes' if group.human_override else 'no'} |"
            )
            continue
        answer = "-"
        if isinstance(base.get("answer"), dict) and base.get("answer"):
            answer = "; ".join(
                f"{qid}={entry.get('value') if isinstance(entry, dict) else entry}"
                for qid, entry in base["answer"].items()
            )
        elif not base.get("available", True):
            answer = f"escalated:{base.get('reason') or base.get('escalated_reason') or '-'}"
        confidence = base.get("confidence")
        lines.append(
            f"| {group.decision_id} | {group.dp} | {_cell(answer)} | "
            f"{_cell(confidence if confidence is not None else '-')} | "
            f"{base.get('mode') or '-'} | {'yes' if base.get('acted') else 'no'} | "
            f"{group.outcome} | {'yes' if group.human_override else 'no'} |"
        )
    lines += ["", "## 逐决策", ""]
    for group in groups:
        lines.append(f"### {group.decision_id}")
        base = group.base
        if base is None:
            lines.append("- decide: （缺失，孤立的 override/settle 行）")
        else:
            lines.append(
                f"- decide: ts={base.get('ts')} available={base.get('available')} "
                f"authority={base.get('authority')} acted={base.get('acted')} "
                f"mode={base.get('mode') or '-'}"
            )
            if base.get("escalated_reason"):
                lines.append(f"- escalated_reason: {base.get('escalated_reason')}")
            if base.get("actual_action"):
                lines.append(f"- actual_action: {base.get('actual_action')}")
        lines.append(
            f"- outcome: {group.outcome} (settled_by={group.settled_by or '-'})"
        )
        if group.note:
            lines.append(f"- note: {group.note}")
        if group.human_override:
            lines.append(
                f"- override: by={group.override_by or '-'} reason={group.override_reason or '-'}"
            )
        lines.append("")
    lines += ["## 分歧样例", ""]
    disagreements = [
        group
        for group in groups
        if group.human_override
        or group.outcome == "rollback"
        or (group.authority_last is not None and str(group.authority_last.get("by", "")).startswith("human"))
    ]
    if not disagreements:
        lines += ["- （无 override / rollback / 人工授权变更）", ""]
    for group in disagreements:
        base = group.base
        jev = "-"
        if base is not None and isinstance(base.get("answer"), dict):
            jev = "; ".join(
                f"{qid}={entry.get('value') if isinstance(entry, dict) else entry}"
                for qid, entry in base["answer"].items()
            )
        human = group.override_reason or (
            group.authority_last.get("change") if group.authority_last is not None else None
        )
        if group.human_override:
            human_action = f"override（{group.override_by or 'human'}）"
        elif group.outcome != "pending":
            human_action = group.outcome
        else:
            human_action = human or "-"
        lines += [
            f"- {group.decision_id}: jev 答 {_cell(jev)}；人做 {_cell(human_action)}；"
            f"理由 {_cell(group.override_reason or human or '-')}",
            "",
        ]
    lines += ["## 候选调整", ""]
    lines += suggestions
    lines += ["", "## 无法关联项", ""]
    if metrics["unlinked"]:
        lines += [f"- {item}" for item in metrics["unlinked"]]
    else:
        lines.append("- （无显式登记的无法关联项）")
    lines.append("")
    return "\n".join(lines)


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:.1f}%"


def _cell(value: object) -> str:
    text = "-" if value is None else str(value)
    return text.replace("|", "\\|").replace("\n", " ")


def _decide_report(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw decide report [--key K] [--phase P] [--write] [--json]` (AC-008).

    Exit 0 even for an empty archive (`N<5` → "数据不足，不结论"); only an
    unreadable archive or a `--write` without `--key` is exit 2.
    """
    key = getattr(args, "key", None) or ""
    phase = str(getattr(args, "phase", None) or "final").strip() or "final"
    try:
        archive, folded, groups = _decide_report_groups(project_dir, key or None)
    except decide_archive.DecisionArchiveError as exc:
        print(f"[mw decide report] {exc}", file=sys.stderr)
        return 2
    metrics = _decide_report_metrics(groups, folded.stats)
    suggestions = _decide_report_suggest(metrics)
    generated_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    markdown = _decide_report_markdown(
        key=key,
        phase=phase,
        archive=archive,
        metrics=metrics,
        suggestions=suggestions,
        groups=groups,
        generated_at=generated_at,
    )
    report_path: pathlib.Path | None = None
    if getattr(args, "write", False):
        if not key:
            print("[mw decide report] --write needs --key <key>", file=sys.stderr)
            return 2
        report_dir = (
            pathlib.Path(project_dir) / ".agenticdoc" / key / "evidence" / "review"
        )
        report_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M")
        report_path = report_dir / f"decision-review-{phase}-{stamp}.md"
        report_path.write_text(markdown, encoding="utf-8", newline="\n")
    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    "archive": str(archive),
                    "key": key or None,
                    "phase": phase,
                    "generated_at": generated_at,
                    "insufficient_data": metrics["n"] < _REPORT_MIN_N,
                    "metrics": metrics,
                    "suggestions": suggestions,
                    "report_path": str(report_path) if report_path else None,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    rate = metrics["override_rate"]
    print(f"report: {archive} (key={key or '-'} phase={phase})")
    print(
        f"  groups={metrics['groups']} rows={metrics['rows']} N={metrics['n']} "
        + " ".join(f"{name}={count}" for name, count in metrics["outcomes"].items())
    )
    print(
        f"  acted={metrics['acted']}/{metrics['decided']} "
        f"escalated={metrics['escalated']}/{metrics['decided']} "
        f"override={metrics['override']} (rate={_pct(rate)}) "
        f"agree_lb95={_pct(metrics['agree_wilson_lb'])} "
        f"nc_raw={metrics['nc_raw']} nc_human={metrics['nc_human']}"
    )
    for dp_id, bucket in sorted(metrics["per_dp"].items()):
        print(
            f"  {dp_id:<26} decisions={bucket['decisions']:<3} "
            f"settled={bucket['settled']:<3} override={bucket['override']}"
        )
    if metrics["n"] < _REPORT_MIN_N:
        print(f"  数据不足，不结论 (N={metrics['n']} < {_REPORT_MIN_N})")
    for line in suggestions:
        print(f"  {line}")
    if report_path is not None:
        print(f"wrote {report_path}")
    return 0


def _decide_sign_key(
    args: argparse.Namespace, project_dir: pathlib.Path
) -> tuple[pathlib.Path, str, str | None]:
    """Resolve ``(key_dir, key, error)`` for `mw decide sign` (FIX-P a).

    ``--key`` wins; otherwise the key is the directory itself when it sits
    directly under ``.agenticdoc`` (so `--project .agenticdoc/<key>` needs no
    extra flag). Anything else refuses instead of guessing a key.
    """
    key = getattr(args, "key_pos", None) or getattr(args, "key", None)
    if key:
        return decide_signoff.key_dir(project_dir, key), key, None
    if project_dir.parent.name == ".agenticdoc":
        return project_dir, project_dir.name, None
    return (
        project_dir,
        "",
        "cannot infer the key: pass --key <key> or --project .agenticdoc/<key>",
    )


def _decide_sign_claim(key_dir_path: pathlib.Path) -> str:
    """The key's claim id (``pm-state.md`` ``- Claim-Id:``), else ``-``."""
    pm_state = key_dir_path / "pm-state.md"
    if not pm_state.is_file():
        return "-"
    try:
        text = pm_state.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "-"
    match = re.search(r"^- Claim-Id:\s*(.+?)\s*$", text, flags=re.MULTILINE)
    return match.group(1) if match else "-"


def _decide_sign_anchor_dp(
    project_dir: pathlib.Path, facts: decide_signoff.SignoffFacts
) -> str:
    """The dp an authority-change row is filed under (no dp changes here).

    Same fallback ladder as `dp apply`: a dp that actually decided, else the
    first enabled dp, else the first registered one — never an invented id.
    """
    for row in facts.rows:
        dp_id = row.get("dp")
        if isinstance(dp_id, str) and dp_id:
            return dp_id
    config = decision_points.load_points_config(project_dir)
    for point in decision_points.DP_REGISTRY:
        if config.effective(point).enabled:
            return point.id
    return decision_points.DP_REGISTRY[0].id


def _decide_sign_summary(
    facts: decide_signoff.SignoffFacts,
    key: str,
    conclusion: str | None,
    allow_empty: bool,
) -> list[str]:
    """Human summary + the machine-line draft (nothing is written)."""
    lines = [
        f"sign: key={key or '-'} archive={facts.archive}",
        f"  counted_rows={len(facts.rows)} available={facts.n_available} "
        f"acted={facts.n_acted} escalated={facts.n_escalated} "
        f"chain_ok={str(facts.chain_ok).lower()}",
        f"  rows_sha256={facts.sha256}",
    ]
    engines = ", ".join(f"{name}={count}" for name, count in facts.engines.items())
    lines.append(f"  engines: {engines or '-'}")
    by_dp: dict[str, list[dict]] = {}
    for row in facts.rows:
        by_dp.setdefault(str(row.get("dp") or "-"), []).append(row)
    for dp_id, group in sorted(by_dp.items()):
        lines.append(
            f"  dp {dp_id}: rows={len(group)} "
            f"available={sum(1 for r in group if r.get('available') is True)} "
            f"acted={sum(1 for r in group if r.get('acted') is True)} "
            f"escalated={sum(1 for r in group if r.get('escalated_reason') is not None)}"
        )
    escalated: dict[str, int] = {}
    for row in facts.rows:
        reason = row.get("escalated_reason")
        if isinstance(reason, str) and reason:
            escalated[reason] = escalated.get(reason, 0) + 1
    if escalated:
        lines.append(
            "  escalated_reason: "
            + ", ".join(f"{name}={count}" for name, count in sorted(escalated.items()))
        )
    lines.append(f"  p0-open: {', '.join(facts.p0_open) or '-'} ({facts.p0_source})")
    for name, found in _decide_sign_verdicts(facts, allow_empty).items():
        detail = "ok" if found["ok"] else f"REFUSED ({len(found['problems'])} problem(s))"
        lines.append(f"  verdict {name}: {detail}")
        for problem in found["problems"]:
            lines.append(f"    - {problem}")
    lines.append("  machine lines (draft):")
    lines.append(f"    conclusion: {conclusion or '<continue|narrow|revoke>'}")
    lines.append(f"    counted_rows: {len(facts.rows)}")
    lines.append(f"    rows_sha256: {facts.sha256}")
    lines.append(f"    engine: {'/'.join(decide_signoff.TRUE_ENGINE)}")
    return lines


def _decide_sign_mode(args: argparse.Namespace) -> tuple[str | None, str | None]:
    """``(signoff mode flag, error)`` for `mw decide sign --auto/--disable`."""
    auto = bool(getattr(args, "auto", False))
    disable = bool(getattr(args, "disable", False))
    if auto and disable:
        return None, "--auto and --disable are mutually exclusive"
    if auto:
        return decision.SIGNOFF_AUTO, None
    if disable:
        return decision.SIGNOFF_DISABLE, None
    return None, None


def _decide_sign_persist_mode(
    control_dir: pathlib.Path, mode: str, *, dry_run: bool, as_json: bool
) -> int:
    """Persist ``signoff`` into ``.mw/decide.json`` (spec §15 AC-023).

    Same read-modify-write shape as `mw decide set`: the merged document is
    validated through the client's own parser before anything is written, the
    replace goes through the P-003 helper (temp + ``os.replace`` under the lock),
    and ``--dry-run`` only prints.
    """
    path = decision.decide_config_path(control_dir)
    raw: dict = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"[mw decide sign] existing {path} is not usable: {exc}", file=sys.stderr)
            return 2
        if not isinstance(loaded, dict):
            print(f"[mw decide sign] existing {path} is not a JSON object", file=sys.stderr)
            return 2
        raw = loaded
    raw["signoff"] = mode
    _cfg, validation_error = decision.DecisionConfig.from_dict(
        raw, project_root=control_dir
    )
    if validation_error:
        print(f"[mw decide sign] {validation_error}", file=sys.stderr)
        return 2
    if not dry_run:
        try:
            _decide_write_config(path, raw)
        except (OSError, RuntimeError) as exc:
            print(f"[mw decide sign] cannot write {path}: {exc}", file=sys.stderr)
            return 2
    if as_json:
        print(
            json.dumps(
                {"path": str(path), "signoff": mode, "written": not dry_run},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    print(f"signoff: {mode} ({'would write' if dry_run else 'wrote'} {path})")
    return 0


def _decide_sign_verdicts(
    facts: decide_signoff.SignoffFacts, allow_empty: bool
) -> dict[str, dict]:
    """Every conclusion's ``{ok, problems}`` (shared by preview and ``--dry-run``).

    ``--allow-empty`` only widens ``continue`` (``narrow`` / ``revoke`` only need
    the hash chain), so the pre-judge a caller makes here is exactly the gate's.
    """
    verdicts: dict[str, dict] = {}
    for name in decide_signoff.CONCLUSIONS:
        ok, problems = decide_signoff.verdict(
            facts, name, allow_empty=allow_empty and name == "continue"
        )
        verdicts[name] = {"ok": ok, "problems": list(problems)}
    return verdicts


def _decide_sign_preview(
    facts: decide_signoff.SignoffFacts,
    key: str,
    allow_empty: bool,
    as_json: bool,
    *,
    note: str | None = None,
) -> int:
    """The read-only preview (summary + machine-line draft, exit 0, no write)."""
    if as_json:
        # Previews carry every conclusion's verdict so a window can refuse
        # before spending a decision-model call.
        print(
            json.dumps(
                {
                    "conclusion": None,
                    "ok": None,
                    "problems": [],
                    "facts": facts.as_dict(),
                    "path": None,
                    "verdicts": _decide_sign_verdicts(facts, allow_empty),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if note:
        print(f"  {note}")
    for line in _decide_sign_summary(facts, key, None, allow_empty):
        print(line)
    return 0


_DECIDE_LIFECYCLE_KEYS = frozenset(
    {
        "meta",
        "decision_id",
        "dp",
        "stage",
        "action",
        "outcome",
        "reason",
        "answer",
        "result",
        "evidence_path",
        "evidence_sha256",
        "event_id",
        "task_after",
    }
)


def _decide_pm_receipt(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    payload, error = _decide_read_envelope_json(args)
    if error or not isinstance(payload, dict):
        _decide_print(decision_receipts.reply(
            {"decision_id": None, "stage": None}, "refused", action="repair-receipt", field="arguments",
            code="invalid-field", instruction="Submit one receipt argument object.",
        ), True)
        return 2
    control = _decide_control_root(project_dir)
    binding = argparse.Namespace(key=args.key, initiator_role="pm", task_key=None)

    def authorized() -> bool:
        if _ap_projection.key_name_refusal(args.key):
            return False
        try:
            rows = _ap_projection.strict_rows_from_bytes((control / ".agenticdoc" / "_index.parallel").read_bytes())
        except (OSError, _ap_projection.ActiveProjectionError):
            return False
        key = _ap_projection.normalize_key(args.key)
        matches = [row for row in rows if _ap_projection.normalize_key(row["key"]) == key]
        if len(matches) != 1 or matches[0]["phase"].lower() == "done":
            return False
        role, _, _ = _decide_actor_binding(control, binding)
        return role == "pm"

    if not authorized():
        _decide_print(decision_receipts.binding_refusal({"decision_id": None, "stage": None}), True)
        return 2
    cfg = _decide_config_snapshot(project_dir)
    try:
        store = _decide_lifecycle_store(control, cfg, decision.credential_snapshot(cfg))
        result = decision_receipts.operate(control, store, args.key, payload, authorized)
    except (OSError, ValueError):
        result = decision_receipts.reconcile({"decision_id": None, "stage": None}, "ledger-unconfirmed")
    _decide_print(result, True)
    return 0


def _decide_lifecycle(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw decide lifecycle --stdin`: the single feedback write face (T02).

    The command records exactly the requested stage. ``consumed`` is a receipt
    only: nothing is executed, completed or signed by this command, and no
    stage is inferred from another. Unknown fields/values are refused before
    any write and never echoed (they may be known secrets).
    """
    as_json = bool(getattr(args, "json", False))
    payload, err = _decide_read_envelope_json(args)
    if err:
        print(f"[mw decide lifecycle] {err}", file=sys.stderr)
        return 2
    assert payload is not None
    unknown = [name for name in payload if name not in _DECIDE_LIFECYCLE_KEYS]
    if unknown:
        _decide_print(
            {
                "status": "refused",
                "recorded": False,
                "error_class": "input",
                "error_recorded": None,
                "error": f"request carries {len(unknown)} unknown field(s)",
            },
            as_json,
        )
        return 2
    missing = [
        name for name in ("meta", "decision_id", "dp", "stage") if name not in payload
    ]
    if missing:
        _decide_print(
            {
                "status": "refused",
                "recorded": False,
                "error_class": "input",
                "error_recorded": None,
                "error": f"request is missing {', '.join(missing)}",
            },
            as_json,
        )
        return 2
    meta, err = _decide_meta_from_payload(payload["meta"])
    if err:
        _decide_print(
            {
                "status": "refused",
                "recorded": False,
                "error_class": "input",
                "error_recorded": None,
                "error": err,
            },
            as_json,
        )
        return 2
    stage = payload["stage"]
    if stage not in decision_lifecycle.STAGES:
        _decide_print(
            {
                "status": "refused",
                "recorded": False,
                "error_class": "input",
                "error_recorded": None,
                "error": f"stage is not one of {decision_lifecycle.STAGES}",
            },
            as_json,
        )
        return 2
    decision_id = payload["decision_id"]
    dp = payload["dp"]
    # Active identity first: feedback for a retired id would append new history
    # to an old decision point, which AC-002 keeps read-only.
    if not isinstance(dp, str):
        _decide_print(
            {
                "status": "refused",
                "recorded": False,
                "error_class": "input",
                "error_recorded": None,
                "error": "dp must be a string decision point id",
            },
            as_json,
        )
        return 2
    try:
        decision_points.require_active_dp(dp)
    except decision.DecisionInputError as exc:
        _decide_print(
            {
                "status": "refused",
                "recorded": False,
                "error_class": "input",
                "error_recorded": None,
                "error": str(exc),
            },
            as_json,
        )
        return 2
    if payload.get("task_after") is not None and (stage not in ("executed", "settled") or meta.task_key is None):
        _decide_print({"status": "refused", "recorded": False, "error_class": "input", "error": "task_after requires an associated task and executed/settled stage"}, as_json)
        return 2

    cfg = _decide_config_snapshot(project_dir)
    credential_snapshot = decision.credential_snapshot(cfg)
    control_root = _decide_control_root(project_dir)
    try:
        store = _decide_lifecycle_store(control_root, cfg, credential_snapshot)
        common = dict(
            decision_id=decision_id,
            dp=dp,
            reason=payload.get("reason"),
            event_id=payload.get("event_id"),
        )
        try:
            task_after = payload.get("task_after")
            terminal_reachability = (
                dp == "dp-w-check-task" and isinstance(task_after, dict) and task_after.get("status") == "failed"
                and ((stage == "executed" and payload.get("action") == "record")
                     or (stage == "settled" and payload.get("outcome") == "ok"))
            )
            role, _reason, detail = _decide_actor_binding(
                project_dir, meta, terminal_reachability_id=decision_id if terminal_reachability else None,
            )
            if role is None:
                raise decision_lifecycle.LifecycleInputError(detail or "receipt actor is unbound")
            binding = dict(decision_id=decision_id, stage=stage, answer=payload.get("answer"),
                           event_id=payload.get("event_id"), required_choice="terminate" if terminal_reachability else None)
            decision_lifecycle.require_receipt_binding(store, meta, **binding)
            if stage == "consumed":
                result = decision_lifecycle.record_consumed(
                    store,
                    meta,
                    answer=payload.get("answer"),
                    **common,
                )
            elif stage == "executed":
                result = decision_lifecycle.record_executed(
                    store,
                    meta,
                    action=payload.get("action"),
                    result=payload.get("result"),
                    task_after=payload.get("task_after"),
                    **common,
                )
            elif stage == "settled":
                result = decision_lifecycle.record_settled(
                    store,
                    meta,
                    outcome=payload.get("outcome"),
                    task_after=payload.get("task_after"),
                    **common,
                )
            else:
                result = decision_lifecycle.record_signoff(
                    store,
                    meta,
                    evidence_path=payload.get("evidence_path"),
                    evidence_sha256=payload.get("evidence_sha256"),
                    snapshot_sha256=payload.get("snapshot_sha256"),
                    **common,
                )
            if result.duplicate:
                # The writer adds nothing on a duplicate. Recheck the now
                # recorded identity so a concurrent reuse cannot report success.
                decision_lifecycle.require_receipt_binding(store, meta, **binding)
        except decision_lifecycle.LifecycleInputError as exc:
            _decide_print(
                {
                    "stage": stage if stage in decision_lifecycle.STAGES else None,
                    "status": "refused",
                    "recorded": False,
                    "error_class": "input",
                    "error_recorded": None,
                    "error": str(exc),
                    "duplicate": False,
                },
                as_json,
            )
            return 2
    except (decision_lifecycle.LifecycleInputError, OSError) as exc:
        # A refused filter or an unusable sink is a *feedback* failure the caller
        # must see, never an unhandled traceback (the receipt stage returns this
        # JSON and the tool reports recorded=false).
        _decide_print(
            {
                "stage": stage,
                "status": "refused"
                if isinstance(exc, decision_lifecycle.LifecycleInputError)
                else "failed",
                "recorded": False,
                "error_class": "input"
                if isinstance(exc, decision_lifecycle.LifecycleInputError)
                else "io",
                "error_recorded": None,
                "error": type(exc).__name__,
            },
            as_json,
        )
        return 1
    _decide_print(
        {
            "stage": result.stage,
            "status": result.status,
            "recorded": result.recorded,
            "error_class": result.error_class,
            "error_recorded": result.error_recorded,
            "event_id": result.event_id,
            "duplicate": result.duplicate,
            "logical_id": meta.logical_id,
            "decision_id": decision_id,
            "line_bytes": result.line_bytes,
        },
        as_json,
    )
    return 0 if result.recorded else 1


def _decide_sign_validate(
    args: argparse.Namespace, key_dir_path: pathlib.Path, key: str
) -> int:
    """Read-only typed validator face (`--validate <file>`) for T25.

    The file is ``{material, current_evidence, expected_logical_id?,
    expected_snapshot?}``. It runs ``validate_key_signoff`` (the T22 read-only
    validator): no model, no credential, no write, no stage close and no second
    approval. The typed result is printed as JSON; exit 0 only when the result
    is a current, active ``finalize`` whose matter/evidence/record all match
    (``signs_key`` is true).
    """
    path = pathlib.Path(str(args.validate))
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"[mw decide sign] cannot read the validator input: {exc}", file=sys.stderr)
        return 2
    allowed = {
        "material",
        "current_evidence",
        "expected_logical_id",
        "expected_snapshot",
    }
    if not isinstance(raw, Mapping) or set(raw) - allowed:
        print(
            "[mw decide sign] validator input must be an object with material, "
            "current_evidence and optional expected ids only",
            file=sys.stderr,
        )
        return 2
    if "material" not in raw or "current_evidence" not in raw:
        print(
            "[mw decide sign] validator input needs material and current_evidence",
            file=sys.stderr,
        )
        return 2
    try:
        validation = decision_signoff_result.validate_key_signoff(
            key_dir_path,
            key,
            raw["material"],
            raw["current_evidence"],
            expected_logical_id=raw.get("expected_logical_id"),
            expected_snapshot=raw.get("expected_snapshot"),
        )
    except Exception as exc:  # noqa: BLE001 - an unreadable key dir is a refusal
        print(f"[mw decide sign] the validator refused: {exc}", file=sys.stderr)
        return 2
    payload = validation.as_dict()
    print(
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=None if getattr(args, "json", False) else 2,
            sort_keys=True,
        )
    )
    return 0 if validation.signs_key else 2


def _decide_sign_reviewed(
    args: argparse.Namespace, key_dir: pathlib.Path, key: str, envelope: dict,
) -> int:
    """Publish the official sign-off from current, reusable review evidence."""
    result = {"decision_source": "pm-evidence", "conclusion": "continue", "signoff_status": "refused"}
    try:
        if set(envelope) != {"decision_source", "review_task", "review_source"} or getattr(args, "retry_write", None):
            raise ValueError("expected a review task and an independent evidence source")
        if (os.environ.get("PI_WORKER_TASK") or "").strip():
            raise ValueError("a worker cannot publish key sign-off")
        status, record = decision_signoff_result.publish_reviewed_signoff(
            key_dir, key, envelope["review_task"], envelope["review_source"],
        )
        result.update(
            conclusion="finalize", signoff_status=status, logical_id=record["logical_id"],
            signoff_path=str(decision_signoff_result.signoff_path(key_dir)),
        )
    except (OSError, ValueError, RuntimeError) as exc:
        result["problems"] = [str(exc)]
        _decide_print(result, bool(args.json))
        return 2
    _decide_print(result, bool(args.json))
    return 0


def _decide_sign_local(
    args: argparse.Namespace, key_dir: pathlib.Path, key: str, envelope: dict,
) -> int:
    """Consume the authenticated PM channel at the official sign-off writer."""
    as_json = bool(getattr(args, "json", False))
    receipt: dict = {
        "decision_source": "pm-evidence", "conclusion": "continue",
        "signoff_status": "not-required", "second_approval": 0,
    }
    proof_id = envelope.get("proof_id")
    nonce = envelope.get("proof_nonce")
    reconcile = envelope.get("reconcile") is True
    expected_fields = {"decision_source", "proof_id", "proof_nonce"}
    if reconcile:
        expected_fields.add("reconcile")
    if (
        set(envelope) != expected_fields
        or getattr(args, "retry_write", None) is not None
        or not isinstance(proof_id, str)
        or not isinstance(nonce, str)
    ):
        receipt["problems"] = ["a private live PM proof is required"]
        _decide_print(receipt, as_json)
        return 2
    if (os.environ.get("PI_WORKER_TASK") or "").strip():
        receipt["problems"] = ["sign-off requires the live PM"]
        _decide_print(receipt, as_json)
        return 2
    read_proof = decision_signoff_result.read_local_signoff_proof
    try:
        with contract_guard.contract_publication_lock(key_dir):
            proof = read_proof(key_dir, key, proof_id, nonce)
            if proof is None:
                raise decision_signoff_result.SignoffResultError("current PM evidence attestation is unavailable")
            record = decision_signoff_result.capture_local_signoff(key_dir, key, proof_id, proof)
            target = decision_signoff_result.signoff_path(key_dir)
            decision_signoff_result.assert_safe_target(key_dir, target)
            snapshot = record["snapshot_sha256"]
            if reconcile:
                receipt["signoff_status"] = "effect-unknown"
                if (
                    proof.get("prepared_sha256") != snapshot
                    or not decision_signoff_result.local_signoff_matches_disk(key_dir, record)
                ):
                    raise decision_signoff_result.SignoffResultError("published sign-off cannot be reconciled with the live prepared snapshot")
                confirmation = read_proof(key_dir, key, proof_id, nonce, published_snapshot=snapshot)
                if confirmation is None or confirmation.get("publication_sha256") != snapshot:
                    raise decision_signoff_result.SignoffResultError("current PM sign-off reconciliation is unavailable")
                receipt.update(signoff_status="reconciled", logical_id=proof_id)
            elif target.exists():
                existing = decision_signoff_result.validate_signoff(key_dir, key)
                if (
                    not existing.valid
                    or existing.decision_source != "pm-evidence"
                    or existing.material_sha256 != record["material_sha256"]
                    or existing.evidence_sha256 != record["evidence_sha256"]
                ):
                    receipt["signoff_status"] = "invalid-existing"
                    raise decision_signoff_result.SignoffResultError("existing sign-off does not match current PM evidence")
                receipt.update(signoff_status="existing", logical_id=existing.logical_id)
            else:
                prepared = read_proof(key_dir, key, proof_id, nonce, prepared_snapshot=snapshot)
                if (
                    prepared is None or prepared.get("prepared_sha256") != snapshot
                    or decision_signoff_result.capture_local_signoff(key_dir, key, proof_id, prepared) != record
                ):
                    raise decision_signoff_result.SignoffResultError("PM evidence changed before sign-off preparation")
                decision_signoff_result.write_local_signoff_result(key_dir, record)
                current = read_proof(key_dir, key, proof_id, nonce)
                if current is None or decision_signoff_result.capture_local_signoff(key_dir, key, proof_id, current) != record:
                    raise decision_signoff_result.SignoffResultError("PM evidence changed before sign-off publication")
                decide_signoff.write_signoff(
                    key_dir, key, decision_signoff_result.local_signoff_text(record), replace=False,
                )
                confirmation = read_proof(
                    key_dir, key, proof_id, nonce, published_snapshot=snapshot,
                )
                if confirmation is None or confirmation.get("publication_sha256") != snapshot:
                    receipt["signoff_status"] = "effect-unknown"
                    raise decision_signoff_result.SignoffResultError("sign-off was published but its current PM readback is unavailable")
                receipt.update(signoff_status="written", logical_id=proof_id)
            receipt.update(conclusion="finalize", signoff_path=str(target))
    except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
        receipt["problems"] = [str(exc)]
        _decide_print(receipt, as_json)
        return 2
    _decide_print(receipt, as_json)
    return 0


def _decide_sign_finalize(
    args: argparse.Namespace,
    project_dir: pathlib.Path,
    key_dir_path: pathlib.Path,
    key: str,
) -> int:
    """`mw decide sign <key> --stdin`: PM material -> one dp-sign-key finalize judgment.

    Pre-call gates preserved: config/typed material/global transport/budget
    (inside ``decide_for``), archive chain, and the sign-off write face. The
    model is called at most once per ``logical_id``; the result record is the
    retry face, the valid sign-off file is the success authority, and feedback
    is reported separately (``feedback_status``).
    """
    as_json = bool(getattr(args, "json", False))
    control_dir = key_dir_path.parent.parent
    cfg, _cfg_error = decision.DecisionConfig.from_project(control_dir)
    if cfg.signoff_error:
        return _decide_sign_refusal(
            key_dir_path, as_json,
            [f".mw/decide.json: {cfg.signoff_error}"],
            logical_id=None,
        )
    if cfg.signoff == decision.SIGNOFF_DISABLE:
        payload = {
            "conclusion": None,
            "signoff_status": "disabled",
            "feedback_status": "not-recorded",
            "signoff_path": None,
            "second_approval": 0,
        }
        _decide_sign_audit_block(
            key_dir_path, payload, ["signoff is disabled in .mw/decide.json"],
        )
        _decide_print(payload, as_json)
        return 0
    retry_id = getattr(args, "retry_write", None)
    payload = None
    preparation = None
    evidence_refs = None
    if getattr(args, "stdin", False):
        payload, err = _decide_read_envelope_json(args)
        if err:
            return _decide_sign_refusal(key_dir_path, as_json, [err], logical_id=retry_id)
        assert payload is not None
        if payload.get("decision_source") == "pm-evidence":
            if "review_task" in payload or "review_source" in payload:
                return _decide_sign_reviewed(args, key_dir_path, key, payload)
            return _decide_sign_local(args, key_dir_path, key, payload)
        if payload.get("decision_source") == "dp":
            payload = {name: value for name, value in payload.items() if name != "decision_source"}
        evidence_refs = payload.get("evidence_refs")
        if "evidence_refs" in payload and not isinstance(evidence_refs, list):
            return _decide_sign_refusal(
                key_dir_path, as_json, ["input-incomplete: evidence_refs must be an array"], logical_id=retry_id
            )
        material, preparation, admission_meta, context, parent_ref, err = (
            _decide_prepared_envelope(payload)
        )
        if err:
            return _decide_sign_refusal(key_dir_path, as_json, [err], logical_id=retry_id)
        assert admission_meta is not None
        if admission_meta.key != key or (
            retry_id and admission_meta.logical_id != retry_id
        ):
            return _decide_sign_refusal(
                key_dir_path, as_json, ["envelope identity does not match the command"],
                logical_id=retry_id,
            )
    else:
        admission_meta = decision_lifecycle.DecisionMeta(
            key=key, logical_id=retry_id, initiator_role="pm",
        )
    verified_role, actor_reason, actor_detail = _decide_actor_binding(
        project_dir, admission_meta
    )
    if verified_role != "pm":
        return _decide_sign_refusal(
            key_dir_path, as_json,
            [actor_reason or "role-forbidden", actor_detail or "sign requires the live PM"],
            logical_id=retry_id or getattr(admission_meta, "logical_id", None),
        )
    if payload is not None:
        issues = decision_points.prepared_request_issues(
            decision_signoff_result.DP_ID, material, preparation, actor_role="pm"
        )
        if context is not None:
            issues = tuple(issues) + tuple(
                ("context", problem)
                for problem in decision_context.validate_context(
                    context, decision_signoff_result.DP_ID
                )
            )
        if issues:
            return _decide_sign_refusal(
                key_dir_path, as_json, ["input-incomplete", *(f"{field}: {problem}" for field, problem in issues)],
                logical_id=admission_meta.logical_id, model_called=False,
            )
    point = decision_points.require_active_dp(decision_signoff_result.DP_ID)
    mode, blocked_reason, _blocked_escalated = _decide_entry_mode(control_dir, point)
    if blocked_reason is not None:
        return _decide_sign_refusal(
            key_dir_path, as_json, [f"dp-sign-key is unavailable ({blocked_reason})"],
            logical_id=admission_meta.logical_id,
        )
    points_view = decision_points.load_points_config(control_dir)
    policy = decision_points.resolve_policy(point.id, points_view.row(point.id), cfg)
    cfg = decision_points._apply_per_dp_budget(cfg, policy)
    credential_snapshot = decision.credential_snapshot(cfg)
    redactor = decision.known_secret_redactor(cfg, snapshot=credential_snapshot)
    facts = decide_signoff.collect(key_dir_path, key)
    problems: list[str] = []
    if not facts.chain_ok:
        problems.append(
            "archive hash chain is broken; refusing to sign an unverifiable history"
        )
    target = decision_signoff_result.signoff_path(key_dir_path)
    try:
        decision_signoff_result.assert_safe_target(key_dir_path, target)
    except decision_signoff_result.SignoffResultError as exc:
        problems.append(f"sign-off path is unsafe: {exc}")
    # Freeze the real contract/goal identity before any request or model call.
    # The response is bound to this capture, never to a later resample.
    requested_basis = decision_signoff_result.capture_native_basis(key_dir_path)
    requested_review = decision_signoff_result.current_review_binding(key_dir_path, key)
    sign_quality_gate = decision_signoff_result.model_quality_gate(key_dir_path, key, requested_review)
    if sign_quality_gate["status"] != "verified" or sign_quality_gate["conclusion"] != "pass":
        requested_review = None
    problems.extend(
        f"native basis is not usable: {problem}"
        for problem in decision_signoff_result.basis_usable_now(requested_basis)
    )
    if problems:
        return _decide_sign_refusal(key_dir_path, as_json, problems, logical_id=None)

    try:
        store = _decide_lifecycle_store(
            _decide_control_root(project_dir), cfg, credential_snapshot
        )
    except (decision_lifecycle.LifecycleInputError, OSError) as exc:
        return _decide_sign_refusal(
            key_dir_path, as_json, [f"the lifecycle ledger is not usable: {exc}"], logical_id=None
        )
    retry_id = getattr(args, "retry_write", None)
    if not retry_id and not getattr(args, "stdin", False):
        return _decide_sign_refusal(
            key_dir_path, as_json, ["the versioned sign path requires --stdin"], logical_id=None
        )

    meta = admission_meta
    if payload is None:
        material = None
    record = None
    record_status = "existing"
    if retry_id:
        try:
            record = decision_signoff_result.read_result(key_dir_path, retry_id)
        except decision_signoff_result.SignoffResultError as exc:
            return _decide_sign_refusal(
                key_dir_path, as_json,
                [f"the persisted result is not usable: {exc}"],
                logical_id=retry_id,
            )
        if record is None:
            return _decide_sign_refusal(
                key_dir_path, as_json,
                ["no persisted result for this logical_id; issue a new judgment"],
                logical_id=retry_id,
            )
        if record.key != key:
            return _decide_sign_refusal(
                key_dir_path, as_json,
                ["the persisted result belongs to a different key"],
                logical_id=record.logical_id,
            )
        if record.rows_sha256 != facts.sha256:
            return _decide_sign_refusal(
                key_dir_path, as_json,
                ["archive evidence changed since the recorded conclusion; issue a new judgment"],
                logical_id=record.logical_id,
            )
        stale_basis = decision_signoff_result.native_basis_problems(
            record.native_basis, requested_basis
        )
        if stale_basis:
            return _decide_sign_refusal(
                key_dir_path, as_json,
                [
                    "native contract/goal basis changed since the recorded conclusion: "
                    + "; ".join(stale_basis)
                ],
                logical_id=record.logical_id,
            )
        if material is not None:
            digest, evidence = decision_signoff_result.digest_material(material)
            if digest != record.material_sha256 or evidence != record.evidence_sha256:
                return _decide_sign_refusal(
                    key_dir_path, as_json,
                    ["material/evidence changed since the recorded conclusion; issue a new judgment"],
                    logical_id=record.logical_id,
                )
        try:
            meta = decision_lifecycle.DecisionMeta(
                key=record.key,
                logical_id=record.logical_id,
                initiator_role=record.initiator_role
                if record.initiator_role in decision_lifecycle.INITIATOR_ROLES
                else "unknown",
                task_key=record.task_key,
                retry_of=record.retry_of,
            )
        except decision_lifecycle.LifecycleInputError as exc:
            return _decide_sign_refusal(
                key_dir_path, as_json,
                [f"the persisted result meta is not usable: {exc}"],
                logical_id=record.logical_id,
            )
    else:
        assert material is not None and preparation is not None and meta is not None
        try:
            record = decision_signoff_result.read_result(key_dir_path, meta.logical_id)
        except decision_signoff_result.SignoffResultError as exc:
            return _decide_sign_refusal(
                key_dir_path, as_json,
                [f"the persisted result is not usable: {exc}"],
                logical_id=meta.logical_id,
            )
        if record is not None:
            digest, evidence = decision_signoff_result.digest_material(material)
            if digest != record.material_sha256 or evidence != record.evidence_sha256:
                return _decide_sign_refusal(
                    key_dir_path, as_json,
                    ["material/evidence changed since the recorded conclusion; issue a new judgment"],
                    logical_id=meta.logical_id,
                )
            if record.rows_sha256 != facts.sha256:
                return _decide_sign_refusal(
                    key_dir_path, as_json,
                    ["archive evidence changed since the recorded conclusion; issue a new judgment"],
                    logical_id=meta.logical_id,
                )
            stale_basis = decision_signoff_result.native_basis_problems(
                record.native_basis, requested_basis
            )
            if stale_basis:
                return _decide_sign_refusal(
                    key_dir_path, as_json,
                    [
                        "native contract/goal basis changed since the recorded conclusion: "
                        + "; ".join(stale_basis)
                    ],
                    logical_id=meta.logical_id,
                )
            return _decide_sign_finish(
                args,
                key_dir_path,
                key,
                meta,
                record,
                facts,
                store,
                facts_claim=_decide_sign_claim(key_dir_path),
                model_called=False,
                record_status="existing",
            )
        # No result: a started-but-unrecorded logical id has no trustworthy
        # conclusion. Never re-call the model for it; a new judgment is new id.
        existing = _decide_lifecycle_facts(store, meta.logical_id)
        if existing["start"] is not None:
            return _decide_sign_refusal(
                key_dir_path, as_json,
                [
                    "this logical_id was started but has no recoverable result; "
                    "issue a new logical_id with retry_of"
                ],
                logical_id=meta.logical_id,
            )
        # Validate the typed material before the creation fact: a malformed
        # envelope must not leave a start fact that looks like a real attempt.
        try:
            point = decision_points.get_decision_point(decision_signoff_result.DP_ID)
        except decision.DecisionInputError as exc:
            return _decide_sign_refusal(
                key_dir_path, as_json, [str(exc)], logical_id=meta.logical_id
            )
        if point.id != decision_signoff_result.DP_ID:
            return _decide_sign_refusal(
                key_dir_path, as_json, ["the dp-sign-key point is not registered"], logical_id=meta.logical_id
            )
        try:
            start = decision_lifecycle.record_start(
                store, meta, decision_id=f"{point.id}:{meta.logical_id}"
            )
        except decision_lifecycle.LifecycleInputError as exc:
            return _decide_sign_refusal(
                key_dir_path, as_json,
                [f"the creation fact was refused: {exc}"],
                logical_id=meta.logical_id,
            )
        if start.duplicate:
            return _decide_sign_refusal(
                key_dir_path, as_json,
                [
                    "this logical_id was started concurrently; issue a new "
                    "logical_id with retry_of instead of re-sending the model"
                ],
                logical_id=meta.logical_id,
            )
        if not start.recorded:
            return _decide_sign_refusal(
                key_dir_path, as_json,
                ["the creation fact could not be recorded; zero model call"],
                logical_id=meta.logical_id,
            )
        trigger = decision_points.Trigger.from_mapping(
            material, trigger_id=meta.logical_id, key=meta.key, task_key=meta.task_key
        )
        capture = decision_points._DecisionCapture(observation=None, intent="answer")
        scope, _channel = decision_points._capture_scope(
            capture, project=control_dir, cfg=cfg, client=None,
            dp_point=point, decision_id=f"{point.id}:{meta.logical_id}",
            trigger=trigger, snapshot=credential_snapshot,
        )
        capture.attach(
            scope, _channel, dp_id=point.id,
            decision_id=f"{point.id}:{meta.logical_id}",
            questions_version=point.questions_version,
        )
        client = decision.DecisionClient(
            cfg, project_root=control_dir, credential_snapshot=credential_snapshot,
            wire_scope=scope,
        )
        try:
            response = client.request_prepared(
                point.id, material, preparation,
                actor_role="pm", logical_id=meta.logical_id,
                **({"evidence_refs": evidence_refs} if evidence_refs is not None else {}),
                sign_quality_gate=sign_quality_gate,
                **({"expected_snapshot": args.prepared_snapshot} if getattr(args, "prepared_snapshot", None) else {}),
            )
        except decision.DecisionInputError as exc:
            return _decide_sign_refusal(
                key_dir_path, as_json, [str(exc)], logical_id=meta.logical_id
            )
        decision_points.capture_prepared_result(capture, client, point, trigger, response, mode)
        file_evidence = getattr(client, "last_file_evidence", [])
        archive_response = response
        if not response.get("available") and response.get("reason") not in decision.REASON_CODES:
            archive_response = {**response, "reason": decision.REASON_BAD_RESPONSE}
        decision_points._maybe_archive(
            True, dp_point=point, trigger=trigger, project_dir=control_dir,
            state=client.last_prepared_state,
            mode=mode, response=archive_response,
            authority="advisory" if response.get("available") else "human",
            escalated_reason=None if response.get("available") else "unavailable",
            acted=False, actual_action=None,
            note=f"intent=answer; prepared_reason={response.get('reason')}", policy=policy,
        )
        if not response.get("available") or response.get("business_decisions") != 1:
            reason = response.get("reason") or "bad-response"
            detail = (response.get("detail") or "").strip()
            problems = [f"dp-sign-key did not produce a conclusion ({reason})"]
            if detail:
                problems.append(detail.splitlines()[0][:240])
            return _decide_sign_refusal(
                key_dir_path, as_json, problems, logical_id=meta.logical_id,
                file_evidence=file_evidence,
                input_diagnostics=response.get("input_diagnostics"),
                model_called=response["attempts"] > 0 if isinstance(response.get("attempts"), int) else None,
            )
        conclusion = response.get("choice")
        if conclusion not in decision_signoff_result.CONCLUSIONS:
            return _decide_sign_refusal(
                key_dir_path, as_json,
                ["dp-sign-key answer is not in the finalize|continue|user-confirm set"],
                logical_id=meta.logical_id,
            )
        transport = response.get("transport") or "none"
        model = response.get("model")
        confidence_source = (
            response.get("confidence_source")
            or decision.CONFIDENCE_SOURCE_UNKNOWN
        )
        if transport == "none" or not model:
            return _decide_sign_refusal(
                key_dir_path, as_json,
                ["the conclusion has no verifiable transport/model provenance"],
                logical_id=meta.logical_id,
            )
        confidence = decision_points._aggregate_confidence(response.get("answers"))
        threshold = decision_points._confidence_threshold(cfg, None, policy)
        if confidence_source == decision.CONFIDENCE_SOURCE_API and (
            confidence is None or confidence < threshold
        ):
            return _decide_sign_refusal(
                key_dir_path, as_json, ["dp-sign-key answer is below the configured confidence threshold"],
                logical_id=meta.logical_id,
                file_evidence=file_evidence,
            )
        # The answer is only applicable to the basis captured before the call.
        # Never bind a stale answer to a contract/goal edited during the call.
        after_response_basis = decision_signoff_result.capture_native_basis(key_dir_path)
        changed_basis = decision_signoff_result.native_basis_problems(
            requested_basis, after_response_basis
        )
        if changed_basis:
            return _decide_sign_refusal(
                key_dir_path, as_json,
                [
                    "native contract/goal basis changed during the model request: "
                    + "; ".join(changed_basis)
                    + "; the answer was not bound or signed"
                ],
                logical_id=meta.logical_id,
            )
        record = decision_signoff_result.build_result(
            key_dir_path,
            key=key,
            logical_id=meta.logical_id,
            decision_id=f"{point.id}:{meta.logical_id}",
            conclusion=str(conclusion),
            material=material,
            facts=facts,
            transport=str(transport),
            model=str(model),
            confidence_source=str(confidence_source),
            task_key=meta.task_key,
            initiator_role=meta.initiator_role,
            retry_of=meta.retry_of,
            snapshot_material=material,
            native_basis=requested_basis,
            prepared_proof={
                "preparation": preparation,
                "response": response,
                "key": meta.key,
                "logical_id": meta.logical_id,
                "decision_id": f"{point.id}:{meta.logical_id}",
                "actor_role": verified_role,
                "material_sha256": decision_signoff_result.digest_material(material)[0],
                "file_evidence": file_evidence,
                "review_binding": requested_review,
                "quality_gate_sha256": decision_signoff_result.canonical_sha256(sign_quality_gate),
            },
        )
        record_status = "written"
        try:
            decision_signoff_result.write_result(
                key_dir_path, record, redact=redactor
            )
        except (decision_signoff_result.SignoffResultError, OSError) as exc:
            # The file remains the success authority and carries the same
            # snapshot, so a logging/retry-face failure is reported separately
            # and never turned into a false sign-off success or failure.
            record_status = f"failed:{type(exc).__name__}"
    assert record is not None and meta is not None
    return _decide_sign_finish(
        args,
        key_dir_path,
        key,
        meta,
        record,
        facts,
        store,
        facts_claim=_decide_sign_claim(key_dir_path),
        model_called=retry_id is None,
        record_status=record_status,
    )


def _decide_sign_payload_base(record, facts, key: str) -> dict:
    return {
        "dp": record.dp,
        "key": key,
        "logical_id": record.logical_id,
        "decision_id": record.decision_id,
        "conclusion": record.conclusion,
        "signoff_path": None,
        "material_sha256": record.material_sha256,
        "evidence_sha256": record.evidence_sha256,
        "archive_sha256": record.rows_sha256,
        "snapshot_sha256": record.snapshot_sha256,
        "counted_rows": len(facts.rows),
        "second_approval": 0,
        "problems": [],
        "write_error_class": None,
    }


def _decide_sign_refusal(
    key_dir_path: pathlib.Path, as_json: bool, problems: list[str], *, logical_id: str | None,
    file_evidence: list[dict] | None = None,
    input_diagnostics: dict | None = None,
    preparation_status: str | None = None,
    model_called: bool | None = None,
) -> int:
    for problem in problems:
        print(f"[mw decide sign] {problem}", file=sys.stderr)
    payload = {
        "dp": decision_signoff_result.DP_ID,
        "logical_id": logical_id,
        "conclusion": None,
        "signoff_status": "failed",
        "feedback_status": "not-recorded",
        "signoff_path": None,
        "second_approval": 0,
        "problems": list(problems),
        **({"model_called": model_called} if model_called is not None else {}),
        **({"file_evidence": file_evidence} if file_evidence else {}),
        **({"input_diagnostics": input_diagnostics} if input_diagnostics is not None else {}),
        **({"preparation_status": preparation_status} if preparation_status is not None else {}),
    }
    _decide_sign_audit_block(key_dir_path, payload, problems)
    _decide_print(payload, as_json)
    return 2


def _decide_sign_audit_block(
    key_dir_path: pathlib.Path, payload: dict, problems: list[str],
) -> None:
    event_id = decision_blocked.record(
        key_dir_path.parent.parent, source="mw-decide-sign", stage="signoff",
        key=key_dir_path.name,
        result={
            "dp": decision_signoff_result.DP_ID,
            "logical_id": payload.get("logical_id"),
            "decision_id": payload.get("decision_id"),
            "reason": payload["signoff_status"],
            "detail": " | ".join(problems),
            "input_diagnostics": payload.get("input_diagnostics"),
        },
    )
    if event_id is not None:
        payload["blocked_event_id"] = event_id


def _decide_sign_finish(
    args: argparse.Namespace,
    key_dir_path: pathlib.Path,
    key: str,
    meta: object,
    record: object,
    facts: object,
    store: object,
    *,
    facts_claim: str,
    model_called: bool,
    record_status: str,
) -> int:
    """Apply one recorded dp-sign-key conclusion (file for finalize, handoff otherwise)."""
    as_json = bool(getattr(args, "json", False))
    proof = record.prepared_proof
    if not isinstance(proof, Mapping):
        return _decide_sign_refusal(
            key_dir_path, as_json, ["the result has no prepared producer proof; issue a new judgment"],
            logical_id=record.logical_id,
        )
    response = proof.get("response")
    preparation = proof.get("preparation")
    if not isinstance(response, Mapping) or not isinstance(preparation, Mapping):
        return _decide_sign_refusal(
            key_dir_path, as_json, ["the prepared producer proof is incomplete"],
            logical_id=record.logical_id,
        )
    issues = decision_points.prepared_request_issues(
        record.dp, record.material, preparation, actor_role=proof.get("actor_role"),
        choice=response.get("choice"), basis_id=response.get("basis_id"),
    )
    if issues:
        return _decide_sign_refusal(
            key_dir_path, as_json, ["the persisted preparation does not satisfy the current contract"],
            logical_id=record.logical_id,
        )
    selected_basis = next(
        (item for item in preparation.get("basis_catalog", [])
         if isinstance(item, Mapping) and item.get("id") == response.get("basis_id")),
        None,
    )
    answers = response.get("answers")
    question_id = decision_points.get_decision_point(record.dp).questions[0]["id"]
    business_answer = answers.get(question_id) if isinstance(answers, Mapping) else None
    basis_answer = answers.get("basis_id") if isinstance(answers, Mapping) else None
    if (
        issues
        or proof.get("key") != record.key
        or proof.get("logical_id") != record.logical_id
        or proof.get("decision_id") != record.decision_id
        or record.decision_id != f"{record.dp}:{record.logical_id}"
        or proof.get("material_sha256") != record.material_sha256
        or record.initiator_role != "pm"
        or response.get("available") is not True
        or response.get("business_decisions") != 1
        or response.get("choice") != record.conclusion
        or response.get("prepared_at") != preparation.get("prepared_at")
        or response.get("basis_source") != decision_points.BASIS_SOURCE
        or not isinstance(selected_basis, Mapping)
        or response.get("basis_text") != selected_basis.get("text")
        or any(response.get(name, []) != selected_basis.get(name, [])
               for name in decision_points.BASIS_ITEM_OPTIONAL_KEYS)
        or not isinstance(business_answer, Mapping)
        or business_answer.get("value") != record.conclusion
        or not isinstance(basis_answer, Mapping)
        or basis_answer.get("value") != response.get("basis_id")
        or response.get("transport") != record.transport
        or response.get("model") != record.model
    ):
        return _decide_sign_refusal(
            key_dir_path, as_json, ["the prepared producer proof does not match the recorded judgment"],
            logical_id=record.logical_id,
        )
    payload = _decide_sign_payload_base(record, facts, key)
    file_evidence = proof.get("file_evidence")
    payload["file_evidence"] = file_evidence if isinstance(file_evidence, list) else []
    if isinstance(file_evidence, list) and file_evidence:
        try:
            changed = decision_file_evidence.check_file_evidence(file_evidence).changed
        except (decision_file_evidence.FileEvidenceError, OSError):
            return _decide_sign_refusal(
                key_dir_path, as_json, ["cited file evidence is no longer readable under the current scope; request a new judgment"],
                logical_id=record.logical_id, file_evidence=file_evidence,
            )
        if changed:
            return _decide_sign_refusal(
                key_dir_path, as_json, ["cited file evidence changed after the judgment; request a new judgment"],
                logical_id=record.logical_id, file_evidence=file_evidence,
            )
        payload["file_evidence"] = file_evidence
    payload.update({
        "available": True,
        "answers": dict(answers),
        "choice": response.get("choice"),
        "basis_id": response.get("basis_id"),
        "basis_text": response.get("basis_text"),
        "finding_ids": response.get("finding_ids"),
        "remaining_ids": response.get("remaining_ids"),
        "desc_measurement": response.get("desc_measurement"),
        "basis_source": response.get("basis_source"),
        "prepared_at": response.get("prepared_at"),
        "preparation": dict(preparation),
        "business_decisions": 1,
    })
    payload["record_status"] = record_status
    payload["model_called"] = model_called
    current_basis = decision_signoff_result.capture_native_basis(key_dir_path)
    stale_basis = decision_signoff_result.native_basis_problems(
        record.native_basis, current_basis
    )
    if stale_basis:
        payload["signoff_status"] = "failed"
        payload["feedback_status"] = "not-recorded"
        payload["problems"] = [
            "native contract/goal basis changed since the recorded conclusion: "
            + "; ".join(stale_basis)
        ]
        _decide_sign_audit_block(key_dir_path, payload, payload["problems"])
        _decide_print(payload, as_json)
        return 2
    feedback: list = []

    def _feedback(stage: str, thunk) -> None:
        try:
            feedback.append(thunk())
        except (decision_lifecycle.LifecycleInputError, OSError):
            feedback.append(
                decision_lifecycle.LifecycleResult(
                    stage=stage, status="failed", error_class="input"
                )
            )

    if record.conclusion == "finalize":
        review_binding = proof.get("review_binding")
        current_qg = decision_signoff_result.model_quality_gate(
            key_dir_path, key, review_binding if isinstance(review_binding, Mapping) else None,
        )
        if (
            current_qg["status"] != "verified" or current_qg["conclusion"] != "pass"
            or decision_signoff_result.canonical_sha256(current_qg) != proof.get("quality_gate_sha256")
        ):
            return _decide_sign_refusal(
                key_dir_path, as_json, ["input-incomplete: finalize requires the same current independent QG proof"],
                logical_id=record.logical_id, file_evidence=payload["file_evidence"], preparation_status="needs-review",
            )
        path = decision_signoff_result.signoff_path(key_dir_path)
        validation = decision_signoff_result.validate_signoff(
            key_dir_path,
            key,
            expected_logical_id=record.logical_id,
            expected_snapshot=record.snapshot_sha256,
        )
        if validation.valid:
            signoff_status = "existing"
            file_hash = validation.file_sha256
            written = path
        else:
            if path.exists() and validation.logical_id == record.logical_id:
                payload["problems"] = [
                    "the existing sign-off file for this logical_id does not match "
                    "its snapshot; refusing to overwrite it"
                ]
                payload["signoff_status"] = "invalid-existing"
                payload["feedback_status"] = "not-recorded"
                _decide_sign_audit_block(key_dir_path, payload, payload["problems"])
                _decide_print(payload, as_json)
                return 2
            try:
                text = decide_signoff.render(
                    facts,
                    record.conclusion,
                    getattr(args, "reason", None),
                    key,
                    facts_claim,
                    result=record,
                )
                with contract_guard.contract_publication_lock(key_dir_path):
                    if decision_signoff_result.model_quality_gate(key_dir_path, key, review_binding) != current_qg:
                        raise decision_signoff_result.SignoffResultError("the independent QG proof changed before publication")
                    if path.exists():
                        existing_text = decision_signoff_result._safe_read_text(key_dir_path, path)
                        if decision_signoff_result.parse_machine_lines(existing_text).get("decision_source") == "pm-evidence":
                            raise decision_signoff_result.SignoffResultError("an existing local sign-off cannot be overwritten")
                    written = decide_signoff.write_signoff(key_dir_path, key, text)
            except (
                decide_signoff.SignoffError,
                decision_signoff_result.SignoffResultError,
                OSError,
            ) as exc:
                payload["signoff_status"] = "failed"
                payload["write_error_class"] = type(exc).__name__
                payload["feedback_status"] = "not-recorded"
                _decide_sign_audit_block(
                    key_dir_path, payload, [f"could not write sign-off ({type(exc).__name__})"],
                )
                _decide_print(payload, as_json)
                return 2
            file_hash = hashlib.sha256(written.read_bytes()).hexdigest()
            signoff_status = "written"
        payload["signoff_status"] = signoff_status
        payload["signoff_path"] = str(written)
        _feedback(
            "consumed",
            lambda: decision_lifecycle.record_consumed(
                store,
                meta,
                decision_id=record.decision_id,
                dp=record.dp,
                answer=record.conclusion,
                answer_source=record.confidence_source,
                event_id=_decide_event_id(record.logical_id, "consumed"),
            ),
        )
        _feedback(
            "signoff",
            lambda: decision_lifecycle.record_signoff(
                store,
                meta,
                decision_id=record.decision_id,
                dp=record.dp,
                evidence_path="evidence/review/sign-final.md",
                evidence_sha256=str(file_hash),
                snapshot_sha256=record.snapshot_sha256,
                reason=getattr(args, "reason", None),
                event_id=_decide_event_id(record.logical_id, "signoff"),
            ),
        )
        payload.update(_decide_feedback_fields(feedback))
        payload["signoff_file_bytes"] = written.stat().st_size
        _decide_print(payload, as_json)
        return 0

    # continue / user-confirm: zero sign-off writes, explicit PM handoff.
    payload["signoff_status"] = "not-required"
    payload["handoff"] = {
        "owner": "pm",
        "kind": record.conclusion,
        "signoff_writes": 0,
        "instruction": (
            "advance the concrete unfinished items listed in unfinished_impact"
            if record.conclusion == "continue"
            else "ask the user to confirm the unverified evidence and unfinished impact"
        ),
    }
    _feedback(
        "executed",
        lambda: decision_lifecycle.record_executed(
            store,
            meta,
            decision_id=record.decision_id,
            dp=record.dp,
            action=record.conclusion,
            result="pm-handoff",
            event_id=_decide_event_id(record.logical_id, "handoff"),
        ),
    )
    payload.update(_decide_feedback_fields(feedback))
    _decide_print(payload, as_json)
    return 0


def _decide_sign(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw decide sign`: sign the PM's dp-sign-key material, or persist the mode.

    One path only (approved design §4.4):

    1. ``--auto`` / ``--disable`` persist ``signoff`` in ``.mw/decide.json`` and
       exit 0 (``--dry-run`` prints only). They never sign.
    2. ``signoff=disable`` -> nothing is written, exit 0 (the ``done`` gate also
       stops requiring the file, D-071).
    3. ``<key> --stdin`` (and ``--retry-write``) sign the PM's four-part dp-sign-key
       material: ``delivery_goal`` / ``actual_completion`` /
       ``verification_evidence.verified`` + ``.unverified`` /
       ``unfinished_impact``. ``finalize`` writes the valid sign-off file.
    4. Any other (legacy, count-based, no-material) invocation is refused
       explicitly with exit 2 and zero writes: the old ``continue|narrow|revoke``
       count face is not part of the approved contract, so the main entry must
       not run it silently or pretend it still works.
    """
    key_dir_path, key, err = _decide_sign_key(args, project_dir)
    if err:
        print(f"[mw decide sign] {err}", file=sys.stderr)
        return 2
    if getattr(args, "for_done", False):
        if any(getattr(args, name, None) for name in ("stdin", "retry_write", "validate", "auto", "disable", "dry_run")):
            print("[mw decide sign] --for-done cannot be combined with another sign-off mode", file=sys.stderr)
            return 2
        if (os.environ.get("PI_WORKER_TASK") or "").strip():
            print("[mw decide sign] a worker cannot prepare key Done", file=sys.stderr)
            return 2
        try:
            result = decision_signoff_result.prepare_reviewed_done(key_dir_path, key)
        except (OSError, ValueError, RuntimeError) as exc:
            _decide_print({"signoff_status": "refused", "problems": [str(exc)]}, bool(args.json))
            return 2
        _decide_print(result, bool(args.json))
        return 0
    if getattr(args, "validate", None) is not None:
        # Read-only typed validator: never a second approval, never a write.
        return _decide_sign_validate(args, key_dir_path, key)
    if getattr(args, "stdin", False) or getattr(args, "retry_write", None):
        if getattr(args, "dry_run", False):
            return _decide_sign_preview(
                decide_signoff.collect(key_dir_path, key),
                key,
                bool(getattr(args, "allow_empty", False)),
                bool(getattr(args, "json", False)),
            )
        # Card T05: the PM-material dp-sign-key path (the only signing path).
        return _decide_sign_finalize(args, project_dir, key_dir_path, key)
    # `.mw/decide.json` and `.mw/decide-points.json` live at the control root,
    # i.e. two levels above the key dir — `--project` may be either one.
    control_dir = key_dir_path.parent.parent
    as_json = bool(getattr(args, "json", False))

    mode_flag, mode_err = _decide_sign_mode(args)
    if mode_err:
        print(f"[mw decide sign] {mode_err}", file=sys.stderr)
        return 2
    if mode_flag is not None:
        return _decide_sign_persist_mode(
            control_dir,
            mode_flag,
            dry_run=bool(getattr(args, "dry_run", False)),
            as_json=as_json,
        )

    cfg, _cfg_err = decision.DecisionConfig.from_project(control_dir)
    if cfg.signoff_error:
        # Design D-065 / AC-023: a typo does not disable the dps, but the sign
        # command refuses instead of silently picking a mode.
        print(f"[mw decide sign] .mw/decide.json: {cfg.signoff_error}", file=sys.stderr)
        print("[mw decide sign] nothing was written", file=sys.stderr)
        return 2
    if cfg.signoff == decision.SIGNOFF_DISABLE:
        sign_path = decide_signoff.signoff_path(key_dir_path, key)
        print(
            "signoff disabled (.mw/decide.json signoff=disable); nothing to sign, "
            f"{sign_path} is not required"
        )
        return 0

    # Explicit refusal instead of a silent legacy run: the count-based
    # continue|narrow|revoke face was replaced by the PM's dp-sign-key material.
    problems = [
        "this command no longer signs the legacy archive counts: dp-sign-key now signs "
        "the PM's four-part material (delivery_goal, actual_completion, "
        "verification_evidence.verified, verification_evidence.unverified, "
        "unfinished_impact)",
        "pass it as {material, meta} on stdin: mw decide sign <key> --project . "
        "--stdin < envelope.json",
        "nothing was written",
    ]
    for problem in problems:
        print(f"[mw decide sign] {problem}", file=sys.stderr)
    if as_json:
        print(
            json.dumps(
                {
                    "conclusion": None,
                    "ok": False,
                    "problems": problems[:2],
                    "facts": None,
                    "path": None,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    return 2


def _decide_dp(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """Dispatch `mw decide dp <action>` (design §2.5)."""
    action = getattr(args, "dp_action", None)
    handlers = {
        "list": _dp_list,
        "show": _dp_show,
        "on": _dp_on,
        "off": _dp_off,
        "set": _dp_set,
        "refresh": _dp_refresh,
        "check": _dp_check,
        "export": _dp_export,
        "verify": _dp_verify,
        "apply": _dp_apply,
    }
    handler = handlers.get(action)
    if handler is None:
        print(f"[mw decide dp] unknown action {action!r}", file=sys.stderr)
        return 2
    return handler(args, project_dir)


def cmd_dispatch(args: argparse.Namespace) -> int:
    """Conductor dispatch helpers (`mw dispatch check ...`).

    W8 of mw-decision-substitution: the decision-worker card judge lives in
    ``autopilot/dispatch.py`` (same criteria ``dispatch()`` refuses on), so a
    worker or PM can see the refusal before spending a spawn. Exit codes mirror
    ``mw decide book check``: 0 clean, 2 refused, 1 usage/IO.
    """
    action = getattr(args, "dispatch_action", None)
    if action == "check":
        argv: list[str] = []
        if getattr(args, "card", None):
            argv += ["--card", args.card]
        if getattr(args, "dp", None):
            argv += ["--dp", args.dp]
        if getattr(args, "book", None):
            argv += ["--book", args.book]
        if getattr(args, "json", False):
            argv.append("--json")
        return dispatch_module.check_command(argv)
    print("dispatch: a subcommand is required (known: check)", file=sys.stderr)
    return 1


def _decision_repair_scope(control: pathlib.Path, binding: list) -> list:
    dp, key, task, role, _, _ = binding
    key_dir = control / ".agenticdoc" / key
    if not task or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", task):
        return [dp, key, role, None]
    workers = replan_tasks.worker_rows(control, key)
    matches = [row for row in workers if row["task_key"] == task]
    card = f"tasks/{task}.md"
    if len(matches) == 1:
        card = f"tasks/{matches[0].get('card_id') or task}.md"
    lineage = replan_tasks.applied_lineage(replan_tasks.records(key_dir), card)
    if lineage:
        source = lineage[-1][0]["source"]
        return [dp, key, role, source.get("task") or source["card"]]
    return [dp, key, role, task if len(matches) == 1 else None]


def _decide_draft(args: argparse.Namespace, project: pathlib.Path) -> int:
    request, error = _decide_read_envelope_json(args)
    try:
        if error:
            raise ValueError(error)
        meta, error = _decide_meta_from_payload(request.get("meta"))
        if error:
            raise ValueError(error)
        control = _decide_control_root(project)
        role, reason, detail = _decide_actor_binding(control, meta)
        if role is None:
            raise ValueError(detail or reason)
        point = decision_points.require_active_dp(args.dp)
        actor = _decide_protocol_actor_role(role)
        if point.role_scope != actor:
            raise ValueError("current role cannot prepare this decision")
        sign = args.dp == decision_signoff_result.DP_ID
        source_root = control if sign else project
        cfg = _decide_config_snapshot(source_root)
        if cfg is None:
            raise ValueError("cannot read current decision configuration")
        if sign:
            policy = decision_points.resolve_policy(args.dp, decision_points.load_points_config(control).row(args.dp), cfg)
            cfg = decision_points._apply_per_dp_budget(cfg, policy)
        credentials = decision.credential_snapshot(cfg)
        if credentials.frozen_known_values() is None:
            raise ValueError("cannot verify draft credential redaction")
        redactor = decision.known_secret_redactor(cfg, snapshot=credentials)
        if role == "pm":
            owner = next(row["claim_id"] for row in mw_state.read_index(control) if row["key"] == meta.key)
        else:
            run = pathlib.Path(os.environ["PI_WORKER_TASK"]).parent / "run.json"
            owner = json.loads(run.read_bytes())["run_id"]
        binding = [args.dp, meta.key, meta.task_key, role, owner, request["trigger"]]
        if not isinstance(request["trigger"], str) or decision.secret_hit(json.dumps(binding), redactor):
            raise ValueError("invalid draft binding")

        def inspect(book):
            material, prep = book.get("material", {}), book.get("preparation", {})
            extra = {}
            if sign:
                key_dir = control / ".agenticdoc" / meta.key
                review = decision_signoff_result.current_review_binding(key_dir, meta.key)
                extra["sign_quality_gate"] = decision_signoff_result.model_quality_gate(key_dir, meta.key, review)
            elif args.dp == "dp-QG":
                extra["qg_review"] = _decide_qg_review(control / ".agenticdoc" / meta.key, meta.key, prep)
            scope = decision_wire.WireScope(sink=control, project_id=str(control), key=meta.key, task_key=meta.task_key)
            client = decision.DecisionClient(cfg, project_root=source_root, credential_snapshot=credentials, wire_scope=scope)
            result = client.request_prepared(args.dp, material, prep, actor_role=actor, evidence_refs=book.get("evidence_refs"),
                                             contract_root=control, preview_only=True, **extra)
            diagnostics = result.get("input_diagnostics", {})
            full_diagnostics = bool(diagnostics)
            checks = []
            if (not diagnostics and book.get("evidence_refs") and isinstance(material, dict)
                    and result.get("reason") == decision.REASON_INPUT_INCOMPLETE and result.get("issues")
                    and not client.last_prepared_state):
                # A bad basis can prevent rendering the question. Explicit file selectors
                # can still be inspected using the same scoped reader as a prepared send.
                sources = decision_points.decision_material_sources
                try:
                    partial = sources.prepare_source_state(
                        {"material": decision_points.model_state_for(args.dp, material), "preparation": prep},
                        source_root, evidence_refs=book["evidence_refs"], max_state_bytes=cfg.max_state_bytes,
                        max_total_tokens=cfg.max_total_tokens, max_state_plus_question_tokens=cfg.max_state_plus_question_tokens)
                    client.last_file_evidence = partial.file_evidence
                    checks.append("evidence")
                except sources.SourceMaterialError as exc:
                    client.last_file_evidence = exc.file_evidence
                    diagnostics = {"issues": exc.diagnostics, "truncated": exc.truncated}
                    if exc.allowed_fields is not None:
                        diagnostics["allowed_fields"] = exc.allowed_fields
                    result["issues"].extend({"field": field, "issue": detail} for field, detail in exc.issues)
            issues = [dict(issue) for issue in diagnostics.get("issues", [])]
            codes = {issue.get("code") for issue in issues}
            if codes and codes <= {"evidence-range-out-of-bounds", "undefined-term", "criterion-reference-unresolved",
                                   "criterion-reference-other-object", "missing-candidates"}:
                checks.append("evidence")
                if full_diagnostics:
                    checks.append("authored-terminology")
            if codes and codes <= {"undefined-term", "missing-candidates"}:
                checks.append("terminology")
            for issue in issues:
                if issue["code"] == "evidence-range-out-of-bounds":
                    issue["check"] = "evidence"
                elif issue["code"] == "undefined-term":
                    source = issue.get("source_field", "")
                    issue["check"] = ("authored-terminology" if source.startswith(("material.", "preparation."))
                                      else "terminology")
            by_field = {issue["field"]: issue for issue in issues}
            for issue in result.get("issues", []) or []:
                if issue["field"] in by_field:
                    by_field[issue["field"]].update(issue)
                else:
                    issues.append(dict(issue))
            if book.get("context") is not None:
                for problem in decision_context.validate_context(book["context"], args.dp):
                    field, _, message = problem.partition(": ")
                    issues.append({"field": field, "issue": message or problem})
            if result.get("status") != "ready" and not issues:
                issues.append({"field": "preparation", "issue": result.get("detail") or result.get("reason")})
            response = {k: result[k] for k in ("snapshot", "choices", "criteria", "historical_references", "sources",
                                               "ballot_notice") if k in result}
            response.update({k: diagnostics[k] for k in ("allowed_fields", "allowed_fields_truncated", "truncated") if k in diagnostics})
            status = "needs-repair" if issues else "ready"
            if result.get("reason") not in {None, decision.REASON_INPUT_INCOMPLETE, decision.REASON_BUDGET_EXHAUSTED}:
                status = "unavailable"
            response.update(status=status, issues=issues, checks=checks)
            if issues:
                response["unchecked"] = ["complete model request"] if diagnostics else [
                    "rendered choices", "contract and terminology in the rendered material", "complete model request"]
            if decision.secret_hit(json.dumps(response, ensure_ascii=False), redactor):
                response = {"status": "unavailable", "issues": [{"field": "evidence_refs",
                            "issue": "redact credential-looking evidence before preparing this matter"}]}
            return response, {r["path"]: r.get("sha256") for r in client.last_file_evidence
                              if not decision.secret_hit(r["path"], redactor)}

        directory = control / ".mw" / "decision-drafts"
        if directory.resolve() != directory:
            raise ValueError("draft directory must belong to the control project")
        tracked = request.get("repair_loop") is True
        scope = _decision_repair_scope(control, binding) if tracked else None
        stage_ref = request.get("host_stage_ref")
        if tracked and stage_ref is not None:
            if (role != "pm" or not isinstance(stage_ref, str) or not stage_ref.strip()
                    or len(stage_ref) > 256 or decision.secret_hit(stage_ref, redactor)):
                raise ValueError("invalid host stage scope")
            scope = [args.dp, meta.key, role, "stage", stage_ref]
        recovery = None
        approval = request.get("recovery_approval")
        if tracked and approval is not None:
            requested_ref = request.get("draft_ref")
            approvals = [gate for gate in gates.enumerate(_ap_conductor.gates_dir(control))
                         if gate.id == approval and gate.key == meta.key and gate.status == "approved"
                         and gate.kind == "stalled" and gate.answer_source in (None, "human") and gate.answered_at
                         and gate.answered_by and not gate.answered_by.startswith("conductor-auto:") and not gate.decision_ref
                         and f"decision-draft:{requested_ref}" in gate.context_refs]
            if len(approvals) != 1:
                raise ValueError("recovery requires an approved human gate for this draft")
            gate = approvals[0]
            approved_at = datetime.fromisoformat(gate.answered_at)
            if approved_at.tzinfo is None:
                raise ValueError("recovery approval lacks a trusted timestamp")
            if gate.expires_at and datetime.now(timezone.utc) >= datetime.fromisoformat(gate.expires_at):
                raise ValueError("recovery approval expired")
            recovery = (gate.id, approved_at.astimezone(timezone.utc).isoformat())
        def recorded(action_ref):
            store = _decide_lifecycle_store(control, cfg, credentials)
            return any(event.get("decision_id") == action_ref and event.get("key") == meta.key
                       and (event.get("lifecycle") in {"signoff", "executed"} if sign else event.get("kind") == "request")
                       for event in decision_lifecycle.read_lifecycle(store).events)

        result = decision_drafts.operate(directory, binding, request, inspect, redactor,
                                         scope=scope, recovery=recovery, recorded=recorded)
        if not tracked and result["status"] in {"needs-repair", "review"}:
            result.update(owner=role, stage="material-preparation", next_step=(
                "Review the indicated change and resubmit this draft." if result["status"] == "review" else
                "Correct the indicated fields and resubmit this draft with repair_id and value."))
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, StopIteration) as exc:
        _decide_print({"status": "unavailable", "transport": "not-sent", "detail": str(exc)}, True)
        return 2
    _decide_print(result, True)
    return 0


def cmd_decide(args: argparse.Namespace) -> int:
    """Decision-service CLI (design D-001/D-003/D-007).

    ``mw decide <run|ask|probe|show|set|report|dp> --project DIR``. Exit codes
    follow D-003: a completed decision — including ``available=false`` — is 0
    (the service is bypassable by design), only invalid arguments/config writes
    are 2. ``ask`` is the human face (FIX-M) and deliberately exits 2 on an
    unavailable answer: a human asked, so there is nothing to bypass. Nothing in
    this command raises: the client normalises runtime failures and the config
    read is fail-soft.
    """
    action = getattr(args, "decide_action", None)
    if action == "capabilities":
        _decide_print({"evidence_refs": 1, "input_diagnostics": 1}, True)
        return 0
    project_dir = pathlib.Path(args.project).resolve()
    if action == "draft":
        return _decide_draft(args, project_dir)
    if action == "run":
        return _decide_run(args, project_dir)
    if action == "lifecycle":
        return _decide_lifecycle(args, project_dir)
    if action == "receipt":
        return _decide_pm_receipt(args, project_dir)
    if action == "prepare":
        payload, error = _decide_read_envelope_json(args)
        if error or not isinstance(payload, dict):
            _decide_print({"preparation_status": "rejected", "detail": error, "dp_result": None}, True)
            return 2
        try:
            key, task = payload["key"], payload["task"]
            if not isinstance(key, str) or not isinstance(task, str):
                raise decision_prepare.Refusal("rejected", "expected key and preparation task")
            control_root = _decide_control_root(project_dir)
            caller_path = os.environ.get("PI_WORKER_TASK", "").strip()
            caller = pathlib.Path(caller_path).resolve(strict=True) if caller_path else None
            identity = argparse.Namespace(key=key, task_key=caller.parent.name if caller else None)
            role, _reason, detail = (
                _decide_worker_binding(control_root, identity) if caller else _decide_pm_binding(control_root, identity)
            )
            if not role:
                raise decision_prepare.Refusal("rejected", detail or "missing current caller authority")
            result = decision_prepare.operate(control_root, payload, key=key, task=task, role=role, caller_task=caller)
        except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
            result = {"preparation_status": exc.status if isinstance(exc, decision_prepare.Refusal) else "rejected",
                      "detail": str(exc), "dp_result": None}
        _decide_print(result, True)
        return 0
    if action == "probe":
        return _decide_probe(args, project_dir)
    if action == "show":
        return _decide_show(args, project_dir)
    if action == "set":
        return _decide_set(args, project_dir)
    if action == "ask":
        return _decide_ask(args, project_dir)
    if action == "book":
        return _decide_book(args, project_dir)
    if action == "report":
        return _decide_report(args, project_dir)
    if action == "sign":
        return _decide_sign(args, project_dir)
    if action == "dp":
        return _decide_dp(args, project_dir)
    if action == "monitor":
        return _decide_monitor(args, project_dir)
    print(f"[mw decide] unknown action {action!r}", file=sys.stderr)
    return 2


# ── Subcommand: decide monitor (mw-decision-dashboard T08a / design D-001) ──
#
# `decision_monitor` (T10) owns the service, identity, token protocol, port
# range and window argv; this file only wires the CLI face:
#
#   mw decide monitor          ensure one project-local instance, mint a fresh
#                              single-use boot code, ask Chromium for an app window
#   mw decide monitor status   read-only health/identity view (never starts)
#   mw decide monitor stop     authenticated shutdown of that instance (never kills)
#
# The user-facing command cannot serve in its own process (it must exit), so the
# instance runs in a detached child through the hidden `_decide_monitor_starter`
# entry. The child gets an explicit argv/cwd (`_monitor_starter_argv`), a hidden
# console on win32 and `start_new_session` on POSIX.

_MONITOR_STARTER_ENTRY = "_decide_monitor_starter"
_MONITOR_BROWSER_ENV = "MW_MONITOR_BROWSER"
_MONITOR_PROFILE_ENV = "MW_MONITOR_BROWSER_PROFILE"
_MONITOR_ACTIONS = ("open", "status", "stop")
_MONITOR_PUBLISH_TIMEOUT_S = 10.0
_MONITOR_HEALTH_WAIT_S = 5.0
_MONITOR_REDACTED = "<redacted>"


def _monitor_starter_argv(control_root: pathlib.Path | str) -> list[str]:
    """The exact hidden-child argv (also the evidence for CI/report logs)."""
    return [
        sys.executable,
        str(pathlib.Path(__file__).resolve()),
        _MONITOR_STARTER_ENTRY,
        "--project",
        str(control_root),
    ]


def _monitor_starter_cwd(control_root: pathlib.Path | str) -> pathlib.Path:
    """The child's cwd: the resolved control root, never an inherited cwd."""
    return pathlib.Path(control_root)


class _SpawnedMonitorInstance:
    """CLI-side view of the monitor this command started in a detached child.

    It carries the small part of the ``MonitorInstance``/``AttachedInstance``
    surface that :func:`decision_monitor.ensure_instance` needs after the
    starter returns: ``port``, ``identity``, ``control_token`` and the health
    identity accessor. ``new_window_url`` reuses the authenticated attach path
    (the child holds the boot codes in its own process, never in this one).
    """

    def __init__(
        self,
        control_root: pathlib.Path,
        proc: subprocess.Popen,
        identity: decision_monitor.InstanceIdentity,
        control_token: str,
    ) -> None:
        self.control_root = pathlib.Path(control_root)
        self.proc = proc
        self.identity = identity
        self.control_token = control_token
        self.recovery: dict[str, object] | None = None

    @property
    def port(self) -> int:
        return self.identity.port

    def _require_identity(self) -> decision_monitor.InstanceIdentity:
        return self.identity

    def new_window_url(self) -> str:
        attached = decision_monitor.AttachedInstance(
            control_root=self.control_root,
            identity=self.identity,
            control_token=self.control_token,
        )
        return attached.new_window_url()


def _monitor_public_url(port: int) -> str:
    """The dashboard URL without the single-use boot fragment."""
    return f"http://{decision_monitor.HOST}:{int(port)}/"


def _monitor_error_fields(exc: BaseException) -> dict[str, object]:
    if isinstance(exc, decision_monitor.MonitorError):
        return {
            "kind": exc.kind,
            "message": exc.message,
            "details": dict(exc.details),
            "guide": list(exc.guide),
        }
    if isinstance(exc, mw_common.ControlRootError):
        return {
            "kind": exc.kind,
            "message": str(exc),
            "details": {},
            "guide": [
                "pass --project <control root> (a directory with .agenticdoc or target.yml)",
                "the monitor never falls back to cwd, a guessed root or a parent workspace",
            ],
        }
    return {"kind": "error", "message": str(exc), "details": {}, "guide": []}


def _monitor_report_error(args: argparse.Namespace, action: str, exc: BaseException) -> int:
    fields = _monitor_error_fields(exc)
    if getattr(args, "json", False):
        print(
            json.dumps(
                {"ok": False, "action": action, "error": fields}, ensure_ascii=False
            )
        )
    else:
        print(
            f"[mw decide monitor] ERROR ({fields['kind']}): {fields['message']}",
            file=sys.stderr,
        )
        for line in fields["guide"]:  # type: ignore[union-attr]
            print(f"[mw decide monitor]   - {line}", file=sys.stderr)
    return 2 if isinstance(exc, mw_common.ControlRootError) else 1


def _monitor_read_recorded(
    root: pathlib.Path,
) -> tuple[decision_monitor.InstanceIdentity, str]:
    """Read + validate the recorded instance without starting or recovering it."""
    state, problem = decision_monitor.read_state(root)
    if problem is not None:
        raise decision_monitor.MonitorError(
            "instance-unknown",
            problem,
            details={"problem": problem},
            guide=decision_monitor.recovery_guide(root),
        )
    if state is None:
        raise decision_monitor.MonitorError(
            "no-instance",
            f"no monitor instance is recorded for {root}",
            details={"state_path": str(decision_monitor.state_path(root))},
            guide=[
                "start it with 'mw decide monitor'",
                "status/stop never start a service by themselves",
            ],
        )
    identity = decision_monitor.identity_from_state(state, control_root=root)
    expected = decision_wire.project_id_for(root)
    if identity.project_id != expected:
        raise decision_monitor.MonitorError(
            "incompatible-instance",
            (
                f"{decision_monitor.state_path(root)} belongs to project "
                f"{identity.project_id}, not to this control root ({expected})"
            ),
            details={
                "expected_project_id": expected,
                "recorded_project_id": identity.project_id,
            },
            guide=decision_monitor.recovery_guide(root),
        )
    token = decision_monitor.read_secret(root)
    if token is None:
        raise decision_monitor.MonitorError(
            "instance-unknown",
            (
                f"{decision_monitor.secret_path(root)} is missing or empty, so the "
                "recorded instance cannot be authenticated"
            ),
            details={"state": state},
            guide=decision_monitor.recovery_guide(root),
        )
    return identity, token


def _monitor_identity_payload(
    identity: decision_monitor.InstanceIdentity,
) -> dict[str, object]:
    return {
        "project_id": identity.project_id,
        "instance_id": identity.instance_id,
        "pid": identity.pid,
        "pid_start_ms": identity.pid_start_ms,
        "port": identity.port,
        "protocol_version": identity.protocol_version,
        "code_fingerprint": identity.code_fingerprint,
        "url": _monitor_public_url(identity.port),
        "compatible": (
            identity.protocol_version == decision_monitor.PROTOCOL_VERSION
            and identity.code_fingerprint == decision_monitor.code_fingerprint()
        ),
    }


def _monitor_redact_window(
    result: Mapping[str, object], boot_code: str
) -> dict[str, object]:
    """Never echo the boot code (window URL/argv) into stdout, JSON or logs."""

    def scrub(value: object) -> object:
        if not isinstance(value, str) or not boot_code:
            return value
        return value.replace(boot_code, _MONITOR_REDACTED)

    payload = dict(result)
    url = payload.get("url")
    if isinstance(url, str):
        if boot_code:
            split = urllib.parse.urlsplit(url)
            url = urllib.parse.urlunsplit(
                (split.scheme, split.netloc, split.path, split.query, "")
            )
        payload["url"] = url.replace(boot_code, _MONITOR_REDACTED) if boot_code else url
    payload["argv"] = [scrub(item) for item in (payload.get("argv") or [])]
    return payload


def _monitor_boot_code(url: str, port: int) -> str:
    """Extract the single-use boot code from the instance's own window URL."""
    split = urllib.parse.urlsplit(url)
    if (
        split.scheme != "http"
        or split.hostname != decision_monitor.HOST
        or split.port != int(port)
        or not split.fragment.startswith("boot=")
    ):
        raise decision_monitor.MonitorError(
            "window-unavailable",
            "the instance did not return a loopback window URL with a boot code",
            guide=["rerun 'mw decide monitor' to mint a fresh window code"],
        )
    code = split.fragment[len("boot=") :]
    if not code:
        raise decision_monitor.MonitorError(
            "window-unavailable",
            "the instance returned an empty boot code",
            guide=["rerun 'mw decide monitor' to mint a fresh window code"],
        )
    return code


def _monitor_profile_dir(control_root: pathlib.Path) -> pathlib.Path:
    """Project-isolated Chromium profile (never the user's own browser profile)."""
    override = (os.environ.get(_MONITOR_PROFILE_ENV) or "").strip()
    if override:
        path = pathlib.Path(override).expanduser()
    else:
        local = (os.environ.get("LOCALAPPDATA") or "").strip()
        base = (
            pathlib.Path(local) / "mw" / "monitor-profile"
            if local
            else pathlib.Path.home() / ".cache" / "mw" / "monitor-profile"
        )
        digest = hashlib.sha256(str(control_root).encode("utf-8")).hexdigest()[:16]
        path = base / digest
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        # The spawn reports the real failure; a missing profile dir is not a
        # reason to lose the already healthy monitor instance.
        pass
    return path


def _monitor_browser_executable() -> str | None:
    """Explicit override first, then the module's Chromium probe (never a guess)."""
    override = (os.environ.get(_MONITOR_BROWSER_ENV) or "").strip()
    if override:
        return override
    return decision_monitor.detect_browser()


def _monitor_child_log(root: pathlib.Path) -> pathlib.Path:
    return root / ".mw" / "decide-monitor.log"


def _terminate_monitor_child(proc: object) -> None:
    """Kill only the child this command just spawned (never a recorded stranger)."""
    poll = getattr(proc, "poll", None)
    if callable(poll) and poll() is not None:
        return
    kill = getattr(proc, "kill", None)
    if callable(kill):
        try:
            kill()
        except OSError:
            pass
    wait = getattr(proc, "wait", None)
    if callable(wait):
        try:
            wait(timeout=5)
        except Exception:  # noqa: BLE001 - best-effort cleanup of our own child
            pass


def _wait_monitor_publication(
    root: pathlib.Path,
    proc: subprocess.Popen,
    log_path: pathlib.Path,
    *,
    timeout_s: float = _MONITOR_PUBLISH_TIMEOUT_S,
) -> tuple[decision_monitor.InstanceIdentity, str]:
    """Wait for the detached child to publish its identity + control token.

    The parent holds the start lock for this whole wait, so a reader can never
    observe a half-started instance. Only the child we spawned may publish here.
    """
    deadline = time.monotonic() + timeout_s
    last = "the child did not publish an instance state"
    while True:
        if proc.poll() is not None:
            raise decision_monitor.MonitorError(
                "starter-failed",
                (
                    f"the monitor starter exited with code {proc.returncode} before "
                    f"publishing state (see {log_path})"
                ),
                details={"exit_code": proc.returncode, "log": str(log_path)},
                guide=[f"read {log_path} for the starter error", "rerun 'mw decide monitor'"],
            )
        state, problem = decision_monitor.read_state(root)
        if problem is not None:
            last = problem
        elif state is not None:
            identity = decision_monitor.identity_from_state(state, control_root=root)
            if identity.pid != proc.pid:
                raise decision_monitor.MonitorError(
                    "instance-unknown",
                    (
                        "the state published during startup names a different process "
                        f"(PID {identity.pid}, starter PID {proc.pid}); refusing to adopt it"
                    ),
                    details={"state": state, "starter_pid": proc.pid},
                    guide=decision_monitor.recovery_guide(root),
                )
            token = decision_monitor.read_secret(root)
            if token is not None:
                return identity, token
            last = "the child published an identity without a control token"
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise decision_monitor.MonitorError(
                "starter-failed",
                (
                    f"the monitor starter did not publish within {timeout_s:.0f}s "
                    f"({last}); the child was stopped (see {log_path})"
                ),
                details={"last": last, "log": str(log_path), "starter_pid": proc.pid},
                guide=[f"read {log_path} for the starter error", "rerun 'mw decide monitor'"],
            )
        time.sleep(min(0.05, remaining))


def _start_monitor_child(control_root: pathlib.Path, info: dict[str, object]) -> object:
    """``ensure_instance`` starter: spawn the hidden child and await publication."""
    root = pathlib.Path(control_root)
    argv = _monitor_starter_argv(root)
    cwd = _monitor_starter_cwd(root)
    log_path = _monitor_child_log(root)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    info.clear()
    info.update({"argv": list(argv), "cwd": str(cwd), "log": str(log_path)})
    kwargs: dict[str, object] = {
        "cwd": str(cwd),
        "close_fds": True,
        "stdin": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        # Hidden console, own process group: the monitor outlives this CLI and
        # never pops a window (design M1/M3, same contract as `mw start`).
        kwargs["creationflags"] = (
            subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
        )
    else:
        kwargs["start_new_session"] = True
    with log_path.open("ab") as log_handle:
        proc = subprocess.Popen(  # noqa: S603
            argv, stdout=log_handle, stderr=log_handle, **kwargs  # type: ignore[arg-type]
        )
    info["pid"] = proc.pid
    try:
        identity, token = _wait_monitor_publication(root, proc, log_path)
    except BaseException:
        _terminate_monitor_child(proc)
        raise
    return _SpawnedMonitorInstance(root, proc, identity, token)


def _monitor_open(args: argparse.Namespace, root: pathlib.Path) -> int:
    info: dict[str, object] = {}

    def starter(
        child_root: pathlib.Path,
        _deps: decision_monitor.MonitorDeps,
        _port_range: tuple[int, int],
        _clock: object,
    ) -> object:
        return _start_monitor_child(child_root, info)

    instance = decision_monitor.ensure_instance(
        root, starter=starter, health_wait_s=_MONITOR_HEALTH_WAIT_S, replace_incompatible=True
    )
    reused = isinstance(instance, decision_monitor.AttachedInstance)
    identity = instance._require_identity() if hasattr(instance, "_require_identity") else instance.identity
    payload: dict[str, object] = {
        "instance": {
            **_monitor_identity_payload(identity),
            "reused": reused,
            "starter": None
            if reused
            else {
                "argv": list(info.get("argv") or []),
                "cwd": info.get("cwd"),
                "log": info.get("log"),
            },
        },
        "recovery": getattr(instance, "recovery", None),
        "replacement": getattr(instance, "replacement", None),
        "no_open": bool(getattr(args, "no_open", False)),
        "window": None,
    }
    window: dict[str, object] | None = None
    if not getattr(args, "no_open", False):
        try:
            boot_code = _monitor_boot_code(instance.new_window_url(), identity.port)
        except decision_monitor.MonitorError as exc:
            window = {
                "spawned": False,
                "visibility": "not-opened",
                "mode": None,
                "url": None,
                "argv": [],
                "reason": exc.message,
                "guide": list(exc.guide),
            }
        else:
            window = decision_monitor.launch_app_window(
                executable=_monitor_browser_executable(),
                port=identity.port,
                boot_code=boot_code,
                profile_dir=_monitor_profile_dir(root),
            )
            window = _monitor_redact_window(window, boot_code)
        payload["window"] = window

    if args.json:
        print(json.dumps({"ok": True, "action": "open", **payload}, ensure_ascii=False))
    else:
        mode = "reused" if reused else "replaced" if payload["replacement"] else "started"
        print(
            f"[mw decide monitor] instance {payload['instance']['url']} "
            f"(pid {identity.pid}, {mode})"
        )
        starter_info = payload["instance"].get("starter")  # type: ignore[union-attr]
        if starter_info:
            print(f"[mw decide monitor] starter: {' '.join(starter_info['argv'])}")
            print(f"[mw decide monitor] cwd: {starter_info['cwd']}")
        if getattr(args, "no_open", False):
            print("[mw decide monitor] window: not opened (--no-open)")
        elif window is not None and window.get("spawned"):
            print("[mw decide monitor] window: spawned (visibility not verified)")
        elif window is not None:
            print(
                f"[mw decide monitor] window: NOT opened: {window.get('reason')}",
                file=sys.stderr,
            )
            for line in window.get("guide") or []:
                print(f"[mw decide monitor]   - {line}", file=sys.stderr)
        print("[mw decide monitor] stop it with 'mw decide monitor stop'")
    return 0


def _monitor_status(args: argparse.Namespace, root: pathlib.Path) -> int:
    identity, token = _monitor_read_recorded(root)
    data = decision_monitor.health(identity.port, token)
    if data is None:
        raise decision_monitor.MonitorError(
            "instance-unresponsive",
            (
                f"PID {identity.pid} is recorded as the monitor for {root}, but its "
                f"loopback port {identity.port} did not answer an authenticated health check"
            ),
            details={"state": identity.as_dict()},
            guide=decision_monitor.recovery_guide(root),
        )
    if not decision_monitor.identity_matches(data, identity):
        raise decision_monitor.MonitorError(
            "instance-unresponsive",
            (
                f"port {identity.port} answered, but not with the recorded identity "
                f"(instance {identity.instance_id}); state and secret were left in place"
            ),
            details={"state": identity.as_dict()},
            guide=decision_monitor.recovery_guide(root),
        )
    instance_payload = _monitor_identity_payload(identity)
    instance_payload.update(
        {
            "healthy": True,
            "pid_start_ms": data.get("pid_start_ms"),
            "capture": data.get("capture"),
            "playground": data.get("playground"),
            "transport": data.get("transport"),
        }
    )
    if args.json:
        print(
            json.dumps(
                {
                    "ok": True,
                    "action": "status",
                    "instance": instance_payload,
                    "state_path": str(decision_monitor.state_path(root)),
                },
                ensure_ascii=False,
            )
        )
    else:
        print(
            f"[mw decide monitor] healthy {instance_payload['url']} "
            f"(pid {identity.pid}, instance {identity.instance_id})"
        )
        if not instance_payload["compatible"]:
            print(
                "[mw decide monitor] warning: the running monitor was built from a "
                "different protocol/code fingerprint; stop it before using this build",
                file=sys.stderr,
            )
        print(f"[mw decide monitor] stop it with 'mw decide monitor stop'")
    return 0


def _monitor_stop(args: argparse.Namespace, root: pathlib.Path) -> int:
    identity, token = _monitor_read_recorded(root)
    attached = decision_monitor.AttachedInstance(
        control_root=root, identity=identity, control_token=token
    )
    result = attached.stop()
    if not isinstance(result, dict) or result.get("stopped") is not True:
        detail = result.get("detail") if isinstance(result, dict) else None
        raise decision_monitor.MonitorError(
            "stop-failed",
            str(detail or "the instance did not confirm the stop"),
            details=result if isinstance(result, dict) else {},
            guide=decision_monitor.recovery_guide(root),
        )
    retained = result.get("state") == "retained"
    guide = decision_monitor.recovery_guide(root) if retained else []
    payload = {
        "ok": True,
        "action": "stop",
        "instance": _monitor_identity_payload(identity),
        "stop": result,
        "guide": guide,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(
            f"[mw decide monitor] stopped {_monitor_public_url(identity.port)} "
            f"(pid {identity.pid}, instance {identity.instance_id})"
        )
        if retained:
            print(
                "[mw decide monitor] the state file still names this instance; "
                "no file was deleted:",
                file=sys.stderr,
            )
            for line in guide:
                print(f"[mw decide monitor]   - {line}", file=sys.stderr)
    return 0


def _decide_monitor(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw decide monitor [status|stop]` (design D-001; T10/T12a reuse).

    Root resolution is fail-closed before any action: an unsupported path never
    starts a service and never falls back to cwd. status/stop only read the
    recorded instance; only the bare/open action may create one.
    """
    action = getattr(args, "monitor_action", None) or "open"
    try:
        root, _source = mw_common.resolve_control_root(project_dir, require_control=True)
        root = pathlib.Path(root)
        if action == "open":
            return _monitor_open(args, root)
        if action == "status":
            return _monitor_status(args, root)
        if action == "stop":
            return _monitor_stop(args, root)
        raise decision_monitor.MonitorError(
            "bad-action",
            f"unknown monitor action {action!r}",
            guide=[f"known actions: {', '.join(_MONITOR_ACTIONS)}"],
        )
    except (decision_monitor.MonitorError, mw_common.ControlRootError) as exc:
        return _monitor_report_error(args, action, exc)


def _join_monitor_stop_threads(timeout_s: float = 10.0) -> None:
    """Let the module's post-response shutdown thread finish before exit.

    ``decision_monitor`` answers ``/api/shutdown`` first and removes its own
    state/secret from a daemon thread (``request_shutdown``); ``serve()`` then
    returns on the main thread as soon as ``stop()`` flips its flag. Without
    this join the interpreter can exit in between and leave a residue. The CLI
    waits here instead of deleting anything itself (the monitor module owns the
    files).
    """
    deadline = time.monotonic() + max(timeout_s, 0.0)
    for thread in threading.enumerate():
        if (
            thread.name != "decide-monitor-stop"
            or thread is threading.current_thread()
            or not thread.is_alive()
        ):
            continue
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        thread.join(timeout=remaining)


def _monitor_starter_entry(argv: list[str]) -> int:
    """Hidden detached-child entry: run the blocking monitor service.

    Never registered as an argparse subcommand (it stays out of `--help`). The
    CLI spawns ``python mw.py _decide_monitor_starter --project <root>`` with an
    explicit cwd; the child publishes its own identity + control token and then
    blocks in :func:`decision_monitor.serve`. It prints no token.
    """
    parser = argparse.ArgumentParser(prog="mw _decide_monitor_starter", add_help=False)
    parser.add_argument("--project", required=True)
    parsed = parser.parse_args(argv)
    try:
        root, _source = mw_common.resolve_control_root(
            pathlib.Path(parsed.project), require_control=True
        )
        code = decision_monitor.serve(root)
        _join_monitor_stop_threads()
        return code
    except (decision_monitor.MonitorError, mw_common.ControlRootError) as exc:
        print(f"[mw decide monitor starter] {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - the log is the parent's only diagnosis
        print(
            f"[mw decide monitor starter] {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1



# ── Subcommand: target (dual-workspace config, mw-dual-workspace D-011) ──────

def _yml_scalar(value: str) -> str:
    """Single-quoted YAML scalar (no escape sequences; Windows paths safe)."""
    return "'" + value.replace("'", "''") + "'"


def _apply_bootstrap_line(text: str, key: str, value: str | None) -> str:
    """Line-level top-level `key: value` update — comments, section bodies and
    line endings elsewhere are preserved byte-for-byte (design D-010: the three
    profile sections are hand-maintained; `target set` never rewrites them via
    YAML round-trip). value=None drops the key."""
    lines = text.splitlines(keepends=True)
    pattern = re.compile(rf"^{re.escape(key)}\s*:")
    out: list[str] = []
    replaced = False
    for line in lines:
        if pattern.match(line):
            if value is not None:
                ending = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
                out.append(f"{key}: {value}{ending}")
            replaced = True
        else:
            out.append(line)
    if value is not None and not replaced:
        idx = 0
        while idx < len(out) and (out[idx].lstrip().startswith("#") or out[idx].strip() == ""):
            idx += 1
        out.insert(idx, f"{key}: {value}\n")
    return "".join(out)


def _target_template(game: str, engine: str | None, vcs: str | None, uproject: str | None) -> str:
    lines = [
        "# Dual-workspace target config (mw target set). Dispatch requires an explicit mode.",
        "# Bootstrap fields are managed by `mw target set/clear`; the three sections",
        "# below are hand-maintained profiles (mw-dual-workspace design D-010).",
        "mode: dual",
        f"game: {game}",
    ]
    if engine is not None:
        lines.append(f"engine: {engine}")
    if vcs is not None:
        lines.append(f"vcs: {vcs}")
    if uproject is not None:
        lines.append(f"uproject: {uproject}")
    lines += [
        "",
        "toolchain:",
        "  # Dual-mode UE project: command templates with {game}/{engine}/{uproject}",
        "  # placeholders (UE game repo + engine source repo, MSVC/UBT). PM-side execution",
        "  # goes through `mw ue-toolchain run <name> [--args \"...\"]`: runs from the control",
        "  # root, archives cmd.txt / run.log / exit.txt / errors.txt / meta.json (exit",
        "  # code + error-signature scan + --watch EOL-normalized before/after hashes).",
        "  # mw exit code = clean exit AND zero signature lines AND zero --watch drift;",
        "  # error signatures are the MSVC/UE set — the run evidence discipline itself is",
        "  # toolchain-agnostic. Practice guide (per-project parts: UBT args, modal",
        "  # windows, fixtures): docs/dual-toolchain-practice-guide.md",
        "  # build_editor: '\"{engine}/Engine/Build/BatchFiles/Build.bat\" ProjEditor Win64 Development -project=\"{uproject}\" -WaitMutex'",
        "  # build_local: same template + -NoUBA -MaxParallelActions=16   # no-Horde fallback",
        "",
        "ignore:",
        "  # L1 deny globs for read/ls/find/grep (absolute or game-root-relative",
        "  # minimatch basis). Uncomment and extend:",
        "  # deny_globs:",
        "  #   - \"**/*.uasset\"",
        "  #   - \"**/DerivedDataCache/**\"",
        "",
        "contract:",
        "  # forbidden_paths: []",
        "  # conventions: |",
        "  #   project conventions injected into every dispatched task.md",
        "  # docs: []",
        "",
    ]
    return "\n".join(lines)


def _print_target_summary(config: dict) -> None:
    print(f"[mw target] mode: {config['mode']} (source: {config['source']})")
    print(f"[mw target] control root: {config['control_root']}")
    print(f"[mw target] game root:    {config['game_root']}")
    print(f"[mw target] engine root:  {config['engine_root'] or '-'}")
    print(f"[mw target] vcs: {config['vcs'] or '-'}  uproject: {config['uproject'] or '-'}")
    if config["toolchain"]:
        print(f"[mw target] toolchain commands: {', '.join(sorted(config['toolchain']))}")
    # Conditionally appended (mw-dual-additional-write-roots AC-002): the
    # undeclared golden stays at dual 6 lines / single 5 lines.
    if config["mode"] == "dual":
        for root_path in config.get("additional_write_roots") or []:
            print(f"[mw target] additional write root: {root_path}")


def _target_set(project_dir: pathlib.Path, args: argparse.Namespace) -> int:
    game = pathlib.Path(args.game).resolve()
    if not game.is_dir():
        print(f"[mw target set] Error: game root not found: {game}", file=sys.stderr)
        return 1
    engine: str | None = None
    if args.engine is not None:
        engine_path = pathlib.Path(args.engine).resolve()
        if not engine_path.is_dir():
            print(f"[mw target set] Error: engine root not found: {engine_path}", file=sys.stderr)
            return 1
        engine = _yml_scalar(str(engine_path))
    vcs = args.vcs
    uproject: str | None = None
    if args.uproject is not None:
        candidate = pathlib.Path(args.uproject)
        if not candidate.is_absolute():
            candidate = game / candidate
        if not candidate.is_file():
            print(f"[mw target set] Error: uproject not found: {candidate}", file=sys.stderr)
            return 1
        uproject = _yml_scalar(args.uproject)

    yml = mw_common.target_yml_path(project_dir)
    yml.parent.mkdir(parents=True, exist_ok=True)
    if yml.exists():
        text = yml.read_text(encoding="utf-8")
        try:
            raw = _try_parse_yml(text)
        except mw_common.TargetConfigError as e:
            # FIX-7: a parseable but non-mapping file is never an empty v1 —
            # refuse instead of migrating/rewriting on top of it.
            print(f"[mw target set] Error ({e.kind}): {e}", file=sys.stderr)
            return 1
        if raw is not None and _yml_shape(raw) == "v2":
            # v2 file: the dual block is the target of the bootstrap write and
            # `active` flips to dual (new branch, design D-008; the v1 flat
            # write below is byte-identical to the historical one — AC-013).
            exact = _read_yml_exact(yml)
            if raw.get("dual") is not None and not _block_layout_ok(exact, "dual"):
                print(
                    f"[mw target set] Error: {_FLOW_LAYOUT_MSG.format(block='dual')}",
                    file=sys.stderr,
                )
                return 1
            exact = _apply_bootstrap_line(exact, "active", "dual")
            exact = _apply_mode_block(
                exact,
                "dual",
                [
                    ("game", _yml_scalar(str(game))),
                    ("engine", engine),
                    ("vcs", f"{vcs}" if vcs is not None else None),
                    ("uproject", uproject),
                ],
                None,
            )
            try:
                _atomic_write_yml(yml, exact)
            except OSError as e:
                print(f"[mw target set] Error: writing {yml} failed: {e}", file=sys.stderr)
                return 1
        elif raw is not None and _yml_shape(raw) == "mixed":
            print(f"[mw target set] Error: {_MIXED_FORMAT_MSG}", file=sys.stderr)
            return 1
        else:
            # v1 (or unparseable) file: the historical flat line write, unchanged
            text = _apply_bootstrap_line(text, "mode", "dual")
            text = _apply_bootstrap_line(text, "game", _yml_scalar(str(game)))
            text = _apply_bootstrap_line(text, "engine", engine)
            text = _apply_bootstrap_line(text, "vcs", f"{vcs}" if vcs is not None else None)
            text = _apply_bootstrap_line(text, "uproject", uproject)
            yml.write_text(text, encoding="utf-8")
    else:
        yml.write_text(
            _target_template(_yml_scalar(str(game)), engine, vcs, uproject),
            encoding="utf-8",
        )
    try:
        config = mw_common.load_target_config(project_dir)
    except mw_common.TargetConfigError as e:
        # Bootstrap fields are written; a hand-maintained section is broken.
        print(f"[mw target set] Warning: config resolves with an error ({e.kind}): {e}", file=sys.stderr)
        return 1
    _print_target_summary(config)
    return 0


def _print_workspace_mode_guidance(project_dir: pathlib.Path) -> None:
    """Explain explicit dispatch configuration without choosing a project mode."""
    print("[mw] Worker dispatch requires an explicit workspace mode; single/default cannot dispatch.")
    print(f"[mw] single: write 'active: single' to {mw_common.target_yml_path(project_dir)}")
    print(f'[mw] dual: mw target set --project "{project_dir}" --game <dir> [--engine <dir>]')
    print(f'[mw] partition: mw partition set --project "{project_dir}" --parent <dir> --partition <dir>')


def _target_clear(project_dir: pathlib.Path) -> int:
    """`mw target clear` (mw-target-partition FIX-6): a v1 file keeps the
    historical whole-file unlink (zero change); a v2 file clears only the
    dual block — active: dual → single, a parked partition block survives,
    and the file is deleted only when no mode block remains (symmetric to
    `mw partition clear`, AC-011)."""
    yml = mw_common.target_yml_path(project_dir)
    if not yml.exists():
        print("[mw target clear] no target.yml — nothing to clear")
        _print_workspace_mode_guidance(project_dir)
        return 0
    exact = _read_yml_exact(yml)
    try:
        raw = _try_parse_yml(exact)
    except mw_common.TargetConfigError as e:
        print(f"[mw target clear] Error ({e.kind}): {e}", file=sys.stderr)
        return 1
    if raw is None:
        print(
            "[mw target clear] Error: target.yml is not valid YAML — fix or remove it first",
            file=sys.stderr,
        )
        return 1
    shape = _yml_shape(raw)
    if shape == "mixed":
        print(f"[mw target clear] Error: {_MIXED_FORMAT_MSG}", file=sys.stderr)
        return 1
    if shape != "v2":
        # v1 flat file: the historical behavior — remove the whole file
        try:
            yml.unlink()
        except OSError as e:
            print(f"[mw target clear] Error: removing {yml} failed: {e}", file=sys.stderr)
            return 1
        print(f"[mw target clear] removed {yml} — queries resolve to single/default")
        _print_workspace_mode_guidance(project_dir)
        return 0
    exact, promote_error = _promote_top_level_additional_roots(exact, raw)
    if promote_error is not None:
        print(f"[mw target clear] Error: {promote_error}", file=sys.stderr)
        return 1
    if not isinstance(raw.get("dual"), dict):
        print("[mw target clear] no dual block — nothing to clear")
        return 0
    lines = exact.splitlines(keepends=True)
    header_idx = _find_block_header(lines, "dual")
    if header_idx is None:
        print(f"[mw target clear] Error: {_FLOW_LAYOUT_MSG.format(block='dual')}", file=sys.stderr)
        return 1
    end = _block_end(lines, header_idx)
    start = header_idx
    if start > 0 and lines[start - 1].strip() == "":
        start -= 1  # the separator blank line appended with the block
    del lines[start:end]
    text = "".join(lines)
    was_active = raw.get("active") == "dual"
    if was_active:
        text = _apply_bootstrap_line(text, "active", "single")
    if not isinstance(raw.get("partition"), dict):
        # no mode block remains — the file carries no mode config anymore
        try:
            yml.unlink()
        except OSError as e:
            print(f"[mw target clear] Error: removing {yml} failed: {e}", file=sys.stderr)
            return 1
        print(f"[mw target clear] removed dual block; no mode blocks remain — deleted {yml}")
        _print_workspace_mode_guidance(project_dir)
        return 0
    try:
        _atomic_write_yml(yml, text)
    except OSError as e:
        print(f"[mw target clear] Error: writing {yml} failed: {e}", file=sys.stderr)
        return 1
    if was_active:
        print("[mw target clear] removed dual block, active: single (partition block kept)")
    else:
        print(f"[mw target clear] removed parked dual block (active stays {raw.get('active')})")
    return 0


def _target_show(project_dir: pathlib.Path) -> int:
    try:
        config = mw_common.load_target_config(project_dir)
    except mw_common.TargetConfigError as e:
        print(f"[mw target show] Error ({e.kind}): {e}", file=sys.stderr)
        return 1
    if config["mode"] == "partition":
        # AC-018a: the partition family owns the view while partition is active
        print(
            "[mw target show] Error: active mode is partition — use `mw partition show` "
            "(partition fields are not part of the target/dual view)",
            file=sys.stderr,
        )
        return 1
    _print_target_summary(config)
    render_failed = False
    for name, command in sorted(config["toolchain"].items()):
        try:
            rendered = mw_common.render_toolchain_command(command, config)
            print(f"[mw target]   {name}: {rendered}")
        except mw_common.TargetConfigError as e:
            render_failed = True
            print(f"[mw target]   {name}: ERROR ({e.kind}): {e}", file=sys.stderr)
    if config["ignore"]["deny_globs"]:
        print(f"[mw target] deny_globs: {len(config['ignore']['deny_globs'])} rule(s)")
    return 1 if render_failed else 0


def _target_on(project_dir: pathlib.Path) -> int:
    """`mw target on` (AC-023, symmetric to `mw partition on`): v2 file with a
    usable dual block → active: dual. v1 files are rejected with the
    migration hint (on/off require v2; `mw partition set` is the migration
    path — `mw target set` keeps writing v1 on v1 files, AC-013)."""
    yml = mw_common.target_yml_path(project_dir)
    if not yml.exists():
        print(
            "[mw target on] Error: no target.yml — run `mw target set --game <dir> ...` first",
            file=sys.stderr,
        )
        return 1
    exact = _read_yml_exact(yml)
    try:
        raw = _try_parse_yml(exact)
    except mw_common.TargetConfigError as e:
        print(f"[mw target on] Error ({e.kind}): {e}", file=sys.stderr)
        return 1
    if raw is None:
        print(
            "[mw target on] Error: target.yml is not valid YAML — fix or remove it first",
            file=sys.stderr,
        )
        return 1
    shape = _yml_shape(raw)
    if shape == "mixed":
        print(f"[mw target on] Error: {_MIXED_FORMAT_MSG}", file=sys.stderr)
        return 1
    if shape == "v1":
        print(
            "[mw target on] Error: target.yml is v1 format — on/off require v2; run "
            "`mw partition set ...` (it migrates v1 to v2 with a .bak backup)",
            file=sys.stderr,
        )
        return 1
    block = raw.get("dual")
    if not isinstance(block, dict) or block.get("game") is None:
        print(
            "[mw target on] Error: no usable dual block (game root missing) — run "
            "`mw target set --game <dir> ...` first",
            file=sys.stderr,
        )
        return 1
    if not _block_layout_ok(exact, "dual"):
        print(f"[mw target on] Error: {_FLOW_LAYOUT_MSG.format(block='dual')}", file=sys.stderr)
        return 1
    text = _apply_bootstrap_line(exact, "active", "dual")
    try:
        _atomic_write_yml(yml, text)
    except OSError as e:
        print(f"[mw target on] Error: writing {yml} failed: {e}", file=sys.stderr)
        return 1
    try:
        mw_common.load_target_config(project_dir)
    except mw_common.TargetConfigError as e:
        print(
            f"[mw target on] Warning: active is now dual but the config resolves with "
            f"an error ({e.kind}): {e}",
            file=sys.stderr,
        )
        return 1
    print("[mw target on] active: dual (takes effect on the next worker spawn; no serve restart needed)")
    return 0


def _target_off(project_dir: pathlib.Path) -> int:
    """`mw target off` (AC-023, symmetric to `mw partition off`): active dual →
    active single, dual block kept. Everything else is an idempotent no-op
    (exit 0) except v1 files, which carry the migration hint (AC-023)."""
    yml = mw_common.target_yml_path(project_dir)
    if not yml.exists():
        print("[mw target off] dual mode is not active (no target.yml) — nothing to do")
        _print_workspace_mode_guidance(project_dir)
        return 0
    exact = _read_yml_exact(yml)
    try:
        raw = _try_parse_yml(exact)
    except mw_common.TargetConfigError as e:
        print(f"[mw target off] Error ({e.kind}): {e}", file=sys.stderr)
        return 1
    if raw is None:
        print(
            "[mw target off] Error: target.yml is not valid YAML — fix or remove it first",
            file=sys.stderr,
        )
        return 1
    shape = _yml_shape(raw)
    if shape == "mixed":
        print(f"[mw target off] Error: {_MIXED_FORMAT_MSG}", file=sys.stderr)
        return 1
    if shape == "v1":
        print(
            "[mw target off] Error: target.yml is v1 format — on/off require v2; run "
            "`mw partition set ...` (it migrates v1 to v2 with a .bak backup)",
            file=sys.stderr,
        )
        return 1
    if raw.get("active") != "dual":
        print(f"[mw target off] dual mode is not active (active: {raw.get('active')}) — nothing to do")
        return 0
    exact, promote_error = _promote_top_level_additional_roots(exact, raw)
    if promote_error is not None:
        print(f"[mw target off] Error: {promote_error}", file=sys.stderr)
        return 1
    text = _apply_bootstrap_line(exact, "active", "single")
    try:
        _atomic_write_yml(yml, text)
    except OSError as e:
        print(f"[mw target off] Error: writing {yml} failed: {e}", file=sys.stderr)
        return 1
    print("[mw target off] active: single (dual block kept; takes effect on the next worker spawn)")
    return 0


def _target_vcs(project_dir: pathlib.Path, vcs_arg: str | None) -> int:
    """Inspect or update only the `vcs` field of an existing dual target.yml."""
    if vcs_arg is None:
        try:
            config = mw_common.load_target_config(project_dir)
        except mw_common.TargetConfigError as e:
            print(f"[mw target vcs] Error ({e.kind}): {e}", file=sys.stderr)
            return 1
        effective = config["vcs"] or "p4 (default)"
        print(f"[mw target vcs] mode: {config['mode']}  vcs: {effective}")
        return 0
    normalized = "none" if vcs_arg.strip().lower() == "local" else vcs_arg.strip().lower()
    if normalized not in ("p4", "git", "none"):
        print(f"[mw target vcs] Error: vcs must be one of p4, git, none (or local), got {vcs_arg!r}", file=sys.stderr)
        return 1
    yml = mw_common.target_yml_path(project_dir)
    if not yml.exists():
        print(
            "[mw target vcs] Error: no target.yml — configure dual mode first with `mw target set --game <dir>`",
            file=sys.stderr,
        )
        return 1
    exact = _read_yml_exact(yml)
    try:
        raw = _try_parse_yml(exact)
    except mw_common.TargetConfigError as e:
        print(f"[mw target vcs] Error ({e.kind}): {e}", file=sys.stderr)
        return 1
    if raw is None:
        print("[mw target vcs] Error: target.yml is not valid YAML — fix or remove it first", file=sys.stderr)
        return 1
    shape = _yml_shape(raw)
    if shape == "mixed":
        print(f"[mw target vcs] Error: {_MIXED_FORMAT_MSG}", file=sys.stderr)
        return 1
    if shape == "v2":
        block = raw.get("dual")
        if not isinstance(block, dict) or block.get("game") is None:
            print(
                "[mw target vcs] Error: no usable dual block (game root missing) — run `mw target set --game <dir>` first",
                file=sys.stderr,
            )
            return 1
        if not _block_layout_ok(exact, "dual"):
            print(f"[mw target vcs] Error: {_FLOW_LAYOUT_MSG.format(block='dual')}", file=sys.stderr)
            return 1
        updated = _apply_mode_block(exact, "dual", [("vcs", normalized)], None)
    else:
        if raw.get("mode") != "dual" and raw.get("game") is None:
            print(
                "[mw target vcs] Error: target.yml is not configured for dual mode — run `mw target set --game <dir>` first",
                file=sys.stderr,
            )
            return 1
        updated = _apply_bootstrap_line(exact, "vcs", normalized)
    try:
        _atomic_write_yml(yml, updated)
    except OSError as e:
        print(f"[mw target vcs] Error: writing {yml} failed: {e}", file=sys.stderr)
        return 1
    try:
        config = mw_common.load_target_config(project_dir)
    except mw_common.TargetConfigError as e:
        print(f"[mw target vcs] Warning: config resolves with an error ({e.kind}): {e}", file=sys.stderr)
        return 1
    _print_target_summary(config)
    return 0


def cmd_target(args: argparse.Namespace) -> int:
    """Dual-workspace target config: set bootstrap fields / clear / show the
    resolved view (mw-dual-workspace AC-005, D-011) + on/off mode switching
    (mw-target-partition AC-023) + in-place vcs switching."""
    project_dir = pathlib.Path(args.project).resolve()
    action = args.target_action
    if action == "show":
        return _target_show(project_dir)
    if action == "vcs":
        return _target_vcs(project_dir, getattr(args, "vcs_value", None))
    if action == "skills-sync":
        return dual_skills.sync(project_dir)
    if action == "set":
        result = _target_set(project_dir, args)
    else:
        handlers = {"clear": _target_clear, "on": _target_on, "off": _target_off}
        result = handlers[action](project_dir)
    return result or dual_skills.sync(project_dir)


# ── Subcommand: toolchain (dual-mode discipline, practice guide) ───────────

def _toolchain_run_dir(control_root: pathlib.Path, out_parent: pathlib.Path | None, name: str) -> pathlib.Path:
    """Fresh run directory <stamp>-<name> under --out (default the
    machine-local .mw/toolchain-runs). Same-second collisions get a -2/-3
    suffix instead of failing."""
    parent = out_parent if out_parent is not None else control_root / ".mw" / "toolchain-runs"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    run_dir = parent / f"{stamp}-{name}"
    n = 2
    while run_dir.exists():
        run_dir = parent / f"{stamp}-{name}-{n}"
        n += 1
    run_dir.mkdir(parents=True)
    return run_dir


def _toolchain_load_config(project_dir: pathlib.Path) -> dict | None:
    """Fail-closed config load for the toolchain subcommands: prints the
    TargetConfigError and returns None (caller returns exit 1)."""
    try:
        return mw_common.load_target_config(project_dir)
    except mw_common.TargetConfigError as e:
        print(f"[mw ue-toolchain] Error: target config {e.kind}: {e}", file=sys.stderr)
        return None


def _toolchain_run_refusal(args: argparse.Namespace, message: str, reason: str, *, requested: str | None = None) -> int:
    """Refuse a `ue-toolchain run` request before it creates anything.

    Keeps the human-readable stderr line and, with `--json`, emits the same
    machine-readable refusal object the `ue-build submit` entry already uses
    (`ok=false`, `reason`, `started=false`). `started=false` is the only positive
    zero-start fact `ue-build`'s production exec accepts: without it a missing run
    dir/cmd.txt/meta.json is *unknown* (and blocks the queue), never a proof that
    nothing was launched.
    """
    payload: dict = {"ok": False, "error": message, "reason": reason, "started": False}
    if requested is not None:
        payload["prepare"] = requested
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    print(f"[mw ue-toolchain] Error: {message}", file=sys.stderr)
    return 1


def _toolchain_run(args: argparse.Namespace) -> int:
    """Execute toolchain.<name> from the control root with the practice
    guide's evidence discipline (§2.2/§2.3/§4.2): verbatim cmd.txt, UTF-8
    combined run.log (.log extension — quality gates only scan *.log),
    exit.txt, errors.txt + meta.json (error-signature scan; --watch proves
    watched sources were not edited while the command ran, EOL-normalized
    so autocr lf flips are not false drift). Verdict = exit 0 AND zero
    error lines AND zero drift; anything else exits 1 so scripts can gate
    on it (differential acceptance compares two runs' errors.txt sets).

    --timeout-sec is a HARD execution deadline for the command's whole process
    tree (ue_build_process.run_bounded -> Job Object on win32), not a wait
    timeout: on expiry the tree is terminated and its exit confirmed before the
    verdict is written. --prepare is refused before start: no native, provably
    bounded preparation entry point exists, so nothing dangerous is ever claimed
    safe and no UBT is launched for a preparation-only request. The same refusal
    also covers a rendered command that carries an action-graph export flag
    (ue_build.PREPARATION_FLAG_TOKENS).

    Every pre-launch refusal (bad deadline, `--prepare`, target-config/unknown
    toolchain/render failure, export flag) also prints, with `--json`, the same
    machine-readable object `ue-build submit` uses (`ok=false`, `reason`,
    `started=false`). `started=false` is the supervisor's own positive zero-start
    statement: `ue-build`'s production exec accepts it as `not-started` and treats
    a missing run dir/cmd.txt/meta.json as *unknown* otherwise."""
    try:
        # Validate before any side effect (run dir, cmd.txt, spawn): a bad
        # deadline must be refused pre-start, never coerced to a default.
        timeout_sec = ue_build_process.validate_timeout_sec(
            getattr(args, "timeout_sec", None), flag="--timeout-sec"
        )
    except ue_build_process.ExecutionDeadlineError as exc:
        return _toolchain_run_refusal(args, str(exc), "execution-deadline-rejected")
    prepare_mode = (getattr(args, "prepare", None) or "").strip()
    if prepare_mode:
        # Refused before the run dir, cmd.txt and the spawn: a preparation-only
        # request must never reach a toolchain command that could preprocess, delete
        # outdated items, rewrite action history or create output directories.
        return _toolchain_run_refusal(
            args,
            f"{ue_build.PREPARATION_UNSUPPORTED_MESSAGE} "
            f"(--prepare={prepare_mode!r}, reason={ue_build.PREPARATION_UNSUPPORTED_REASON})",
            ue_build.PREPARATION_UNSUPPORTED_REASON,
            requested=prepare_mode,
        )
    project_dir = pathlib.Path(args.project).resolve()
    try:
        config = mw_common.load_target_config(project_dir)
    except mw_common.TargetConfigError as exc:
        return _toolchain_run_refusal(
            args, f"target config {exc.kind}: {exc}", "target-config-error"
        )
    toolchain = config.get("toolchain") or {}
    template = toolchain.get(args.name)
    if template is None:
        return _toolchain_run_refusal(
            args,
            f"no toolchain command named '{args.name}' "
            f"(configured: {', '.join(toolchain) or 'none'})",
            "unknown-toolchain",
        )
    try:
        command = mw_common.render_toolchain_command(template, config)
    except mw_common.TargetConfigError as e:
        return _toolchain_run_refusal(args, f"{e.kind}: {e}", "toolchain-command-unrenderable")
    # forwarded extra args (--args "...") are appended verbatim; a single
    # string sidesteps argparse's REMAINDER quirk (everything after the name
    # positional would be swallowed, including --project)
    if args.args and args.args.strip():
        command = command + " " + args.args.strip()
    # The same frozen preparation policy as `ue-build submit`, also covering a
    # toolchain template that itself switches UBT into action-graph export mode.
    # Still before the run dir, cmd.txt and the spawn: nothing is launched for it.
    try:
        ue_build.refuse_unsupported_preparation(prepare_mode, command)
    except ue_build.UeBuildPreparationUnsupported as exc:
        return _toolchain_run_refusal(
            args,
            f"{exc} (reason={ue_build.PREPARATION_UNSUPPORTED_REASON})",
            ue_build.PREPARATION_UNSUPPORTED_REASON,
            requested=exc.requested,
        )

    control_root = pathlib.Path(config["control_root"])
    out_parent = pathlib.Path(args.out).resolve() if args.out else None
    run_dir = _toolchain_run_dir(control_root, out_parent, args.name)

    watched: list[dict] = []
    for w in args.watch or []:
        p = pathlib.Path(w)
        if not p.is_absolute():
            p = control_root / p
        watched.append({
            "path": str(p),
            "before": mw_common.sha256_eol_normalized(p) if p.is_file() else None,
            "after": None,
        })

    (run_dir / "cmd.txt").write_text(command + "\n", encoding="utf-8", newline="\n")
    print(f"[mw ue-toolchain] run: {command}")
    print(f"[mw ue-toolchain] dir: {run_dir}")
    try:
        exec_res = ue_build_process.run_bounded(
            command,
            shell=True,
            cwd=str(control_root),
            timeout_sec=timeout_sec,
            log_path=run_dir / "run.log",
        )
    except ue_build_process.ProcessSupervisionError as exc:
        # Fail closed: no tree supervision means no execution and no verdict.
        (run_dir / "run.log").write_text(f"[mw ue-toolchain] {exc}\n", encoding="utf-8", newline="\n")
        (run_dir / "exit.txt").write_text("1\n", encoding="utf-8", newline="\n")
        (run_dir / "errors.txt").write_text("", encoding="utf-8", newline="\n")
        (run_dir / "meta.json").write_text(
            json.dumps(
                {
                    "name": args.name,
                    "template": template,
                    "command": command,
                    "cwd": str(control_root),
                    "exit_code": 1,
                    "seconds": 0.0,
                    "error_line_count": 0,
                    "watched_drift_count": 0,
                    "watched": [],
                    "timeout_sec": timeout_sec,
                    "timed_out": False,
                    "cleanup_confirmed": False,
                    "ok": False,
                    "reason": "process-supervision-unavailable",
                    "run_dir": str(run_dir),
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
            newline="\n",
        )
        print(f"[mw ue-toolchain] Error: {exc}", file=sys.stderr)
        return 1
    seconds = float(exec_res["seconds"])
    returncode = int(exec_res["exit_code"])
    log_text = (run_dir / "run.log").read_text(encoding="utf-8", errors="replace")
    (run_dir / "exit.txt").write_text(f"{returncode}\n", encoding="utf-8", newline="\n")
    error_lines = mw_common.scan_build_error_lines(log_text)
    (run_dir / "errors.txt").write_text(
        "".join(line + "\n" for line in error_lines), encoding="utf-8", newline="\n"
    )
    for entry in watched:
        p = pathlib.Path(entry["path"])
        entry["after"] = mw_common.sha256_eol_normalized(p) if p.is_file() else None
        entry["drift"] = entry["after"] != entry["before"]
    drift = [e for e in watched if e["drift"]]

    timed_out = bool(exec_res["timed_out"])
    cleanup_confirmed = bool(exec_res["cleanup_confirmed"])
    tree_terminated_after_exit = bool(exec_res.get("tree_terminated_after_exit"))
    if not cleanup_confirmed:
        reason = "timeout-cleanup-unconfirmed" if timed_out else "tree-exit-unconfirmed"
    elif timed_out:
        reason = "timeout"
    elif tree_terminated_after_exit:
        # Unbounded (no --timeout-sec) legacy call whose parent exited while its own
        # descendants were still alive: they were terminated, so the run is never a
        # clean success and the parent's exit code is not reported as one.
        reason = "residual-tree-terminated-after-parent-exit"
    elif returncode != 0:
        reason = "toolchain-failed"
    elif error_lines:
        reason = "error-signatures"
    elif drift:
        reason = "watch-drift"
    else:
        reason = None
    ok = (
        returncode == 0
        and not error_lines
        and not drift
        and not timed_out
        and cleanup_confirmed
        and not tree_terminated_after_exit
    )
    meta = {
        "name": args.name,
        "template": template,
        "command": command,
        "cwd": str(control_root),
        "exit_code": returncode,
        "seconds": round(seconds, 2),
        "error_line_count": len(error_lines),
        "watched_drift_count": len(drift),
        "watched": watched,
        "timeout_sec": timeout_sec,
        "timed_out": timed_out,
        "cleanup_confirmed": cleanup_confirmed,
        "tree_terminated_after_exit": bool(exec_res.get("tree_terminated_after_exit")),
        "tree_cleanup": exec_res.get("cleanup_detail"),
        "ok": ok,
        "reason": reason,
        "run_dir": str(run_dir),
    }
    (run_dir / "meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n"
    )
    print(
        f"[mw ue-toolchain] exit={returncode} seconds={seconds:.1f} "
        f"error_lines={len(error_lines)} watched_drift={len(drift)}/{len(watched)} "
        f"— {'OK' if ok else 'ATTENTION'}"
    )
    if timed_out:
        print(
            f"[mw ue-toolchain] deadline: timeout after {timeout_sec:g}s "
            f"(tree cleanup confirmed={cleanup_confirmed})",
            file=sys.stderr,
        )
    if tree_terminated_after_exit:
        print(
            "[mw ue-toolchain] unbounded run (no --timeout-sec): the command exited "
            "while its own descendants were still running; they were terminated, so "
            "this is NOT a clean success. Pass --timeout-sec for a bounded run.",
            file=sys.stderr,
        )
    if args.json:
        print(json.dumps(meta, indent=2, ensure_ascii=False))
    return 0 if ok else 1


def _toolchain_targets(args: argparse.Namespace) -> int:
    """List UE build target names discovered from <game>/Source/*.Target.cs
    (practice §2.1: names are read, never guessed)."""
    project_dir = pathlib.Path(args.project).resolve()
    config = _toolchain_load_config(project_dir)
    if config is None:
        return 1
    targets = mw_common.discover_build_targets(config["game_root"])
    if not targets:
        print(f"[mw ue-toolchain] no *.Target.cs under {config['game_root']}\\Source (non-UE game root?)")
        return 0
    for t in targets:
        print(f"- {t['name']} ({t['kind']}) — {t['file']}")
    print("[mw ue-toolchain] editor targets end in 'Editor'; use them for incremental editor builds")
    return 0


def _toolchain_hash(args: argparse.Namespace) -> int:
    """EOL-normalized sha256 (practice §5.5) for freeze/drift checks."""
    for raw in args.files:
        p = pathlib.Path(raw)
        if not p.is_file():
            print(f"[mw ue-toolchain] Error: not a file: {p}", file=sys.stderr)
            return 1
        print(f"{mw_common.sha256_eol_normalized(p)}  {p}")
    return 0


def cmd_toolchain(args: argparse.Namespace) -> int:
    if args.toolchain_action == "run":
        return _toolchain_run(args)
    if args.toolchain_action == "targets":
        return _toolchain_targets(args)
    return _toolchain_hash(args)


def cmd_ue_deploy(args: argparse.Namespace) -> int:
    """Forward dual deployment to its isolated implementation."""
    return ue_deploy.cmd_ue_deploy(args)


def cmd_ue_build(args: argparse.Namespace) -> int:
    """Forward dual coalescing UE build queue commands to ue_build."""
    return ue_build.cmd_ue_build(args)


def cmd_ue_verify(args: argparse.Namespace) -> int:
    """Forward dual UE verification commands to ue_verify."""
    return ue_verify.cmd_ue_verify(args)


# ── Subcommand: rag (RAG server config + skill sync, mw-rag-integration) ────
#
# Verbs (D-010): list / probe / sync (`audit` is added by T-10). `sync` is the
# ONLY writer of <project>/.pi/skills/mw-rag.md (D-012/AC-017) — the pi session
# itself never installs or removes it (D-014, zero write surface). `probe` is
# diagnostic: an unreachable server is reported, never raised and never an
# exit code (design §4.2, 5s per enabled server, enabled set only).

_RAG_SKILL_SOURCE_RELATIVE = ("skills", "mw-rag", "SKILL.md")
_RAG_SKILL_INSTALL_RELATIVE = (".pi", "skills", "mw-rag.md")
_RAG_PROBE_TIMEOUT_S = 5.0
_RAG_MCP_PROTOCOL_VERSION = "2025-03-26"
_RAG_CAPABILITY_KEYS = ("graph", "chat", "rewrite")


def _rag_skill_source() -> pathlib.Path:
    """Framework-repo skill source (never resolved through cwd)."""
    return _SCRIPT_DIR.joinpath(*_RAG_SKILL_SOURCE_RELATIVE)


def _rag_skill_target(project_dir: pathlib.Path) -> pathlib.Path:
    """pi project-level skill slot: <project>/.pi/skills/mw-rag.md."""
    return pathlib.Path(project_dir).joinpath(*_RAG_SKILL_INSTALL_RELATIVE)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: pathlib.Path) -> str | None:
    try:
        return _sha256_bytes(path.read_bytes())
    except OSError:
        return None


def _rag_enabled(config: dict) -> list[str]:
    return [
        name for name in (config.get("enabled") or [])
        if isinstance(name, str) and name.strip()
    ]


def _rag_skill_state(project_dir: pathlib.Path) -> dict:
    """Installation status of .pi/skills/mw-rag.md vs the framework source."""
    source = _rag_skill_source()
    target = _rag_skill_target(project_dir)
    source_sha = _sha256_file(source) if source.is_file() else None
    target_sha = _sha256_file(target) if target.is_file() else None
    if target_sha is None:
        status = "absent"
    elif source_sha is None:
        status = "source-missing"
    elif target_sha == source_sha:
        status = "installed"
    else:
        status = "drift"
    return {
        "path": str(target),
        "status": status,
        "source_sha256": source_sha,
        "installed_sha256": target_sha,
    }


def _rag_install_skill(project_dir: pathlib.Path) -> int:
    """Byte-copy the skill source into <project>/.pi/skills/mw-rag.md.

    Temp file + os.replace in the target directory: atomic and byte-identical
    (AC-017). `.pi/skills` is created only here (an enabled project), and no
    other file under it is ever touched.
    """
    source = _rag_skill_source()
    if not source.is_file():
        print(f"[mw rag sync] Error: framework skill source not found: {source}", file=sys.stderr)
        return 1
    data = source.read_bytes()
    digest = _sha256_bytes(data)
    target = _rag_skill_target(project_dir)
    if target.is_file() and _sha256_file(target) == digest:
        print(f"[mw rag sync] unchanged (already installed) {target} sha256={digest}")
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + f".tmp{os.getpid()}")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    print(f"[mw rag sync] installed {target} sha256={digest}")
    return 0


def _rag_remove_skill(project_dir: pathlib.Path) -> int:
    """Remove .pi/skills/mw-rag.md when RAG is not enabled. Only that file."""
    target = _rag_skill_target(project_dir)
    if not target.exists():
        print(f"[mw rag sync] unchanged (not enabled, {target} absent)")
        return 0
    digest = _sha256_file(target)
    target.unlink()
    print(f"[mw rag sync] removed {target} sha256={digest}")
    return 0


def _cmd_rag_sync(args: argparse.Namespace) -> int:
    project_dir = pathlib.Path(args.project).resolve()
    config, error = mw_common.load_rag_config(project_dir)
    if error:
        print(f"[mw rag sync] Error: {error}", file=sys.stderr)
        return 1
    if _rag_enabled(config):
        return _rag_install_skill(project_dir)
    return _rag_remove_skill(project_dir)


def _rag_format_origins(entry: dict) -> list[tuple[str, object, str]]:
    """Flatten one merged server entry into (field, value, origin) rows."""
    origin = entry.get("origin") or {}
    rows: list[tuple[str, object, str]] = []
    for path, value in (
        ("transport", entry.get("transport")),
        ("adapter", entry.get("adapter")),
        ("sources", ",".join(entry.get("sources") or [])),
        ("path_roots_file", entry.get("path_roots_file")),
    ):
        rows.append((path, value, str(origin.get(path, "-"))))
    for block in ("mcp", "skill", "capabilities"):
        data = entry.get(block)
        if not isinstance(data, dict):
            continue
        for key, value in data.items():
            path = f"{block}.{key}"
            rows.append((path, value, str(origin.get(path, "-"))))
    return rows


def _cmd_rag_list(args: argparse.Namespace) -> int:
    project_dir = pathlib.Path(args.project).resolve()
    config, error = mw_common.load_rag_config(project_dir)
    if error:
        print(f"[mw rag list] Error: {error}", file=sys.stderr)
        return 1
    enabled = _rag_enabled(config)
    if args.json:
        print(json.dumps(config, indent=2, ensure_ascii=False, default=str))
        return 0
    print(f"[mw rag] enabled: {', '.join(enabled) if enabled else '(none)'}")
    print(f"[mw rag] default server: {config.get('default_server') or '-'}")
    print(f"[mw rag] fingerprint: {config.get('fingerprint')}")
    servers = config.get("servers") or {}
    for name in sorted(servers):
        mark = "enabled" if name in enabled else "disabled"
        print(f"[mw rag] server {name} [{mark}]")
        for field, value, field_origin in _rag_format_origins(servers[name]):
            print(f"  {field} = {value if value is not None else '-'} [{field_origin}]")
    return 0


def _mcp_post(
    url: str,
    payload: dict,
    *,
    token: str | None = None,
    session_id: str | None = None,
    timeout: float,
) -> tuple[dict, str | None]:
    """One JSON-RPC 2.0 POST (design §4.2: stdlib only, no SSE)."""
    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if token:
        headers["X-MCP-Token"] = token
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read().decode("utf-8", "replace")
        returned_session = response.headers.get("Mcp-Session-Id")
    if not body.strip():
        return {}, returned_session
    parsed = json.loads(body)
    return parsed if isinstance(parsed, dict) else {}, returned_session


def _mcp_sources(payload: dict) -> list[str] | None:
    if not isinstance(payload, dict):
        return None
    result = payload.get("result", payload)
    if isinstance(result, list):
        return [str(item) for item in result]
    if isinstance(result, dict):
        for key in ("sources", "source"):
            value = result.get(key)
            if isinstance(value, list):
                return [str(item) for item in value]
    return None


def _mcp_capabilities(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return {}
    result = payload.get("result", payload)
    if not isinstance(result, dict):
        return {}
    caps = result.get("capabilities")
    if not isinstance(caps, dict):
        return {}
    return {key: caps[key] for key in _RAG_CAPABILITY_KEYS if isinstance(caps.get(key), bool)}


def _probe_mcp_server(entry: dict, timeout: float) -> dict:
    """initialize -> Mcp-Session-Id -> list_sources. Raises on connect failure."""
    mcp = entry.get("mcp") or {}
    url = mcp.get("url")
    out: dict = {"reachable": False, "error": None, "session": False, "sources": None}
    if not url:
        out["error"] = "mcp.url is missing"
        return out
    token = None
    token_env = mcp.get("token_env")
    if token_env:
        token = os.environ.get(str(token_env))
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": _RAG_MCP_PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "mw-rag-probe", "version": "1"},
        },
    }
    _response, session_id = _mcp_post(url, init, token=token, timeout=timeout)
    out["reachable"] = True
    out["session"] = bool(session_id)
    if session_id:
        try:
            _mcp_post(
                url,
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                token=token,
                session_id=session_id,
                timeout=timeout,
            )
        except Exception:  # noqa: BLE001 - notification is best-effort
            pass
    try:
        listed, _ = _mcp_post(
            url,
            {"jsonrpc": "2.0", "id": 2, "method": "list_sources", "params": {}},
            token=token,
            session_id=session_id,
            timeout=timeout,
        )
        out["sources"] = _mcp_sources(listed)
        server_caps = _mcp_capabilities(listed)
        if server_caps:
            out["server_capabilities"] = server_caps
    except Exception as exc:  # noqa: BLE001 - reachable, but the source list is not
        out["error"] = f"list_sources: {type(exc).__name__}: {exc}"
    return out


def _probe_skill_server(entry: dict, project_dir: pathlib.Path) -> dict:
    """skill transport: reachable iff the configured skill dir exists."""
    out: dict = {"reachable": False, "error": None, "session": False, "sources": None}
    skill = entry.get("skill") or {}
    raw_dir = skill.get("dir")
    if not raw_dir:
        out["error"] = "skill.dir is missing"
        return out
    path = pathlib.Path(str(raw_dir))
    if not path.is_absolute():
        path = pathlib.Path(project_dir) / path
    if path.is_dir():
        out["reachable"] = True
    else:
        out["error"] = f"skill.dir not found: {path}"
    return out


def _rag_probe_server(
    name: str,
    entry: dict,
    project_dir: pathlib.Path,
    timeout: float | None = None,
) -> dict:
    """Probe one enabled server; never raises. Capability correction per D-004."""
    timeout = _RAG_PROBE_TIMEOUT_S if timeout is None else timeout
    started = time.monotonic()
    transport = str(entry.get("transport") or "mcp")
    result: dict = {
        "server": name,
        "transport": transport,
        "reachable": False,
        "error": None,
        "session": False,
        "sources": None,
    }
    try:
        if transport in ("mcp", "both") and isinstance(entry.get("mcp"), dict):
            result.update(_probe_mcp_server(entry, timeout))
        elif transport == "skill" and isinstance(entry.get("skill"), dict):
            result.update(_probe_skill_server(entry, project_dir))
        else:
            result["error"] = (
                f"server '{name}' has no probeable mcp/skill block (transport={transport})"
            )
    except Exception as exc:  # noqa: BLE001 - probe failures are diagnostics, not errors
        result["reachable"] = False
        result["error"] = f"{type(exc).__name__}: {exc}"
    declared = {
        key: bool((entry.get("capabilities") or {}).get(key))
        for key in _RAG_CAPABILITY_KEYS
    }
    server_caps = result.pop("server_capabilities", None) or {}
    corrected: list[str] = []
    for key in _RAG_CAPABILITY_KEYS:
        if key in server_caps and server_caps[key] != declared[key]:
            declared[key] = server_caps[key]
            corrected.append(key)
    result["capabilities"] = declared
    result["corrected"] = corrected
    result["elapsed_ms"] = int((time.monotonic() - started) * 1000)
    return result


def _cmd_rag_probe(args: argparse.Namespace) -> int:
    project_dir = pathlib.Path(args.project).resolve()
    config, error = mw_common.load_rag_config(project_dir)
    if error:
        print(f"[mw rag probe] Error: {error}", file=sys.stderr)
        return 1
    enabled = _rag_enabled(config)
    servers = config.get("servers") or {}
    results = {
        name: _rag_probe_server(name, servers.get(name) or {}, project_dir)
        for name in enabled
    }
    if args.json:
        print(json.dumps(
            {
                "enabled": enabled,
                "fingerprint": config.get("fingerprint"),
                "servers": results,
            },
            indent=2,
            ensure_ascii=False,
            default=str,
        ))
        return 0
    if not enabled:
        print("[mw rag probe] no enabled servers")
        return 0
    for name, result in results.items():
        state = "reachable" if result["reachable"] else "unreachable"
        detail = f" ({result['error']})" if result.get("error") else ""
        corrected = f" corrected={','.join(result['corrected'])}" if result["corrected"] else ""
        print(f"[mw rag probe] {name}: {state}{detail}{corrected}")
    return 0


# ── `mw rag audit`: read-only citation + require cross-check (T-10) ─────────
#
# D-008: stdout is the default surface and `--out` is the only file this
# command is allowed to write; nothing under the project is created, removed
# or modified (VC-019 writes=0, D-014). `rag_call` rows are read key=value by
# key (never by position or a whole-line anchor), so extra/new fields can
# never crash the parser; citations use the D-004 grammar
# (`server:source:file_path:line`) whose TS implementation is the contract.

_RAG_EVIDENCE_KINDS = (
    "rag_call",
    "rag_fallback",
    "rag-unavailable",
    "rag-rewrite-degraded",
    "rag-budget-exceeded",
    "rag-required-missing",
)
# key=value tokens; the audit reads the fields it needs by name.
_RAG_KV_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=(\S+)")
# D-004 citation extraction. `parse_citation` accepts any file_path (spaces,
# `::`, Unicode); this *extractor* is stricter because it runs over prose and
# trace logs: server/source are identifier-shaped and file_path is a single
# whitespace-free token, so `13:00:53` / `node:internal/...:1517` in a log line
# cannot masquerade as a citation. Callers additionally require the server to
# be a configured name.
_RAG_CITATION_RE = re.compile(
    r"(?<![\w:./-])([A-Za-z0-9_][A-Za-z0-9_.-]*):([A-Za-z0-9_][A-Za-z0-9_.-]*):"
    r"(\S*?):([0-9]+)(?=$|[\s)\]\"',;`!?.])"
)
_RAG_PATH_DEFAULT_ROLE = "engine"


def parse_citation(text: str) -> dict | None:
    """Parse `server:source:file_path:line` (D-004) -> four fields or None.

    Left: two `:`-free segments (server, source). Right: the final segment is
    the line (ASCII digits only). Everything in between is file_path verbatim,
    so `::`, Windows backslashes, spaces and Unicode survive. Mirrors the TS
    `adapter.ts::parseCitation`.
    """
    if not isinstance(text, str):
        return None
    first = text.find(":")
    if first <= 0:
        return None
    server = text[:first]
    rest = text[first + 1:]
    second = rest.find(":")
    if second <= 0:
        return None
    source = rest[:second]
    tail = rest[second + 1:]
    last = tail.rfind(":")
    if last < 0:
        return None
    file_path = tail[:last]
    line_text = tail[last + 1:]
    if not file_path or re.fullmatch(r"[0-9]+", line_text) is None:
        return None
    return {
        "server": server,
        "source": source,
        "file_path": file_path,
        "line": int(line_text),
    }


def parse_rag_evidence_line(line: str) -> dict | None:
    """Parse one trace line -> {"kind", "fields"} by key=value, else None.

    Field lookup is by key, never positional: `rag_call`'s canonical prefix is
    the six fields `server/tool/via/ms/results/mcp_tool`, but any extra field a
    later revision adds is simply carried in `fields` (the audit keeps working).
    """
    if not isinstance(line, str):
        return None
    for kind in _RAG_EVIDENCE_KINDS:
        if re.search(rf"(?<![A-Za-z0-9_-]){re.escape(kind)}(?![A-Za-z0-9_-])", line):
            fields: dict[str, str] = {}
            for key, value in _RAG_KV_RE.findall(line):
                fields.setdefault(key, value)
            return {"kind": kind, "fields": fields}
    return None


def _rag_int(value: object) -> int:
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        return int(value)
    return 0


def _rag_read_lines(path: pathlib.Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _rag_safe_print(text: str) -> None:
    """Print without dying on a legacy code page (GBK console, mojibake trace)."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        text = text.encode(encoding, "replace").decode(encoding, "replace")
    print(text)


def _rag_relpath(path: pathlib.Path, project_dir: pathlib.Path) -> str:
    try:
        return pathlib.Path(path).resolve().relative_to(
            pathlib.Path(project_dir).resolve()
        ).as_posix()
    except (OSError, ValueError):
        return pathlib.Path(path).as_posix()


def _rag_load_path_roots(
    path_roots_file: object, project_dir: pathlib.Path
) -> tuple[dict | None, str | None]:
    """Path-roots mapping for one server -> (roots, reason).

    `roots is None` means "cannot cross-check" (unconfigured / missing /
    malformed), which the audit reports as `unverified` rather than crashing.
    Mirrors the TS `adapter.ts::loadPathRoots`.
    """
    if not isinstance(path_roots_file, str) or not path_roots_file.strip():
        return None, "path_roots not configured"
    path = pathlib.Path(path_roots_file)
    if not path.is_absolute():
        path = pathlib.Path(project_dir) / path
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return None, f"path_roots file missing: {path}"
    try:
        data = json.loads(text)
    except ValueError:
        return None, f"path_roots file is not valid JSON: {path}"
    if not isinstance(data, dict):
        return None, f"path_roots file must be a JSON object: {path}"
    roots: dict[str, str] = {}
    for key, value in data.items():
        if str(key).startswith("_"):
            continue
        if not isinstance(value, str) or not value.strip():
            return None, f"path_roots entry '{key}' must be a non-empty path string"
        roots[str(key)] = value
    return roots, None


def _rag_resolve_local_path(
    file_path: str, roots: dict, project_dir: pathlib.Path
) -> tuple[str | None, bool, str | None]:
    """Map one `role::rel` (bare rel -> `engine`) onto the local tree.

    Returns (local_path, exists, reason). Unknown role and path traversal are
    `missing` findings (the reference cannot be resolved), matching T-10.
    """
    role = _RAG_PATH_DEFAULT_ROLE
    relative = file_path
    separator = file_path.find("::")
    if separator >= 0:
        role = file_path[:separator].strip()
        relative = file_path[separator + 2:]
    if role not in roots:
        available = ", ".join(sorted(roots)) or "none"
        return None, False, f"unknown role '{role}' (available roles: {available})"
    root = pathlib.Path(roots[role])
    if not root.is_absolute():
        root = pathlib.Path(project_dir) / root
    try:
        root = root.resolve()
        normalized = relative.strip().replace("\\", "/").lstrip("/")
        resolved = (root / normalized).resolve()
        resolved.relative_to(root)
    except (OSError, ValueError):
        return None, False, f"path traversal escapes role '{role}' root: {file_path}"
    if resolved.is_file():
        return str(resolved), True, None
    return str(resolved), False, "file missing"


def _rag_check_citation(
    citation: str, config: dict, project_dir: pathlib.Path
) -> dict | None:
    """Cross-check one citation against the merged config + local tree."""
    parsed = parse_citation(citation)
    if parsed is None:
        return None
    record: dict = dict(parsed)
    record["citation"] = citation
    entry = (config.get("servers") or {}).get(parsed["server"])
    if not isinstance(entry, dict):
        record.update(
            status="unverified", local_path=None, exists=False,
            reason=f"unknown server '{parsed['server']}'",
        )
        return record
    roots, reason = _rag_load_path_roots(entry.get("path_roots_file"), project_dir)
    if roots is None:
        record.update(status="unverified", local_path=None, exists=False, reason=reason)
        return record
    local_path, exists, why = _rag_resolve_local_path(
        parsed["file_path"], roots, project_dir
    )
    if exists:
        record.update(status="ok", local_path=local_path, exists=True, reason=None)
    else:
        record.update(status="missing", local_path=local_path, exists=False, reason=why)
    return record


def _rag_extract_citations(line: str, known: set[str]) -> list[str]:
    """Candidate citations in one text line (configured servers only).

    Backtick spans are parsed as a whole first, which is how the skill writes
    citations and is the only way a `file_path` containing spaces stays
    unambiguous. The token regex then picks up bare (unquoted) citations; a
    server name that is not configured is treated as ordinary prose because
    `a:b:c:1` is indistinguishable from a timestamp or a module path.
    """
    found: list[str] = []
    seen: set[str] = set()
    for span in re.findall(r"`([^`\n]+)`", line):
        text = span.strip()
        parsed = parse_citation(text)
        if parsed is None or parsed["server"] not in known or text in seen:
            continue
        seen.add(text)
        found.append(text)
    for match in _RAG_CITATION_RE.finditer(line):
        text = match.group(0)
        if text in seen or match.group(1) not in known or "\ufffd" in text:
            continue
        seen.add(text)
        found.append(text)
    return found


def _rag_audit_collect_citations(
    path: pathlib.Path, config: dict, project_dir: pathlib.Path, attrib: dict
) -> list[dict]:
    records: list[dict] = []
    rel = _rag_relpath(path, project_dir)
    known = {
        str(name) for name in (config.get("servers") or {})
        if isinstance(name, str) and name
    }
    if not known:
        return records
    for lineno, line in enumerate(_rag_read_lines(path), start=1):
        for text in _rag_extract_citations(line, known):
            checked = _rag_check_citation(text, config, project_dir)
            if checked is None:
                continue
            record = dict(attrib)
            record.update(checked)
            record["file"] = rel
            record["line_number"] = lineno
            records.append(record)
    return records


def _rag_audit_doc_citations(
    rag_dir: pathlib.Path, config: dict, project_dir: pathlib.Path, key_name: str
) -> list[dict]:
    """Citations from `<key>/rag/**/*.md` (research docs, D-008)."""
    if not rag_dir.is_dir():
        return []
    records: list[dict] = []
    for md in sorted(rag_dir.rglob("*.md")):
        attrib = {
            "source_kind": "rag-doc",
            "key": key_name,
            "task_key": md.stem,
            "worker": None,
            "role": "rag-research",
            "phase": "",
        }
        records.extend(_rag_audit_collect_citations(md, config, project_dir, attrib))
    return records


def _rag_audit_collect_calls(
    trace_path: pathlib.Path, project_dir: pathlib.Path, attrib: dict
) -> list[dict]:
    """`rag_call` rows (+ degraded association) from one worker trace.log."""
    calls: list[dict] = []
    degraded: set[tuple[str, str]] = set()
    rel = _rag_relpath(trace_path, project_dir)
    for lineno, line in enumerate(_rag_read_lines(trace_path), start=1):
        parsed = parse_rag_evidence_line(line)
        if parsed is None:
            continue
        fields = parsed["fields"]
        if parsed["kind"] == "rag-rewrite-degraded":
            degraded.add((fields.get("server", ""), fields.get("tool", "")))
            continue
        if parsed["kind"] != "rag_call":
            continue
        record = dict(attrib)
        record.update({
            "file": rel,
            "line_number": lineno,
            "server": fields.get("server", ""),
            "tool": fields.get("tool", ""),
            "via": fields.get("via", ""),
            "ms": _rag_int(fields.get("ms")),
            "results": _rag_int(fields.get("results")),
            "mcp_tool": fields.get("mcp_tool"),
            "degraded": False,
        })
        calls.append(record)
    for record in calls:
        if (record["server"], record["tool"]) in degraded:
            record["degraded"] = True
    return calls


def _rag_task_meta(task_path: pathlib.Path) -> dict:
    """task.md `type:` / `phase:` header declarations (missing -> "").

    Both keys come from the AC-005 single source `mw_common.read_task_type` /
    `read_task_header_scalar` (T-14): first value of the header region, BOM
    stripped, body lines never win. Same judgement the worker uses, so role
    attribution here cannot drift from the spawn-time role."""
    try:
        content = task_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {"type": "", "phase": ""}
    task_type = mw_common.read_task_type(content).type or ""
    phase = mw_common.read_task_header_scalar(content, "phase") or ""
    return {"type": task_type, "phase": phase}


def _rag_terminal_workers(
    project_dir: pathlib.Path, agenticdoc: pathlib.Path
) -> dict[str, list[tuple[str, pathlib.Path, dict]]]:
    """Terminal `_workers.parallel` rows grouped by key: {key: [(worker, dir, row)]}.

    Non-terminal entries are skipped on purpose: a half-written output.md must
    never participate in the judgement (D-008).
    """
    grouped: dict[str, list[tuple[str, pathlib.Path, dict]]] = {}
    workers_path = mw_common.workers_path(project_dir)
    if not workers_path.exists():
        return grouped
    for entry in mw_common.parse_workers_file(workers_path):
        if entry["status"] not in mw_common._TERMINAL_STATUSES:
            continue
        task_path = pathlib.Path(entry["task_path"])
        worker_dir = task_path.parent
        if not worker_dir.is_dir():
            continue
        try:
            rel = task_path.resolve().relative_to(agenticdoc.resolve())
        except (OSError, ValueError):
            continue
        if len(rel.parts) < 3 or rel.parts[1] != "workers":
            continue
        grouped.setdefault(rel.parts[0], []).append((rel.parts[2], worker_dir, entry))
    return grouped


def _rag_audit_project(project_dir: pathlib.Path, key: str | None = None) -> dict:
    """Read-only audit of one project -> `{calls, citations, missing, unverified,
    required_missing, ...}` (T-10 / AC-015). Never writes, never goes online.

    Required judgement = `role.require OR phase.require` (union, no exception);
    "used RAG" = at least one verifiable (locally existing) citation attributable
    to the task; a bare `rag_call` row is not enough (VC-020).
    """
    project = pathlib.Path(project_dir)
    config, error = mw_common.load_rag_config(project)
    report: dict = {
        "project": str(project),
        "key": key,
        "enabled": _rag_enabled(config) if not error else [],
        "calls": [],
        "citations": [],
        "missing": [],
        "unverified": [],
        "required_missing": [],
        "error": error,
    }
    if error:
        return report
    agenticdoc = project / ".agenticdoc"
    workers = _rag_terminal_workers(project, agenticdoc)
    if key is not None:
        key_dirs = [agenticdoc / key] if (agenticdoc / key).is_dir() else []
    elif agenticdoc.is_dir():
        key_dirs = sorted(
            (p for p in agenticdoc.iterdir() if p.is_dir()), key=lambda p: p.name
        )
    else:
        key_dirs = []

    citations: list[dict] = []
    calls: list[dict] = []
    required_missing: list[dict] = []
    for key_dir in key_dirs:
        key_name = key_dir.name
        doc_citations = _rag_audit_doc_citations(
            key_dir / "rag", config, project, key_name
        )
        citations.extend(doc_citations)
        for worker, worker_dir, entry in workers.get(key_name, []):
            meta = _rag_task_meta(worker_dir / "task.md")
            task_type = meta["type"]
            # Unknown/absent `type:` falls back to coding, mirroring
            # `roleForTaskType` (shared/dispatch-models.ts:78) and
            # `mw_common.py:303` (T-16 / D-105).
            role = mw_common.TASK_TYPE_TO_ROLE.get(task_type, "coding")
            phase = meta["phase"]
            attrib = {
                "source_kind": "worker",
                "key": key_name,
                "task_key": str(entry.get("task_key") or worker),
                "worker": worker,
                "role": role,
                "phase": phase,
            }
            worker_citations: list[dict] = []
            for name in ("output.md", "trace.log"):
                path = worker_dir / name
                if not path.is_file():
                    continue
                found = _rag_audit_collect_citations(path, config, project, attrib)
                worker_citations.extend(found)
                citations.extend(found)
            calls.extend(
                _rag_audit_collect_calls(worker_dir / "trace.log", project, attrib)
            )
            if not mw_common._rag_required_for(config, role, phase):
                continue
            used = any(record["status"] == "ok" for record in worker_citations)
            if not used and role == "research":
                # A rag-research task's citations land in <key>/rag/*.md, not in
                # its own worker dir (T-09), so the key's docs count for it.
                used = any(record["status"] == "ok" for record in doc_citations)
            if used:
                continue
            server, _source, _rewrite = mw_common._rag_resolve_defaults(config, role, phase)
            required_missing.append({
                "key": key_name,
                "task_key": str(entry.get("task_key") or worker),
                "worker": worker,
                "role": role,
                "phase": phase,
                "server": server,
                "reason": "required role/phase without a verifiable citation",
            })

    citations.sort(key=lambda c: (
        c["key"], str(c.get("worker") or ""), c["file"], c["line_number"], c["citation"]
    ))
    calls.sort(key=lambda c: (
        c["key"], str(c.get("worker") or ""), c["line_number"], c["tool"]
    ))
    required_missing.sort(key=lambda r: (r["key"], r["worker"], r["role"], r["phase"]))
    report["citations"] = citations
    report["calls"] = calls
    report["missing"] = [c for c in citations if c["status"] == "missing"]
    report["unverified"] = [c for c in citations if c["status"] == "unverified"]
    report["required_missing"] = required_missing
    return report


def _rag_audit_where(record: dict) -> str:
    worker = record.get("worker") or record.get("task_key") or "-"
    phase = record.get("phase") or "-"
    return f"{record.get('key')}/{worker}[{record.get('role')}/{phase}]"


def _rag_audit_text_lines(report: dict) -> list[str]:
    enabled = report.get("enabled") or []
    lines = [
        f"[mw rag audit] enabled={', '.join(enabled) if enabled else '(none)'} "
        f"key={report.get('key') or '*'}",
        f"[mw rag audit] calls={len(report['calls'])} "
        f"citations={len(report['citations'])} missing={len(report['missing'])} "
        f"unverified={len(report['unverified'])} "
        f"required_missing={len(report['required_missing'])}",
    ]
    for record in report["missing"]:
        lines.append(
            f"[mw rag audit] missing {_rag_audit_where(record)} "
            f"{record['citation']} -> {record['reason']}"
        )
    for record in report["unverified"]:
        lines.append(
            f"[mw rag audit] unverified {_rag_audit_where(record)} "
            f"{record['citation']} -> {record['reason']}"
        )
    for record in report["required_missing"]:
        lines.append(
            f"[mw rag audit] required-missing {record['key']}/{record['worker']} "
            f"role={record['role']} phase={record['phase'] or '-'} "
            f"server={record['server'] or '-'}"
        )
    return lines


def _cmd_rag_audit(args: argparse.Namespace) -> int:
    """`mw rag audit`: 0 clean / 1 warning / 2 usage or config error (D-008)."""
    project = pathlib.Path(args.project)
    if not project.is_dir():
        print(f"[mw rag audit] Error: project directory not found: {args.project}", file=sys.stderr)
        return 2
    project = project.resolve()
    key = args.key
    if key is not None and not (project / ".agenticdoc" / key).is_dir():
        print(
            f"[mw rag audit] Error: no such key directory: {project / '.agenticdoc' / key}",
            file=sys.stderr,
        )
        return 2
    report = _rag_audit_project(project, key=key)
    if report.get("error"):
        print(f"[mw rag audit] Error: {report['error']}", file=sys.stderr)
        return 2
    payload = json.dumps(report, indent=2, ensure_ascii=False, default=str)
    if args.out:
        out_path = pathlib.Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_path.with_name(out_path.name + f".tmp{os.getpid()}")
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, out_path)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
    if args.json:
        _rag_safe_print(payload)
    else:
        for line in _rag_audit_text_lines(report):
            _rag_safe_print(line)
    if report["missing"] or report["unverified"] or report["required_missing"]:
        return 1
    return 0


# ── Subcommand: rag init (zero-interaction template generator) ──────────────
#
# `mw rag init` renders the canonical templates from rag_templates.py and
# writes them. Discipline (design D-202~D-206): zero interaction (no prompt),
# project files by default (machine layer only on --machine/--only-machine),
# never YAML-round-trip target.yml (text-level append/replace so comments and
# other sections survive), refuse existing targets unless --force, and make
# --dry-run/--print pure reads (exit 0, zero writes).

_RAG_INIT_SERVER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def _rag_machine_write_path() -> pathlib.Path | None:
    """Machine-layer path for `mw rag init --machine`, including the create case.

    `mw_common.machine_rag_servers_path()` returns None when the file does not
    exist yet, so the same env order is mirrored here for the write target.
    MW_RAG_SERVERS_HOME wins over HOME so a test hook can never make init touch
    the user's real HOME.
    """
    home = (os.environ.get(mw_common.RAG_ENV_HOME) or "").strip()
    if home:
        return pathlib.Path(home) / ".agents" / "rag-servers.yml"
    existing = mw_common.machine_rag_servers_path()
    if existing is not None:
        return existing
    override = (os.environ.get(mw_common.RAG_ENV_FILE) or "").strip()
    if override:
        return pathlib.Path(override)
    for var in ("HOME", "USERPROFILE"):
        home = (os.environ.get(var) or "").strip()
        if home:
            return pathlib.Path(home) / ".agents" / "rag-servers.yml"
    return None


def _rag_init_target_state(path: pathlib.Path) -> tuple[str, str]:
    """(state, detail): missing | no-rag | has-rag | unreadable."""
    if not path.exists():
        return "missing", "does not exist (will be created)"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return "unreadable", str(exc)
    if re.search(r"^rag\s*:", text, flags=re.MULTILINE):
        return "has-rag", "already has a top-level 'rag:' key"
    return "no-rag", "exists without a top-level 'rag:' key (will be appended)"


def _replace_top_level_block(text: str, key: str, new_block: str) -> str:
    """Replace the top-level `key:` block (from its line to the next top-level
    key or EOF) with `new_block`, leaving every other byte untouched. Used by
    `--force` so target.yml's comments and other sections survive (D-204)."""
    lines = text.splitlines(keepends=True)
    start = None
    for i, line in enumerate(lines):
        if re.match(rf"^{re.escape(key)}\s*:", line):
            start = i
            break
    if start is None:
        return text
    end = len(lines)
    for j in range(start + 1, len(lines)):
        line = lines[j]
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[0] not in (" ", "\t"):
            end = j
            break
    return "".join(lines[:start]) + new_block + "".join(lines[end:])


def _cmd_rag_init_print(project_dir: pathlib.Path, servers_text: str, target_text: str) -> None:
    """Emit the 3-section --print contract (manual parity, T-22)."""
    for path, text in (
        (mw_common.rag_servers_path(project_dir), servers_text),
        (mw_common.target_yml_path(project_dir), target_text),
        (project_dir / ".mw" / "rag-roots.json", rag_templates.ROOTS_TEMPLATE),
    ):
        print(f"# ===== file: {path} =====")
        sys.stdout.write(text)


def _cmd_rag_init(args: argparse.Namespace) -> int:
    project_dir = pathlib.Path(args.project)
    if not project_dir.is_dir():
        print(f"[mw rag init] Error: project directory not found: {args.project}", file=sys.stderr)
        return 1
    project_dir = project_dir.resolve()
    if args.machine and args.only_machine:
        print("[mw rag init] Error: --machine and --only-machine are mutually exclusive", file=sys.stderr)
        return 1

    server = (args.server or rag_templates.DEFAULT_SERVER).strip()
    if not _RAG_INIT_SERVER_RE.match(server):
        print(
            f"[mw rag init] Error: invalid --server {server!r} "
            "(use letters/digits/'.'/'_'/'-', starting alphanumeric)",
            file=sys.stderr,
        )
        return 1
    url = (args.url or rag_templates.DEFAULT_MCP_URL).strip()
    token_env = (args.token_env if args.token_env is not None else rag_templates.DEFAULT_TOKEN_ENV).strip()
    transport = args.transport or "mcp"

    # Step 1: a broken existing config must never abort init (init repairs it);
    # only an unreadable/absent project dir (checked above) is fatal.
    config, _error = mw_common.load_rag_config(project_dir)
    known_servers = set((config.get("servers") or {}).keys())

    servers_text = rag_templates.render_servers_template(
        server,
        url,
        token_env,
        transport,
        rag_templates.DEFAULT_SKILL_DIR,
        rag_templates.DEFAULT_SKILL_CLI_ENTRY,
        not args.no_roots,
    )
    target_text = rag_templates.render_target_rag_template(server, args.enable, args.enable)

    project_servers = mw_common.rag_servers_path(project_dir)
    target_yml = mw_common.target_yml_path(project_dir)
    roots_path = project_dir / ".mw" / "rag-roots.json"

    # --print is a pure read (D-205): emit the templates and exit 0 before any
    # refusal/plan logic can turn it into an error.
    if args.print_templates:
        _cmd_rag_init_print(project_dir, servers_text, target_text)
        return 0

    machine_path = _rag_machine_write_path() if (args.machine or args.only_machine) else None

    plans: list[dict] = []
    refusals: list[tuple[pathlib.Path, str]] = []
    report: list[tuple[str, pathlib.Path, str]] = []

    def _plan_servers(path: pathlib.Path, label: str) -> None:
        if path.exists() and not args.force:
            refusals.append((path, "already exists (use --force to overwrite)"))
            report.append(("refuse", path, "already exists (use --force to overwrite)"))
        else:
            state = "overwrite" if path.exists() else "write"
            plans.append({"kind": label, "path": path, "text": servers_text, "state": state})
            report.append((state, path, "servers template"))

    if not args.only_machine:
        _plan_servers(project_servers, "servers")
        target_state, target_detail = _rag_init_target_state(target_yml)
        if target_state == "unreadable":
            refusals.append((target_yml, target_detail))
            report.append(("refuse", target_yml, target_detail))
        elif target_state == "has-rag" and not args.force:
            reason = "already has a top-level 'rag:' key (use --force to replace it)"
            refusals.append((target_yml, reason))
            report.append(("refuse", target_yml, reason))
        else:
            plans.append({"kind": "target", "path": target_yml, "text": target_text, "state": target_state})
            report.append((target_state, target_yml, target_detail))
    else:
        report.append(("skip", project_servers, "--only-machine: project files are not written"))
        report.append(("skip", target_yml, "--only-machine: project files are not written"))
        report.append(("skip", roots_path, "--only-machine: project files are not written"))

    if machine_path is not None:
        _plan_servers(machine_path, "machine-servers")

    if not args.no_roots and not args.only_machine:
        if roots_path.exists() and not args.force:
            reason = "already exists (use --force to overwrite)"
            refusals.append((roots_path, reason))
            report.append(("refuse", roots_path, reason))
        else:
            state = "overwrite" if roots_path.exists() else "write"
            plans.append({"kind": "roots", "path": roots_path,
                          "text": rag_templates.ROOTS_TEMPLATE, "state": state})
            report.append((state, roots_path, "rag-roots.json template"))

    # --enable references the server from target.yml, so it must actually be
    # declared (freshly written or already present) or the config would break.
    declared = set(known_servers)
    for plan in plans:
        if plan["kind"] in ("servers", "machine-servers"):
            declared.add(server)
    if args.enable and server not in declared:
        reason = f"cannot --enable server {server!r}: not declared in any rag-servers.yml"
        refusals.append((target_yml, reason))
        report.append(("refuse", target_yml, reason))

    if args.dry_run:
        print("[mw rag init] dry-run — no files written")
        for action, path, detail in report:
            print(f"[mw rag init] {action:9s} {path}  ({detail})")
        return 0

    if refusals:
        for path, reason in refusals:
            print(f"[mw rag init] Error: refusing to write {path}: {reason}", file=sys.stderr)
        print("[mw rag init] nothing written. Edit by hand or re-run with --force.", file=sys.stderr)
        return 1

    try:
        for plan in plans:
            kind, path = plan["kind"], plan["path"]
            if kind != "target":
                _atomic_write_yml(path, plan["text"])
                continue
            if plan["state"] == "missing":
                _atomic_write_yml(path, plan["text"])
                continue
            current = path.read_text(encoding="utf-8")
            if plan["state"] == "no-rag":
                base = current if current.endswith("\n") else current + "\n"
                _atomic_write_yml(path, base + "\n" + plan["text"])
            else:  # has-rag + --force: replace only that top-level block
                _atomic_write_yml(path, _replace_top_level_block(current, "rag", plan["text"]))
    except OSError as exc:
        print(f"[mw rag init] Error: writing files failed: {exc}", file=sys.stderr)
        return 1

    for plan in plans:
        print(f"[mw rag init] wrote {plan['path']}")
    print("[mw rag init] next steps:")
    print(f"  1. Edit {project_servers}: set mcp.url and mcp.token_env (env var NAME only).")
    print(f"  2. Add {server!r} to rag.enabled in {target_yml} (or re-run with --enable).")
    print("  3. Run `mw rag list --project <dir>`, `mw rag probe`, `mw rag sync`; "
          "restart `mw serve` so workers pick up the change.")
    return 0


def cmd_rag(args: argparse.Namespace) -> int:
    return _RAG_ACTIONS[args.rag_action](args)


_RAG_ACTIONS = {
    "init": _cmd_rag_init,
    "list": _cmd_rag_list,
    "probe": _cmd_rag_probe,
    "audit": _cmd_rag_audit,
    "sync": _cmd_rag_sync,
}


def _doctor_rag(project_dir: pathlib.Path) -> dict:
    """RAG section for `mw doctor` (shape of mw_common._doctor_dispatch).

    Informational: a broken config or an unreachable server is surfaced, never
    flagged as a chain issue. Probe runs for the enabled set only, so a project
    without RAG does no network I/O (D-014).
    """
    project_dir = pathlib.Path(project_dir)
    machine_path = mw_common.machine_rag_servers_path()
    project_path = mw_common.rag_servers_path(project_dir)
    section: dict = {
        "exists": bool(project_path.exists() or machine_path is not None),
        "machine_file": str(machine_path) if machine_path is not None else None,
        "project_file": str(project_path) if project_path.exists() else None,
        "skill": _rag_skill_state(project_dir),
    }
    config, error = mw_common.load_rag_config(project_dir)
    if error:
        section["error"] = error
        section["enabled"] = []
        section["default_server"] = None
        section["fingerprint"] = None
        section["probe"] = {}
        section["required_missing"] = 0
        return section
    enabled = _rag_enabled(config)
    servers = config.get("servers") or {}
    section["enabled"] = enabled
    section["default_server"] = config.get("default_server")
    section["fingerprint"] = config.get("fingerprint")
    section["probe"] = {
        name: {
            "reachable": result["reachable"],
            "transport": result["transport"],
            "error": result.get("error"),
            "corrected": result["corrected"],
        }
        for name, result in (
            (name, _rag_probe_server(name, servers.get(name) or {}, project_dir))
            for name in enabled
        )
    }
    # Required-but-unused count from the same read-only audit (T-10 item 3).
    section["required_missing"] = len(
        (_rag_audit_project(project_dir).get("required_missing") or [])
    )
    return section


def _format_rag_doctor_line(section: dict) -> str:
    enabled = section.get("enabled") or []
    if section.get("error"):
        return f"rag: ERROR - {section['error']}"
    if not enabled:
        skill = section.get("skill") or {}
        return f"rag: not enabled (skill {skill.get('status', 'unknown')})"
    probe = section.get("probe") or {}
    state = ", ".join(
        f"{name}={'reachable' if item.get('reachable') else 'unreachable'}"
        for name, item in sorted(probe.items())
    )
    fingerprint = (section.get("fingerprint") or "")[:12]
    skill_status = (section.get("skill") or {}).get("status", "unknown")
    required_missing = int(section.get("required_missing") or 0)
    required = f"; required_missing={required_missing}" if required_missing else ""
    return (
        f"rag: enabled={', '.join(enabled)}; probe={state}; "
        f"fingerprint={fingerprint}; skill={skill_status}{required}"
    )


# ── Write-face refusal surface (mw-write-face-guard W-15 / AC-006) ──────────

#: Conductor audit event family (`autopilot/dispatch.py` WRITE_FACE_AUDIT_*).
#: `write-face-overlap` / `write-face-undeclared` are themselves the stable
#: code; `write-face-rejected` is a container that carries the parse-time code
#: in its detail (card requirement 4).
_WRITE_FACE_EVENT_PREFIX = "write-face-"
_WRITE_FACE_RECENT_LIMIT = 5
#: by_code bucket for a row whose code could not be read from its name/detail
#: (the row is still counted — requirement 4 forbids dropping it).
_WRITE_FACE_UNKNOWN_CODE = "unknown"


def _write_face_detail_parts(detail: str) -> tuple[str | None, str]:
    """Split an audit detail into ``(task_key, rest)`` on the FIRST ``": "``.

    Both audit channels prefix the refused task key and their tail carries
    further colons (PM `"<key>: write-face-overlap: overlap-with:<key>"`),
    so ``split(":")`` would truncate the reason (card requirement 4).
    """
    head, sep, rest = detail.partition(": ")
    if not sep:
        return None, detail
    return (head or None), rest


def _parse_write_face_event(event: dict) -> dict:
    """One conductor timeline `write-face-*` event -> a `recent` entry.

    Only the event name is guaranteed.  The shipped overlap/undeclared shapes
    are read for their side fields; a `write-face-rejected` container is read
    for its code.  An unexpected detail still yields a counted row whose
    unread fields stay ``None`` (never dropped).
    """
    ev = str(event.get("ev") or "")
    detail = str(event.get("detail") or "")
    task_key, rest = _write_face_detail_parts(detail)
    code: str | None = None
    overlap_with: str | None = None
    sample: str | None = None
    if ev == "write-face-overlap":
        code = ev
        marker = "overlap with "
        index = rest.find(marker)
        if index >= 0:
            tail = rest[index + len(marker):]
            other, at_sep, after = tail.partition(" at ")
            overlap_with = other.split(" (", 1)[0].strip() or None
            if at_sep:
                sample = after.split(" (", 1)[0].strip() or None
    elif ev == "write-face-undeclared":
        code = ev
    else:
        # `write-face-rejected` (or a future write-face-* container): the
        # detail is `"<code> <operator detail>"`.
        code = rest.split(" ", 1)[0].strip() or None
    return {
        "source": "conductor",
        "ts": None,
        "task_key": task_key,
        "code": code,
        "overlap_with": overlap_with,
        "sample": sample,
    }


def _parse_write_face_ledger_row(row: dict) -> dict | None:
    """One `auto-decisions.jsonl` row -> a `recent` entry, or ``None`` when
    the row is not a write-face refusal.

    `recordDispatchAlarm` (pm-orchestrator.ts) writes
    ``{seq, phase: "dispatch-alarm", kind, count, detail}`` with no key
    column: the refused task key prefixes `detail` and the tail is the
    byte-identical conductor refusal reason.  `write-scope-risk` shares the
    channel but is not a refusal, so it must not enter the refusal counts
    (card requirement 4).
    """
    if str(row.get("phase") or "") != "dispatch-alarm":
        return None
    if str(row.get("kind") or "") != "write-face-refusal":
        return None
    detail = str(row.get("detail") or "")
    task_key, reason = _write_face_detail_parts(detail)
    overlap = re.search(r"overlap-with:(\S+)", reason)
    sample = re.search(r"sample=(\S+)", reason)
    return {
        "source": "pm",
        "ts": None,
        "task_key": task_key,
        "code": reason.partition(":")[0].strip() or None,
        "overlap_with": overlap.group(1) if overlap else None,
        "sample": sample.group(1) if sample else None,
    }


def _doctor_write_face(project_dir: pathlib.Path) -> dict:
    """Read-only write-face refusal surface for `mw doctor` (AC-006).

    Two independent audit channels, each already scoped to write-face:

    * conductor — timeline events named ``write-face-*``; `query_events`
      walks the rotated generations too, so history is not lost;
    * PM — `auto-decisions.jsonl` rows with ``phase == "dispatch-alarm"``
      and ``kind == "write-face-refusal"`` (`conductor.auto_decision_rows`
      is the tolerant single reader: torn lines skipped, absent file empty).

    Zero writes, zero locks, no influence on `summary`/`issues`: a refusal is
    normal gate behaviour, so 0 and N are both healthy.  Every read is
    fail-soft — a broken source contributes nothing (never raises).
    """
    project_dir = pathlib.Path(project_dir)
    by_code: dict[str, int] = {}
    by_source = {"conductor": 0, "pm": 0}
    # (recency sort key, entry).  Conductor events carry a timestamp; the PM
    # ledger has none, so those rows sort as the oldest and only fill the
    # window when fewer than `_WRITE_FACE_RECENT_LIMIT` timestamped events
    # exist.  The key's tail keeps equal-second events in seq order.
    ranked: list[tuple[tuple[bool, str, str, int], dict]] = []

    try:
        events = _ap_timeline.query_events(
            _ap_timeline.timeline_path(project_dir)
        ).events
    except Exception:  # noqa: BLE001 — the surface must never break doctor
        events = []
    for event in events:
        if not isinstance(event, dict):
            continue
        ev = str(event.get("ev") or "")
        if not ev.startswith(_WRITE_FACE_EVENT_PREFIX):
            continue
        entry = _parse_write_face_event(event)
        ts = event.get("ts")
        entry["ts"] = str(ts) if ts else None
        by_source["conductor"] += 1
        code = entry.get("code") or _WRITE_FACE_UNKNOWN_CODE
        by_code[code] = by_code.get(code, 0) + 1
        ranked.append(
            (
                (entry["ts"] is not None, entry["ts"] or "", "conductor",
                 int(event.get("seq") or 0)),
                entry,
            )
        )

    try:
        rows = _ap_conductor.auto_decision_rows(project_dir)
    except Exception:  # noqa: BLE001 — ditto
        rows = []
    for row in rows:
        entry = _parse_write_face_ledger_row(row) if isinstance(row, dict) else None
        if entry is None:
            continue
        by_source["pm"] += 1
        code = entry.get("code") or _WRITE_FACE_UNKNOWN_CODE
        by_code[code] = by_code.get(code, 0) + 1
        ranked.append(((False, "", "pm", int(row.get("seq") or 0)), entry))

    ranked.sort(key=lambda item: item[0])
    recent = [entry for _, entry in ranked[-_WRITE_FACE_RECENT_LIMIT:]]
    recent.reverse()  # newest first
    return {
        "total": by_source["conductor"] + by_source["pm"],
        "by_code": dict(sorted(by_code.items())),
        "by_source": by_source,
        "recent": recent,
    }


def _format_write_face_doctor_line(section: dict) -> str:
    total = int(section.get("total") or 0)
    by_source = section.get("by_source") or {}
    if not total:
        return "write-face: no gate refusals (conductor=0, pm=0)"
    codes = ", ".join(
        f"{code}={count}"
        for code, count in sorted((section.get("by_code") or {}).items())
    )
    return (
        f"write-face: {total} gate refusal(s) "
        f"(conductor={int(by_source.get('conductor') or 0)}, "
        f"pm={int(by_source.get('pm') or 0)}); by_code={codes}"
    )


# ── Subcommand: partition (large-project split, mw-target-partition) ────────

_PARTITION_RESERVED_ROOT_NAMES = frozenset(("parent", "partition", "game", "engine", "uproject"))
_PARTITION_ROOT_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_PARTITION_ENV_FAMILY = (
    mw_common.ENV_PARTITION_PARENT,
    mw_common.ENV_PARTITION_ROOT,
    mw_common.ENV_TARGET_GAME,
    mw_common.ENV_TARGET_ENGINE,
)
_V1_FLAT_KEYS = ("mode", "game", "engine", "uproject")
_MIXED_FORMAT_MSG = (
    "target.yml is mixed format (v2 'active:' key together with v1 flat fields) "
    "— resolve the file to one format first"
)
_FLOW_LAYOUT_MSG = (
    "the {block} block uses an unsupported layout (flow style?) — "
    "rewrite it in block style first"
)


def _read_yml_exact(path: pathlib.Path) -> str:
    """Read target.yml without newline translation — the block-level editor
    (D-008) preserves hand-maintained lines byte-for-byte, so the file's real
    endings must survive the read/write round trip."""
    with open(path, "r", encoding="utf-8", newline="") as f:
        return f.read()


def _try_parse_yml(text: str) -> dict | None:
    """yaml.safe_load without the resolver's validation. None when the file
    is not parseable (callers fail closed); a parseable but non-mapping
    document (list / scalar top level) raises TargetConfigError(invalid-
    config) with the resolver's message instead of counting as an empty
    mapping — mw-target-partition FIX-7: the CLI writers must refuse a
    malformed file (no silent v1 migration / rewrite on top of it)."""
    import yaml

    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError:
        return None
    if not isinstance(raw, dict):
        raise mw_common.TargetConfigError(
            "invalid-config", "target.yml: top level must be a mapping"
        )
    return raw


def _yml_shape(raw: dict) -> str:
    """File shape for the writers: 'v2' (top-level `active:`), 'v1' (flat
    fields), or 'mixed' (active + v1 flat fields — rejected, never written)."""
    if "active" in raw:
        if any(k in raw for k in _V1_FLAT_KEYS):
            return "mixed"
        return "v2"
    return "v1"


def _atomic_write_yml(yml: pathlib.Path, text: str) -> None:
    """Atomic target.yml write: temp file + os.replace (spec §2.3 — a crash
    mid-write never truncates the config; concurrent sets serialize on the
    final rename). Endings are written verbatim (no translation)."""
    yml.parent.mkdir(parents=True, exist_ok=True)
    tmp = yml.with_name(yml.name + f".tmp{os.getpid()}")
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, yml)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _dominant_ending(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _line_ending(line: str) -> str:
    if line.endswith("\r\n"):
        return "\r\n"
    if line.endswith("\n"):
        return "\n"
    return ""


def _find_block_header(lines: list[str], block_key: str) -> int | None:
    """Index of the top-level `block_key:` mapping header line, or None."""
    pattern = re.compile(rf"^{re.escape(block_key)}\s*:\s*(#.*)?(\r?\n)?$")
    for i, line in enumerate(lines):
        if pattern.match(line):
            return i
    return None


def _block_end(lines: list[str], start: int) -> int:
    """First index after the block whose header sits at `start`: content is
    every indented line plus blank runs followed by more indented lines."""
    j = start + 1
    while j < len(lines):
        line = lines[j]
        if line.strip() == "":
            k = j + 1
            while k < len(lines) and lines[k].strip() == "":
                k += 1
            if k < len(lines) and lines[k][:1] in (" ", "\t"):
                j = k
                continue
            return j
        if line[:1] not in (" ", "\t"):
            return j
        j += 1
    return j


def _block_layout_ok(text: str, block_key: str) -> bool:
    """The line-level block editor needs a `block_key:` mapping header at
    column 0; a flow-style block (or a scalar value) is an unsupported layout
    — reject instead of appending a duplicate key."""
    return _find_block_header(text.splitlines(keepends=True), block_key) is not None


def _edit_block_scalar(
    body: list[str],
    key: str,
    value: str | None,
    scalar_keys: tuple[str, ...],
    ending: str,
) -> list[str]:
    """Line-level edit of one 2-space-indented bootstrap scalar inside a mode
    block: replace in place (comments and every other line untouched), drop
    the line when value is None (omitted fields are not persisted), insert
    after the last bootstrap scalar (else at the top of the block body).
    Mirrors _apply_bootstrap_line's contract at depth 1 (design D-008)."""
    pattern = re.compile(rf"^  {re.escape(key)}\s*:")
    out: list[str] = []
    replaced = False
    for line in body:
        if pattern.match(line):
            if value is not None:
                out.append(f"  {key}: {value}{_line_ending(line) or ending}")
            replaced = True
        else:
            out.append(line)
    if value is not None and not replaced:
        scalar_re = re.compile(rf"^  ({'|'.join(re.escape(k) for k in scalar_keys)})\s*:")
        idx = 0
        for i, line in enumerate(out):
            if scalar_re.match(line):
                idx = i + 1
        out.insert(idx, f"  {key}: {value}{ending}")
    return out


def _edit_block_roots(
    body: list[str],
    roots: list[tuple[str, str]],
    scalar_keys: tuple[str, ...],
    ending: str,
) -> list[str]:
    """Whole-section rewrite of the 2-space `roots:` mapping inside a mode
    block (design D-008): the located section (header + its indented body) is
    replaced as a unit; an empty list drops the section (--root not given).
    Blank lines trailing the section stay outside the replaced range."""
    idx: int | None = None
    for i, line in enumerate(body):
        if re.match(r"^  roots\s*:", line):
            idx = i
            break
    section: list[str] = []
    if roots:
        section.append(f"  roots:{ending}")
        for name, value in roots:
            section.append(f"    {name}: {value}{ending}")
    if idx is None:
        if not section:
            return body
        scalar_re = re.compile(rf"^  ({'|'.join(re.escape(k) for k in scalar_keys)})\s*:")
        insert_at = 0
        for i, line in enumerate(body):
            if scalar_re.match(line):
                insert_at = i + 1
        return body[:insert_at] + section + body[insert_at:]
    # Section extent: the `  roots:` line plus following blank or 4+-indented
    # lines (entries are written at 4-space indent; 2-space content belongs
    # to the surrounding block).
    j = idx + 1
    while j < len(body):
        line = body[j]
        if line.strip() == "":
            k = j
            while k < len(body) and body[k].strip() == "":
                k += 1
            if k < len(body) and body[k][:1] == " " and len(body[k]) - len(body[k].lstrip()) >= 4:
                j = k
                continue
            break
        if line[:1] == " " and len(line) - len(line.lstrip()) >= 4:
            j += 1
            continue
        break
    while j > idx + 1 and body[j - 1].strip() == "":
        j -= 1
    return body[:idx] + section + body[j:]


def _apply_mode_block(
    text: str,
    block_key: str,
    scalars: list[tuple[str, str | None]],
    roots: list[tuple[str, str]] | None,
) -> str:
    """Block-level edit of one v2 mode block (design D-008): bootstrap
    scalars are line-edited (comments preserved), the roots mapping is
    rewritten as a whole section, and every other line of the block — the
    hand-maintained toolchain/ignore/contract profiles and their comments —
    is preserved byte-for-byte. The block is appended (after a blank
    separator) when missing; roots=None skips roots handling entirely."""
    ending = _dominant_ending(text)
    scalar_keys = tuple(key for key, _ in scalars)
    lines = text.splitlines(keepends=True)
    header_idx = _find_block_header(lines, block_key)
    if header_idx is None:
        block: list[str] = [f"{block_key}:{ending}"]
        for key, value in scalars:
            if value is not None:
                block.append(f"  {key}: {value}{ending}")
        if roots:
            block.append(f"  roots:{ending}")
            for name, value in roots:
                block.append(f"    {name}: {value}{ending}")
        out = list(lines)
        if out and not out[-1].endswith("\n"):
            out[-1] = out[-1] + ending
        if any(line.strip() for line in out):
            out.append(ending)
        out.extend(block)
        return "".join(out)
    end = _block_end(lines, header_idx)
    body = lines[header_idx + 1 : end]
    for key, value in scalars:
        body = _edit_block_scalar(body, key, value, scalar_keys, ending)
    if roots is not None:
        body = _edit_block_roots(body, roots, scalar_keys, ending)
    lines[header_idx + 1 : end] = body
    return "".join(lines)


def _additional_roots_layout_error(reason: str) -> str:
    return (
        f"top-level 'additional_write_roots' {reason}; the command must not leave an "
        "unscoped dual declaration behind (it becomes invalid once active is not dual). "
        "Convert it to a block list under 'dual.additional_write_roots:', add a block-style "
        "'dual:' block, or remove the declaration — no file was written"
    )


def _promote_top_level_additional_roots(text: str, raw: dict) -> tuple[str, str | None]:
    """Move a top-level `additional_write_roots` block list into the `dual:`
    block before a command changes `active` away from dual
    (mw-dual-additional-write-roots design D-003).

    Exact-text: comments, line endings and every other line are preserved;
    the entries are re-indented under the block. Fail-closed zero-write
    shapes — both declarations, a missing/flow `dual:` block, a flow/inline
    list or an entry-less section — return an error message for the caller to
    print before touching the file. A v1 file has no block to promote into:
    its declaration is legal until `_migrate_v1_text` moves it.

    Returns (text, None) when there is nothing to promote.
    """
    lines = text.splitlines(keepends=True)
    ending = _dominant_ending(text)
    header_re = re.compile(r"^additional_write_roots\s*:$")
    top_idx: int | None = None
    for i, line in enumerate(lines):
        if re.match(r"^additional_write_roots\s*:", line) is None:
            continue
        if header_re.match(line.rstrip("\r\n")) is None:
            return text, _additional_roots_layout_error(
                "is not a block-level list (flow/inline or scalar values are unsupported)"
            )
        top_idx = i
        break
    if top_idx is None:
        return text, None
    dual = raw.get("dual")
    if not isinstance(dual, dict) or not _block_layout_ok(text, "dual"):
        return text, _additional_roots_layout_error(
            "requires a block-style 'dual:' block to move under"
        )
    if "additional_write_roots" in dual:
        return text, _additional_roots_layout_error(
            "is declared both at the top level and in the 'dual:' block"
        )
    top_end = _block_end(lines, top_idx)
    body = lines[top_idx + 1 : top_end]
    entries = [line for line in body if line.strip() and not line.lstrip().startswith("#")]
    if not entries or any(re.match(r"^[ \t]+-\s*\S", line) is None for line in entries):
        return text, _additional_roots_layout_error(
            "must be a block list of '- <absolute path>' entries"
        )
    base_indent = min(len(line) - len(line.lstrip(" \t")) for line in body if line.strip())
    section = [f"  additional_write_roots:{_line_ending(lines[top_idx]) or ending}"]
    for line in body:
        if line.strip() == "":
            section.append(line)
        else:
            section.append("    " + line[base_indent:])
    del lines[top_idx:top_end]
    dual_idx = _find_block_header(lines, "dual")
    if dual_idx is None:  # unreachable after _block_layout_ok, kept fail-closed
        return text, _additional_roots_layout_error(
            "requires a block-style 'dual:' block to move under"
        )
    dual_end = _block_end(lines, dual_idx)
    if dual_end > dual_idx + 1 and not lines[dual_end - 1].endswith(("\n", "\r")):
        lines[dual_end - 1] = lines[dual_end - 1] + ending
    lines[dual_end:dual_end] = section
    return "".join(lines), None


def _migrate_v1_text(text: str) -> str:
    """One-shot v1 → v2 migration (design D-008): every v1 field — bootstrap
    scalars and the hand-maintained toolchain/ignore/contract profiles —
    moves into a v2 dual block; `active` mirrors the v1 resolution (dual when
    a game root existed, else single). Layout may change (yaml generator);
    field content is preserved (AC-022 asserts the content level).

    mw-target-partition FIX-7: a non-mapping document raises instead of
    migrating as an empty config (the caller's _try_parse_yml gate makes
    this unreachable in practice — kept fail-closed for direct callers)."""
    import yaml

    raw = yaml.safe_load(text)
    if not isinstance(raw, dict):
        raise mw_common.TargetConfigError(
            "invalid-config", "target.yml: top level must be a mapping"
        )
    active = "dual" if raw.get("game") is not None else "single"
    dual: dict = {}
    for key in (
        "game",
        "engine",
        "vcs",
        "uproject",
        "toolchain",
        "ignore",
        "contract",
        # mw-dual-additional-write-roots D-003: a v1 top-level declaration
        # moves into the generated dual block instead of being dropped.
        "additional_write_roots",
    ):
        value = raw.get(key)
        if value is not None:
            dual[key] = value
    data: dict = {"active": active}
    if dual:
        data["dual"] = dual
    header = (
        "# Workspace target config (v2 — migrated from the v1 flat format by `mw partition set`).\n"
        "# 'active' selects the mode (single | dual | partition); mode blocks carry bootstrap\n"
        "# fields plus hand-maintained profiles. Backup of the v1 file: target.yml.bak.\n"
    )
    return header + yaml.safe_dump(
        data, allow_unicode=True, default_flow_style=False, sort_keys=False
    )


def _partition_template(
    parent: str,
    partition: str,
    vcs: str | None,
    roots: list[tuple[str, str]],
) -> str:
    """Fresh v2 target.yml for a control root with no file yet: active
    partition + the partition block (bootstrap + roots as given — omitted
    fields are not persisted) + comment scaffolding for the hand-maintained
    profiles (mirrors _target_template)."""
    lines = [
        "# Workspace target config (mw partition set). 'active' selects the mode",
        "# (single | dual | partition); mode blocks carry bootstrap fields plus",
        "# hand-maintained profiles (mw-target-partition design D-008).",
        "active: partition",
        "partition:",
        f"  parent: {parent}",
        f"  partition: {partition}",
    ]
    if vcs is not None:
        lines.append(f"  vcs: {vcs}")
    if roots:
        lines.append("  roots:")
        for name, value in roots:
            lines.append(f"    {name}: {value}")
    lines += [
        "  toolchain:",
        "  # command templates with {parent}/{partition}/{root name} placeholders, e.g.",
        "  # build: 'build.bat {partition} {sdk}'",
        "",
        "  ignore:",
        "  # L1 deny globs for read/ls/find/grep (absolute or partition-root-relative",
        "  # minimatch basis). Uncomment and extend:",
        "  # deny_globs:",
        "  #   - \"**/DerivedDataCache/**\"",
        "",
        "  contract:",
        "  # forbidden_paths: []",
        "  # conventions: |",
        "  #   project conventions injected into every dispatched task.md",
        "  # docs: []",
        "",
    ]
    return "\n".join(lines)


def _print_partition_summary(config: dict) -> None:
    print(f"[mw partition] mode: {config['mode']} (source: {config['source']})")
    print(f"[mw partition] control root: {config['control_root']}")
    print(f"[mw partition] parent root: {config['parent_root'] or '-'}")
    print(f"[mw partition] partition root: {config['partition_root'] or '-'}")
    roots = config.get("roots") or {}
    for name in sorted(roots):
        print(f"[mw partition] root {name}: {roots[name]}")
    print(f"[mw partition] vcs: {config['vcs'] or '-'}")
    if config["toolchain"]:
        print(f"[mw partition] toolchain commands: {', '.join(sorted(config['toolchain']))}")


def _partition_env_conflict() -> list[str]:
    """Set vars across the two families (MW_PARTITION_* / MW_TARGET_*); a
    blank value counts as unset (same normalization as the resolver)."""
    conflicts: list[str] = []
    for name in _PARTITION_ENV_FAMILY:
        value = os.environ.get(name)
        if value is not None and value.strip() != "":
            conflicts.append(name)
    return conflicts


def _parse_root_args(root_args: list[str] | None) -> list[tuple[str, str]]:
    """--root NAME=DIR values: split on the first '=', validate the name
    (^[A-Za-z0-9_-]+$, not a reserved name), reject duplicates. Raises
    ValueError with the reason (the caller prints stderr + exit 1)."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in root_args or []:
        name, sep, value = item.partition("=")
        if not sep or not name or value.strip() == "":
            raise ValueError(f"--root expects NAME=DIR, got {item!r}")
        if _PARTITION_ROOT_NAME_RE.match(name) is None or name in _PARTITION_RESERVED_ROOT_NAMES:
            raise ValueError(
                f"--root name '{name}' is invalid (must match [A-Za-z0-9_-]+ and must not "
                "be a reserved name: parent, partition, game, engine, uproject)"
            )
        if name in seen:
            raise ValueError(f"--root name '{name}' given more than once")
        seen.add(name)
        out.append((name, value))
    return out


def _resolve_cli_path(project_dir: pathlib.Path, value: str) -> pathlib.Path:
    """CLI path: relative values anchor to the control root (spec §2.1)."""
    p = pathlib.Path(value)
    if not p.is_absolute():
        p = project_dir / p
    return p.resolve()


def _partition_set(project_dir: pathlib.Path, args: argparse.Namespace) -> int:
    # (1) cross-family env guard: a live env override could silently disagree
    # with the written file — reject before touching anything (file,
    # migration, .bak all untouched).
    conflicts = _partition_env_conflict()
    if conflicts:
        print(
            "[mw partition set] Error: cross env: "
            f"{', '.join(conflicts)} is set — unset MW_PARTITION_* / MW_TARGET_* before "
            "writing target.yml (env overrides are read-only activations, never persisted)",
            file=sys.stderr,
        )
        return 1

    # (2) argument validation
    if not args.parent:
        print(
            "[mw partition set] Error: --parent is required "
            "(the parent project root — extended writable workspace for the partition)",
            file=sys.stderr,
        )
        return 1
    parent = _resolve_cli_path(project_dir, args.parent)
    partition = (
        _resolve_cli_path(project_dir, args.partition)
        if args.partition is not None
        else project_dir.resolve()
    )
    try:
        roots = _parse_root_args(args.root)
    except ValueError as e:
        print(f"[mw partition set] Error: {e}", file=sys.stderr)
        return 1
    vcs = args.vcs

    # (3) path existence (parent / explicit partition / named roots)
    if not parent.is_dir():
        print(f"[mw partition set] Error: parent root not found: {parent}", file=sys.stderr)
        return 1
    if args.partition is not None and not partition.is_dir():
        print(f"[mw partition set] Error: partition root not found: {partition}", file=sys.stderr)
        return 1
    root_values: list[tuple[str, str]] = []
    for name, raw_path in roots:
        root_path = _resolve_cli_path(project_dir, raw_path)
        if not root_path.is_dir():
            print(f"[mw partition set] Error: root '{name}' not found: {root_path}", file=sys.stderr)
            return 1
        root_values.append((name, _yml_scalar(str(root_path))))

    # (4) root relation: parent and partition distinct, non-nested (realpath)
    a = os.path.normcase(os.path.normpath(str(parent)))
    b = os.path.normcase(os.path.normpath(str(partition)))
    if a == b or a.startswith(b + os.sep) or b.startswith(a + os.sep):
        print(
            "[mw partition set] Error: root relation is invalid — parent "
            f"({parent}) and partition ({partition}) must not be equal or nested",
            file=sys.stderr,
        )
        return 1

    yml = mw_common.target_yml_path(project_dir)
    migrated = False
    if yml.exists():
        exact = _read_yml_exact(yml)
        try:
            raw = _try_parse_yml(exact)
        except mw_common.TargetConfigError as e:
            # FIX-7: a parseable but non-mapping file is never an empty v1 —
            # refuse before any .bak / migration touches the disk.
            print(f"[mw partition set] Error ({e.kind}): {e}", file=sys.stderr)
            return 1
        if raw is None:
            print(
                "[mw partition set] Error: target.yml is not valid YAML — fix or remove it first",
                file=sys.stderr,
            )
            return 1
        shape = _yml_shape(raw)
        if shape == "mixed":
            print(f"[mw partition set] Error: {_MIXED_FORMAT_MSG}", file=sys.stderr)
            return 1
        if shape == "v2" and raw.get("partition") is not None and not _block_layout_ok(exact, "partition"):
            print(
                f"[mw partition set] Error: {_FLOW_LAYOUT_MSG.format(block='partition')}",
                file=sys.stderr,
            )
            return 1
        if shape == "v2":
            # mw-dual-additional-write-roots D-003: the command moves active
            # off dual, so a top-level declaration must become mode-scoped
            # BEFORE any write (a post-write reload cannot repair the file).
            exact, promote_error = _promote_top_level_additional_roots(exact, raw)
            if promote_error is not None:
                print(f"[mw partition set] Error: {promote_error}", file=sys.stderr)
                return 1
        if shape == "v1":
            # (5a) one-shot v1 → v2 migration: the .bak is written from the
            # original bytes BEFORE the new content lands — a failure between
            # the two leaves the original file and the backup intact. FIX-8:
            # the backup itself is a unique temp file + os.replace (same
            # atomicity as the main write — a crash never truncates .bak).
            bak = yml.with_name(yml.name + ".bak")
            tmp = bak.with_name(bak.name + f".tmp{os.getpid()}")
            try:
                shutil.copyfile(str(yml), str(tmp))
                os.replace(tmp, bak)
            except OSError as e:
                print(f"[mw partition set] Error: writing backup {bak} failed: {e}", file=sys.stderr)
                return 1
            finally:
                try:
                    tmp.unlink()
                except OSError:
                    pass
            migrated = True
            try:
                exact = _migrate_v1_text(exact)
            except mw_common.TargetConfigError as e:
                print(f"[mw partition set] Error ({e.kind}): {e}", file=sys.stderr)
                return 1
    else:
        exact = _partition_template(
            _yml_scalar(str(parent)), _yml_scalar(str(partition)), vcs, root_values
        )

    # (5b) block-level write: active → partition; partition block bootstrap
    # scalars line-edited (comments kept), roots rewritten as a whole section;
    # omitted fields are not persisted (vcs/roots dropped when not given).
    exact = _apply_bootstrap_line(exact, "active", "partition")
    exact = _apply_mode_block(
        exact,
        "partition",
        [
            ("parent", _yml_scalar(str(parent))),
            ("partition", _yml_scalar(str(partition))),
            ("vcs", vcs),
        ],
        root_values,
    )
    try:
        _atomic_write_yml(yml, exact)
    except OSError as e:
        print(f"[mw partition set] Error: writing {yml} failed: {e}", file=sys.stderr)
        return 1
    if migrated:
        print(
            "[mw partition set] migrated v1 target.yml to v2 (all v1 fields moved into the "
            f"dual block); backup: {yml.with_name(yml.name + '.bak')}"
        )
    try:
        config = mw_common.load_target_config(project_dir)
    except mw_common.TargetConfigError as e:
        # Bootstrap fields are written; a hand-maintained section is broken.
        print(
            f"[mw partition set] Warning: config resolves with an error ({e.kind}): {e}",
            file=sys.stderr,
        )
        return 1
    _print_partition_summary(config)
    return 0


def _partition_show(project_dir: pathlib.Path) -> int:
    try:
        config = mw_common.load_target_config(project_dir)
    except mw_common.TargetConfigError as e:
        print(f"[mw partition show] Error ({e.kind}): {e}", file=sys.stderr)
        return 1
    yml = mw_common.target_yml_path(project_dir)
    if config["mode"] != "partition":
        # mw-target-partition FIX-4 (AC-018a): no special case for a missing
        # file — active is not partition, so the command exits 1 naming the
        # current mode and the switch commands (on/set), exactly like every
        # other non-partition shape.
        if yml.exists():
            try:
                raw = _try_parse_yml(_read_yml_exact(yml))
            except mw_common.TargetConfigError as e:
                print(f"[mw partition show] Error ({e.kind}): {e}", file=sys.stderr)
                return 1
            raw = raw or {}
            if _yml_shape(raw) == "v1":
                where = "target.yml is v1 format (no partition mode)"
                hint = (
                    "run `mw partition set --parent <dir> --partition <dir>` — it migrates "
                    "v1 to v2 (with a target.yml.bak backup)"
                )
            else:
                where = f"active mode is '{raw.get('active')}'"
                hint = (
                    "run `mw partition on` (after `mw partition set`), or "
                    "`mw partition set --parent <dir> --partition <dir>` to reconfigure"
                )
        elif config["source"] == "env":
            where = f"{config['mode']} mode via env"
            hint = "run `mw partition set --parent <dir> --partition <dir>` first"
        else:
            where = f"active mode is '{config['mode']}' (no target.yml)"
            hint = "run `mw partition set --parent <dir> --partition <dir>` first"
        print(
            f"[mw partition show] Error: partition mode is not active ({where}) — {hint}",
            file=sys.stderr,
        )
        return 1
    _print_partition_summary(config)
    render_failed = False
    for name, command in sorted(config["toolchain"].items()):
        try:
            rendered = mw_common.render_toolchain_command(command, config)
            print(f"[mw partition]   {name}: {rendered}")
        except mw_common.TargetConfigError as e:
            render_failed = True
            print(f"[mw partition]   {name}: ERROR ({e.kind}): {e}", file=sys.stderr)
    if config["ignore"]["deny_globs"]:
        print(f"[mw partition] deny_globs: {len(config['ignore']['deny_globs'])} rule(s)")
    return 1 if render_failed else 0


def _partition_clear(project_dir: pathlib.Path) -> int:
    conflicts = _partition_env_conflict()
    if conflicts:
        print(
            "[mw partition clear] Error: cross env: "
            f"{', '.join(conflicts)} is set — unset MW_PARTITION_* / MW_TARGET_* before "
            "changing target.yml",
            file=sys.stderr,
        )
        return 1
    yml = mw_common.target_yml_path(project_dir)
    if not yml.exists():
        print("[mw partition clear] no partition block — nothing to clear")
        _print_workspace_mode_guidance(project_dir)
        return 0
    exact = _read_yml_exact(yml)
    try:
        raw = _try_parse_yml(exact)
    except mw_common.TargetConfigError as e:
        print(f"[mw partition clear] Error ({e.kind}): {e}", file=sys.stderr)
        return 1
    if raw is None:
        print(
            "[mw partition clear] Error: target.yml is not valid YAML — fix or remove it first",
            file=sys.stderr,
        )
        return 1
    shape = _yml_shape(raw)
    if shape == "mixed":
        print(f"[mw partition clear] Error: {_MIXED_FORMAT_MSG}", file=sys.stderr)
        return 1
    if shape == "v2":
        # Every v2 rewrite in this command happens below; promote the
        # top-level declaration first so a missing/flow dual block fails
        # closed before the unlink/write (v1 flat declarations are legal and
        # have no block to move into).
        exact, promote_error = _promote_top_level_additional_roots(exact, raw)
        if promote_error is not None:
            print(f"[mw partition clear] Error: {promote_error}", file=sys.stderr)
            return 1
    if shape != "v2" or not isinstance(raw.get("partition"), dict):
        # v1 flat file or a v2 without the block: nothing to remove
        print("[mw partition clear] no partition block — nothing to clear")
        return 0
    lines = exact.splitlines(keepends=True)
    header_idx = _find_block_header(lines, "partition")
    if header_idx is None:
        print(
            f"[mw partition clear] Error: {_FLOW_LAYOUT_MSG.format(block='partition')}",
            file=sys.stderr,
        )
        return 1
    end = _block_end(lines, header_idx)
    start = header_idx
    if start > 0 and lines[start - 1].strip() == "":
        start -= 1  # the separator blank line appended with the block
    del lines[start:end]
    text = "".join(lines)
    was_active = raw.get("active") == "partition"
    if was_active:
        text = _apply_bootstrap_line(text, "active", "single")
    if not isinstance(raw.get("dual"), dict):
        # no mode block remains — the file carries no mode config anymore
        try:
            yml.unlink()
        except OSError as e:
            print(f"[mw partition clear] Error: removing {yml} failed: {e}", file=sys.stderr)
            return 1
        print(f"[mw partition clear] removed partition block; no mode blocks remain — deleted {yml}")
        _print_workspace_mode_guidance(project_dir)
        return 0
    try:
        _atomic_write_yml(yml, text)
    except OSError as e:
        print(f"[mw partition clear] Error: writing {yml} failed: {e}", file=sys.stderr)
        return 1
    if was_active:
        print("[mw partition clear] removed partition block, active: single (dual block kept)")
    else:
        print(f"[mw partition clear] removed parked partition block (active stays {raw.get('active')})")
    return 0


def _partition_on(project_dir: pathlib.Path) -> int:
    yml = mw_common.target_yml_path(project_dir)
    if not yml.exists():
        print(
            "[mw partition on] Error: no target.yml — run "
            "`mw partition set --parent <dir> --partition <dir>` first",
            file=sys.stderr,
        )
        return 1
    exact = _read_yml_exact(yml)
    try:
        raw = _try_parse_yml(exact)
    except mw_common.TargetConfigError as e:
        print(f"[mw partition on] Error ({e.kind}): {e}", file=sys.stderr)
        return 1
    if raw is None:
        print(
            "[mw partition on] Error: target.yml is not valid YAML — fix or remove it first",
            file=sys.stderr,
        )
        return 1
    shape = _yml_shape(raw)
    if shape == "mixed":
        print(f"[mw partition on] Error: {_MIXED_FORMAT_MSG}", file=sys.stderr)
        return 1
    if shape == "v1":
        print(
            "[mw partition on] Error: target.yml is v1 format — on/off require v2; run "
            "`mw partition set ...` (it migrates v1 to v2 with a .bak backup)",
            file=sys.stderr,
        )
        return 1
    block = raw.get("partition")
    if not isinstance(block, dict):
        print(
            "[mw partition on] Error: no partition block — run "
            "`mw partition set --parent <dir> --partition <dir>` first",
            file=sys.stderr,
        )
        return 1
    missing = [k for k in ("parent", "partition") if block.get(k) is None]
    if missing:
        print(
            f"[mw partition on] Error: the partition block is missing field(s) {', '.join(missing)} "
            "— run `mw partition set ...` first",
            file=sys.stderr,
        )
        return 1
    if not _block_layout_ok(exact, "partition"):
        print(f"[mw partition on] Error: {_FLOW_LAYOUT_MSG.format(block='partition')}", file=sys.stderr)
        return 1
    exact, promote_error = _promote_top_level_additional_roots(exact, raw)
    if promote_error is not None:
        print(f"[mw partition on] Error: {promote_error}", file=sys.stderr)
        return 1
    text = _apply_bootstrap_line(exact, "active", "partition")
    try:
        _atomic_write_yml(yml, text)
    except OSError as e:
        print(f"[mw partition on] Error: writing {yml} failed: {e}", file=sys.stderr)
        return 1
    try:
        mw_common.load_target_config(project_dir)
    except mw_common.TargetConfigError as e:
        print(
            "[mw partition on] Warning: active is now partition but the config resolves with "
            f"an error ({e.kind}): {e}",
            file=sys.stderr,
        )
        return 1
    print("[mw partition on] active: partition (takes effect on the next worker spawn; no serve restart needed)")
    return 0


def _partition_off(project_dir: pathlib.Path) -> int:
    yml = mw_common.target_yml_path(project_dir)
    if not yml.exists():
        print("[mw partition off] partition mode is not active (no target.yml) — nothing to do")
        _print_workspace_mode_guidance(project_dir)
        return 0
    exact = _read_yml_exact(yml)
    try:
        raw = _try_parse_yml(exact)
    except mw_common.TargetConfigError as e:
        print(f"[mw partition off] Error ({e.kind}): {e}", file=sys.stderr)
        return 1
    if raw is None:
        print(
            "[mw partition off] Error: target.yml is not valid YAML — fix or remove it first",
            file=sys.stderr,
        )
        return 1
    shape = _yml_shape(raw)
    if shape == "mixed":
        print(f"[mw partition off] Error: {_MIXED_FORMAT_MSG}", file=sys.stderr)
        return 1
    if shape == "v1":
        print(
            "[mw partition off] Error: target.yml is v1 format — on/off require v2; run "
            "`mw partition set ...` (it migrates v1 to v2 with a .bak backup)",
            file=sys.stderr,
        )
        return 1
    if raw.get("active") != "partition":
        print(f"[mw partition off] partition mode is not active (active: {raw.get('active')}) — nothing to do")
        return 0
    text = _apply_bootstrap_line(exact, "active", "single")
    try:
        _atomic_write_yml(yml, text)
    except OSError as e:
        print(f"[mw partition off] Error: writing {yml} failed: {e}", file=sys.stderr)
        return 1
    print("[mw partition off] active: single (partition block kept; takes effect on the next worker spawn)")
    return 0


def cmd_partition(args: argparse.Namespace) -> int:
    """Partition-workspace target config (mw-target-partition): set (v1 → v2
    migration + partition block write) / show / clear / on / off."""
    project_dir = pathlib.Path(args.project).resolve()
    if args.partition_action == "set":
        return _partition_set(project_dir, args) or dual_skills.sync(project_dir)
    if args.partition_action == "clear":
        return _partition_clear(project_dir)
    if args.partition_action == "on":
        return _partition_on(project_dir) or dual_skills.sync(project_dir)
    if args.partition_action == "off":
        return _partition_off(project_dir)
    return _partition_show(project_dir)


# ── Subcommand: model (dispatch model defaults) ──────────────────────────────

def _dispatch_extra_keys(path: pathlib.Path, *, include_models: bool = False) -> dict:
    """Read the YAML values the model command needs to preserve."""
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError):
        return {}
    if not isinstance(data, dict):
        return {}
    if not include_models:
        data.pop("models", None)
    return data


def _model_write_path(
    path: pathlib.Path,
    models: dict[str, str] | None = None,
    fallback_models: dict[str, list[str]] | None = None,
    *,
    strict: bool | None = None,
) -> None:
    """Update supplied dispatch settings in one dispatch.yml and preserve other keys."""
    import yaml

    data = _dispatch_extra_keys(path, include_models=models is None)
    if models:
        data["models"] = models
    if fallback_models:
        data["fallback_models"] = fallback_models
    elif fallback_models is not None:
        data.pop("fallback_models", None)
    if strict is not None:
        data["strict"] = strict
    _atomic_write_yml(
        path,
        yaml.safe_dump(data, allow_unicode=True, default_flow_style=False, sort_keys=True),
    )


def _model_write(
    project_dir: pathlib.Path,
    models: dict[str, str] | None = None,
    fallback_models: dict[str, list[str]] | None = None,
    *,
    strict: bool | None = None,
) -> None:
    """Update supplied dispatch settings in <project_dir>/.mw/dispatch.yml."""
    _model_write_path(
        mw_common.dispatch_config_path(project_dir),
        models=models,
        fallback_models=fallback_models,
        strict=strict,
    )


def cmd_thinking(args: argparse.Namespace) -> int:
    """Configure thinking for new pi workers without changing models."""
    return thinking_config.cmd_thinking(args, _atomic_write_yml)


def cmd_settings(args: argparse.Namespace) -> int:
    """Open the local Web UI for editing global/project dispatch.yml settings."""
    import settings_web

    raw_project = getattr(args, "project", None)
    project_dir = pathlib.Path(raw_project).resolve() if raw_project else None
    scope = getattr(args, "scope", "global") or "global"
    if scope == "project" and project_dir is None:
        print("[mw settings] Error: --scope project requires --project <dir>", file=sys.stderr)
        return 1
    return settings_web.run_settings_cli(
        project_dir=project_dir,
        default_scope=scope,
        port=int(getattr(args, "port", 0) or 0),
        no_open=bool(getattr(args, "no_open", False)),
    )


def cmd_model(args: argparse.Namespace) -> int:
    """Inspect and configure worker model defaults and override priority."""
    is_global = bool(getattr(args, "global_scope", False))
    action = args.model_action
    if is_global:
        project_dir: pathlib.Path | None = None
        target_path = mw_common.global_dispatch_config_path()
    else:
        raw_project = getattr(args, "project", None)
        if not raw_project:
            print(
                f"[mw model {action}] Error: --project is required unless --global is specified",
                file=sys.stderr,
            )
            return 1
        project_dir = pathlib.Path(raw_project).resolve()
        target_path = mw_common.dispatch_config_path(project_dir)

    if action == "strict":
        existing, err = mw_common.load_dispatch_config_file(target_path)
        if err:
            print(f"[mw model strict] Error: {err}", file=sys.stderr)
            return 1
        enabled = args.value == "on"
        if existing.get("strict") is not enabled:
            try:
                _model_write_path(target_path, strict=enabled)
            except OSError as exc:
                print(f"[mw model strict] Error writing {target_path}: {exc}", file=sys.stderr)
                return 1
        print(f"[mw model strict] {args.value} → {target_path}")
        return 0

    if action == "set":
        role, value = args.role, args.value.strip()
        if role not in mw_common.DISPATCH_ROLES:
            print(
                f"[mw model set] Error: unknown role {role!r} "
                f"(valid: {', '.join(mw_common.DISPATCH_ROLES)})",
                file=sys.stderr,
            )
            return 1
        prefix, model_id = mw_common.parse_model_value(value)
        if not prefix or not model_id:
            print(
                f"[mw model set] Error: value must be 'prefix/model' "
                f"(e.g. timi/glm-5.3), got {value!r}",
                file=sys.stderr,
            )
            return 1
        if prefix not in mw_common.KNOWN_MODEL_PREFIXES:
            print(
                f"[mw model set] Error: unknown prefix {prefix!r} "
                f"(valid: {', '.join(sorted(mw_common.KNOWN_MODEL_PREFIXES))})",
                file=sys.stderr,
            )
            return 1
        # T-11: a vision role must be able to read images. The probe is
        # fail-open: only a hard "no" refuses (missing/unavailable stays
        # "unknown" and writes), and --force overrides entirely.
        if args.force and role != "vision":
            print(
                f"[mw model set] Error: --force is only valid for the 'vision' role "
                f"(got {role!r}); it only skips the image-capability probe",
                file=sys.stderr,
            )
            return 1
        if role == "vision":
            if args.force:
                print(f"[mw model set] --force: image-capability probe skipped for {value}")
            else:
                verdict = mw_common.model_images(value)
                if verdict == "no":
                    print(
                        f"[mw model set] Error: {value} reports images=no — a 'vision' "
                        "role model must accept image input",
                        file=sys.stderr,
                    )
                    print(
                        "[mw model set] Suggest: pick a vision-capable model, e.g. "
                        "`mw model set vision timi/deepseek-v4-flash-vision-exp`, or "
                        f"override with `mw model set vision {value} --force`",
                        file=sys.stderr,
                    )
                    return 1
                if verdict == "unknown":
                    print(
                        f"[mw model set] skip: image capability of {value} is unknown "
                        "(probe unavailable or model not listed); writing anyway"
                    )
        existing, err = mw_common.load_dispatch_config_file(target_path)
        if err:
            print(
                f"[mw model set] Error: existing dispatch.yml is unusable ({err}) — "
                "fix or remove it before writing",
                file=sys.stderr,
            )
            return 1
        models = dict(existing.get("models", {}))
        models[role] = value
        _model_write_path(target_path, models)
        print(f"[mw model set] {role} = {value} → {target_path}")
        return 0

    if action == "clear":
        role = args.role
        existing, err = mw_common.load_dispatch_config_file(target_path)
        if err:
            print(f"[mw model clear] Error: {err}", file=sys.stderr)
            return 1
        models = dict(existing.get("models", {}))
        if role == "all":
            if not models:
                print("[mw model clear] nothing configured")
                return 0
            _model_write_path(target_path, {})
            print(f"[mw model clear] removed all roles → {target_path}")
            return 0
        if role not in mw_common.DISPATCH_ROLES:
            print(
                f"[mw model clear] Error: unknown role {role!r} "
                f"(valid: {', '.join(mw_common.DISPATCH_ROLES)} or 'all')",
                file=sys.stderr,
            )
            return 1
        if role not in models:
            print(f"[mw model clear] {role} is not configured")
            return 0
        del models[role]
        _model_write_path(target_path, models)
        print(f"[mw model clear] removed {role} → {target_path}")
        return 0

    if action == "set-fallback":
        # mw-model-fallback-cli: an ordered per-task-type fallback chain. The
        # comma-separated value goes through the same validator the launcher
        # and doctor read with, so CLI writes and file reads cannot diverge.
        task_type = args.role
        if task_type not in mw_common.FALLBACK_TASK_TYPES:
            print(
                f"[mw model set-fallback] Error: unknown task type {task_type!r} "
                f"(valid: {', '.join(sorted(mw_common.FALLBACK_TASK_TYPES))})",
                file=sys.stderr,
            )
            return 1
        if not args.value.strip():
            print(
                "[mw model set-fallback] Error: value must be a comma-separated list of "
                f"1..{mw_common.FALLBACK_MAX_MODELS} 'prefix/model' entries "
                "(e.g. timi/deepseek-v4.1-flash,zai/glm-5.3)",
                file=sys.stderr,
            )
            return 1
        cleaned, err = mw_common.validate_fallback_models({task_type: args.value.split(",")})
        if err:
            print(f"[mw model set-fallback] Error: {err}", file=sys.stderr)
            return 1
        existing, err = mw_common.load_dispatch_config_file(target_path)
        if err:
            print(
                f"[mw model set-fallback] Error: existing dispatch.yml is unusable ({err}) "
                "— fix or remove it before writing",
                file=sys.stderr,
            )
            return 1
        fallbacks, fb_err = mw_common.load_fallback_models_file(target_path)
        if fb_err:
            print(
                "[mw model set-fallback] Error: existing fallback_models is unusable "
                f"({fb_err}) — fix or remove it before writing",
                file=sys.stderr,
            )
            return 1
        chain = cleaned[task_type]
        fallbacks[task_type] = chain
        _model_write_path(target_path, fallback_models=fallbacks)
        print(
            f"[mw model set-fallback] {task_type} = {', '.join(chain)} "
            f"({len(chain)} in order) → {target_path}"
        )
        return 0

    if action == "clear-fallback":
        task_type = args.role
        if task_type not in mw_common.FALLBACK_TASK_TYPES:
            print(
                f"[mw model clear-fallback] Error: unknown task type {task_type!r} "
                f"(valid: {', '.join(sorted(mw_common.FALLBACK_TASK_TYPES))})",
                file=sys.stderr,
            )
            return 1
        existing, err = mw_common.load_dispatch_config_file(target_path)
        if err:
            print(f"[mw model clear-fallback] Error: {err}", file=sys.stderr)
            return 1
        fallbacks, fb_err = mw_common.load_fallback_models_file(target_path)
        if fb_err:
            print(f"[mw model clear-fallback] Error: {fb_err}", file=sys.stderr)
            return 1
        if task_type not in fallbacks:
            print(f"[mw model clear-fallback] {task_type} is not configured")
            return 0
        del fallbacks[task_type]
        _model_write_path(target_path, fallback_models=fallbacks)
        print(f"[mw model clear-fallback] removed {task_type} → {target_path}")
        return 0

    # show
    _target_cfg, target_err = mw_common.load_dispatch_config_file(target_path)
    scope_label = "global config" if is_global else "config"
    print(f"{scope_label}: {target_path}{' (missing — nothing configured)' if not target_path.exists() else ''}")
    if target_err:
        print(f"Error: {target_err}")
        return 1
    _target_fb, target_fb_err = mw_common.load_fallback_models_file(target_path)
    if target_fb_err:
        print(f"fallback: Error: {target_fb_err}")
        return 1

    if not is_global:
        global_path = mw_common.global_dispatch_config_path()
        print(f"global: {global_path}{' (missing)' if not global_path.exists() else ''}")

    effective, eff_errs = mw_common.load_effective_dispatch_config(
        project_dir, include_project=not is_global
    )
    eff_models = effective.get("models", {})
    eff_sources = effective.get("model_sources", {})
    strict_val = effective.get("strict", False)
    strict_src = effective.get("strict_source", "default")
    print(f"strict: {'on' if strict_val else 'off'} [{strict_src}]")

    window = "" if is_global or project_dir is None else mw_common.read_window_model(project_dir)
    if not is_global:
        print(f"window model: {window or '(none recorded)'}")

    for role in mw_common.DISPATCH_ROLES:
        configured = eff_models.get(role, "")
        if configured:
            src = eff_sources.get(role, "project")
            print(f"{role}: {configured} [{src}] images={mw_common.model_images(configured)}")
            continue
        value, source = mw_common.resolve_dispatch_model(
            cli="pi",
            task_type=role if role != "main" else "coding",
            entry_model="",
            config_models={},
            window_model=window,
        )
        effective_preview = value or "(route default: glm-5.3 for pi+timi, gpt-5.6-sol for codex)"
        capability = mw_common.model_images(value) if value else "unknown"
        print(f"{role}: (unset) → {effective_preview} [{source}] images={capability}")

    eff_fallbacks, fb_sources, fb_errs = mw_common.load_effective_fallback_models(
        project_dir, include_project=not is_global
    )
    if eff_fallbacks:
        for task_type in sorted(eff_fallbacks):
            src = fb_sources.get(task_type, "project")
            print(f"fallback {task_type}: {', '.join(eff_fallbacks[task_type])} [{src}]")
    else:
        print("fallback: (none configured)")
    for layer_err in eff_errs + fb_errs:
        print(f"Warning: {layer_err}")
    return 0


# ── Subcommand: autopilot (xkey verification CLI) ────────────────────────────
# mw-autopilot-verify-cli D-005/D-006/D-014. `mw autopilot verify set` is the
# only Python-side writer of the four xkey keys; the TS console writes the same
# file and takes the same lock. The lock budget is frozen (retries=6,
# base_delay=0.02 -> worst case ~1.26 s): an unavailable lock must fail loudly
# instead of hanging for the 14 h the mw_common defaults would allow. The retry
# constants are module-level so tests can monkeypatch them.

_AP_VERIFY_LOCK_FILENAME = "autopilot-config.lock"
_AP_VERIFY_LOCK_RETRIES = 6
_AP_VERIFY_LOCK_BASE_DELAY = 0.02
_AP_XKEY_KEYS = (
    "xkey_repair",
    "xkey_verify_cmd",
    "xkey_verify_timeout_s",
    "xkey_verify_cwd",
)


def _ap_verify_lock_path(project_dir: pathlib.Path) -> pathlib.Path:
    return pathlib.Path(project_dir) / ".mw" / _AP_VERIFY_LOCK_FILENAME


def _ap_verify_error(action: str, message: str) -> int:
    print(f"[mw autopilot verify {action}] Error: {message}", file=sys.stderr)
    return 1


def _ap_read_raw_config(path: pathlib.Path) -> tuple[dict | None, str | None]:
    """Read + schema-validate the raw project config (fail-closed).

    Returns ``(raw, None)`` or ``(None, message)``. A missing file yields
    ``({}, None)`` — it means 'autopilot never enabled', not an error."""
    if not path.exists():
        return {}, None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"cannot read {path}: {exc}"
    try:
        _ap_config.validate_config(raw)
    except _ap_config.ConfigError as exc:
        return None, str(exc)
    return raw, None


def _ap_resolve_verify_cwd(cwd_key: str, target: dict) -> tuple[str | None, str | None]:
    """Resolve ``xkey_verify_cwd`` against a resolved target config (D-008).

    ``""`` = auto (``workspace_root``: partition->partition, dual->game,
    single/legacy->control). ``control``/``partition``/``parent`` and
    ``<root name>`` are explicit selectors. Returns ``(path, None)`` or
    ``(None, message)``; a typo fails closed (kind ``invalid-config``)."""
    mode = target.get("mode")
    roots = target.get("roots") or {}
    if cwd_key == "":
        return mw_common.workspace_root(target), None
    if cwd_key == "control":
        return target["control_root"], None
    if cwd_key == "partition" and target.get("partition_root") is not None:
        return target["partition_root"], None
    if cwd_key == "parent" and target.get("parent_root") is not None:
        return target["parent_root"], None
    if cwd_key in roots:
        return roots[cwd_key], None
    valid = ["'' (auto)", "control"]
    if target.get("partition_root") is not None:
        valid += ["partition", "parent"]
    valid += sorted(roots)
    return None, (
        f"invalid-config: xkey_verify_cwd {cwd_key!r} is not a valid root for "
        f"{mode} mode (valid: {', '.join(valid)})"
    )


def _ap_verify_set(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """Locked read-modify-write of the four xkey keys (D-006/D-014).

    The 13 keys are completed with defaults, then the new argv (and optional
    timeout) is dry-run through the same renderer/cwd resolver the conductor
    uses; any failure refuses to write. The write itself only goes through
    ``autopilot.config.save_config``."""
    action = "set"
    # REMAINDER keeps the separator itself in the list (argparse passes the
    # first `--` through for a REMAINDER positional), so drop exactly one
    # leading separator before storing the argv.
    raw_argv = [str(token) for token in (args.argv or [])]
    if raw_argv and raw_argv[0] == "--":
        raw_argv = raw_argv[1:]
    argv = raw_argv
    # REMAINDER swallows everything after `--`, so a misplaced --project would
    # be stored as a literal token (mw.py:983-985 self-noted pitfall).
    if "--project" in argv:
        return _ap_verify_error(
            action, "--project must appear before '--' (tokens after '--' are stored verbatim)"
        )
    if not argv:
        return _ap_verify_error(
            action, "no argv given after '--' (use `clear` to remove the command)"
        )
    changes: dict = {"xkey_verify_cmd": argv}
    if args.timeout is not None:
        if args.timeout < 1:
            return _ap_verify_error(action, f"--timeout must be >= 1, got {args.timeout}")
        changes["xkey_verify_timeout_s"] = args.timeout

    path = _ap_config.config_path(project_dir)
    lock = _ap_verify_lock_path(project_dir)
    try:
        mw_common.acquire_lock(
            lock, retries=_AP_VERIFY_LOCK_RETRIES, base_delay=_AP_VERIFY_LOCK_BASE_DELAY
        )
    except RuntimeError as exc:
        return _ap_verify_error(
            action, f"{exc} (remove the stale lock if no writer is active)"
        )
    try:
        raw, err = _ap_read_raw_config(path)
        if err is not None:
            return _ap_verify_error(
                action,
                f"existing _autopilot/config.json is unusable ({err}) — "
                "fix or remove it before writing",
            )
        merged = {**_ap_config.default_config(), **(raw or {}), **changes}
        try:
            _ap_config.validate_config(merged)
        except _ap_config.ConfigError as exc:
            return _ap_verify_error(action, str(exc))
        # Dry-run: the writer must resolve argv and cwd exactly like the
        # conductor does (effective view: project layer + machine layer), so a
        # bad placeholder/root never lands on disk. `set` never changes the cwd
        # key, so the effective cwd read here is what the next tick will use.
        try:
            target = mw_common.load_target_config(project_dir)
            rendered = mw_common.render_argv(merged["xkey_verify_cmd"], target)
        except mw_common.TargetConfigError as exc:
            return _ap_verify_error(action, f"{exc.kind}: {exc}")
        try:
            effective_values, _, _ = mw_common._autopilot_effective_values(project_dir)
        except _ap_config.ConfigError as exc:  # fail-closed: never write over an unusable layer
            return _ap_verify_error(action, f"effective config is unusable ({exc})")
        cwd_key = str(effective_values.get("xkey_verify_cwd") or "")
        cwd, cwd_err = _ap_resolve_verify_cwd(cwd_key, target)
        if cwd_err is not None:
            return _ap_verify_error(action, cwd_err)
        written = _ap_config.save_config(project_dir, merged)
    finally:
        mw_common.release_lock(lock)

    print(f"[mw autopilot verify set] {written}")
    print(
        "  xkey_verify_cmd: "
        + json.dumps(merged["xkey_verify_cmd"], ensure_ascii=False)
    )
    print(f"  xkey_verify_timeout_s: {merged['xkey_verify_timeout_s']}")
    print(f"  xkey_verify_cwd: {cwd_key or '(auto)'}")
    print(f"  argv: {json.dumps(rendered, ensure_ascii=False)}")
    print(f"  cwd: {cwd}")
    return 0


def _ap_verify_show(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """Read-only effective view (D-014): values + origins + expanded argv/cwd.

    Never creates a directory or a file (no ``.mw/``, no lock)."""
    path = _ap_config.config_path(project_dir)
    values: dict = {}
    origins: dict = {}
    diagnostics: list[str] = []
    argv: list[str] | None = None
    cwd: str | None = None
    error: str | None = None
    try:
        values, origins, diagnostics = mw_common._autopilot_effective_values(project_dir)
    except _ap_config.ConfigError as exc:  # project layer is fail-closed
        error = str(exc)
    if error is None:
        cmd = [str(part) for part in (values.get("xkey_verify_cmd") or [])]
        try:
            target = mw_common.load_target_config(project_dir)
            argv = mw_common.render_argv(cmd, target)
        except mw_common.TargetConfigError as exc:
            error = f"{exc.kind}: {exc}"
        else:
            cwd, cwd_err = _ap_resolve_verify_cwd(
                str(values.get("xkey_verify_cwd") or ""), target
            )
            if cwd_err is not None:
                error = cwd_err

    if getattr(args, "as_json", False):
        payload = {
            "path": str(path),
            "exists": path.exists(),
            "values": {key: values.get(key) for key in _AP_XKEY_KEYS} if not error else None,
            "origins": {key: origins.get(key, "default") for key in _AP_XKEY_KEYS} if not error else None,
            "argv": argv,
            "cwd": cwd,
            "diagnostics": diagnostics,
            "error": error,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        if error is not None:
            return _ap_verify_error("show", error)
        return 0

    suffix = " (missing — nothing configured)" if not path.exists() else " (exists)"
    print(f"config: {path}{suffix}")
    if error is not None:
        return _ap_verify_error("show", error)
    for key in _AP_XKEY_KEYS:
        value = values.get(key)
        if key == "xkey_verify_cwd" and not value:
            shown = "(auto)"
        else:
            shown = json.dumps(value, ensure_ascii=False)
        print(f"{key}: {shown} [{origins.get(key, 'default')}]")
    print(f"argv: {json.dumps(argv, ensure_ascii=False)}")
    print(f"cwd: {cwd}")
    for diagnostic in diagnostics:
        print(f"diagnostics: {diagnostic}")
    return 0


def _ap_verify_clear(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """Remove only the four xkey keys; the file is never deleted (D-005).

    No key present -> ``nothing configured``, no write, exit 0. Other keys
    keep their values (the file stays partial rather than being default-filled,
    so the byte footprint of an unrelated key never changes)."""
    action = "clear"
    path = _ap_config.config_path(project_dir)
    if not path.exists():
        print("[mw autopilot verify clear] nothing configured")
        return 0
    raw, err = _ap_read_raw_config(path)
    if err is not None:
        return _ap_verify_error(
            action,
            f"existing _autopilot/config.json is unusable ({err}) — "
            "fix or remove it before writing",
        )
    if not any(key in (raw or {}) for key in _AP_XKEY_KEYS):
        print("[mw autopilot verify clear] nothing configured")
        return 0

    lock = _ap_verify_lock_path(project_dir)
    try:
        mw_common.acquire_lock(
            lock, retries=_AP_VERIFY_LOCK_RETRIES, base_delay=_AP_VERIFY_LOCK_BASE_DELAY
        )
    except RuntimeError as exc:
        return _ap_verify_error(
            action, f"{exc} (remove the stale lock if no writer is active)"
        )
    try:
        raw, err = _ap_read_raw_config(path)
        if err is not None:
            return _ap_verify_error(
                action,
                f"existing _autopilot/config.json is unusable ({err}) — "
                "fix or remove it before writing",
            )
        removed = [key for key in _AP_XKEY_KEYS if key in (raw or {})]
        if not removed:
            print("[mw autopilot verify clear] nothing configured")
            return 0
        for key in removed:
            del raw[key]
        _ap_config.save_config(project_dir, raw)
    finally:
        mw_common.release_lock(lock)
    print(f"[mw autopilot verify clear] removed {', '.join(removed)} → {path}")
    return 0


def cmd_autopilot(args: argparse.Namespace) -> int:
    """Autopilot CLI: `verify set|show|clear` (xkey channel), `gates` and
    `contract-guard`.

    Errors print ``[mw autopilot <action>] Error: ...`` to stderr and return 1;
    only `verify set`/`clear` write (both under the dedicated lock). `gates`
    (pre-existing) and `contract-guard` (T-11) are read-only machine exits."""
    project_dir = pathlib.Path(args.project).resolve()
    if args.autopilot_action == "gates":
        return _ap_gates(args, project_dir)
    if args.autopilot_action == "answer":
        return _ap_answer(args, project_dir)
    if args.autopilot_action == "gate":
        return _ap_gate(args, project_dir)
    if args.autopilot_action == "stage-close-material":
        return _ap_stage_close_material(args, project_dir)
    if args.autopilot_action == "family":
        return _ap_family(args, project_dir)
    if args.autopilot_action == "halted-recovery":
        return _ap_halted_recovery_entry(args, project_dir)
    if args.autopilot_action == "contract-guard":
        return _ap_contract_guard(args, project_dir)
    if args.autopilot_action == "contract-freeze":
        return _ap_contract_freeze(args, project_dir)
    if args.autopilot_action != "verify":
        print(
            f"[mw autopilot] Error: unknown action {args.autopilot_action!r}",
            file=sys.stderr,
        )
        return 1
    if args.verify_action == "set":
        return _ap_verify_set(args, project_dir)
    if args.verify_action == "clear":
        return _ap_verify_clear(args, project_dir)
    return _ap_verify_show(args, project_dir)


# ── `mw autopilot gates`: layer-B machine exit (T-13 / AC-006, AC-012) ───────

# Per-kind consequence table for the card's A/R line. Code constants only - no
# prose derivation and no model call (design D3.2 L3; TS mirror console.ts
# GATE_ACTIONS).
_GATE_CARD_ACTIONS: dict[str, tuple[str, str, str]] = {
    "stage-confirm": (
        "stage opens, its keys become eligible",
        "stage stays halted until a new proposal",
        "no",
    ),
    "stage-close": (
        "stage -> closed, next stage-confirm opens",
        "stage -> halted, roadmap edit required",
        "no",
    ),
    "stalled": ("one resume round granted for the key", "key stays stalled (terminal)", "yes"),
    "budget-exhausted": (
        "one resume round granted for the loop",
        "loop stays exhausted (terminal)",
        "yes",
    ),
    "goal-change": ("new goal adopted, keys re-validate", "goal change refused, halt and report", "no"),
    "xkey-authorize": ("cross-key write ticket authorized", "ticket refused, blocker recorded", "no"),
}

# Each gate renders EXACTLY 13 lines, each <= 110 columns (design D-015).
_GATE_CARD_LINE_MAX = 110


def _gate_card_clamp(value: object, limit: int) -> str:
    text = value if isinstance(value, str) else str(value)
    limit = max(0, limit)
    return text if len(text) <= limit else text[: max(0, limit - 1)] + "\u2026"


def _gate_card_line(value: object) -> str:
    return _gate_card_clamp(value, _GATE_CARD_LINE_MAX)


def _gate_downstream_keys(stage: object, entry: dict) -> list[str] | None:
    """Keys depending (transitively) on the gate's key, or every key of a
    stage-level gate's stage. None when the roadmap/stage is unavailable.
    Same derivation as console.ts downstreamKeys."""
    if stage is None:
        return None
    key = entry.get("key")
    if not key:
        return [k.key for k in stage.keys]
    found: set[str] = set()
    grew = True
    while grew:
        grew = False
        for item in stage.keys:
            if item.key in found:
                continue
            if key in item.depends_on or any(dep in found for dep in item.depends_on):
                found.add(item.key)
                grew = True
    return sorted(found)


def _gate_verdict_summary(value: object) -> str:
    """`key:verdict` summary from the verdicts_final snapshot (L5)."""
    if not isinstance(value, list):
        return mw_common.GATE_MISSING_SENTINEL
    parts: list[str] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        parts.append(f"{item.get('key', '?')}:{item.get('verdict', '?')}")
    return ",".join(parts) if parts else mw_common.GATE_MISSING_SENTINEL


def _render_gate_cards(section: dict, project_dir: pathlib.Path) -> list[str]:
    """The layer-B card: header + EXACTLY 13 lines per pending gate, fixed
    order, each line <= 110 columns (AC-026 / design D3.2). Missing v2 fields
    render the one sentinel literal - never prose, never a guess. Pure read:
    no model/dispatch reference, no directory creation."""
    sentinel = mw_common.GATE_MISSING_SENTINEL
    pending = section.get("pending") or []
    if not pending:
        total = section.get("total", 0)
        return [f"no pending gates ({total} total, {total - section.get('pending_count', 0)} answered)"]
    stages: dict[int, object] = {}
    try:
        parsed = _ap_roadmap.load_roadmap(_ap_roadmap.roadmap_path(project_dir))
        stages = {stage.number: stage for stage in parsed.stages}
    except Exception:
        stages = {}
    lines: list[str] = [f"{len(pending)} pending gate(s):"]
    for entry in pending:
        gate_id = entry["id"]
        kind = entry["kind"]
        created_at = mw_common._gate_node_value(entry.get("created_at"))
        waited = mw_common._gate_node_value(entry.get("waited_s"))
        waited_text = sentinel if waited is None else mw_common._gate_waited_text(waited)
        action = _GATE_CARD_ACTIONS.get(kind)
        approve, reject, reversible = action if action is not None else (sentinel, sentinel, sentinel)
        stage = stages.get(entry.get("stage")) if entry.get("stage") is not None else None
        goal = stage.goal if stage is not None and stage.goal else sentinel
        refs = entry.get("context_refs") or []
        src = refs[1] if len(refs) > 1 else sentinel
        history = entry.get("history") or []
        history_text = (
            "none"
            if not history
            else "; ".join(
                f"{h['gate_id']} [{h['kind']}] {h['scope']} {h['status']} {h['answered_at'] or '\u2014'}"
                for h in history
            )
        )
        notes = [h for h in history if h.get("note")]
        prior_note = f"[{notes[-1]['gate_id']}] {notes[-1]['note']}" if notes else "none"
        constraints = entry.get("constraints")
        constraints_text = sentinel if not constraints else "; ".join(str(c) for c in constraints)
        downstream = _gate_downstream_keys(stage, entry)
        impact = (
            sentinel
            if downstream is None
            else f"downstream={len(downstream)} keys [{','.join(downstream[:5])}]"
        )
        roadmap_status = stage.status if stage is not None else sentinel
        q_tail = f" (full: {entry['path']})"
        records = entry.get("evidence") or []
        if not records:
            evidence_text = f"evidence: {sentinel}"
        else:
            described = []
            for record in records[:3]:
                rel = record.get("ref") or record.get("path") or "?"
                if record.get("path") is None:
                    described.append(f"{rel} ({sentinel})")
                else:
                    described.append(f"{rel} ({record['bytes']}B, mtime={record['mtime']})")
            evidence_text = "evidence: " + "; ".join(described)
            if len(records) > 3:
                evidence_text += f" +{len(records) - 3} more"
            if entry.get("drift_detail"):
                evidence_text += f" DRIFT({entry['drift_detail']})"
        open_items = entry.get("open_items")
        open_text = sentinel if open_items is None else json.dumps(open_items, ensure_ascii=False)
        lines.append(_gate_card_line(f"{gate_id} [{kind}] {entry['scope']} created={created_at} waited={waited_text}"))
        lines.append(
            _gate_card_line(
                f"Q: {_gate_card_clamp(entry.get('question') or '', max(0, _GATE_CARD_LINE_MAX - 3 - len(q_tail)))}{q_tail}"
            )
        )
        lines.append(
            _gate_card_line(
                f"A: approve = {approve} (reversible: {reversible}) | "
                f"R: reject = {reject} (reversible: {reversible})"
            )
        )
        lines.append(
            _gate_card_line(
                f"goal: {_gate_card_clamp(goal, 60)} | "
                f"goal_sha256={entry.get('goal_sha256') or sentinel} | "
                f"proposal_sha256={entry.get('proposal_sha256') or sentinel} | "
                f"roadmap_validation={sentinel if entry.get('roadmap_validation') is None else json.dumps(entry['roadmap_validation'], ensure_ascii=False)}"
            )
        )
        lines.append(
            _gate_card_line(
                f"reason: {mw_common._gate_node_value(entry.get('reason_code')) or sentinel} "
                f'src="{_gate_card_clamp(src, 60)}" | verdict: l3={_gate_verdict_summary(entry.get("verdicts_final"))}'
            )
        )
        lines.append(_gate_card_line(evidence_text))
        lines.append(
            _gate_card_line(
                f"impact: {impact} | stage-close: {'this gate' if kind == 'stage-close' else 'na'} | "
                f"next-stage: na | roadmap: {roadmap_status}"
            )
        )
        lines.append(_gate_card_line(f"history: {history_text}"))
        lines.append(
            _gate_card_line(
                f"default: {mw_common._gate_node_value(entry.get('default_action')) or sentinel} | "
                f"ttl: {mw_common._gate_node_value(entry.get('expires_at')) or sentinel}"
            )
        )
        lines.append(
            _gate_card_line(
                f"budget: loop={entry.get('loop') or sentinel} "
                f"used={entry.get('used_rounds') if entry.get('used_rounds') is not None else sentinel}/"
                f"{entry.get('round_limit') if entry.get('round_limit') is not None else sentinel} "
                f"credits={entry.get('credits_used') if entry.get('credits_used') is not None else sentinel}"
            )
        )
        lines.append(
            _gate_card_line(
                f"constraints: {_gate_card_clamp(constraints_text, 50)} | "
                f"prior: {_gate_card_clamp(prior_note, 40)}"
            )
        )
        lines.append(_gate_card_line(f"open-items: {open_text}"))
        lines.append(
            _gate_card_line(
                f"answer: {entry['answer_entry']['value']}  "
                f"expected: {entry.get('answer_source') or sentinel}"
            )
        )
    return lines


def _ap_gates(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw autopilot gates [--json]`: read-only gate queue view. Text = the
    layer-B 13-line cards; --json = the doctor gate segment (layer C machine
    exit, same shape as `mw doctor --json`'s `gates` key)."""
    section = mw_common._doctor_gates(project_dir)
    if section.get("error"):
        print(f"[mw autopilot gates] Error: {section['error']}", file=sys.stderr)
        return 1
    if getattr(args, "as_json", False):
        print(json.dumps(section, indent=2, default=str))
        return 0
    for line in _render_gate_cards(section, project_dir):
        print(line)
    for err in section.get("parse_errors") or []:
        print(f"warning: {err['path']}: {err['error']}")
    # T-24 / VC-048: an off-gate prose authorization is visible in the gates
    # view too (the JSON section carries the full `crosskey_prose` node).
    for request in (section.get("crosskey_prose") or {}).get("requests") or []:
        if request.get("authorization") != "prose":
            continue
        print(
            "warning: cross-key request "
            f"{request.get('request_id') or request['path']} is authorized by prose "
            f"only ({request['path']}) - treated as unauthorized (VC-048)"
        )
    return 0


def _ap_answer(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw autopilot answer --gate-id <id> (--approve|--reject) [--note N]
    [--answered-by WHO] [--confirm-destructive]`: write one human gate answer.

    Thin wrapper over `conductor.answer_gate_confirmed` (AC-009): a `reject` is
    destructive and is refused without `--confirm-destructive`, with the
    accurate consequence printed and NOTHING written. A confirmed answer uses
    the same byte-preserving four-field rewrite as the TS `/autopilot gate`
    writer, so `answered_by`/`answered_at`/the timeline audit is preserved."""
    decision = "approve" if getattr(args, "approve", False) else "reject"
    host = os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME") or "host"
    answered_by = getattr(args, "answered_by", None) or f"mw-cli@{host}"
    st = _ap_conductor.ConductorState(
        _ap_timeline.Timeline(_ap_timeline.timeline_path(project_dir)),
        _ap_conductor.goal_mtime_ns(project_dir),
    )
    result = _ap_conductor.answer_gate_confirmed(
        project_dir, st, args.gate_id, decision,
        answered_by=answered_by,
        note=getattr(args, "note", None),
        confirm=bool(getattr(args, "confirm_destructive", False)),
    )
    if not result.ok:
        print(f"[mw autopilot answer] Error: {result.error}", file=sys.stderr)
        return 1
    print(
        f"[mw autopilot answer] {result.gate_id} → {result.status} "
        f"(answered_by={answered_by})"
    )
    return 0


def _ap_pm_book_meta(book: object, owner_key: str) -> decision_lifecycle.DecisionMeta:
    """Read the PM identity of a prepared gate book (never inferred from argv)."""
    if not isinstance(book, Mapping):
        raise _ap_conductor.gate_effects.GateBlocked("prepared book must be an object")
    body = book.get("book") if isinstance(book.get("book"), Mapping) else book
    meta, err = _decide_meta_from_book_local(body.get("meta"))
    if err:
        raise _ap_conductor.gate_effects.GateBlocked(err)
    if meta.initiator_role != "pm" or meta.key != owner_key:
        raise _ap_conductor.gate_effects.GateBlocked(
            "prepared book identity is not the current claimed PM key")
    return meta


def _ap_prepared_for_trigger(project_dir: pathlib.Path, trigger_gate_id: str,
                             owner_key: str, book: object) -> _ap_conductor.gates.Gate:
    """The prepared gate for this trigger (existing one on a replay).

    A trigger that already produced an executed prepared gate must replay that
    gate instead of being refused as "already produced", so a repeated `run`
    never creates a second decision.
    """
    for gate in _ap_conductor.gates.enumerate(_ap_conductor.gates_dir(project_dir)):
        if gate.historical or f"trigger:{trigger_gate_id}" not in gate.context_refs:
            continue
        if gate.effect not in ("applied", "in-progress", "unknown"):
            continue
        return gate
    return _ap_conductor.prepare_pm_gate(
        project_dir, trigger_gate_id, owner_key=owner_key, book=book)


def _ap_pm_gate_request(project_dir: pathlib.Path, prepared: _ap_conductor.gates.Gate,
                        owner_key: str, book: object, *, client: object | None = None) -> dict:
    """Prepare -> one real prepared request -> the formal TS answer writer.

    The model answer, its basis and the authorization never come from CLI JSON:
    the book supplies only the PM material/preparation/meta, the transport
    produces the one business decision, and `gate-writer.ts` deposits it. A
    recorded start without a recorded request is an unknown outcome and is not
    re-sent; a recorded request is reused without a second model call.
    """
    return _ap_conductor.request_prepared_gate(
        project_dir, prepared, owner_key=owner_key, book=book, client=client)


def _ap_audit_gate_block(
    project: pathlib.Path, args: argparse.Namespace, stage: str, *,
    prepared: object = None, result: object = None, error: str | None = None,
) -> None:
    if error is None and getattr(result, "state", None) != "blocked":
        return
    _ap_conductor.record_gate_block(
        project, source="mw-autopilot-family" if hasattr(args, "family") else "mw-autopilot-gate",
        stage=stage, key=args.key,
        gate_id=getattr(prepared, "id", None) or getattr(args, "gate_id", None)
        or getattr(args, "trigger", None),
        decision_ref=getattr(result, "parent_ref", None) or getattr(prepared, "decision_ref", None),
        detail=error or getattr(result, "reason", None) or "gate is blocked",
    )


def _ap_gate_run(args: argparse.Namespace, project_dir: pathlib.Path, *,
                 client: object | None = None) -> int:
    """`mw autopilot gate run`: the normal PM request/answer/consume chain.

    prepare -> same-call prepared request -> the one TS writer -> current-source
    recheck -> real object consumer. Model output is the only answer source; a
    replay never sends a second request and an unknown interrupted state stops.
    """
    try:
        book = json.loads(pathlib.Path(args.book).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _ap_audit_gate_block(
            project_dir, args, "book-validation", error=f"unreadable prepared book ({type(exc).__name__})",
        )
        print(f"[mw autopilot gate] Error: unreadable prepared book ({exc})", file=sys.stderr)
        return 1
    prepared = None
    stage = "prepare"
    try:
        prepared = _ap_prepared_for_trigger(project_dir, args.trigger, args.key, book)
        stage = "request"
        request = _ap_pm_gate_request(
            project_dir, prepared, args.key, book, client=client)
        stage = "consume"
        result = _ap_conductor.consume_pm_gate(
            project_dir, prepared.id, owner_key=args.key, book=book)
    except _ap_conductor.gate_effects.GateBlocked as exc:
        _ap_audit_gate_block(project_dir, args, stage, prepared=prepared, error=str(exc))
        print(f"[mw autopilot gate] Error: {exc}", file=sys.stderr)
        return 2
    _ap_audit_gate_block(project_dir, args, stage, prepared=prepared, result=result)
    print(json.dumps({
        "status": result.state,
        "gate_id": prepared.id,
        "request": request,
        "reason": result.reason,
        "decision_ref": result.parent_ref,
        "receipt": result.receipt,
        "duplicate": result.duplicate,
    }, ensure_ascii=False, sort_keys=True))
    return {"applied": 0, "blocked": 2, "failed": 4}.get(result.state, 3)


def _ap_gate(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw autopilot gate prepare|consume`: the PM's H01-H05 entry.

    Both actions require the calling process (or a direct child) to be the
    current claimed PM window; `prepare` binds one unresolved conductor trigger
    to the PM's prepared book, `consume` applies the answered prepared gate
    through the real project-object adapter and the deployed authority source.
    """
    book: object | None = None
    if getattr(args, "book", None):
        try:
            book = json.loads(pathlib.Path(args.book).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            _ap_audit_gate_block(
                project_dir, args, "book-validation", error=f"unreadable prepared book ({type(exc).__name__})",
            )
            print(f"[mw autopilot gate] Error: unreadable prepared book ({exc})", file=sys.stderr)
            return 1
    try:
        if args.gate_action == "run":
            return _ap_gate_run(args, project_dir)
        if args.gate_action == "prepare":
            prepared = _ap_conductor.prepare_pm_gate(
                project_dir, args.trigger, owner_key=args.key, book=book)
            sidecar = _ap_conductor._prepared_gate_sidecar(project_dir, prepared.id)
            print(json.dumps({
                "status": "prepared",
                "gate_id": prepared.id,
                "gate_file": str(prepared.path),
                "sidecar": str(sidecar),
                "matter_ref": prepared.matter_ref,
                "substantive_version": prepared.substantive_version,
                "transport": prepared.transport,
            }, ensure_ascii=False, sort_keys=True))
            return 0
        result = _ap_conductor.consume_pm_gate(
            project_dir, args.gate_id, owner_key=args.key, book=book)
    except _ap_conductor.gate_effects.GateBlocked as exc:
        _ap_audit_gate_block(project_dir, args, args.gate_action, error=str(exc))
        print(f"[mw autopilot gate] Error: {exc}", file=sys.stderr)
        return 2
    _ap_audit_gate_block(project_dir, args, "consume", result=result)
    print(json.dumps({
        "state": result.state,
        "reason": result.reason,
        "decision_ref": result.parent_ref,
        "receipt": result.receipt,
        "duplicate": result.duplicate,
    }, ensure_ascii=False, sort_keys=True))
    return {"applied": 0, "blocked": 2, "failed": 4}.get(result.state, 3)


def _ap_family_run(args: argparse.Namespace, project_dir: pathlib.Path, *,
                   client: object | None = None) -> int:
    """`mw autopilot family run`: one normal PM family request/answer/consume."""
    try:
        book = json.loads(pathlib.Path(args.book).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _ap_audit_gate_block(
            project_dir, args, "book-validation", error=f"unreadable prepared book ({type(exc).__name__})",
        )
        print(f"[mw autopilot family] Error: unreadable prepared book ({exc})", file=sys.stderr)
        return 1
    prepared = None
    stage = "prepare"
    try:
        prepared = _ap_conductor.prepare_pm_family_gate(
            project_dir, args.family, owner_key=args.key, book=book)
        stage = "request"
        request = _ap_pm_gate_request(
            project_dir, prepared, args.key, book, client=client)
        stage = "consume"
        result = _ap_conductor.consume_pm_family_gate(
            project_dir, prepared.id, owner_key=args.key, book=book)
    except _ap_conductor.gate_effects.GateBlocked as exc:
        _ap_audit_gate_block(project_dir, args, stage, prepared=prepared, error=str(exc))
        print(f"[mw autopilot family] Error: {exc}", file=sys.stderr)
        return 2
    _ap_audit_gate_block(project_dir, args, stage, prepared=prepared, result=result)
    print(json.dumps({
        "status": result.state,
        "family": args.family,
        "gate_id": prepared.id,
        "request": request,
        "reason": result.reason,
        "decision_ref": result.parent_ref,
        "receipt": result.receipt,
        "duplicate": result.duplicate,
    }, ensure_ascii=False, sort_keys=True))
    return {"applied": 0, "blocked": 2, "failed": 4}.get(result.state, 3)


def _ap_family(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw autopilot family prepare|consume|run`: H06/H07/H08 normal entry."""
    book: object | None = None
    if getattr(args, "book", None):
        try:
            book = json.loads(pathlib.Path(args.book).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            _ap_audit_gate_block(
                project_dir, args, "book-validation", error=f"unreadable prepared book ({type(exc).__name__})",
            )
            print(f"[mw autopilot family] Error: unreadable prepared book ({exc})",
                  file=sys.stderr)
            return 1
    try:
        if args.family_action == "run":
            return _ap_family_run(args, project_dir)
        if args.family_action == "prepare":
            prepared = _ap_conductor.prepare_pm_family_gate(
                project_dir, args.family, owner_key=args.key, book=book)
            print(json.dumps({
                "status": "prepared", "family": args.family,
                "gate_id": prepared.id, "gate_file": str(prepared.path),
                "matter_ref": prepared.matter_ref,
                "substantive_version": prepared.substantive_version,
                "transport": prepared.transport,
            }, ensure_ascii=False, sort_keys=True))
            return 0
        result = _ap_conductor.consume_pm_family_gate(
            project_dir, args.gate_id, owner_key=args.key, book=book)
    except _ap_conductor.gate_effects.GateBlocked as exc:
        _ap_audit_gate_block(project_dir, args, args.family_action, error=str(exc))
        print(f"[mw autopilot family] Error: {exc}", file=sys.stderr)
        return 2
    _ap_audit_gate_block(project_dir, args, "consume", result=result)
    print(json.dumps({
        "status": result.state, "family": args.family,
        "reason": result.reason, "decision_ref": result.parent_ref,
        "receipt": result.receipt, "duplicate": result.duplicate,
    }, ensure_ascii=False, sort_keys=True))
    return {"applied": 0, "blocked": 2, "failed": 4}.get(result.state, 3)


def _ap_halted_recovery(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw autopilot halted-recovery run`: prepare the real stalled gate and run H11."""
    try:
        payload = json.loads(pathlib.Path(args.input).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"[mw autopilot halted-recovery] Error: unreadable input ({exc})",
              file=sys.stderr)
        return 1
    if not isinstance(payload, dict):
        print("[mw autopilot halted-recovery] Error: input must be an object", file=sys.stderr)
        return 2
    try:
        submission = _ap_conductor.prepare_pm_halted_recovery(
            project_dir, args.key,
            note=payload.get("pm_note"), preparation=payload.get("preparation"))
        result = _ap_recovery.run_pm_halted_recovery(project_dir, args.key, submission)
    except _ap_conductor.gate_effects.GateBlocked as exc:
        print(f"[mw autopilot halted-recovery] Error: {exc}", file=sys.stderr)
        return 2
    except (_ap_recovery.RecoveryBlocked, _ap_conductor.operator_authority.AuthorityError) as exc:
        print(f"[mw autopilot halted-recovery] Error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"submission": {"stage": submission["stage"], "stage_version":
                                     submission["stage_version"],
                                     "gate_id": submission["gate_id"]},
                      "result": result}, ensure_ascii=False, sort_keys=True, default=str))
    return 0 if result.get("ok") is True else 2


def _ap_halted_recovery_view(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    view = _ap_recovery.read_halted_recovery_view(project_dir, args.key)
    print(json.dumps(view, ensure_ascii=False, sort_keys=True, default=str))
    return 0 if view.get("ok") is True else 2


def _ap_halted_recovery_consume(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    st = _ap_conductor.ConductorState(
        _ap_timeline.Timeline(_ap_timeline.timeline_path(project_dir)),
        _ap_conductor.goal_mtime_ns(project_dir))
    result = _ap_conductor.consume_halted_recovery(project_dir, args.key, st)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, default=str))
    return 0 if result.get("state") in ("recorded", "duplicate") else 2


def _ap_halted_recovery_entry(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    if args.recovery_action == "run":
        return _ap_halted_recovery(args, project_dir)
    if args.recovery_action == "view":
        return _ap_halted_recovery_view(args, project_dir)
    return _ap_halted_recovery_consume(args, project_dir)


def _ap_stage_close_material(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw autopilot stage-close-material`: the only producer of the CURRENT
    stage-close submission. An invalid/stale submission writes nothing."""
    try:
        submission = json.loads(pathlib.Path(args.input).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"[mw autopilot stage-close-material] Error: unreadable input ({exc})", file=sys.stderr)
        return 1
    try:
        path = _ap_conductor.submit_stage_close_material(
            project_dir, args.stage, owner_key=args.key, submission=submission)
    except _ap_conductor.gate_effects.GateBlocked as exc:
        print(f"[mw autopilot stage-close-material] Error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"status": "submitted", "path": str(path), "stage": args.stage},
                     ensure_ascii=False, sort_keys=True))
    return 0


def _ap_contract_guard(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw autopilot contract-guard [--key K] [--json]`: read-only G3 verdict.

    The judgement is delegated to `autopilot.contract_guard.evaluate` (T-04) -
    this CLI never re-derives freeze/diff/approval logic, and never writes (the
    freeze sidecar is produced by the conductor / the T-04 library, not here).
    Exit 0 = the done gate would not refuse (no anchor included); 1 = an
    unauthorized frozen-contract change, or an unreadable gate queue. `--json`
    carries no timestamp and no absolute path, so it is reproducible."""
    key = getattr(args, "key", None)
    try:
        if key:
            entries = [mw_common._contract_guard_entry(project_dir, key)]
        else:
            scan = mw_common._contract_guard_scan(project_dir)
            entries = list(scan["keys"]) if scan is not None else []
    except (ValueError, OSError) as exc:  # GateFormatError is a ValueError
        print(f"[mw autopilot contract-guard] Error: {exc}", file=sys.stderr)
        return 1

    def refused(entry: dict) -> bool:
        # `no_anchor` is present on the `--key` path and stripped from the
        # doctor-scan shape (a scan entry is always anchored).
        return (not entry["authorized"]) and not entry.get("no_anchor", False)

    failed = any(refused(entry) for entry in entries)
    if getattr(args, "as_json", False):
        payload = {
            "keys": [
                {
                    "authorized": entry["authorized"],
                    "carrier": entry["carrier"],
                    "changed_ids": entry["changed_ids"],
                    "freeze": not entry.get("no_anchor", False),
                    "key": entry["key"],
                    "reasons": entry["reasons"],
                    "refused": refused(entry),
                }
                for entry in entries
            ],
            "ok": not failed,
            "refused": failed,
            "unauthorized": sum(1 for entry in entries if refused(entry)),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        return 1 if failed else 0

    if not entries:
        print("contract-guard: no freeze sidecar (nothing to check)")
        return 0
    for entry in entries:
        changed = ",".join(entry["changed_ids"]) or "-"
        carrier = entry["carrier"] or "none"
        if entry.get("no_anchor", False):
            print(f"contract-guard: {entry['key']} freeze=no carrier=none ok=yes (no anchor)")
        elif entry["authorized"]:
            print(
                f"contract-guard: {entry['key']} freeze=yes changed={changed} "
                f"carrier={carrier} ok=yes"
            )
        else:
            print(
                f"contract-guard: {entry['key']} freeze=yes changed={changed} "
                f"carrier={carrier} ok=no refused"
            )
    return 1 if failed else 0


# ── `mw autopilot contract-freeze`: explicit G3 anchor writer (T-23 / AC-025) ──

#: `--block` choice -> the blocks it processes. `all` = both acceptance
#: boundaries; a block left out is reported as `skipped` without being touched.
_CONTRACT_FREEZE_BLOCKS: dict[str, tuple[tuple[str, str], ...]] = {
    "ac": (("ac", "spec"),),
    "vc": (("vc", "design"),),
    "all": (("ac", "spec"), ("vc", "design")),
}


def _read_optional_text(path: pathlib.Path) -> str:
    """UTF-8 text or ``""`` when the artifact is absent.

    A missing ``spec.md``/``design.md`` yields an empty family - the freeze
    then has nothing to fill for that block (never an error)."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def _contract_freeze_plan(
    existing: dict | None,
    identity: object,
    selected: tuple[tuple[str, str], ...],
    force: bool,
) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, object]], dict[str, list[str]]]:
    """Pure per-block decision against one sidecar snapshot.

    Returns ``(blocks, statuses, replaced)``:
      - ``blocks``: final ``{family: {id: sha}}`` to persist (the on-disk
        snapshot for a block that is not touched).
      - ``statuses``: ``{block: {"status": ..., "ids": [...]}}`` with
        ``written`` (filled or ``--force`` re-frozen), ``unchanged``
        (present and equal to the current text -> default skip), ``refused``
        (present and different without ``--force``), or ``skipped`` (not
        selected, or no ids to anchor).
      - ``replaced``: ``{block: [changed/removed ids]}`` for the ``--force``
        print and the refusal diagnostic.
    """
    acs = dict(getattr(identity, "acs", {}) or {})
    vcs = dict(getattr(identity, "vcs", {}) or {})
    current = {"ac": acs, "vc": vcs}
    family_of = {"ac": "spec", "vc": "design"}
    selected_names = {name for name, _ in selected}
    blocks: dict[str, dict[str, str]] = {}
    statuses: dict[str, dict[str, object]] = {}
    replaced: dict[str, list[str]] = {}
    for name in ("ac", "vc"):
        family = family_of[name]
        frozen_raw = existing.get(family) if isinstance(existing, dict) else None
        frozen = dict(frozen_raw) if isinstance(frozen_raw, dict) else {}
        blocks[family] = frozen
        if name not in selected_names:
            statuses[name] = {"status": "skipped", "ids": []}
            continue
        cur = current[name]
        if not frozen:
            if cur:
                blocks[family] = dict(cur)
                statuses[name] = {"status": "written", "ids": sorted(cur)}
            else:
                statuses[name] = {"status": "skipped", "ids": []}
            continue
        if frozen == cur:
            statuses[name] = {"status": "unchanged", "ids": sorted(frozen)}
            continue
        ids = sorted(
            field_id
            for field_id in set(frozen) | set(cur)
            if frozen.get(field_id) != cur.get(field_id)
        )
        replaced[name] = ids
        if force:
            blocks[family] = dict(cur)
            statuses[name] = {"status": "written", "ids": sorted(cur)}
        else:
            statuses[name] = {"status": "refused", "ids": ids}
    return blocks, statuses, replaced


def _ap_contract_freeze(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """`mw autopilot contract-freeze --project P --key K [--block ac|vc|all]
    [--force] [--json]`: the explicit G3 anchor writer.

    T-23's human entry for a block the first-sight producer never anchored
    (historical keys are never backfilled automatically). A missing block is
    filled; an existing block whose frozen shas equal the current text is left
    untouched (``unchanged``); an existing block whose text changed is refused
    without ``--force`` (exit 1, the replaced ids are printed) and re-frozen
    with ``--force`` (old/new family sha printed). A full freeze with current
    AC and VC blocks can also establish missing Function Flow identities for
    scoped QG. When the full contract is current, it also syncs an explicit
    required sign-off declaration. Backfills retain the original freeze metadata.
    """
    key = args.key
    force = bool(getattr(args, "force", False))
    selected = _CONTRACT_FREEZE_BLOCKS[getattr(args, "block", "all") or "all"]
    key_dir = project_dir / ".agenticdoc" / key
    freeze_rel = contract_guard.freeze_path(key_dir).relative_to(project_dir).as_posix()
    flow_status = None
    signoff_status = None
    try:
        with contract_guard.contract_publication_lock(key_dir):
            existing = contract_guard.read_freeze(key_dir)
            spec = _read_optional_text(key_dir / contract_guard.SPEC_FILE_NAME)
            design = _read_optional_text(key_dir / contract_guard.DESIGN_FILE_NAME)
            identity = contract_guard.extract_contract(spec, design)
            blocks, statuses, replaced = _contract_freeze_plan(existing, identity, selected, force)
            family_write = any(item["status"] == "written" for item in statuses.values())
            flow_backfill = {}
            if len(selected) == 2 and all(item["status"] in {"written", "unchanged"} for item in statuses.values()):
                current_flows = contract_guard.function_flow_identities(design)
                frozen_flows = (existing or {}).get("function_flows")
                if current_flows and not frozen_flows:
                    flow_backfill = current_flows
                    flow_status = {"status": "written", "ids": sorted(current_flows)}
                elif current_flows or frozen_flows:
                    flow_status = {
                        "status": "unchanged" if frozen_flows == current_flows else "drifted",
                        "ids": sorted(current_flows),
                    }
            if len(selected) == 2 and contract_guard.requires_decision_signoff(spec):
                if existing is None:
                    if family_write:
                        signoff_status = "written"
                elif existing.get("decision_signoff") == "required":
                    signoff_status = "unchanged"
                elif flow_status is None or flow_status["status"] == "drifted":
                    signoff_status = "blocked"
                else:
                    signoff_status = "written"
            if family_write or flow_backfill or signoff_status == "written":
                payload = (
                    contract_guard.build_freeze(key, spec, design) if family_write or existing is None
                    else dict(existing)
                )
                payload.update(blocks)
                if flow_backfill:
                    payload["function_flows"] = flow_backfill
                if signoff_status == "written":
                    payload["decision_signoff"] = "required"
                elif existing is not None:
                    # The writer retains any already frozen required declaration.
                    payload.pop("decision_signoff", None)
                contract_guard.write_freeze(key_dir, payload)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"[mw autopilot contract-freeze] Error: {exc}", file=sys.stderr)
        return 1

    refused = signoff_status == "blocked" or any(statuses[name]["status"] == "refused" for name in ("ac", "vc"))
    if getattr(args, "as_json", False):
        print(json.dumps(
            {
                "key": key,
                "freeze_rel": freeze_rel,
                "blocks": {name: statuses[name] for name in ("ac", "vc")},
                **({"function_flows": flow_status} if flow_status is not None else {}),
                **({"decision_signoff": {"status": signoff_status, "value": "required"}} if signoff_status else {}),
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        ))
        return 1 if refused else 0

    print(f"contract-freeze: {key} freeze={freeze_rel}")
    if flow_status is not None:
        flow_ids = ",".join(flow_status["ids"]) or "-"
        print(f"contract-freeze: function_flows {flow_status['status']} ids={flow_ids}")
    if signoff_status:
        detail = " (requires current AC, VC and Function Flow)" if signoff_status == "blocked" else ""
        print(f"contract-freeze: decision_signoff {signoff_status} value=required{detail}")
    family_of = {"ac": "spec", "vc": "design"}
    for name in ("ac", "vc"):
        status = statuses[name]["status"]
        ids = ",".join(statuses[name]["ids"]) or "-"
        line = f"contract-freeze: {name} {status} ids={ids}"
        if name in replaced:
            line += f" replaced={','.join(replaced[name])}"
        if status == "written" and name in replaced:
            # --force re-freeze diagnostics: old/new family sha.
            family = family_of[name]
            old_block = existing.get(family) if isinstance(existing, dict) else None
            old_sha = contract_guard.family_sha(old_block if isinstance(old_block, dict) else {})
            line += f" old_sha={old_sha} new_sha={contract_guard.family_sha(blocks[family])}"
        if status == "refused":
            line += " - pass --force to re-freeze"
        print(line)
    return 1 if refused else 0


# ── Subcommand: pull-agentictask ───────────────────────────────────────────────

def _git_short_commit(repo: pathlib.Path) -> str:
    try:
        return subprocess.check_output(
            ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
            text=True,
            encoding="utf-8",
            errors="replace",
            stderr=subprocess.DEVNULL,
        ).strip() or "unknown"
    except Exception:
        return "unknown"


def _rmtree_robust(path: pathlib.Path) -> None:
    """rmtree that survives Windows read-only files (git pack/.idx are read-only,
    and plain shutil.rmtree raises PermissionError on them)."""
    def _on_error(func, p, _exc):
        try:
            os.chmod(p, 0o777)
        except OSError:
            pass
        func(p)
    # Python 3.12+ renamed onerror→onexc; pass onexc where available, else onerror.
    try:
        shutil.rmtree(path, onexc=_on_error)  # type: ignore[call-arg]
    except TypeError:
        shutil.rmtree(path, onerror=_on_error)


def _copy_agentictask_source(src: pathlib.Path, dst: pathlib.Path) -> None:
    """Copy the framework source tree into the cache, excluding .git/__pycache__."""
    if dst.exists():
        _rmtree_robust(dst)
    shutil.copytree(
        str(src),
        str(dst),
        ignore=shutil.ignore_patterns(*_AGENTICTASK_IGNORE),
    )


def _git(
    args: list[str], *, cwd: pathlib.Path | None = None, timeout: float | None = None
) -> subprocess.CompletedProcess:
    """Run a git command, capturing output. Never raises: a non-zero exit, a
    missing binary, and a timeout all come back as a failure CompletedProcess
    (every caller only inspects `returncode`). `timeout=None` keeps long
    operations (fetch/pull/push) unbounded; identity collection passes 3 s."""
    cmd = ["git"]
    if cwd is not None:
        cmd += ["-C", str(cwd)]
    cmd += args
    kwargs: dict = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if timeout is not None:
        kwargs["timeout"] = timeout
    if sys.platform == "win32":
        # A windowless serve must not flash a console window for any child.
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
    try:
        return subprocess.run(cmd, **kwargs)
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(cmd, 1, "", str(exc))


def _validate_agentictask_install(dst: pathlib.Path) -> tuple[bool, str]:
    """An AgenticTask checkout must carry install.py (the installer we invoke later)."""
    if not (dst / "install.py").is_file():
        return False, f"{dst} does not look like an AgenticTask repo (missing install.py)."
    return True, ""


def _checkout_framework_dir() -> pathlib.Path:
    """The mw checkout's own AgenticTask install (dev machines only).

    mw.py always lives inside a Multi-Workers checkout; when that checkout has
    itself been mw-inited, this is the live working repo the framework is
    developed and published from — always fresher than any cache. The directory
    is untracked in the Multi-Workers repo, so it only exists where someone ran
    `mw init` on the checkout itself.
    """
    return _repo_root() / ".agents" / "skills" / "agentic-task"


def _resolve_framework_source(sync_source: str | None) -> pathlib.Path:
    """Pick the AgenticTask install source, freshest first:

    1. --sync-agentictask <dir>  (explicit override)
    2. the mw checkout's own .agents/skills/agentic-task — the live working
       repo on a dev machine; bypasses the cache entirely, so installs can
       never go stale behind it. May carry uncommitted state: commit & push
       first when you want published state propagated.
    3. the .tmp/agentic-task cache — bootstrap fallback; auto-cloned once from
       the default remote when missing, refreshed later via pull-agentictask.
    """
    if sync_source:
        return pathlib.Path(sync_source).resolve()
    checkout = _checkout_framework_dir()
    if (checkout / "install.py").is_file():
        return checkout
    if not (_TMP_AGENTICTASK / "install.py").is_file():
        pulled, pull_msg = _pull_agentictask(_DEFAULT_AGENTICTASK_REMOTE, force=False)
        print(f"[mw init] auto-pull: {pull_msg}")
    return _TMP_AGENTICTASK


def _pull_via_git(url: str, *, force: bool, branch: str) -> tuple[bool, str]:
    """Clone the framework repo into the cache, or fast-forward an existing clone.
    The cache becomes a real, independently pushable git repo (see push-agentictask)."""
    dst = _TMP_AGENTICTASK
    git_dir = dst / ".git"

    if git_dir.exists():
        # Existing clone → update in place, preserving local commits/edits.
        fetch = _git(["fetch", "origin"], cwd=dst)
        if fetch.returncode != 0:
            return False, f"git fetch failed: {(fetch.stderr or fetch.stdout).strip()}"
        if force:
            # Explicitly discard local state and align with the remote branch.
            reset = _git(["reset", "--hard", f"origin/{branch}"], cwd=dst)
            if reset.returncode != 0:
                return False, f"git reset --hard failed: {(reset.stderr or reset.stdout).strip()}"
        else:
            pull = _git(["pull", "--ff-only", "origin", branch], cwd=dst)
            if pull.returncode != 0:
                return False, (
                    f"git pull --ff-only failed (local diverged from origin/{branch}?): "
                    f"{(pull.stderr or pull.stdout).strip()} — resolve manually or use --force."
                )
    elif dst.exists():
        # A non-git cache (old copytree layout) sits here. Converting it to a clone
        # is destructive, so require --force before we rmtree it.
        if not force:
            return False, (
                f"non-git cache present at {dst}. Use --force to replace it with a fresh clone."
            )
        _rmtree_robust(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        clone = _git(["clone", "--branch", branch, url, str(dst)])
        if clone.returncode != 0:
            return False, f"git clone failed: {(clone.stderr or clone.stdout).strip()}"
    else:
        dst.parent.mkdir(parents=True, exist_ok=True)
        clone = _git(["clone", "--branch", branch, url, str(dst)])
        if clone.returncode != 0:
            return False, f"git clone failed: {(clone.stderr or clone.stdout).strip()}"

    ok, err = _validate_agentictask_install(dst)
    if not ok:
        return False, err
    return True, f"cloned/updated from {url}@{branch} (commit {_git_short_commit(dst)}) → {dst}"


def _pull_via_copy(src: pathlib.Path, *, force: bool) -> tuple[bool, str]:
    """Copy a local framework source dir into the cache (no .git → not pushable).
    Fallback for offline/vendored sources; the git path is preferred."""
    src = src.resolve()
    if not src.is_dir():
        return False, f"source not found: {src}"
    ok, err = _validate_agentictask_install(src)
    if not ok:
        return False, err
    if _TMP_AGENTICTASK.exists() and not force:
        return True, f"cache already present: {_TMP_AGENTICTASK} (use --force to refresh)"
    _TMP_AGENTICTASK.parent.mkdir(parents=True, exist_ok=True)
    _copy_agentictask_source(src, _TMP_AGENTICTASK)
    return True, (
        f"copied from {src} (commit {_git_short_commit(src)}) → {_TMP_AGENTICTASK} "
        "(plain copy, no .git — not pushable; use a git URL for push support)"
    )


def _pull_agentictask(source: str, *, force: bool, branch: str = _DEFAULT_AGENTICTASK_BRANCH) -> tuple[bool, str]:
    """Populate the local cache. A git URL (or an absent local dir) clones/updates a
    real git repo; an existing local dir is copied byte-for-byte. Returns (ok, message)."""
    source = str(source)
    if _is_git_url(source):
        return _pull_via_git(source, force=force, branch=branch)
    # Non-URL: an existing local directory → copytree; otherwise treat as a git target
    # only if it looks like a URL (handled above). A missing local path is an error.
    return _pull_via_copy(pathlib.Path(source), force=force)


def cmd_pull_agentictask(args: argparse.Namespace) -> int:
    ok, msg = _pull_agentictask(args.source, force=args.force, branch=args.branch)
    if ok:
        print(f"[mw pull-agentictask] {msg}")
        return 0
    print(f"[mw pull-agentictask] Error: {msg}", file=sys.stderr)
    return 1


def cmd_push_agentictask(args: argparse.Namespace) -> int:
    """Commit (optional) + push local framework changes from the .tmp clone back to
    its remote. Requires the cache to be a real git clone (pull from a git URL first)."""
    dst = _TMP_AGENTICTASK
    if not (dst / ".git").exists():
        print(
            f"[mw push-agentictask] Error: {dst} is not a git clone. "
            "Run 'python mw.py pull-agentictask --force' (from a git URL) first.",
            file=sys.stderr,
        )
        return 1

    # Is the working tree dirty?
    status = _git(["status", "--porcelain"], cwd=dst)
    if status.returncode != 0:
        print(f"[mw push-agentictask] Error: git status failed: {(status.stderr or status.stdout).strip()}",
              file=sys.stderr)
        return 1
    dirty = bool(status.stdout.strip())

    if dirty:
        if not args.message:
            print(
                "[mw push-agentictask] Error: working tree has uncommitted changes. "
                "Pass -m/--message to commit them, or commit manually first.",
                file=sys.stderr,
            )
            return 1
        add = _git(["add", "-A"], cwd=dst)
        if add.returncode != 0:
            print(f"[mw push-agentictask] Error: git add failed: {(add.stderr or add.stdout).strip()}",
                  file=sys.stderr)
            return 1
        commit = _git(["commit", "-m", args.message], cwd=dst)
        if commit.returncode != 0:
            print(f"[mw push-agentictask] Error: git commit failed: {(commit.stderr or commit.stdout).strip()}",
                  file=sys.stderr)
            return 1
        print(f"[mw push-agentictask] committed: {args.message} ({_git_short_commit(dst)})")

    push = _git(["push", "origin", args.branch], cwd=dst)
    if push.returncode != 0:
        print(f"[mw push-agentictask] Error: git push failed: {(push.stderr or push.stdout).strip()}",
              file=sys.stderr)
        return 1
    print(f"[mw push-agentictask] pushed to origin/{args.branch} (commit {_git_short_commit(dst)})")
    return 0


# ── Subcommand: init ─────────────────────────────────────────────────────────

_BUNDLE_REL = pathlib.Path("dist") / "extensions" / "agent-team-loop.js"


def _bundle_path() -> pathlib.Path:
    return _SCRIPT_DIR / _BUNDLE_REL


def _check_bundle() -> bool:
    return _bundle_path().exists()


# ── Bundle build (bash-free, cwd-independent) ──────────────────────────────────

# Source entry point, relative to the repo root (mw.py lives at
# <repo>/packages/multi-workers/mw.py, so the root is two levels up).
_EXT_SRC_REL = (
    pathlib.Path("packages") / "coding-agent" / "src" / "extensions" / "agent-team-loop" / "index.ts"
)

# esbuild + self-check, driven by node. SRC/OUT come from env vars (MW_SRC/MW_OUT)
# so no Windows backslash ever lands inside a JS string literal. Mirrors the
# format/target/external contract of build-extension.sh (ESM so the host's
# jiti.import(path, {default:true}) unwraps the activate() function reliably).
#
# MW_VERSION is the packages/coding-agent/package.json version injected through
# `define` (C-31): a bundled module cannot resolve that package.json at runtime,
# so config.ts's `pkg.version` read fell back to "0.0.0" and the producer
# identity line became incomparable. The define inlines the real version
# literal into the emitted bundle.
_BUILD_NODE_SCRIPT = r"""
const esbuild = require('esbuild');
const { createJiti } = require('jiti');
const url = require('url');
const SRC = process.env.MW_SRC;
const OUT = process.env.MW_OUT;
const VERSION = process.env.MW_VERSION || '';
esbuild.build({
  entryPoints: [SRC],
  bundle: true,
  outfile: OUT,
  platform: 'node',
  format: 'esm',
  target: 'node18',
  external: ['node:*'],
  define: { __PI_CODING_AGENT_VERSION__: JSON.stringify(VERSION) },
  logLevel: 'warning',
}).then(() => {
  const j = createJiti(url.pathToFileURL(process.cwd() + '/').href, { moduleCache: false });
  return j.import(OUT, { default: true });
}).then((f) => {
  if (typeof f !== 'function') {
    console.error('Self-check FAILED: host loader expects a function, got ' + typeof f);
    process.exit(1);
  }
  console.log('built + self-check OK (' + (f.name || 'anon') + ')' + (VERSION ? ' version=' + VERSION : ''));
}).catch((e) => {
  console.error('Build FAILED: ' + ((e && e.message) || e));
  process.exit(1);
});
"""

# The version source the injected bundle literal and the service baseline share
# (single source: packages/coding-agent/package.json, lockstep releases).
_FRAMEWORK_PACKAGE_JSON_REL = pathlib.Path("packages") / "coding-agent" / "package.json"


def _repo_root() -> pathlib.Path:
    return _SCRIPT_DIR.parent.parent


def _framework_version() -> str:
    """Version literal injected into the extension bundle, or "" when unreadable.

    Best-effort: a missing/unparseable package.json leaves the define empty, so
    config.ts falls back to its runtime read exactly as before.
    """
    try:
        data = json.loads((_repo_root() / _FRAMEWORK_PACKAGE_JSON_REL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    version = data.get("version") if isinstance(data, dict) else None
    return version.strip() if isinstance(version, str) else ""


def _build_bundle(out: pathlib.Path | None = None) -> tuple[bool, str]:
    """Compile the agent-team-loop extension bundle with esbuild and self-check
    that it loads as a function (the host loader contract).

    `out` defaults to the tracked bundle path (`<mw>/dist/extensions/
    agent-team-loop.js`); tests pass a temporary path so the real artifact is
    never touched. Pure Python + node: no bash, no msys `pwd -W`, and
    cwd-independent — all paths derive from mw.py's own location, so ANY pi
    window can rebuild mw regardless of its working directory. node runs with
    cwd=repo root so that require('esbuild')/require('jiti') resolve from the
    repo's node_modules.
    """
    repo_root = _repo_root()
    src = repo_root / _EXT_SRC_REL
    if out is None:
        out = _bundle_path()
    if not src.is_file():
        return False, f"extension source not found: {src}"
    node = shutil.which("node")
    if node is None:
        return False, "node not found on PATH — install Node.js to build the extension."

    out.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["MW_SRC"] = str(src)
    env["MW_OUT"] = str(out)
    env["MW_VERSION"] = _framework_version()
    result = subprocess.run(  # noqa: S603
        [node, "-e", _BUILD_NODE_SCRIPT],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        return False, (result.stderr or result.stdout or "esbuild build failed").strip()
    return True, (result.stdout or "").strip() or f"built {out}"


def _rebuild_pi_dist() -> tuple[bool, str]:
    """Rebuild packages/coding-agent/dist via `npm run build` (tsgo + copy-assets).

    The npm global `pi` links to packages/coding-agent, so the runtime executes
    the repo's dist. Without this rebuild the built-in agent-team-loop copy
    compiled into dist goes stale behind the freshly installed global bundle
    (mostly benign - the global bundle wins activation - but it drifts
    silently), and any pi-core changes never reach the runtime at all.
    """
    pkg = _repo_root() / "packages" / "coding-agent"
    npm = shutil.which("npm")
    if npm is None:
        return False, "npm not found on PATH - cannot rebuild packages/coding-agent/dist"
    result = subprocess.run(  # noqa: S603
        [npm, "run", "build"],
        cwd=str(pkg),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        tail = (result.stderr or result.stdout or "npm run build failed").strip().splitlines()
        return False, "npm run build failed: " + " | ".join(tail[-3:])
    return True, "dist rebuilt"


def _mw_py_path_file() -> pathlib.Path:
    """Sidecar next to the global extension recording mw.py's absolute path, so
    the extension's findMwPy() resolves mw.py from any project (the repo-relative
    lookup fails when the bundle is loaded from the global install dir)."""
    return _global_ext_dir() / ".mw-py-path"


def _write_mw_py_path() -> None:
    p = _mw_py_path_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(str(pathlib.Path(__file__).resolve()), encoding="utf-8")


def _agentictask_update_install() -> tuple[bool, str]:
    """Install the /update-agentictask convenience extension into pi's global
    extensions dir. Machine-independent template (agentictask-update.ts ships
    next to mw.py): mw.py is located at runtime via MW_PY / the .mw-py-path
    sidecar, so nothing is rendered per machine. Idempotent: skips when the
    installed copy is identical, overwrites a drifted one. Returns (ok, msg)."""
    src = pathlib.Path(__file__).parent / "agentictask-update.ts"
    if not src.is_file():
        return False, f"agentictask-update template missing: {src}"
    ext_dir = _global_ext_dir()
    ext_dir.mkdir(parents=True, exist_ok=True)
    dst = ext_dir / "agentictask-update.ts"
    content = src.read_text(encoding="utf-8")
    if dst.is_file() and dst.read_text(encoding="utf-8") == content:
        return True, f"agentictask-update extension up-to-date: {dst}"
    dst.write_text(content, encoding="utf-8")
    return True, f"agentictask-update extension installed: {dst}"


def _goal_gate_install() -> tuple[bool, str]:
    """Install the goal.md loader + write gate into pi's global extensions dir.

    Machine-independent template (goal.ts ships next to mw.py). The gate is
    repo-owned so it is traceable and carries permanent regression tests
    (mw-goal-gate-write-intent): it used to live only as a hand-installed file
    in ~/.pi/agent/extensions with no tests, and its bash heuristic gated
    read-only commands (every mention of goal.md) instead of writes.
    Idempotent: skips when the installed copy is identical, overwrites a
    drifted one. Byte-exact (read/write bytes) so the installed copy hashes
    equal to the template on every platform. Returns (ok, msg)."""
    src = pathlib.Path(__file__).parent / "goal.ts"
    if not src.is_file():
        return False, f"goal.ts template missing: {src}"
    ext_dir = _global_ext_dir()
    ext_dir.mkdir(parents=True, exist_ok=True)
    dst = ext_dir / "goal.ts"
    content = src.read_bytes()
    if dst.is_file() and dst.read_bytes() == content:
        return True, f"goal.md write gate up-to-date: {dst}"
    dst.write_bytes(content)
    return True, f"goal.md write gate installed: {dst}"


def _deploy_bundle(no_dist: bool) -> int:
    """Install the freshly built bundle globally: bundle copy + .mw-py-path
    sidecar + /update-agentictask command + goal.md write gate + pi dist
    rebuild. Shared by `mw build --install` and `mw update-env --apply`.
    Returns exit code.

    The dist rebuild runs BEFORE the global copy: if it fails the old global
    bundle is left untouched (fail-closed) instead of pairing a fresh global
    copy with a stale dist (partial deploy, AC-009(c))."""
    dist_msg = ""
    if not no_dist:
        dok, dmsg = _rebuild_pi_dist()
        if not dok:
            print(f"[mw build] Error: {dmsg}", file=sys.stderr)
            return 1
        dist_msg = dmsg
    ext_dst = _global_ext_dir() / "agent-team-loop.js"
    ext_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(str(_bundle_path()), str(ext_dst))
    _write_mw_py_path()
    ok_u, msg_u = _agentictask_update_install()
    print(f"[mw build] {msg_u}" if ok_u else f"[mw build] Warning: {msg_u}",
          file=None if ok_u else sys.stderr)
    ok_g, msg_g = _goal_gate_install()
    print(f"[mw build] {msg_g}" if ok_g else f"[mw build] Warning: {msg_g}",
          file=None if ok_g else sys.stderr)
    print(f"[mw build] installed globally: {ext_dst}")
    # The npm global `pi` links to packages/coding-agent, so the runtime
    # executes the repo's dist — the rebuild above made it match the source.
    if no_dist:
        print("[mw build] dist rebuild skipped (--no-dist)")
        return 0
    print(f"[mw build] {dist_msg}: {_repo_root() / 'packages' / 'coding-agent' / 'dist'}")
    return 0


# Pathspecs whose uncommitted changes would be silently compiled into tracked
# build artifacts: `mw build --install` runs tsgo over coding-agent/src, while
# `mw bootstrap` runs the root build over every workspace's src. `git diff
# --quiet` is not enough here: it misses staged and untracked files, and tsgo's
# include: src/**/*.ts compiles new untracked sources too.
_BUILD_DIRTY_PATHS = ["packages/coding-agent/src"]
_BOOTSTRAP_DIRTY_PATHS = ["packages/*/src/**"]


def _git_dirty_paths(repo: pathlib.Path, paths: list[str]) -> list[str] | None:
    """Porcelain lines for uncommitted changes under `paths` (staged, unstaged
    and untracked). None when the check cannot be made (not a git checkout): a
    non-git tree cannot commit compiled artifacts, so the guard is skipped
    rather than blocking."""
    if not (repo / ".git").exists():
        return None
    r = _git(["status", "--porcelain", "--untracked-files=all", "--", *paths], cwd=repo)
    if r.returncode != 0 or r.stdout is None:
        return None
    return [ln for ln in r.stdout.splitlines() if ln.strip()]


def _refuse_dirty_build(label: str, dirty: list[str], paths: list[str],
                        allow_cmd: str) -> None:
    """Refusal shown by both `mw build --install` and `mw bootstrap`."""
    shown = "\n".join(f"  {ln}" for ln in dirty[:5])
    if len(dirty) > 5:
        shown += f"\n  ...（另有 {len(dirty) - 5} 处）"
    print(
        f"[{label}] Error: 工作树有未提交改动，构建会把它编进 tracked 产物"
        f"（多会话共享 cwd 时多半属于别的会话）：\n{shown}\n"
        f"(共 {len(dirty)} 处；拦截面 {', '.join(paths)})\n"
        f"确认后重跑：{allow_cmd}",
        file=sys.stderr,
    )


def _bootstrap_dirty_guard(repo_root: pathlib.Path, allow_dirty: bool) -> bool:
    """False (after printing the refusal) when the root `npm run build` in
    `mw bootstrap` would compile uncommitted packages/*/src changes into the
    tracked dist trees. Non-git trees skip the check."""
    dirty = _git_dirty_paths(repo_root, _BOOTSTRAP_DIRTY_PATHS)
    if not dirty:
        return True
    if allow_dirty:
        print("[mw bootstrap] --allow-dirty: 已按脏树构建，产物可能含未提交源码", flush=True)
        return True
    _refuse_dirty_build("mw bootstrap", dirty, _BOOTSTRAP_DIRTY_PATHS,
                        "mw bootstrap --allow-dirty")
    return False


def cmd_build(args: argparse.Namespace) -> int:
    if args.install:
        allow_dirty = bool(getattr(args, "allow_dirty", False))
        dirty = _git_dirty_paths(_repo_root(), _BUILD_DIRTY_PATHS)
        if dirty and not allow_dirty:
            _refuse_dirty_build("mw build", dirty, _BUILD_DIRTY_PATHS,
                                "mw build --install --allow-dirty")
            return 1
        if dirty:
            print("[mw build] --allow-dirty: 已按脏树构建，产物可能含未提交源码")
    ok, msg = _build_bundle()
    if not ok:
        print(f"[mw build] Error: {msg}", file=sys.stderr)
        return 1
    print(f"[mw build] {msg}")
    print(f"[mw build] bundle: {_bundle_path()}")
    if args.install:
        rc = _deploy_bundle(no_dist=args.no_dist)
        if rc == 0:
            print("[mw build] Restart open pi windows to load the new bundle and dist.")
        return rc
    return 0


def _sync_dir(src: pathlib.Path, dst: pathlib.Path) -> None:
    """Copy files from src into dst; only update files that exist in src. Keep dst-only files."""
    import shutil
    for item in src.rglob("*"):
        if item.is_file():
            rel = item.relative_to(src)
            target = dst / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(item), str(target))


def _install_framework(
    project_dir: pathlib.Path,
    *,
    source: pathlib.Path,
    codex_scope: str = "project",
) -> tuple[bool, str]:
    """Install the AgenticTask framework into project_dir by invoking the
    installer bundled with the framework source (single source of truth). This
    lays down .claude/ + .agents/skills/agentic-task and writes .agentic-framework.
    Returns (ok, message)."""
    installer = source / "install.py"
    if not installer.is_file():
        return (
            False,
            f"AgenticTask framework not found at {source}. "
            "Run 'python mw.py pull-agentictask' to clone it from the remote repo first.",
        )
    cmd = [
        sys.executable,
        str(installer),
        str(project_dir),
        "--codex-scope",
        codex_scope,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        return False, (result.stderr or result.stdout or "install.py failed").strip()
    return True, f"framework installed from {source}"


# The MW collaboration guide is the one managed section of a project's
# AGENTS.md: it starts at its heading and ends with its marker lines. The
# digest marker records the shipped template a section was installed from, so
# a later release can tell "never edited here" (safe to refresh in place)
# from "carries project edits" (never rewritten).
_AGENT_GUIDE_HEADING = "## Multi-Workers 协作约定"
_AGENT_GUIDE_VERSION = "<!-- mw:agent-collaboration-version: 3 -->"
_AGENT_GUIDE_MARKER_RE = re.compile(r"^<!-- mw:agent-collaboration.*? -->$")
_AGENT_GUIDE_DIGEST_RE = re.compile(r"^<!-- mw:agent-collaboration-digest: ([0-9a-f]{64}) -->$")
# Bodies (see `_agent_guide_body`) of every v3 guide shipped before the digest
# marker existed. A section matching one of them was installed verbatim.
_LEGACY_SHIPPED_GUIDE_DIGESTS = frozenset({
    "efc5271d5d2905a1dfbc29f6d95e3e188ca3952263d6492ed9cb62436ed5a320",
    "9e08f4acfb4bf2ec3d0c49173f4d59d1c8aea3dd9ef74eabead134bd2c064c17",
    "4423237c2277c85397c3814317899cde621bf58f13b0d51b2ac4416524c33b59",
    "1e05b9b9315c44a0c5aaa010cf9729a0cf6c18be2151b2f88db874181ecb58d0",
    "b294d7646d6320f2bf9dcd3b4c689db05f09f646d2ecc4fc0e6d82ff7a4a8ef4",
})


def _agent_guide_body(text: str) -> str:
    """Guide text up to its first marker line, LF-normalized, trailing blanks dropped."""
    lines = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.startswith("<!-- mw:agent-collaboration"):
            break
        lines.append(line)
    return "\n".join(lines).rstrip()


def _agent_guide_digest(text: str) -> str:
    return hashlib.sha256(_agent_guide_body(text).encode("utf-8")).hexdigest()


def _render_agent_guide(template: str, digest: str, eol: str) -> str:
    """The shipped guide followed by its digest marker, in the file's line ending."""
    text = template.rstrip("\n") + f"\n<!-- mw:agent-collaboration-digest: {digest} -->\n"
    return text.replace("\n", eol)


def _locate_agent_guide(text: str) -> tuple[int, int, str | None] | None:
    """Span `[start, end)` of the installed v3 guide in
    `text.splitlines(keepends=True)`, plus the digest recorded by its marker
    (None for sections installed before the marker existed). None when there
    is no v3 guide: nothing installed yet, or an older version whose section
    stays and gets the current one appended after it."""
    bare = [line.rstrip("\r\n") for line in text.splitlines(keepends=True)]
    start = next((i for i in range(len(bare) - 1, -1, -1) if bare[i] == _AGENT_GUIDE_HEADING), None)
    if start is None:
        return None
    end = start + 1
    while end < len(bare) and not _AGENT_GUIDE_MARKER_RE.match(bare[end]):
        end += 1
    if end >= len(bare):
        return None
    first_marker, digest = end, None
    while end < len(bare) and _AGENT_GUIDE_MARKER_RE.match(bare[end]):
        match = _AGENT_GUIDE_DIGEST_RE.match(bare[end])
        if match:
            digest = match.group(1)
        end += 1
    if _AGENT_GUIDE_VERSION not in bare[first_marker:end]:
        return None
    return start, end, digest


def _install_project_agent_guide(project_dir: pathlib.Path) -> tuple[pathlib.Path, str]:
    """Install or refresh the MW collaboration guide in the project's AGENTS.md.

    Returns `(guide, status)`: "" when nothing needed doing, "appended" when
    the guide was added, "refreshed" when an unedited shipped section was
    replaced with the current template, "kept" when the section carries
    project edits (or cannot be re-encoded byte-for-byte) and was left alone."""
    template = (_SCRIPT_DIR / "templates" / "AGENTS.md").read_text(encoding="utf-8")
    mw_lite_template = (_SCRIPT_DIR / "templates" / "mw_lite.md").read_text(encoding="utf-8")
    codex_template = (_SCRIPT_DIR / "templates" / "codex_doc.md").read_text(encoding="utf-8")
    guide = project_dir / "AGENTS.md"
    uppercase = project_dir / "AGENTS.MD"
    if not guide.exists() and uppercase.is_file():
        guide = uppercase

    lock = project_dir / ".mw" / "init-agents.lock"
    mw_common.acquire_lock(lock, deadline_s=5)
    try:
        mw_lite_dst = project_dir / ".agenticdoc" / "templates" / "mw_lite.md"
        if not mw_lite_dst.resolve().is_relative_to(project_dir):
            raise ValueError(f"MW Lite template points outside the project: {mw_lite_dst}")
        if not mw_lite_dst.exists():
            mw_lite_dst.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write_yml(mw_lite_dst, mw_lite_template)
        codex_dst = project_dir / ".agenticdoc" / "templates" / "codex_doc.md"
        if not codex_dst.resolve().is_relative_to(project_dir):
            raise ValueError(f"Codex template points outside the project: {codex_dst}")
        # Upgrade only the exact shipped SDD template; project customizations
        # and in-progress key records are never rewritten by init.
        old_codex_hash = "7cba6e49e18f0dc36c7bd1210abdea53b674ce2be2415470f3fe52a1807b123c"
        shipped_v2 = (codex_dst.is_file() and hashlib.sha256(
            codex_dst.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == old_codex_hash)
        if not codex_dst.exists() or shipped_v2:
            codex_dst.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write_yml(codex_dst, codex_template)
        if not guide.resolve().is_relative_to(project_dir):
            raise ValueError(f"project guide points outside the project: {guide}")
        original = guide.read_bytes() if guide.exists() else b""
        encoding, bom = "utf-8", b""
        if original.startswith(b"\xff\xfe"):
            encoding, bom = "utf-16-le", b"\xff\xfe"
        elif original.startswith(b"\xfe\xff"):
            encoding, bom = "utf-16-be", b"\xfe\xff"
        elif original.startswith(b"\xef\xbb\xbf"):
            bom = b"\xef\xbb\xbf"
        existing = original.decode(encoding).removeprefix("\ufeff")
        digest = _agent_guide_digest(template)
        lines = existing.splitlines(keepends=True)
        span = _locate_agent_guide(existing)
        if span is None:
            # Append in the existing encoding without rewriting project-owned
            # bytes. The marker survives edits to the installed section, and a
            # guide from an older version stays where it is.
            eol = _dominant_ending(existing)
            separator = ""
            if existing and not existing.endswith(eol * 2):
                separator = eol if existing.endswith(eol) else eol * 2
            with guide.open("ab") as stream:
                stream.write((separator + _render_agent_guide(template, digest, eol)).encode(encoding))
            return guide, "appended"
        start, end, recorded = span
        section = "".join(lines[start:end])
        if _agent_guide_digest(section) == digest and recorded is not None:
            return guide, ""
        if _agent_guide_digest(section) not in (digest, recorded, *_LEGACY_SHIPPED_GUIDE_DIGESTS):
            return guide, "kept"
        eol = _dominant_ending(section)
        rendered = _render_agent_guide(template, digest, eol)
        if not section.endswith(("\n", "\r\n")):
            rendered = rendered[: -len(eol)]
        head, tail = "".join(lines[:start]), "".join(lines[end:])
        if bom + (head + section + tail).encode(encoding) != original:
            return guide, "kept"
        # Temp file + os.replace: a crash mid-write never truncates the guide.
        tmp = guide.with_name(guide.name + f".tmp{os.getpid()}")
        try:
            with open(tmp, "wb") as stream:
                stream.write(bom + (head + rendered + tail).encode(encoding))
            os.replace(tmp, guide)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
        return guide, "refreshed"
    finally:
        mw_common.release_lock(lock)



def cmd_init(args: argparse.Namespace) -> int:
    # AC-036: bundle must exist before creating any directories
    if not _check_bundle():
        print(
            f"[mw init] Error: Extension bundle not found at {_bundle_path()}\n"
            "Run 'bash packages/multi-workers/build-extension.sh' to build it first.",
            file=sys.stderr,
        )
        return 1

    project_dir = pathlib.Path(args.project).resolve()

    # AC-020: create directory structure
    (project_dir / ".agenticdoc").mkdir(parents=True, exist_ok=True)
    (project_dir / ".mw").mkdir(parents=True, exist_ok=True)
    (project_dir / ".pi" / "extensions").mkdir(parents=True, exist_ok=True)

    # Copy user-global default dispatch.yml into new projects when present,
    # without ever overwriting an existing project-level dispatch.yml.
    project_dispatch = mw_common.dispatch_config_path(project_dir)
    global_dispatch = mw_common.global_dispatch_config_path()
    if not project_dispatch.exists() and global_dispatch.exists():
        shutil.copy2(str(global_dispatch), str(project_dispatch))
        print(f"[mw init] Default dispatch config copied: {global_dispatch} -> {project_dispatch}")

    # `_index.parallel` is the sole authority; `_index.md` is only its derived
    # complete-active projection (design D-002/D-006):
    # `active_keys: ["a", "b"]`, `[]` when nothing is active. The missing-table
    # creation is done INSIDE the shared lock below with a re-check, so a
    # concurrent claim writer can never have a freshly written active row
    # truncated by an init that observed the table as missing (VC-004/T-09).
    index_parallel = project_dir / ".agenticdoc" / "_index.parallel"

    # Hold the SAME shared `.mw/index.lock` every claim writer takes while
    # creating/rechecking the authority and correcting the projection from the
    # CURRENT parallel rows. On a fresh root this writes the empty collection;
    # on an existing root it never writes an empty list over live active keys.
    # The helper takes no lock of its own, so there is no deadlock.
    index_lock = project_dir / ".mw" / "index.lock"
    try:
        mw_common.acquire_lock(index_lock, retries=4, base_delay=0.02, deadline_s=5)
    except (OSError, RuntimeError) as exc:
        print(f"[mw init] Error acquiring index.lock: {exc}", file=sys.stderr)
        return 1
    projection_incomplete = False
    try:
        if not index_parallel.exists():
            index_parallel.write_bytes(b"")
        projection_state = _ap_projection.sync_init_projection(project_dir)
    except (OSError, _ap_projection.ActiveProjectionError) as exc:
        print(f"[mw init] Error syncing active-key projection: {exc}", file=sys.stderr)
        return 1
    finally:
        mw_common.release_lock(index_lock)
    if projection_state == "migrated":
        print(
            "[mw init] Migrated a safely recognized legacy _index.md scalar "
            "to the canonical active_keys projection",
            file=sys.stderr,
        )
    if projection_state == "incomplete-user-content":
        projection_incomplete = True
        print(
            "[mw init] INCOMPLETE: existing _index.md is not a safely migratable "
            "program/legacy projection; left untouched. The active projection is "
            "incomplete; preserve the user content or replace the file explicitly, "
            "then rerun mw init.",
            file=sys.stderr,
        )

    # Project goal is the north-star that every key/spec derives from. Seed a
    # `status: draft` skeleton so the goal brainstorm workflow (/goal) — or the
    # user editing it by hand — has something to fill in. Do NOT write real
    # content here: the goal must be co-created interactively, not fabricated.
    goal_md = project_dir / ".agenticdoc" / "goal.md"
    if not goal_md.exists():
        goal_md.write_text(
            "# Project Goal\n\n"
            "> status: draft\n"
            "> 项目总目标尚未确立。运行 /goal 与 Agent 对话共创，"
            "或直接编辑本文件填好三段内容后把 status 改为 active。\n\n"
            "## Goal\n\n"
            "<!-- 项目要达成的总目标：要构建/解决什么，核心交付是什么 -->\n\n"
            "## Context\n\n"
            "<!-- Agent 应知的上下文：技术栈、已有系统、相关约束 -->\n\n"
            "## Key Constraints\n\n"
            "<!-- 关键约束：性能要求、禁止的做法、测试规则等 -->\n",
            encoding="utf-8",
        )

    # AC-036: install Extension bundle — GLOBAL WINS.
    # The extension is normally installed globally by `mw setup` (~/.pi/agent/
    # extensions/), which loads for every project. A project-local copy would then
    # register the same tools a second time and the host rejects the load with a
    # "tool conflicts" error. So: only install locally when there is NO global copy,
    # and delete any stale local copy when a global one exists.
    global_bundle = _global_ext_dir() / "agent-team-loop.js"
    bundle_dst = project_dir / ".pi" / "extensions" / "agent-team-loop.js"
    if global_bundle.exists():
        if bundle_dst.exists():
            bundle_dst.unlink()
            print(f"[mw init] Removed redundant project-local extension (global install active): {bundle_dst}")
        else:
            print(f"[mw init] Using global extension install: {global_bundle}")
    else:
        shutil.copy2(str(_bundle_path()), str(bundle_dst))
        print(f"[mw init] Extension installed: {bundle_dst}")

    # Install the AgenticTask framework (.claude/ + .agents/skills/agentic-task)
    # by default so pi/codex can run the framework out of the box. Skippable
    # with --no-framework.
    #   - --sync-agentictask SOURCE overrides the install source with a local dir.
    #   - Otherwise _resolve_framework_source picks the freshest source: the mw
    #     checkout's own framework repo (dev machine), then the .tmp cache
    #     (auto-cloned once from the default remote so fresh machines work
    #     unattended).
    # Framework failure is a WARNING, not fatal: the bundle + mw service must still
    # come up so any project (even offline/unrelated) initializes cleanly.
    if not args.no_framework:
        source = _resolve_framework_source(args.sync_agentictask)
        ok, msg = _install_framework(project_dir, source=source, codex_scope=args.codex_scope)
        print(f"[mw init] {msg}" if ok else f"[mw init] Warning: {msg}", file=sys.stderr if not ok else None)

    try:
        guide, guide_status = _install_project_agent_guide(project_dir)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"[mw init] Error installing project agent guide: {exc}", file=sys.stderr)
        return 1
    print(f"[mw init] Project agent guide: {guide}")
    if guide_status == "refreshed":
        print("[mw init] MW collaboration section: unedited shipped section updated to the current template")
    elif guide_status == "kept":
        print("[mw init] MW collaboration section has project edits; left as-is (current template not applied)")
    if projection_incomplete:
        return 1
    print(f"[mw init] Project initialized: {project_dir}")
    _print_workspace_mode_guidance(project_dir)
    return 0


# ── Subcommand: setup (one-time per machine) ───────────────────────────────────

def _global_ext_dir() -> pathlib.Path:
    """pi's global extensions dir (single source: mw_common.global_ext_dir)."""
    return mw_common.global_ext_dir()


def cmd_setup(args: argparse.Namespace) -> int:
    """Bootstrap the machine so ANY project auto-installs on pi launch:
    (1) cache the framework source, (2) install the extension bundle GLOBALLY so
    pi loads it in every project → its session_start auto-runs `mw init` per project."""
    # Rebuild first when asked (bash-free) so a single `mw setup --build` from any
    # window refreshes and deploys the bundle in one shot.
    if args.build:
        ok, msg = _build_bundle()
        if not ok:
            print(f"[mw setup] Error: build failed: {msg}", file=sys.stderr)
            return 1
        print(f"[mw setup] {msg}")

    if not _check_bundle():
        print(
            f"[mw setup] Error: Extension bundle not found at {_bundle_path()}\n"
            "Run 'python mw.py build' (or 'mw setup --build') to build it first.",
            file=sys.stderr,
        )
        return 1

    # (1) framework source cache (clone from remote URL, or copy from a local dir)
    ok, msg = _pull_agentictask(args.source, force=args.force, branch=args.branch)
    print(f"[mw setup] {msg}" if ok else f"[mw setup] Warning: pull failed: {msg}",
          file=sys.stderr if not ok else None)

    # (2) global extension install
    import shutil
    ext_dir = _global_ext_dir()
    ext_dir.mkdir(parents=True, exist_ok=True)
    ext_dst = ext_dir / "agent-team-loop.js"
    shutil.copy2(str(_bundle_path()), str(ext_dst))
    _write_mw_py_path()
    print(f"[mw setup] Extension installed globally: {ext_dst}")

    # (2b) /update-agentictask convenience command (reads the sidecar above;
    # failure is a warning — the core loop works without it).
    ok_u, msg_u = _agentictask_update_install()
    print(f"[mw setup] {msg_u}" if ok_u else f"[mw setup] Warning: {msg_u}",
          file=None if ok_u else sys.stderr)

    # (2c) goal.md loader + write gate (the repo template is the source of
    # truth; failure is a warning — the core loop works without it).
    ok_g, msg_g = _goal_gate_install()
    print(f"[mw setup] {msg_g}" if ok_g else f"[mw setup] Warning: {msg_g}",
          file=None if ok_g else sys.stderr)

    # (3) pin pi's shellPath when missing (fresh-machine shell bootstrap):
    # additive merge into ~/.pi/agent/settings.json — PowerShell detected via
    # PATH, mirroring pi's own resolution order. Never overwrites an existing
    # value; never rewrites a malformed file (mw_common.ensure_pi_shell_path).
    shell = mw_common.ensure_pi_shell_path(env=os.environ, fix=True)
    if shell["status"] in ("filled", "replaced"):
        print(f"[mw setup] pi shellPath {shell['status']}: {shell['shell_path']}")
    elif shell["status"] == "ok":
        print(f"[mw setup] pi shellPath already configured: {shell['shell_path']}")
    elif shell["status"] != "not-applicable":
        print(
            f"[mw setup] Warning: pi shellPath {shell['status']} — {shell['detail']}",
            file=sys.stderr,
        )
    print("[mw setup] Done — pi will now auto-init the agent-team loop in every project on launch.")
    return 0


# ── Subcommand: bootstrap (fresh-machine one-shot, steps 1-8) ─────────────────

# Fallback minimum node version when the root package.json engines.node is
# unreadable (kept in sync with package.json ">=22.19.0").
_NODE_MIN_FALLBACK = (22, 19, 0)


def _version_tuple(raw: str) -> tuple[int, int, int] | None:
    """"v22.19.0" / "22.19.0" → (22, 19, 0); unparseable → None."""
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", raw)
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def _node_engine_min(repo_root: pathlib.Path) -> tuple[int, int, int]:
    """Minimum node version from the root package.json `engines.node` so the
    check never drifts from the declared requirement. Falls back to
    _NODE_MIN_FALLBACK when unreadable — bootstrap must not block on metadata."""
    try:
        data = json.loads((repo_root / "package.json").read_text(encoding="utf-8"))
        parsed = _version_tuple(str(data["engines"]["node"]))
        if parsed is not None:
            return parsed
    except (OSError, KeyError, ValueError, json.JSONDecodeError):
        pass
    return _NODE_MIN_FALLBACK


def _run_stream(cmd: list[str], *, cwd: pathlib.Path) -> bool:
    """Run a long child (npm/pip) with inherited stdio so progress streams to
    the console. cmd[0] must be a RESOLVED executable (shutil.which), never a
    bare name — Windows Popen does not apply PATHEXT resolution."""
    result = subprocess.run(cmd, cwd=str(cwd))  # noqa: S603 - resolved paths, list args, no shell
    return result.returncode == 0


def _npm_hydrate(target_root: pathlib.Path) -> bool:
    """Repo-standard dependency hydration: `npm ci --ignore-scripts` on a fresh
    tree, `npm install --ignore-scripts` when node_modules already exists.

    Single source of truth for the install vector shared by `mw bootstrap`
    step 2 and `mw worktree add` (design decision D-6) so the two can never
    drift. `--ignore-scripts` is a repo hard rule (lifecycle scripts need an
    explicit review). cmd[0] is a resolved executable because Windows Popen
    does not apply PATHEXT resolution.
    """
    npm = shutil.which("npm")
    if npm is None:
        return False
    target_root = pathlib.Path(target_root)
    install_cmd = [
        npm,
        "install" if (target_root / "node_modules").is_dir() else "ci",
        "--ignore-scripts",
    ]
    return _run_stream(install_cmd, cwd=target_root)


def _run_capture(cmd: list[str], *, timeout: float = 60.0) -> str | None:
    """Short child with captured stdout (version probes). None = failed."""
    try:
        result = subprocess.run(  # noqa: S603 - resolved paths, list args, no shell
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


# Fallback scoped name when packages/coding-agent/package.json is unreadable.
_PI_PKG_NAME_FALLBACK = "@earendil-works/pi-coding-agent"


def _pi_package_name(repo_root: pathlib.Path) -> str:
    """The pi package's scoped name, read from its own package.json (no drift)."""
    try:
        data = json.loads(
            (repo_root / "packages" / "coding-agent" / "package.json").read_text(encoding="utf-8")
        )
        name = data.get("name")
        if isinstance(name, str) and name:
            return name
    except (OSError, ValueError):
        pass
    return _PI_PKG_NAME_FALLBACK


def _global_pi_package_dir(npm: str, repo_root: pathlib.Path) -> pathlib.Path | None:
    """Where the global install of the pi package sits (`npm root -g`/<name>).
    None when npm fails or the dir is absent — the caller decides what that
    means (after npm link, the package must exist there)."""
    root_raw = _run_capture([npm, "root", "-g"])
    if not root_raw:
        return None
    pkg_dir = pathlib.Path(root_raw.strip()) / _pi_package_name(repo_root)
    return pkg_dir if pkg_dir.exists() else None


def _pi_link_target_ok(global_pkg: pathlib.Path, repo_pkg: pathlib.Path) -> bool:
    """True when the global package path resolves (realpath — junctions and
    symlinks included) to the repo's packages/coding-agent. This is what makes
    the global `pi` THIS fork rather than a leftover registry install of the
    official package (which lacks the timi provider and only fails later, at
    worker dispatch time)."""
    return os.path.normcase(os.path.realpath(global_pkg)) == os.path.normcase(
        os.path.realpath(repo_pkg)
    )


def cmd_bootstrap(args: argparse.Namespace) -> int:
    """Fresh-machine one-shot: everything from prerequisites to a running,
    doctor-verified service. Re-runnable: every step is idempotent or
    self-verifying.

      1. prerequisites: python >= 3.11, node >= engines.node, npm, git, and
         the credential-route status. Missing credentials do NOT abort a
         fresh install (~/.pi/agent/auth.json cannot exist yet): steps 2-6
         are credential-free, so bootstrap warns, skips the service start
         (step 7), and points at the --fast re-run for after credentials
         are configured
      2. node_modules: `npm ci --ignore-scripts` on a fresh clone,
         `npm install --ignore-scripts` when node_modules exists (incremental)
      3. repo build: root `npm run build` (tui→ai→…→coding-agent; the ai build
         fetches the models.dev catalog — network required)
      4. global `pi`: `npm link packages/coding-agent` — workers run
         `pi --provider timi` and the timi provider/models only exist in this
         fork, so the npm-registry pi cannot be used; verified via `pi --version`
      5. mw setup --build: extension bundle + global extension install +
         AgenticTask framework source cache
      6. mw init: per-project init (idempotent; .agenticdoc may already be
         committed) + framework install into .agents/ / .claude/
      7. mw start: background service (proxy + launcher + conductor), waiting
         for the PID file (serve runs its route precheck before writing it)
      8. mw doctor: full-chain verification

    --fast skips steps 2-3 for credential-fix re-runs (requires a previous
    full bootstrap); --no-start leaves the service down (the doctor verdict
    then tolerates the expected 'service not running' issue).
    """
    t0 = time.monotonic()
    repo_root = _repo_root()
    project_dir = (
        pathlib.Path(args.project).resolve() if args.project else repo_root
    )
    node_modules = repo_root / "node_modules"
    dist_cli = repo_root / "packages" / "coding-agent" / "dist" / "cli.js"

    def step(n: int, msg: str) -> None:
        print(f"[mw bootstrap] step {n}/8: {msg}", flush=True)

    def skip(n: int, msg: str) -> None:
        print(f"[mw bootstrap] step {n}/8: skipped ({msg})", flush=True)

    def fail(msg: str) -> int:
        print(f"[mw bootstrap] Error: {msg}", file=sys.stderr, flush=True)
        return 1

    if args.fast and not (node_modules.is_dir() and dist_cli.is_file()):
        return fail(
            "--fast needs a previous full bootstrap (node_modules + dist missing) — "
            "run without --fast first"
        )

    # 1. prerequisites
    step(1, "prerequisites (python, node, npm, git, credential route)")
    if sys.version_info < (3, 11):
        return fail(f"python >= 3.11 required (tomllib / fromisoformat), running {sys.version.split()[0]}")
    node = shutil.which("node")
    npm = shutil.which("npm")
    git = shutil.which("git")
    if node is None or npm is None:
        return fail("node/npm not found on PATH — install Node.js (see package.json engines.node)")
    if git is None:
        return fail("git not found on PATH — needed to clone the AgenticTask framework")
    node_raw = _run_capture([node, "--version"])
    node_ver = _version_tuple(node_raw) if node_raw else None
    if node_ver is None or node_ver < _node_engine_min(repo_root):
        return fail(
            f"node >= {'.'.join(map(str, _node_engine_min(repo_root)))} required "
            f"(package.json engines.node), running {node_raw or 'unknown'}"
        )
    providers_path = pathlib.Path(__file__).parent / "providers.json"
    config = mw_common.load_providers(providers_path)
    precheck = mw_common.route_precheck(config, os.environ)
    creds_missing = bool(precheck["all_missing"])
    if creds_missing:
        # Fresh machine: nothing is configured yet (~/.pi/agent/auth.json
        # does not exist). That must not block the install — steps 2-6 are
        # credential-free, pi windows open without the service, and the
        # service start (step 7) is skipped until credentials exist.
        print(
            "[mw bootstrap] Warning: no route has credentials yet (fresh install?)\n"
            "  Steps 2-6 proceed; the service start (step 7) will be skipped.\n"
            "  Configure later (the default worker route is timi):\n"
            "    set TIMI_API_KEY in your environment, or\n"
            "    write ~/.pi/agent/auth.json: {\"timi\": {\"key\": \"<key>\"}}\n"
            "  Then start the service: python mw.py bootstrap --fast\n"
            "  (pi windows and /mw commands work without the service)",
            flush=True,
        )
    else:
        available = ", ".join(
            r["route"] for r in precheck["routes"] if r["available"]
        )
        print(
            f"[mw bootstrap] python {sys.version.split()[0]}, node {node_raw}, "
            f"git ok; credential routes available: {available}",
            flush=True,
        )
    try:
        import yaml  # noqa: F401 - availability probe for target.yml (dual-workspace)
    except ImportError:
        print("[mw bootstrap] PyYAML missing — attempting pip install (dual-workspace target.yml)", flush=True)
        if not _run_stream([sys.executable, "-m", "pip", "install", "pyyaml"], cwd=repo_root):
            print(
                "[mw bootstrap] Warning: pip install pyyaml failed — dual-workspace "
                "target.yml stays disabled; single-mode works without it",
                flush=True,
            )

    # 2. node_modules
    if args.fast:
        skip(2, "--fast")
    else:
        step(2, "npm ci/install --ignore-scripts")
        if not _npm_hydrate(repo_root):
            return fail("npm install failed — see the output above")

    # 3. repo build (all packages, dependency order)
    if args.fast:
        skip(3, "--fast")
    else:
        step(3, "npm run build (root; the ai build fetches models.dev — network required)")
        if not _bootstrap_dirty_guard(repo_root, bool(getattr(args, "allow_dirty", False))):
            return 1
        if not _run_stream([npm, "run", "build"], cwd=repo_root):
            return fail("repo build failed — see the output above")

    # 4. global pi link (the runtime must be THIS fork: timi provider lives here)
    step(4, "npm link packages/coding-agent (global pi = this repo)")
    if not _run_stream([npm, "link"], cwd=repo_root / "packages" / "coding-agent"):
        return fail("npm link failed — see the output above")
    pi_bin = shutil.which("pi")
    if pi_bin is None:
        return fail("pi not on PATH after npm link")
    # The global pi must BE this fork, not just any pi: a machine that
    # previously installed the official package from the npm registry must
    # not silently keep running it (no timi provider — workers would only
    # fail later, at dispatch time, far away from the real cause).
    repo_pkg = repo_root / "packages" / "coding-agent"
    global_pkg = _global_pi_package_dir(npm, repo_root)
    if global_pkg is None:
        return fail(
            "global pi package not found via 'npm root -g' — npm link did not "
            f"install {_pi_package_name(repo_root)} globally"
        )
    if not _pi_link_target_ok(global_pkg, repo_pkg):
        return fail(
            f"global pi is not linked to this repo: {global_pkg} does not resolve "
            f"to {repo_pkg}. It is likely a registry install of the official "
            "package (no timi provider). Fix: "
            f"npm uninstall -g {_pi_package_name(repo_root)} && re-run bootstrap"
        )
    pi_ver = _run_capture([pi_bin, "--version"])
    if pi_ver is None:
        return fail(f"pi --version failed at {pi_bin} — is packages/coding-agent/dist built?")
    print(f"[mw bootstrap] pi on PATH: {pi_bin} ({pi_ver})", flush=True)

    # 5. machine setup: bundle + global extension + framework source cache
    step(5, "mw setup --build (extension bundle, global install, framework cache)")
    setup_args = argparse.Namespace(
        build=True, source=args.source, branch=args.branch, force=False,
    )
    if cmd_setup(setup_args) != 0:
        return fail("mw setup failed — see the output above")

    # 6. project init (idempotent; global extension wins over a local copy)
    step(6, f"mw init {project_dir}")
    init_args = argparse.Namespace(
        project=str(project_dir), no_framework=False, codex_scope="project",
        sync_agentictask=None,
    )
    if cmd_init(init_args) != 0:
        return fail("mw init failed — see the output above")
    if not (project_dir / ".agents" / "skills" / "agentic-task" / "SKILL.md").is_file():
        print(
            "[mw bootstrap] Warning: AgenticTask framework not installed — the "
            "/agentic PM workflow is unavailable (workers still dispatch). "
            "Check the mw setup / mw init messages above.",
            flush=True,
        )

    # 7. service start (background proxy + launcher + conductor)
    pid_path = _pid_path(project_dir)
    if args.no_start:
        skip(7, "--no-start; start later with: python mw.py start --project <dir>")
    elif _check_pid(pid_path) is not None:
        skip(7, f"already running (PID {_check_pid(pid_path)})")
    elif creds_missing:
        skip(
            7,
            "no credential route configured — set TIMI_API_KEY or write "
            "~/.pi/agent/auth.json, then: python mw.py bootstrap --fast",
        )
    else:
        step(7, "mw start (background service: proxy + launcher + conductor)")
        start_args = argparse.Namespace(
            project=str(project_dir), pi_port=7001, claude_port=7003,
            deepseek_port=None, poll_interval=5, max_workers=None, providers=None,
        )
        if cmd_start(start_args) != 0:
            return fail("mw start failed — see the output above")
        # serve runs its route precheck BEFORE writing the PID file, so "PID
        # file exists" implies "service actually started" (cmd_serve contract)
        for _ in range(60):
            time.sleep(0.5)
            if _check_pid(pid_path) is not None:
                break
        pid = _check_pid(pid_path)
        if pid is None:
            return fail(
                "service did not come up within 30s — inspect "
                f"{project_dir / '.mw' / 'mw.log'}"
            )
        print(f"[mw bootstrap] service running (PID {pid})", flush=True)

    # 8. full-chain verification
    step(8, "mw doctor (full-chain verification)")
    report = mw_common.doctor_report(
        project_dir, fix=False, config=config, stale_after_sec=90,
    )
    report["conductor"] = _ap_conductor.conductor_status(project_dir)
    print(mw_common.format_doctor_text(report))
    issues = list(report["summary"]["issues"])
    if args.no_start or creds_missing:
        # Expected by construction — do not fail the verdict for what was
        # asked (--no-start) or for the documented fresh-install path
        # (credentials configured after bootstrap; service starts on the
        # --fast re-run).
        issues = [i for i in issues if "mw service not running" not in i]
    timi_missing = [
        r for r in precheck["routes"] if r["route"] == "timi" and not r["available"]
    ]
    if timi_missing:
        action = (
            "Configure it, then: python mw.py bootstrap --fast"
            if creds_missing
            else "Set it and restart: python mw.py stop --project <dir> && "
                 "python mw.py bootstrap --fast"
        )
        print(
            "[mw bootstrap] Warning: TIMI_API_KEY is not set — pi workers "
            f"(the default dispatch route) cannot run. {action}",
            flush=True,
        )
    elapsed = int(time.monotonic() - t0)
    if issues:
        print(f"[mw bootstrap] finished with {len(issues)} issue(s) in {elapsed}s", flush=True)
        return 1
    print(f"[mw bootstrap] done in {elapsed}s", flush=True)
    return 0


# ── CLI ───────────────────────────────────────────────────────────────────────

# ── Subcommand: update-env (UPDATE.md §3/§4 as a tool) ─────────────────────

# Adapter dirs install.py copies from <framework>/claude/ into <project>/.claude/
# (mirror of CLAUDE_DIRS in the framework's install.py / diff-installed.py).
_CLAUDE_ADAPTER_DIRS = ("commands", "agents", "skills", "scripts")
_UPDATE_ENV_SKIP_DIRS = ("__pycache__", "dist", ".tmp", "test")
_UPDATE_ENV_MARKS = {"ok": "  ok ", "stale": "STALE", "warn": "WARN ", "info": "info ", "skip": "skip "}


def _ts(mtime: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(mtime))


def _newest_file_mtime(root: pathlib.Path) -> float | None:
    """Newest file mtime under root (seconds), or None when it holds no files."""
    newest: float | None = None
    for f in root.rglob("*"):
        if not f.is_file():
            continue
        m = f.stat().st_mtime
        newest = m if newest is None else max(newest, m)
    return newest


def _runtime_code_files(root: pathlib.Path | None = None) -> list[pathlib.Path]:
    """The serve's runtime code set: *.py|*.json under the tree, skipping
    __pycache__/dist/.tmp and any `test`/`test_*`/`_*` entry. One definition
    shared by the mtime baseline and the content digest, so "what counts as
    code" cannot drift between the two judges. Excluded directories are pruned
    during a scandir walk, before their contents are ever enumerated."""
    tree = pathlib.Path(root) if root is not None else _SCRIPT_DIR
    out: list[pathlib.Path] = []
    pending: list[pathlib.Path] = [tree]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name not in _UPDATE_ENV_SKIP_DIRS:
                                pending.append(pathlib.Path(entry.path))
                            continue
                        if not entry.is_file():
                            continue
                    except OSError:
                        continue
                    f = pathlib.Path(entry.path)
                    if f.suffix not in _RUNTIME_CODE_SUFFIXES:
                        continue
                    if f.name.startswith("test_") or f.name.startswith("_"):
                        continue
                    out.append(f)
        except OSError:
            continue
    return out


def _mw_code_newest_mtime(root: pathlib.Path | None = None) -> float | None:
    """Staleness baseline for a running serve — the Python mirror of the TS
    side's mwCodeNewestMtimeMs: only runtime code (*.py|*.json), skipping
    __pycache__/dist/.tmp/test and test_*/_* files. `.tmp` is excluded on both
    sides (the framework cache is not serve runtime code), and `test` is
    excluded because 69% of the input files under this tree are fixtures —
    editing a fixture must not turn a healthy serve stale. `root` defaults to
    the checker's own tree; identity comparison always passes the meta tree."""
    newest: float | None = None
    for f in _runtime_code_files(root):
        try:
            m = f.stat().st_mtime
        except OSError:
            continue
        newest = m if newest is None else max(newest, m)
    return newest


def _runtime_digest(root: pathlib.Path | None = None) -> str | None:
    """sha256 over the runtime file set: sorted relative posix path + NUL +
    raw bytes. Paths are in the digest (so delete/rename is visible where
    mtime is blind); mtimes are NOT (a `touch` must not read as drift).
    Cross-language contract: the TS mirror, if it grows one, must produce the
    identical string. None when the set is empty/unreadable (fail-open)."""
    tree = pathlib.Path(root) if root is not None else _SCRIPT_DIR
    files = _runtime_code_files(tree)
    if not files:
        return None
    h = hashlib.sha256()
    try:
        for f in sorted(files, key=lambda p: p.relative_to(tree).as_posix()):
            h.update(f.relative_to(tree).as_posix().encode("utf-8"))
            h.update(b"\0")
            h.update(f.read_bytes())
    except OSError:
        return None
    return "sha256:" + h.hexdigest()


def _resolve_git_dir(start: pathlib.Path) -> pathlib.Path | None:
    """Ascend from `start` to the containing `.git`, following a `gitdir:`
    file (linked worktree) when present. Pure file reads, no git binary."""
    try:
        cur = pathlib.Path(start).resolve()
    except OSError:
        return None
    for candidate in (cur, *cur.parents):
        dotgit = candidate / ".git"
        if dotgit.is_dir():
            return dotgit
        if dotgit.is_file():
            try:
                text = dotgit.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                return None
            if not text.lower().startswith("gitdir:"):
                return None
            target = text.split(":", 1)[1].strip()
            path = pathlib.Path(target)
            if not path.is_absolute():
                path = (dotgit.parent / path).resolve()
            return path
    return None


def _common_git_dir(git_dir: pathlib.Path) -> pathlib.Path | None:
    """The `commondir` target (linked worktrees keep `packed-refs` there)."""
    try:
        text = (git_dir / "commondir").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not text:
        return None
    candidate = pathlib.Path(text)
    if not candidate.is_absolute():
        candidate = (git_dir / candidate).resolve()
    return candidate


def _packed_ref_oid(packed: pathlib.Path, ref: str) -> str | None:
    try:
        text = packed.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "^")):
            continue
        parts = line.split()
        if len(parts) == 2 and parts[1] == ref and re.fullmatch(r"[0-9a-fA-F]{40}", parts[0]):
            return parts[0].lower()
    return None


def _head_oid_from_git_dir(git_dir: pathlib.Path) -> str | None:
    try:
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if re.fullmatch(r"[0-9a-fA-F]{40}", head):
        return head.lower()  # detached HEAD
    if not head.startswith("ref:"):
        return None
    ref = head.split(":", 1)[1].strip()
    roots = [git_dir]
    common = _common_git_dir(git_dir)
    if common is not None and common != git_dir:
        roots.append(common)
    for root in roots:
        try:
            loose = root.joinpath(*ref.split("/")).read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if re.fullmatch(r"[0-9a-fA-F]{40}", loose):
            return loose.lower()
    for root in roots:
        oid = _packed_ref_oid(root / "packed-refs", ref)
        if oid:
            return oid
    return None


def _git_head_oid(code_dir: pathlib.Path) -> str | None:
    """Full 40-hex HEAD OID, comparable across writers.

    Must NOT use `_git_head_short`: `rev-parse --short` returns a length that
    varies with the object database (9 hex here vs 40 for a file read), so a
    short form can never equal a full OID — reusing it would make every
    comparison a permanent false drift. Pure file read first (no spawn), git
    as a timeout-guarded fallback, None when neither works (fail-open)."""
    git_dir = _resolve_git_dir(pathlib.Path(code_dir))
    if git_dir is not None:
        oid = _head_oid_from_git_dir(git_dir)
        if oid:
            return oid
    r = _git(["rev-parse", "HEAD"], cwd=pathlib.Path(code_dir), timeout=_GIT_TIMEOUT_SEC)
    if r is not None and r.returncode == 0:
        oid = r.stdout.strip()
        if re.fullmatch(r"[0-9a-fA-F]{40}", oid):
            return oid.lower()
    return None


def _git_dirty_counts(repo: pathlib.Path) -> tuple[int, int] | None:
    """(tracked_changes, untracked_files) or None when git is unavailable,
    times out, or exits non-zero. Deliberately distinct from `_git_dirty`:
    that one reports (0, 0) on failure, which is fine for its callers but
    wrong for identity — "unknown" must not read as "clean"."""
    r = _git(["status", "--porcelain"], cwd=pathlib.Path(repo), timeout=_GIT_TIMEOUT_SEC)
    if r is None or r.returncode != 0 or r.stdout is None:
        return None
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    tracked = sum(1 for ln in lines if not ln.startswith("??"))
    return (tracked, len(lines) - tracked)


def _read_serve_meta(project_dir: pathlib.Path) -> dict:
    """serve.meta as a dict, tolerating absence, unreadable files, and the
    half-written JSON an older non-atomic writer could leave behind."""
    try:
        data = json.loads(_serve_meta_path(project_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _as_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    return None


def _same_path(a: object, b: object) -> bool:
    try:
        return os.path.normcase(str(pathlib.Path(str(a)).resolve())) == os.path.normcase(
            str(pathlib.Path(str(b)).resolve())
        )
    except OSError:
        return False


def _iso_ms(ms: float | None) -> str:
    if ms is None:
        return "?"
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms / 1000))


def _fmt_duration(sec: float) -> str:
    total = int(max(0, sec))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days}d{hours}h{minutes}m"
    if hours:
        return f"{hours}h{minutes}m"
    return f"{minutes}m"


def serve_code_verdict(
    project_dir: pathlib.Path,
    *,
    checker_dir: pathlib.Path | None = None,
    fallback_started_ms: float | None = None,
) -> dict:
    """Classify whether the running serve's code is the disk's code (AC-005).

    Decision order: content (digest — authoritative; mtime only for legacy
    meta) -> commit (legacy meta only, the AC-005 literal) -> capability
    (`meta.schema < SERVE_META_SCHEMA` = "must restart") -> undecidable. The
    baseline tree is always `meta.code_dir`, never the checker's own tree
    (`same_tree=False` makes `capability` unknown instead of guessed). Never
    raises and never alerts on missing fields (fail-open).
    """
    project_dir = pathlib.Path(project_dir)
    checker = pathlib.Path(checker_dir) if checker_dir is not None else _SCRIPT_DIR
    meta = _read_serve_meta(project_dir)
    started_ms = _as_int(meta.get("started_at_ms"))
    if started_ms is None and fallback_started_ms is not None:
        started_ms = int(fallback_started_ms)
    code_dir_raw = meta.get("code_dir")
    tree = pathlib.Path(code_dir_raw) if isinstance(code_dir_raw, str) and code_dir_raw else checker
    same_tree = _same_path(tree, checker)
    expected_digest = meta.get("code_digest") if isinstance(meta.get("code_digest"), str) else None
    expected_commit = meta.get("commit") if isinstance(meta.get("commit"), str) else None
    schema = _as_int(meta.get("schema")) or 0
    result: dict = {
        "verdict": "undecidable",
        "reason": None,
        "restart_required": False,
        "tree": str(tree),
        "checker_tree": str(checker),
        "same_tree": same_tree,
        "serve_pid": _as_int(meta.get("pid")),
        "schema": schema,
        "expected_schema": SERVE_META_SCHEMA,
        "started_at_ms": started_ms,
        "base_ms": None,
        "code_mtime_ms": None,
        "drift_age_s": None,
        "upper_bound": False,
        "expected_commit": expected_commit,
        "actual_commit": None,
        "expected_digest": expected_digest,
        "actual_digest": None,
        "dirty_tracked": _as_int(meta.get("dirty_tracked")),
        "dirty_untracked": _as_int(meta.get("dirty_untracked")),
        "version": meta.get("version") if isinstance(meta.get("version"), str) else "",
        "detail": "",
        "fix": "/mw restart",
    }
    if not meta:
        result["reason"] = "meta-missing"
        result["detail"] = _serve_code_detail(result)
        return result
    if not tree.is_dir():
        result["reason"] = "code-dir-missing"
        result["detail"] = _serve_code_detail(result)
        return result
    base_ms = _as_int(meta.get("code_mtime_ms")) or started_ms
    result["base_ms"] = base_ms
    if base_ms is None:
        result["reason"] = "no-baseline"
        result["detail"] = _serve_code_detail(result)
        return result

    newest = _mw_code_newest_mtime(tree)
    mtime_ms = None if newest is None else int(newest * 1000)
    digest_now = _runtime_digest(tree)
    commit_now = _git_head_oid(tree)
    result["code_mtime_ms"] = mtime_ms
    result["actual_digest"] = digest_now
    result["actual_commit"] = commit_now

    if expected_digest is not None:
        content_changed = digest_now != expected_digest
    else:
        content_changed = mtime_ms is not None and mtime_ms > base_ms + _SERVE_META_MTIME_SLACK_MS
    commit_moved = bool(expected_commit and commit_now and expected_commit != commit_now)
    capability = (schema >= SERVE_META_SCHEMA) if same_tree else None
    now_ms = int(time.time() * 1000)

    if content_changed:
        since = mtime_ms if mtime_ms is not None else base_ms
        result.update(
            verdict="drift",
            reason="content-changed",
            drift_age_s=max(0, (now_ms - since) // 1000),
            upper_bound=mtime_ms is None,
        )
    elif commit_moved and expected_digest is None and capability is not False:
        result.update(
            verdict="drift",
            reason="head-moved",
            drift_age_s=max(0, (now_ms - base_ms) // 1000),
            upper_bound=True,
        )
    if result["verdict"] != "drift" and capability is False:
        result.update(
            verdict="drift",
            reason="schema-stale",
            drift_age_s=max(0, (now_ms - base_ms) // 1000),
            upper_bound=True,
        )
    if result["verdict"] == "drift":
        result["restart_required"] = True
    elif commit_moved:
        result["verdict"] = "history-only"
        result["reason"] = "head-moved"
    elif digest_now is None or mtime_ms is None:
        result["verdict"] = "undecidable"
        result["reason"] = "tree-unreadable"
    else:
        result["verdict"] = "fresh"
        result["reason"] = None
    result["detail"] = _serve_code_detail(result)
    return result


def _serve_code_detail(v: dict) -> str:
    """One-line, grep-stable status/detail string. Contains every required
    element: expected/actual commit, drift duration, mtime pair, and the fix."""
    exp = v["expected_commit"] or "(unavailable)"
    act = v["actual_commit"] or "(unavailable)"
    digest = v["actual_digest"]
    digest_short = digest[7:19] if isinstance(digest, str) and digest.startswith("sha256:") else "(unavailable)"
    dirty = (
        "n/a"
        if v["dirty_tracked"] is None
        else f"{v['dirty_tracked']}/{v['dirty_untracked']}"
    )
    age = v["drift_age_s"]
    age_txt = "-" if age is None else (">=" if v["upper_bound"] else "") + _fmt_duration(age)
    if v["verdict"] == "drift":
        head = {
            "content-changed": "STALE CODE (content changed)",
            "head-moved": "STALE CODE (head moved)",
            "schema-stale": "CAPABILITY DRIFT (schema older than checker)",
        }.get(v["reason"], "STALE CODE")
    elif v["verdict"] == "history-only":
        head = "fresh (history-only)"
    elif v["verdict"] == "undecidable":
        head = f"unverifiable ({v['reason']})"
    else:
        head = "fresh"
    return (
        f"{head}: tree={v['tree']} schema={v['schema']}/{v['expected_schema']} "
        f"serve_pid={v['serve_pid']} started={_iso_ms(v['started_at_ms'])} "
        f"code newest mtime={_iso_ms(v['code_mtime_ms'])} (base={_iso_ms(v['base_ms'])}) "
        f"expected commit={exp} actual commit={act} drift_age={age_txt} "
        f"dirty_at_start={dirty} version={v['version'] or '?'} digest={digest_short} fix: {v['fix']}"
    )


def _format_serve_identity(identity: dict) -> str:
    """One startup line for .mw/mw.log: the identity the serve was stamped
    with (mw.log is append-only across sessions, unlike conductor.log)."""
    digest = identity.get("code_digest")
    digest_short = digest[7:19] if isinstance(digest, str) and digest.startswith("sha256:") else "unavailable"
    dirty = (
        "n/a"
        if identity.get("dirty_tracked") is None
        else f"{identity['dirty_tracked']}/{identity['dirty_untracked']}"
    )
    return (
        f"commit={identity.get('commit') or 'unavailable'} "
        f"version={identity.get('version') or '?'} schema={identity.get('schema')} "
        f"mtime={_iso_ms(identity.get('code_mtime_ms'))} digest={digest_short} dirty={dirty}"
    )


def _report_serve_code_drift(project_dir: pathlib.Path, seen: set) -> None:
    """One drift comparison for the serve loop: stderr (-> .mw/mw.log) +
    timeline `config`, rate-limited by `(code_dir, meta_commit, head_commit,
    serve_pid)` — i.e. once per drift per serve lifetime. Python never
    auto-restarts (the TS side owns interactive restart). Never raises: a
    tick must not be able to kill serve."""
    try:
        verdict = serve_code_verdict(project_dir)
        if verdict["verdict"] != "drift":
            return
        key = (
            str(verdict["tree"]),
            verdict["expected_commit"] or "-",
            verdict["actual_commit"] or "-",
            verdict["serve_pid"],
        )
        if key in seen:
            return
        seen.add(key)
        # Both channels carry the identical `detail` (the timeline is the
        # persistent record; stderr is the live one).
        print(f"[mw serve] {verdict['detail']}", file=sys.stderr, flush=True)
        _ap_timeline.Timeline(_ap_timeline.timeline_path(project_dir)).append(
            "config", detail=verdict["detail"]
        )
    except Exception:  # noqa: BLE001 - the serve loop must survive any check failure
        pass


def _serve_code_doctor_section(project_dir: pathlib.Path) -> dict:
    """`mw doctor` section for AC-005 (verdict/fields/fix)."""
    pid = _check_pid(_pid_path(project_dir))
    if pid is None:
        return {
            "running": False,
            "verdict": "n/a",
            "reason": "not-running",
            "restart_required": False,
            "tree": None,
            "schema": None,
            "expected_schema": SERVE_META_SCHEMA,
            "commit_expected": None,
            "commit_actual": None,
            "code_mtime_ms": None,
            "base_ms": None,
            "drift_age_s": None,
            "digest_expected": None,
            "digest_actual": None,
            "dirty_tracked": None,
            "dirty_untracked": None,
            "detail": "serve not running",
            "fix": "/mw restart",
        }
    v = serve_code_verdict(project_dir)
    return {
        "running": True,
        "verdict": v["verdict"],
        "reason": v["reason"],
        "restart_required": v["restart_required"],
        "tree": v["tree"],
        "schema": v["schema"],
        "expected_schema": v["expected_schema"],
        "commit_expected": v["expected_commit"],
        "commit_actual": v["actual_commit"],
        "code_mtime_ms": v["code_mtime_ms"],
        "base_ms": v["base_ms"],
        "drift_age_s": v["drift_age_s"],
        "digest_expected": v["expected_digest"],
        "digest_actual": v["actual_digest"],
        "dirty_tracked": v["dirty_tracked"],
        "dirty_untracked": v["dirty_untracked"],
        "detail": v["detail"],
        "fix": v["fix"],
        "identity_mismatch": _serve_identity_mismatch(project_dir, pid),
    }


def _serve_identity_mismatch(project_dir: pathlib.Path, pid: int) -> str | None:
    """Optional OS-probe cross-check of `meta.started_at_ms` (state face only).

    Catches a leftover meta / recycled PID: the process the PID file names may
    not be the process the meta describes. Informational — never an alarm
    (PID reuse and clock skew are real false-positive sources)."""
    started = _as_int(_read_serve_meta(project_dir).get("started_at_ms"))
    if started is None:
        return None
    os_start = process_start_ms(pid)
    if os_start is None or abs(os_start - started) <= 60_000:
        return None
    return (
        f"serve identity mismatch (PID {pid} started {_iso_ms(os_start)} but "
        f"serve.meta says {_iso_ms(started)}) - possible leftover meta or recycled PID"
    )


def process_start_ms(pid: int) -> int | None:
    """OS-reported process start time (epoch ms), independent of serve.meta.

    Optional +1 probe (design C9/E): cross-checks `meta.started_at_ms` to catch
    a leftover meta / recycled PID. Windows via ctypes GetProcessTimes (the
    same precedent as mw_common._is_alive_win32); POSIX via /proc/<pid>/stat.
    Returns None whenever the platform path cannot answer.
    """
    if pid <= 0:
        return None
    if sys.platform == "win32":
        import ctypes
        import ctypes.wintypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            creation = ctypes.wintypes.FILETIME()
            exit_t = ctypes.wintypes.FILETIME()
            kernel_t = ctypes.wintypes.FILETIME()
            user_t = ctypes.wintypes.FILETIME()
            if not kernel32.GetProcessTimes(
                handle,
                ctypes.byref(creation),
                ctypes.byref(exit_t),
                ctypes.byref(kernel_t),
                ctypes.byref(user_t),
            ):
                return None
            ticks = (creation.dwHighDateTime << 32) | creation.dwLowDateTime
            return ticks // 10_000 - 11_644_473_600_000  # 1601-01-01 -> epoch
        finally:
            kernel32.CloseHandle(handle)
    try:
        stat = pathlib.Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        after = stat.rsplit(")", 1)[1].split()
        start_ticks = int(after[19])
        btime = 0
        for line in pathlib.Path("/proc/stat").read_text(encoding="utf-8").splitlines():
            if line.startswith("btime "):
                btime = int(line.split()[1])
                break
        hz = os.sysconf("SC_CLK_TCK")
        return btime * 1000 + int(start_ticks * 1000 / hz)
    except (OSError, ValueError, IndexError):
        return None


def _update_git_counts(repo: pathlib.Path) -> dict | None:
    """(behind, ahead) of HEAD vs origin/<default branch> using LOCAL refs —
    no network. None when the repo or the origin ref is unavailable."""
    if not (repo / ".git").exists():
        return None

    def _count(rev: str) -> int | None:
        r = _git(["rev-list", "--count", rev], cwd=repo)
        if r.returncode != 0:
            return None
        try:
            return int(r.stdout.strip())
        except ValueError:
            return None

    origin_ref = f"origin/{_DEFAULT_AGENTICTASK_BRANCH}"
    behind = _count(f"HEAD..{origin_ref}")
    ahead = _count(f"{origin_ref}..HEAD")
    if behind is None or ahead is None:
        return None
    return {"behind": behind, "ahead": ahead}


def _git_dirty(repo: pathlib.Path) -> tuple[int, int]:
    """(tracked_changes, untracked_files) via git status --porcelain.
    Tracked changes are real uncommitted state installs would propagate;
    untracked strays are only reported, never flagged."""
    r = _git(["status", "--porcelain"], cwd=repo)
    if r.returncode != 0 or r.stdout is None:
        return (0, 0)
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    tracked = sum(1 for ln in lines if not ln.startswith("??"))
    return (tracked, len(lines) - tracked)


def _git_head_short(repo: pathlib.Path) -> str | None:
    r = _git(["rev-parse", "--short", "HEAD"], cwd=repo)
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def _claude_adapter_drift(project_dir: pathlib.Path, source: pathlib.Path) -> int:
    """Count of files that differ or are missing on either side between
    the rendered Claude adapter from <source> and <project>/.claude/
    (mirror of diff-installed.py's comparison; __pycache__/.pyc ignored)."""
    installer = source / "install.py"
    if installer.is_file():
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("_agentictask_install_drift", str(installer))
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                render_fn = getattr(mod, "render_claude_tree", None)
                if callable(render_fn):
                    expected: dict[str, bytes] = render_fn(source)
                    actual: dict[str, pathlib.Path] = {}
                    for sub in _CLAUDE_ADAPTER_DIRS:
                        dst_root = project_dir / ".claude" / sub
                        if not dst_root.is_dir():
                            continue
                        for p in dst_root.rglob("*"):
                            if not p.is_file():
                                continue
                            rel = p.relative_to(dst_root)
                            if "__pycache__" in rel.parts or p.suffix in (".pyc", ".pyo"):
                                continue
                            actual[f"{sub}/{rel.as_posix()}"] = p
                    diff = len(expected.keys() - actual.keys()) + len(actual.keys() - expected.keys())
                    for rel in expected.keys() & actual.keys():
                        if actual[rel].read_bytes() != expected[rel]:
                            diff += 1
                    return diff
        except Exception:
            pass

    diff = 0
    for sub in _CLAUDE_ADAPTER_DIRS:
        src_root = source / "claude" / sub
        dst_root = project_dir / ".claude" / sub
        rels: set[str] = set()
        for root in (src_root, dst_root):
            if not root.is_dir():
                continue
            for p in root.rglob("*"):
                if not p.is_file():
                    continue
                rel = p.relative_to(root)
                if "__pycache__" in rel.parts or p.suffix in (".pyc", ".pyo"):
                    continue
                rels.add(rel.as_posix())
        for rel in sorted(rels):
            s, d = src_root / rel, dst_root / rel
            if not s.is_file() or not d.is_file() or s.read_bytes() != d.read_bytes():
                diff += 1
    return diff


def _skill_references_drift(project_dir: pathlib.Path, source: pathlib.Path) -> int:
    """Count of files that differ or are missing between render_skill_references(<source>)
    and <project>/.agents/skills/agentic-task/references/."""
    installer = source / "install.py"
    if not installer.is_file():
        return 0
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("_agentictask_skill_refs_drift", str(installer))
        if not spec or not spec.loader:
            return 0
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        render_fn = getattr(mod, "render_skill_references", None)
        if not callable(render_fn):
            return 0
        expected: dict[str, bytes] = render_fn(source)
    except Exception:
        return 0

    skill_root = project_dir / ".agents" / "skills" / "agentic-task"
    refs_root = skill_root / "references"
    actual: dict[str, pathlib.Path] = {}
    if refs_root.is_dir():
        for p in refs_root.rglob("*"):
            if not p.is_file():
                continue
            rel = p.relative_to(skill_root)
            if "__pycache__" in rel.parts or p.suffix in (".pyc", ".pyo"):
                continue
            actual[rel.as_posix()] = p

    diff = len(expected.keys() - actual.keys()) + len(actual.keys() - expected.keys())
    for rel in expected.keys() & actual.keys():
        if actual[rel].read_bytes() != expected[rel]:
            diff += 1
    return diff


def _read_framework_manifest(project_dir: pathlib.Path) -> dict[str, str]:
    """Parse <project>/.agentic-framework key=value lines (written by install.py)."""
    manifest: dict[str, str] = {}
    p = project_dir / ".agentic-framework"
    if not p.is_file():
        return manifest
    for line in p.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            manifest[key.strip()] = value.strip()
    return manifest


def _resolve_framework_source_readonly() -> pathlib.Path | None:
    """Source resolution for checks — unlike _resolve_framework_source this
    never auto-clones (no network, no prints): checkout repo > .tmp cache."""
    checkout = _checkout_framework_dir()
    if (checkout / "install.py").is_file():
        return checkout
    if (_TMP_AGENTICTASK / "install.py").is_file():
        return _TMP_AGENTICTASK
    return None


def _check_update_env(project_dir: pathlib.Path) -> dict:
    """All anchor checks from UPDATE.md §1 (A1-A8 + legacy patterns) as a
    machine-readable report. Pure reads — no network, no side effects."""
    checks: list[dict] = []

    def add(cid: str, layer: str, status: str, detail: str, fix: str = "", *, auto: bool = False) -> None:
        checks.append({"id": cid, "layer": layer, "status": status,
                       "detail": detail, "fix": fix, "auto": auto})

    initialized = (project_dir / ".agenticdoc").is_dir()
    source = _resolve_framework_source_readonly()

    # ── machine layer ──

    # A1 extension bundle (same comparison as doctor's bundle section)
    b = mw_common._doctor_bundle()
    if not b.get("available"):
        add("bundle", "machine", "warn", f"全局扩展 bundle 缺失: {b.get('note', '')}",
            "python mw.py setup（manual）")
    elif b.get("stale") is None:
        add("bundle", "machine", "info",
            f"bundle {b.get('global_bundle_mtime', '?')}（源不可比: {b.get('note', '')}）")
    elif b["stale"]:
        add("bundle", "machine", "stale",
            f"全局 bundle {b['global_bundle_mtime']} 早于源码 {b['source_newest_mtime']}",
            "重建+全局重装 bundle，随后重启 pi 窗口", auto=True)
    else:
        add("bundle", "machine", "ok",
            f"bundle {b['global_bundle_mtime']} ≥ 源码最新 {b['source_newest_mtime']}")

    # A1b repo bundle content (AC-009(b)/(c)): the tracked repo bundle's
    # GATE_KINDS set and guard behaviour markers vs the status-model source.
    # The A1/A2 mtime anchors cannot see a content-stale bundle at all.
    rb = mw_common.repo_bundle_anchor()
    rb_detail = str(rb.get("detail", ""))
    if rb.get("stale") is None:
        add("repo-bundle", "machine", "info", f"无法判定: {rb_detail}",
            "确认是完整检出（packages/multi-workers/dist + status-model.ts）")
    elif rb["stale"]:
        add("repo-bundle", "machine", "stale", rb_detail,
            "mw build（重建 repo bundle → 全局重装 → 重建 coding-agent dist），随后重启 pi 窗口",
            auto=True)
    else:
        add("repo-bundle", "machine", "ok", rb_detail)

    # A2b coding-agent dist content (AC-009(c)): every tracked *.map embeds its
    # source (inlineSources), so sourcesContent drift is detectable with no build.
    sd = mw_common.sourcemap_drift()
    sd_detail = str(sd.get("detail", ""))
    if sd.get("stale") is None:
        add("pi-dist-content", "machine", "skip", f"无法判定: {sd_detail}")
    elif sd["stale"]:
        add("pi-dist-content", "machine", "stale", sd_detail,
            "mw build --install（重建 coding-agent dist），随后重启 pi 窗口",
            auto=True)
    else:
        add("pi-dist-content", "machine", "ok", sd_detail)

    # A2 pi dist (coarse mtime heuristic; the npm-linked global pi runs from here)
    dist_dir = _repo_root() / "packages" / "coding-agent" / "dist"
    src_dir = _repo_root() / "packages" / "coding-agent" / "src"
    if dist_dir.is_dir() and src_dir.is_dir():
        dist_new = _newest_file_mtime(dist_dir)
        src_new = _newest_file_mtime(src_dir)
        if dist_new is None or src_new is None:
            add("pi-dist", "machine", "info", "dist 或 src 为空，跳过比较")
        elif src_new > dist_new + 2.0:
            add("pi-dist", "machine", "stale",
                f"dist {_ts(dist_new)} 早于 src {_ts(src_new)}（粗粒度启发式）",
                "mw build --install（含 dist 重建），随后重启 pi 窗口", auto=True)
        else:
            add("pi-dist", "machine", "ok", f"dist {_ts(dist_new)} ≥ src 最新 {_ts(src_new)}")
    else:
        add("pi-dist", "machine", "skip", "无 dist/src（非完整检出）")

    # A4 framework source repo (the live working repo on a dev machine)
    checkout = _checkout_framework_dir()
    if (checkout / "install.py").is_file():
        tracked, untracked = _git_dirty(checkout)
        counts = _update_git_counts(checkout)
        unpushed = counts["ahead"] if counts else 0
        parts = []
        if unpushed:
            parts.append(f"未推送 commit ×{unpushed}")
        if tracked:
            parts.append(f"未提交变更 ×{tracked}")
        if untracked:
            parts.append(f"未跟踪文件 ×{untracked}")
        if unpushed or tracked:
            add("framework-source", "machine", "warn",
                "；".join(parts) + " — 本机安装会携带未发布状态，他机/克隆需 push 后才可同步",
                "git commit + push（发布）")
        else:
            extra = f"，未跟踪文件 ×{untracked}" if untracked else ""
            add("framework-source", "machine", "ok",
                f"干净且已推送（HEAD {_git_head_short(checkout) or '?'}）{extra}")
    else:
        add("framework-source", "machine", "skip", "检出仓无框架目录（源解析落到 .tmp 缓存）")

    # A5 .tmp framework cache (bootstrap fallback source)
    if (_TMP_AGENTICTASK / ".git").exists():
        counts = _update_git_counts(_TMP_AGENTICTASK)
        if counts is None:
            add("tmp-cache", "machine", "warn", "缓存无 origin/master 引用（未 fetch 或非克隆）",
                "python mw.py pull-agentictask")
        elif counts["behind"] > 0 and counts["ahead"] == 0:
            add("tmp-cache", "machine", "stale",
                f".tmp 缓存落后 origin/{_DEFAULT_AGENTICTASK_BRANCH} {counts['behind']} commit",
                "python mw.py pull-agentictask", auto=True)
        elif counts["ahead"] > 0:
            add("tmp-cache", "machine", "warn",
                f".tmp 缓存领先 origin {counts['ahead']} commit（本地发散）",
                "mw push-agentictask 发布，或 pull-agentictask --force 对齐")
        else:
            add("tmp-cache", "machine", "ok", "与 origin 一致")
    else:
        add("tmp-cache", "machine", "skip", ".tmp 缓存不存在（init 按需自动克隆）")

    # ── project layer ──

    # A3 serve staleness (T-13/AC-005): the code_digest judge with meta.code_dir
    # as the baseline tree, falling back to the legacy mtime judge for old meta.
    pid = _check_pid(_pid_path(project_dir))
    if pid is None:
        hint = "打开 pi 窗口自动启动，或 python mw.py start" if initialized else "项目未初始化"
        add("serve", "project", "info", "serve 未运行（PID 文件缺失或进程不在）", hint)
    else:
        meta_p = _serve_meta_path(project_dir)
        try:
            fallback_ms = (meta_p if meta_p.exists() else _pid_path(project_dir)).stat().st_mtime * 1000
        except OSError:
            fallback_ms = None
        v = serve_code_verdict(project_dir, fallback_started_ms=fallback_ms)
        if v["verdict"] == "drift":
            add("serve", "project", "stale", v["detail"],
                "重启 serve（在飞 worker 由新 launcher 收养；本项目窗口 /mw restart）", auto=True)
        elif v["verdict"] == "undecidable":
            add("serve", "project", "info", f"运行中 (PID {pid})；无法判定代码漂移（{v['reason']}）")
        else:
            commit = v["actual_commit"] or "(unavailable)"
            add("serve", "project", "ok",
                f"运行中 (PID {pid})，代码新鲜（{v['verdict']}，commit {commit[:9]}）")

    if not initialized:
        add("project", "project", "info", "项目未初始化（无 .agenticdoc）",
            "python mw.py init --project <dir>")
    else:
        # A6 skill clone
        clone = project_dir / ".agents" / "skills" / "agentic-task"
        if not (clone / "install.py").is_file():
            add("skill-clone", "project", "stale", "skill 克隆缺失", "框架重装（install.py）", auto=True)
        else:
            counts = _update_git_counts(clone)
            if counts is None:
                add("skill-clone", "project", "warn", "克隆无 origin/master 引用，无法比较",
                    "手动检查 git 状态")
            elif counts["ahead"] > 0:
                add("skill-clone", "project", "warn",
                    f"克隆领先 origin {counts['ahead']} commit（项目侧改动）",
                    "sync_framework.py from-install 发布，或 git push")
            elif counts["behind"] > 0:
                add("skill-clone", "project", "stale",
                    f"克隆落后 origin/{_DEFAULT_AGENTICTASK_BRANCH} {counts['behind']} commit",
                    "框架重装（pull --ff-only）", auto=True)
            else:
                add("skill-clone", "project", "ok", "与 origin 一致")

        # A7 .claude adapters + skill references + A8 manifest — against the resolved source
        if source is None:
            add("skill-references", "project", "skip", "无源可比")
            add("claude-adapters", "project", "warn",
                "无法解析框架源（checkout 与 .tmp 均无 install.py）",
                "python mw.py pull-agentictask")
            add("manifest", "project", "skip", "无源可比")
        else:
            ref_drift = _skill_references_drift(project_dir, source)
            if ref_drift:
                add("skill-references", "project", "stale",
                    f"skill references 与核心源差异 {ref_drift} 个文件",
                    "框架重装（重新渲染 references/）", auto=True)
            else:
                add("skill-references", "project", "ok", "skill references 与核心源一致")
            drift = _claude_adapter_drift(project_dir, source)
            if drift:
                add("claude-adapters", "project", "stale",
                    f".claude 适配器与框架源差异 {drift} 个文件", "框架重装（复制 claude/）", auto=True)
            else:
                add("claude-adapters", "project", "ok", ".claude 适配器与框架源一致")
            manifest = _read_framework_manifest(project_dir)
            installed_commit = manifest.get("commit", "")
            source_head = _git_head_short(source)
            if not installed_commit:
                add("manifest", "project", "stale", ".agentic-framework 缺失或无 commit=",
                    "框架重装", auto=True)
            elif source_head and installed_commit != source_head:
                add("manifest", "project", "stale",
                    f"安装于 {installed_commit}，源 HEAD {source_head}", "框架重装", auto=True)
            else:
                add("manifest", "project", "ok",
                    f"安装时间点 = 源 HEAD（{installed_commit or '?'}）")

        # S4 legacy patterns layout (pre-efe1e44)
        legacy = [d for d in (project_dir / ".agenticdoc").glob("*/patterns") if d.is_dir()]
        if legacy:
            add("legacy-patterns", "project", "warn",
                f"检测到旧版 <key>/patterns 布局 ×{len(legacy)}（pre-efe1e44）",
                "python .agents/skills/agentic-task/scripts/migrate_patterns.py --dry-run")
        else:
            add("legacy-patterns", "project", "ok", "无旧版 patterns 布局")

    summary = {
        "ok": sum(1 for c in checks if c["status"] == "ok"),
        "stale": sum(1 for c in checks if c["status"] == "stale"),
        "warn": sum(1 for c in checks if c["status"] == "warn"),
        "healthy": all(c["status"] in ("ok", "info", "skip") for c in checks),
    }
    return {
        "project": str(project_dir),
        "framework_source": str(source) if source else None,
        "checks": checks,
        "summary": summary,
    }


def _apply_update_env(project_dir: pathlib.Path, report: dict) -> tuple[list[str], list[str]]:
    """Execute the auto-fixable checks in dependency order (UPDATE.md §4):
    bundle/dist rebuild → cache pull → framework reinstall → serve restart.
    Returns (applied, manual_notes). Window-side actions (/reload, restarting
    pi) stay manual — a CLI cannot touch live pi processes."""
    applied: list[str] = []
    manual: list[str] = []
    by_id = {c["id"]: c for c in report["checks"]}

    def stale(cid: str) -> bool:
        c = by_id.get(cid)
        return bool(c) and c["status"] == "stale" and c.get("auto")

    # S1: bundle + pi dist. Rebuild BEFORE deploying (AC-009(c)): copying a
    # stale repo bundle to the global dir only refreshes its mtime, so the
    # re-check would report healthy while the content stays old (fail-open).
    if any(stale(cid) for cid in ("repo-bundle", "bundle", "pi-dist", "pi-dist-content")):
        ok, msg = _build_bundle()
        if not ok:
            manual.append(f"bundle 重建失败: {msg} — 未部署（避免 fail-open）")
        else:
            rc = _deploy_bundle(no_dist=False)
            if rc == 0:
                applied.append("bundle+dist 重建并全局重装")
                manual.append("重启 pi 窗口以加载新 bundle/dist")
            else:
                manual.append("mw build --install 失败 — 手动排查后重试")

    # .tmp cache (before framework reinstall — the cache may be its source)
    if stale("tmp-cache"):
        ok, msg = _pull_agentictask(_DEFAULT_AGENTICTASK_REMOTE, force=False,
                                    branch=_DEFAULT_AGENTICTASK_BRANCH)
        if ok:
            applied.append(f".tmp 缓存更新: {msg}")
        else:
            manual.append(f".tmp 缓存更新失败: {msg}")

    # S3: framework reinstall (skill clone / .claude adapters / manifest).
    # Source resolution happens HERE so a cache pulled in the previous step
    # is already visible; the live checkout (when present) still wins.
    if any(stale(cid) for cid in ("skill-clone", "skill-references", "claude-adapters", "manifest")):
        source = _resolve_framework_source_readonly()
        if source is None:
            manual.append("框架重装跳过：无可用源 — 先 python mw.py pull-agentictask")
        else:
            skill_clone = project_dir / ".agents" / "skills" / "agentic-task"
            if stale("skill-clone") and (skill_clone / ".git").exists() and source.resolve() == skill_clone.resolve():
                st = _git(["status", "--porcelain"], cwd=skill_clone)
                if st.returncode == 0 and not st.stdout.strip():
                    pr = _git(["pull", "--ff-only"], cwd=skill_clone)
                    if pr.returncode == 0:
                        applied.append("skill 克隆快进更新 (pull --ff-only)")
            ok, msg = _install_framework(project_dir, source=source)
            if ok:
                applied.append(f"框架重装: {msg}")
                manual.append("各 pi 窗口运行 /reload 刷新 skill 摘要与 goal 门禁")
            else:
                manual.append(f"框架重装失败: {msg}")

    # S2: serve restart — last, so the restarted serve is the freshest state
    if stale("serve"):
        if _stop_serve(project_dir):
            cmd_start(argparse.Namespace(
                project=str(project_dir), pi_port=7001, claude_port=7003,
                deepseek_port=None, poll_interval=5, max_workers=None, providers=None))
            applied.append("serve 已重启（在飞 worker 由新 launcher 收养）")
        else:
            manual.append("serve 30s 内未退出 — 手动 /mw restart 或 /mw doctor")

    return applied, manual


def _format_update_env_text(report: dict) -> str:
    lines = [f"[mw update-env] project: {report['project']}"]
    if report.get("framework_source"):
        lines.append(f"[mw update-env] 框架源: {report['framework_source']}")
    lines.append("(远端比较基于本地 origin 引用 — 加 --fetch 先刷新)")
    layer = None
    for c in report["checks"]:
        if c["layer"] != layer:
            layer = c["layer"]
            lines.append(f"— {'机器层' if layer == 'machine' else '项目层'} —")
        mark = _UPDATE_ENV_MARKS.get(c["status"], c["status"])
        lines.append(f"  [{mark}] {c['id']:<18} {c['detail']}")
        if c["fix"] and c["status"] != "ok":
            auto_tag = " [auto]" if c.get("auto") else ""
            lines.append(f"       ↳{auto_tag} {c['fix']}")
    s = report["summary"]
    lines.append(f"— 汇总: {s['ok']} ok / {s['stale']} stale / {s['warn']} warn — "
                 f"{'healthy' if s['healthy'] else '需要动作'}")
    if report.get("applied"):
        lines.append("— 已执行（--apply）—")
        lines.extend(f"  ✓ {a}" for a in report["applied"])
    if report.get("manual"):
        lines.append("— 待人工 —")
        lines.extend(f"  • {m}" for m in report["manual"])
    if not report.get("applied") and s["stale"]:
        lines.append("提示: python mw.py update-env --apply 可自动执行 [auto] 项")
    return "\n".join(lines)


def cmd_update_env(args: argparse.Namespace) -> int:
    """Incremental self-check over the update anchors (UPDATE.md §3/§4).

    Read-only by default: prints each anchor's state + the minimal action.
    --apply executes the auto-fixable ones (build/install/pull/reinstall/serve
    restart) and re-checks; window-side reloads stay manual. Exit 0 = healthy
    (nothing stale/warn), 1 = attention needed — like doctor."""
    project_dir = pathlib.Path(args.project).resolve()

    if args.fetch:
        seen_repos: set[pathlib.Path] = set()
        for repo in (_TMP_AGENTICTASK, _checkout_framework_dir(), project_dir / ".agents" / "skills" / "agentic-task"):
            resolved = repo.resolve()
            if resolved in seen_repos:
                continue
            seen_repos.add(resolved)
            if (repo / ".git").exists():
                r = _git(["fetch", "origin"], cwd=repo)
                state = "ok" if r.returncode == 0 else (r.stderr or r.stdout).strip()[:120]
                print(f"[mw update-env] fetch {repo}: {state}")

    report = _check_update_env(project_dir)
    applied: list[str] = []
    manual_notes: list[str] = []
    if args.apply:
        applied, manual_notes = _apply_update_env(project_dir, report)
        report = _check_update_env(project_dir)  # verify against fresh anchors

    report["applied"] = applied
    report["manual"] = manual_notes + [
        f"[{c['id']}] {c['fix']}" for c in report["checks"]
        if c["status"] in ("stale", "warn") and c["fix"]
    ]

    if args.json:
        print(json.dumps(report, indent=2, default=str, ensure_ascii=False))
    else:
        print(_format_update_env_text(report))
    return 0 if report["summary"]["healthy"] else 1


def cmd_worktree(args: argparse.Namespace) -> int:
    """`mw worktree add|rm|list` (G2): the ONLY legitimate way to clean up a
    linked worktree that may carry reparse points. The six-step rm transaction
    and its dependency injection live in worktree_cmd.py."""
    return worktree_cmd.cmd_worktree(
        args,
        repo_root=_repo_root(),
        git=_git,
        npm_hydrate=_npm_hydrate,
    )


def _add_serve_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project", required=True, help="Project directory")
    parser.add_argument("--pi-port", type=int, default=7001)
    parser.add_argument("--claude-port", type=int, default=7003)
    parser.add_argument("--deepseek-port", type=int, default=None)
    parser.add_argument("--poll-interval", type=int, default=5)
    parser.add_argument("--max-workers", type=int, default=None)
    parser.add_argument("--providers", default=None)


# -- Subcommand: stats (mw-usage-monitor T-03, design 3.3 / 5 / 7) ----------

#: Formats accepted by ``--since``; echoed on a bad value (design 7: rc=2).
_STATS_BOUND_HINT = "7d / 24h / 30m / YYYY-MM-DD"
_STATS_SINCE_HINT = _STATS_BOUND_HINT + " / all"

_STATS_UNTIL_HINT = _STATS_BOUND_HINT + " / YYYY-MM-DDTHH:MM"


def cmd_stats(args: argparse.Namespace) -> int:
    """`mw stats`: token + wall-clock attribution over a time window.

    The report is built by ``usage.build_report`` (design 5 contract). A
    missing ledger is not an error: session logs are still scanned and the
    text path renders ``no ledger yet`` / ``no usage in window`` (design 7).
    """
    now = datetime.now(timezone.utc)
    since_text = ("7d" if args.since is None else args.since).strip()
    try:
        since = usage.parse_since(since_text, now)
    except ValueError:
        print(
            f"[mw stats] invalid --since {since_text!r}; use {_STATS_SINCE_HINT}",
            file=sys.stderr,
        )
        return 2
    until_text = str(args.until or "").strip()
    until = None
    if until_text:
        try:
            until = usage.parse_until(until_text, now)
        except ValueError:
            # Same rc=2 path / message shape as ``--since`` (no second dialect).
            print(
                f"[mw stats] invalid --until {until_text!r}; use {_STATS_UNTIL_HINT}",
                file=sys.stderr,
            )
            return 2
        if until <= since:
            # The read-only kernel yields an empty window; rejecting the bound
            # is the CLI's job (spec §11.2 R7).
            print("mw stats: --until must be after --since", file=sys.stderr)
            return 2
    if args.limit is not None and args.limit < 0:
        print("mw stats: --limit must be >= 0", file=sys.stderr)
        return 2
    # `--all-projects` is only the explicit spelling of the bare default, so
    # combining it with a `--project` filter is a contradiction, not a no-op.
    if args.all_projects and args.project:
        print("mw stats: --all-projects conflicts with --project", file=sys.stderr)
        return 2
    project_filter = None if args.all_projects else args.project
    # R15-R17: the HTML page is the readable view of the WHOLE window, while
    # the text table and the JSON ``runs[]`` keep the ``--limit`` cut (R10).
    # ``--json`` wins on purity: its document stays byte-identical (AC-023), so
    # the uncut ``runs_all`` row list is never built for it.
    needs_html = args.html is not None or args.detail
    if needs_html and args.json:
        print(
            "[mw stats] note: --json suppresses the full run table",
            file=sys.stderr,
        )
    filters = {
        "window": since_text,
        "key": args.key,
        "type": args.type,
        "model": args.model,
        "project": project_filter,
        "source": args.source,
    }
    report = usage.build_report(
        now=now,
        since=since,
        until=until,
        limit=args.limit,
        detail=args.detail,
        include_all_runs=needs_html and not args.json,
        filters=filters,
    )
    if args.since is None and args.until is None:
        history = usage.build_report(now=now, filters={**filters, "window": "all"})
        group_windows = dict.fromkeys(("key", "project"), "all")
        for dimension in group_windows:
            report["groups"][dimension] = history["groups"][dimension]
        report["group_windows"] = group_windows
    if args.json:
        # `runs[]` / `runs_total` are part of the report itself (R8): the JSON
        # contract never depends on `--detail`, so nothing is trimmed here.
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(usage.format_report_text(report, detail=args.detail))
    # R11/R12: a static HTML sibling of the same report. `--detail` implies it
    # (the terminal table is a summary, the browser is the readable view).
    if needs_html:
        # AC-019 + script safety: an unnamed `--json` run never pops a window
        # (same effect as `--no-open`); an explicit `--html PATH` still does.
        explicit_path = bool(str(args.html or "").strip())
        _publish_stats_html(
            report,
            args.html or "",
            no_open=args.no_open or (args.json and not explicit_path),
            as_json=args.json,
        )
    return 0


#: Env switch that suppresses opening the report (AC-019); `0` = open again.
_STATS_NO_OPEN_ENV = "MW_STATS_NO_OPEN"


def _publish_stats_html(
    report: Mapping[str, object],
    spec: str,
    *,
    no_open: bool,
    as_json: bool,
) -> pathlib.Path | None:
    """Write the static HTML report, then open it in the browser (R11/R12).

    ``spec`` is the raw ``--html`` value: an explicit PATH, or empty for the
    default ``<usage_dir>/reports/usage-<YYYYMMDD-HHMMSS>.html`` (one fresh
    file per call, history is never overwritten). Failures here never change
    the exit code: the text/JSON report was already printed (AC-019).
    """
    explicit = spec.strip()
    if explicit:
        target = pathlib.Path(explicit).expanduser()
    else:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = usage.usage_dir() / "reports" / f"usage-{stamp}.html"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(usage.render_html(report))
    except OSError as exc:
        print(f"[mw stats] warning: cannot write {target}: {exc}", file=sys.stderr)
        return None
    # `--json` keeps stdout a pure JSON document; the path is diagnostics.
    if as_json:
        print(f"[mw stats] html: {target}", file=sys.stderr)
    else:
        print(f"html: {target}")
    suppress = str(os.environ.get(_STATS_NO_OPEN_ENV) or "").strip()
    if no_open or (suppress and suppress != "0"):
        return target
    try:
        opened = webbrowser.open(target.as_uri())
    except Exception:  # noqa: BLE001 - no default browser is a warning, not an error
        opened = False
    if not opened:
        print(f"[mw stats] warning: cannot open {target}", file=sys.stderr)
    return target


# -- Subcommand: review-split (claim-driven-review-orchestration T-02, design 2.2)

#: Valid switch values. The authority is `autopilot/review_split.py` (imported
#: by the conductor too, which never loads this CLI module); these are aliases
#: so the help text, `set` and the resolver can never drift apart.
_REVIEW_SPLIT_MODES: tuple[str, ...] = _review_split_module.REVIEW_SPLIT_MODES
_REVIEW_SPLIT_DEFAULT = _review_split_module.REVIEW_SPLIT_DEFAULT
_REVIEW_SPLIT_ENV = _review_split_module.REVIEW_SPLIT_ENV


def _review_split_config_path(project_dir: pathlib.Path) -> pathlib.Path:
    return _review_split_module.review_split_config_path(project_dir)


def _review_split_normalize(value: object) -> str | None:
    """Case-insensitive mode coercion; None for anything unknown (never raises)."""
    return _review_split_module.as_review_split_mode(value)


def _review_split_resolve(project_dir: pathlib.Path) -> dict:
    """CLI view of the effective switch — thin wrapper over the shared module.

    Keeps the historical CLI payload (`mode` / `source` / `config_path` /
    `invalid_env`, the T-02 contract) and adds `invalid`, the module's full
    rejection reason: an illegal env value is echoed raw (the same text as
    `invalid_env`), while a corrupt / ill-shaped / ill-versioned config file
    now surfaces as `config-invalid-json` & co. instead of staying silent.
    """
    state = _review_split_module.resolve_review_split(project_dir)
    raw_env = os.environ.get(_REVIEW_SPLIT_ENV)
    invalid_env = (
        raw_env
        if raw_env is not None and _review_split_normalize(raw_env) is None
        else None
    )
    return {
        "mode": state["mode"],
        "source": state["source"],
        "config_path": state["config_path"],
        "invalid_env": invalid_env,
        "invalid": state["invalid"],
        # `on` is a legal value with no implementation behind it (M3 cancelled
        # with the M1 verdict). Reporting it keeps a stale config file from
        # looking like an active feature.
        "wired": _review_split_module.is_review_split_wired(state["mode"]),
    }


def _review_split_set(args: argparse.Namespace, project_dir: pathlib.Path) -> int:
    """Persist the switch (P-003 shape: temp file + os.replace) — thin wrapper.

    The module validates BEFORE anything touches the filesystem, so an invalid
    value is a pure exit-2 no-op — not even the `.mw/` directory appears.
    """
    try:
        written = _review_split_module.set_review_split(project_dir, args.mode)
    except ValueError as exc:
        # The module's message carries the reason (illegal value vs. legal but
        # unwired `on` tier); a fixed "invalid mode" text would hide the latter.
        print(f"mw review-split: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(
            f"mw review-split: cannot write {_review_split_config_path(project_dir)}: {exc}",
            file=sys.stderr,
        )
        return 1
    print(f"review-split: mode={written['mode']} wrote {written['config_path']}")
    return 0


def cmd_review_split(args: argparse.Namespace) -> int:
    """`mw review-split status|set` (design 2.2 / AC-S1b).

    `status` is strictly read-only (no directory creation, no report files) and
    always exits 0: it reports the effective value, its origin and the config
    path. `set` is the only writer and refuses unknown values with exit 2.
    """
    project_dir = pathlib.Path(args.project).resolve()
    action = getattr(args, "review_split_action", None)
    if action == "status":
        state = _review_split_resolve(project_dir)
        if args.as_json:
            print(json.dumps(state, ensure_ascii=False))
            return 0
        line = (
            f"review-split: mode={state['mode']} source={state['source']} "
            f"config={state['config_path']}"
        )
        if state["invalid_env"] is not None:
            line += f" invalid_env={state['invalid_env']}"
        # `invalid` is the shared module's rejection reason. When it is just
        # the env text already printed as `invalid_env`, don't repeat it; the
        # config diagnostics (`config-invalid-json`, ...) only show up here.
        if state["invalid"] and state["invalid"] != state["invalid_env"]:
            line += f" invalid={state['invalid']}"
        if not state["wired"]:
            line += " wired=no"
        print(line)
        return 0
    if action == "set":
        return _review_split_set(args, project_dir)
    print(f"[mw review-split] unknown action {action!r}", file=sys.stderr)
    return 2


def cmd_install_cli(_args: argparse.Namespace) -> int:
    if os.name != "nt":
        print("[mw install-cli] Windows launcher only", file=sys.stderr)
        return 2
    directory = pathlib.Path(__file__).resolve().parents[2] / ".mw/bin"
    launcher = directory / "mw.cmd"
    content = (
        '@echo off\r\n'
        'setlocal DisableDelayedExpansion\r\n'
        'python -B "%~dp0..\\..\\packages\\multi-workers\\mw.py" %*\r\n'
        'exit /b %errorlevel%\r\n'
    ).encode("ascii")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        try:
            with launcher.open("xb") as stream:
                stream.write(content)
        except FileExistsError:
            if launcher.read_bytes() != content:
                raise ValueError(f"Refusing to overwrite existing launcher: {launcher}") from None
    except (OSError, ValueError) as exc:
        print(f"[mw install-cli] {exc}", file=sys.stderr)
        return 1
    print(f"[mw install-cli] {launcher}")
    found = shutil.which("mw.cmd")
    if not found or pathlib.Path(found).resolve() != launcher.resolve():
        print(f"[mw install-cli] Put {directory} first on PATH, then open a new terminal.")
    return 0


_UE_FRAME_NEEDS_GENERATION = 3


def _ue_frame_counts(target: pathlib.Path) -> dict[str, int]:
    counts = {}
    for name, filename in (("terms", "terms.csv"), ("testcases", "testcase.csv"), ("gates", "gates.csv")):
        try:
            with (target / "agent" / filename).open(encoding="utf-8-sig", newline="") as stream:
                counts[name] = sum(1 for _ in csv.DictReader(stream))
        except OSError:
            counts[name] = 0
    return counts


def _ue_frame_gaps(target: pathlib.Path) -> list[str]:
    """Why this install is not yet a spec package for the target plugin (empty = complete)."""
    agent = target / "agent"
    try:
        config = json.loads((agent / "module.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return ["缺少可解析的 agent/module.json"]
    roots = [str(root).strip("/\\") for root in config.get("source_roots") or []]

    def inside(path: str) -> bool:
        return any(path == root or path.startswith(root + "/") for root in roots)

    try:
        with (agent / "terms.csv").open(encoding="utf-8-sig", newline="") as stream:
            terms = list(csv.DictReader(stream))
    except OSError:
        terms = []
    gaps = []
    if not [term for term in terms if inside(term.get("path") or "")]:
        scope = ", ".join(roots) if roots else "(未配置 source_roots)"
        gaps.append(f"terms.csv 没有落在 {scope} 内的术语")
    counts = _ue_frame_counts(target)
    if counts["testcases"] == 0:
        gaps.append("testcase.csv 为空（已实现的 UE AutomationTest 尚未登记）")
    if counts["gates"] == 0:
        gaps.append("gates.csv 为空（没有可执行门禁）")
    if config.get("design_status") != "ready":
        gaps.append(f"agent/module.json 的 design_status 仍是 {config.get('design_status') or 'draft'}")
    try:
        first = (target / "DESIGN.md").read_text(encoding="utf-8-sig").splitlines()[0]
    except (OSError, IndexError):
        first = ""
    if not first or "（草稿）" in first:
        gaps.append("DESIGN.md 仍是模板草稿")
    return gaps


def _ue_frame_failed(stage: str, target: pathlib.Path, log_path: pathlib.Path) -> int:
    try:
        with log_path.open("rb") as log:
            log.seek(max(0, log_path.stat().st_size - 4000))
            tail = log.read().decode("utf-8", errors="replace").strip()
    except OSError:
        tail = ""
    print(f"{stage}失败：{target}\n完整日志：{log_path}\n{tail}")
    return 1


def _ue_frame_report(target: pathlib.Path, log_path: pathlib.Path, *, run_gate: bool) -> int:
    if run_gate:
        gate = target / "agent/gates/package_gate.py"
        with log_path.open("ab") as log:
            log.write("\n=== 规范门禁 ===\n".encode("utf-8"))
            log.flush()
            try:
                result = subprocess.run([sys.executable, "-X", "utf8", "-B", str(gate)], stdout=log, stderr=log)
            except OSError as exc:
                log.write(f"{exc}\n".encode("utf-8"))
                result = None
        if result is None or result.returncode:
            return _ue_frame_failed("规范门禁", target, log_path)
    gaps = _ue_frame_gaps(target)
    counts = _ue_frame_counts(target)
    if gaps:
        print(f"框架已安装：{target}")
        print("模块规范尚未针对该插件生成（不算安装成功）：")
        for gap in gaps:
            print(f"- {gap}")
        print("下一步：在 Pi 中重新运行 /mw ue-continue-develop-frame install 由 PM 依据源码生成；"
              "或在本模块按 agent/GUIDE.md 生成 agent/catalog.json 与 DESIGN.md，"
              "运行 catalog.py --write/--check 与 gates/package_gate.py 后用 verify 复核。")
        print(f"日志：{log_path}")
        return _UE_FRAME_NEEDS_GENERATION
    print(f"已安装并通过模块规范校验：{target}")
    print(f"terms {counts['terms']} 条 / testcase {counts['testcases']} 项 / gates {counts['gates']} 个；"
          f"人工审核入口 {target / 'agent/REVIEW.md'}")
    print(f"日志：{log_path}")
    return 0


def _ue_frame_target(project: pathlib.Path, module_arg: str | None) -> pathlib.Path:
    config = mw_common.load_target_config(project)
    if config["mode"] != "dual":
        raise ValueError(f"需要 dual 工作区；当前模式为 {config['mode']}")
    game = pathlib.Path(mw_common.workspace_root(config)).resolve()
    plugins = (game / "Plugins").resolve()
    if not game.is_dir() or not plugins.is_relative_to(game) or plugins == game:
        raise ValueError(f"无效的 Game/Plugins 目录：{plugins}")
    if not module_arg:
        raise ValueError("需要 --module 指定正在开发的插件目录（Game/Plugins 下的相对路径，如 Plugins/MyPlugin）")
    module = pathlib.Path(module_arg)
    target = (game / module).resolve()
    if module.anchor or not target.is_relative_to(plugins) or target == plugins:
        raise ValueError("--module 必须是 Game/Plugins 下的相对路径")
    if not target.is_dir():
        raise ValueError(f"插件目录不存在：{target}")
    if not any(target.glob("*.uplugin")):
        raise ValueError(f"目标不是 UE 插件（缺少 *.uplugin）：{target}")
    return target


def _ue_frame_log(project: pathlib.Path, prefix: str) -> pathlib.Path:
    logs = project / ".mw" / "ue-continue-develop-frame"
    logs.mkdir(parents=True, exist_ok=True)
    return pathlib.Path(tempfile.mkdtemp(prefix=prefix, dir=logs)) / "run.log"


def cmd_ue_continue_develop_frame(args: argparse.Namespace) -> int:
    if args.frame_action == "verify":
        return cmd_ue_continue_develop_frame_verify(args)
    return cmd_ue_continue_develop_frame_install(args)


def cmd_ue_continue_develop_frame_install(args: argparse.Namespace) -> int:
    try:
        project, _ = mw_common.resolve_control_root(args.project, require_control=False)
        target = _ue_frame_target(project, args.module)
        log_path = _ue_frame_log(project, "install-")
    except (OSError, ValueError, mw_common.ControlRootError, mw_common.TargetConfigError) as exc:
        print(f"[mw ue-continue-develop-frame] {exc}")
        return 2

    if (target / "agent").is_dir():
        print(f"已安装：{target}（不覆盖模块数据，仅校验）")
        return _ue_frame_report(target, log_path, run_gate=True)

    installer = _SCRIPT_DIR / "templates/ue-continue-develop-frame/install.py"
    source = "src" if (target / "src").is_dir() and not (target / "Source").is_dir() else "Source"
    install = [str(installer), "--target", str(target), "--name", args.name or target.name]
    for source_root in args.source_root or [source]:
        install.extend(("--source-root", source_root))
    stages = [("安装", install)]
    with log_path.open("wb") as log:
        for stage, argv in stages:
            log.write(f"\n=== {stage} ===\n".encode("utf-8"))
            log.flush()
            try:
                result = subprocess.run([sys.executable, "-X", "utf8", "-B", *argv], stdout=log, stderr=log)
            except OSError as exc:
                log.write(f"{exc}\n".encode("utf-8"))
                return _ue_frame_failed(stage, target, log_path)
            if result.returncode:
                return _ue_frame_failed(stage, target, log_path)
    return _ue_frame_report(target, log_path, run_gate=False)


def cmd_ue_continue_develop_frame_verify(args: argparse.Namespace) -> int:
    try:
        project, _ = mw_common.resolve_control_root(args.project, require_control=False)
        target = _ue_frame_target(project, args.module)
        log_path = _ue_frame_log(project, "verify-")
    except (OSError, ValueError, mw_common.ControlRootError, mw_common.TargetConfigError) as exc:
        print(f"[mw ue-continue-develop-frame] {exc}")
        return 2
    if not (target / "agent").is_dir():
        print(f"[mw ue-continue-develop-frame] 尚未安装框架：{target}")
        return 2
    return _ue_frame_report(target, log_path, run_gate=True)


def cmd_scope_review(args: argparse.Namespace) -> int:
    """Refresh the frozen sha256 of ONE already-approved card (mw-card-freeze-repair-chain).

    The human write face for `scope_review.refresh_card`: no approval is created,
    the goal/plan hashes must still be current, and only one hash changes.
    """
    import scope_review

    project = pathlib.Path(args.project).resolve()
    try:
        if scope_review.KEY.fullmatch(args.key) is None or args.key.endswith("."):
            raise ValueError("invalid key for scope review")
        key_dir = project / ".agenticdoc" / args.key
        print(scope_review.refresh_card(key_dir, args.approve_card))
    except (OSError, ValueError) as exc:
        print(f"scope-review: {exc}", file=sys.stderr)
        return 1
    return 0


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Multi-Workers service manager")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    sub.add_parser("install-cli", help="Register the Windows mw command in the checkout bin directory")
    frame = sub.add_parser("ue-continue-develop-frame", help="Install the UE continuous development frame into an existing plugin")
    frame_sub = frame.add_subparsers(dest="frame_action", required=True)
    install = frame_sub.add_parser("install", help="Install the frame draft into an existing plugin and report spec gaps")
    install.add_argument("--project", default=".", metavar="DIR",
                         help="MW control workspace (defaults to the current directory)")
    install.add_argument("--module", metavar="PATH",
                         help="Existing plugin path relative to dual Game, e.g. Plugins/MyPlugin (required)")
    install.add_argument("--name", help="Module name (defaults to the target directory name)")
    install.add_argument("--source-root", action="append", metavar="PATH",
                         help="Module-relative source root (repeatable, defaults to Source or src)")
    verify = frame_sub.add_parser("verify", help="Re-check that terms/testcase/gates/DESIGN belong to this plugin")
    verify.add_argument("--project", default=".", metavar="DIR",
                        help="MW control workspace (defaults to the current directory)")
    verify.add_argument("--module", metavar="PATH",
                        help="Existing plugin path relative to dual Game, e.g. Plugins/MyPlugin (required)")

    pm_state_p = sub.add_parser("pm-state", help="Manage complete-SDD PM handoff state")
    pm_state_sub = pm_state_p.add_subparsers(required=True)
    pm_state.add_compact_arguments(pm_state_sub.add_parser(
        "compact", help="Preview or apply reversible PM handoff compaction",
    ))

    _add_serve_args(sub.add_parser("serve", help="Run in foreground"))
    _add_serve_args(sub.add_parser("start", help="Run in background"))

    for name in ("stop", "status"):
        p = sub.add_parser(name)
        p.add_argument("--project", required=True)

    # `--project` stays optional: a bare `mw stats` means the whole machine
    # (RQ4 2). The window runner no longer appends a control root, so
    # `/mw stats` is machine-level too; `--all-projects` states that explicitly.
    stats_p = sub.add_parser(
        "stats",
        help="Token and wall-clock usage over a time window (worker runs + PM sessions)",
    )
    stats_p.add_argument("--since", metavar="WINDOW",
                         help=f"Window to report: {_STATS_SINCE_HINT} (default: 7d, "
                              "with all-time key/project groups when neither bound is given)")
    stats_p.add_argument("--key", default=None, metavar="KEY",
                         help="Only runs owned by this key directory")
    stats_p.add_argument("--type", default=None, metavar="TYPE",
                         help="Only runs of this task type (coding / review / research / ...)")
    stats_p.add_argument("--model", default=None, metavar="MODEL",
                         help="Only usage whose provider/model contains this substring")
    stats_p.add_argument("--project", default=None, metavar="DIR",
                         help="Only this project (path or basename); omit for the whole machine")
    stats_p.add_argument("--all-projects", action="store_true",
                         help="Explicitly report every project on this machine (the default; "
                              "refused together with --project)")
    stats_p.add_argument("--source", default=None, choices=("worker", "pm"),
                         help="Only worker runs, or only PM window sessions")
    stats_p.add_argument("--json", action="store_true",
                         help="Emit the fixed JSON contract instead of the text brief")
    stats_p.add_argument("--until", default=None, metavar="WINDOW",
                         help="window upper bound (exclusive): 7d / 24h / 30m / "
                              "YYYY-MM-DD / YYYY-MM-DDTHH:MM (default: now)")
    stats_p.add_argument("--detail", action="store_true",
                         help="append the per-run table (key / task / type / model / tokens / wall)")
    stats_p.add_argument("--limit", type=int, default=20, metavar="N",
                         help="max runs in the detail table and JSON runs[] (0 = all, default 20)")
    stats_p.add_argument("--html", nargs="?", const="", default=None, metavar="PATH",
                         help="write a static HTML report (default: "
                              "<usage_dir>/reports/usage-YYYYMMDD-HHMMSS.html)")
    stats_p.add_argument("--no-open", action="store_true",
                         help="do not open the HTML report in the browser")

    doctor_p = sub.add_parser(
        "doctor",
        help="Full-chain diagnostic: service, proxy ports, logs, queue, credentials, bundle",
    )
    doctor_p.add_argument("--project", required=True)
    doctor_p.add_argument("--providers", default=None,
                          help="Path to providers.json (default: the mw package copy)")
    doctor_p.add_argument("--json", action="store_true", help="Emit the JSON report (used by /mw doctor)")
    doctor_p.add_argument("--fix", action="store_true", help="Auto-fix stale entries and stale PID files")
    doctor_p.add_argument("--stale-after", type=int, default=90, metavar="SEC",
                          help="Worker heartbeat staleness threshold in seconds (default: %(default)s, "
                               "in sync with the TS HEARTBEAT_STALE_MS constant)")
    doctor_p.add_argument("--worktree-scan-roots", default=None, metavar="DIR1;DIR2",
                          help="AC-009 opt-in domain (c): semicolon-separated roots to hunt for "
                               "<root>/<worktree>/node_modules junctions pointing back into this "
                               "repo (default: off; the registry and <repo>/node_modules domains "
                               "always run without this flag)")

    target_p = sub.add_parser(
        "target",
        help="Dual-workspace target config: set bootstrap fields, clear, or show the resolved view",
    )
    target_sub = target_p.add_subparsers(dest="target_action", required=True)
    target_set_p = target_sub.add_parser("set", help="Write bootstrap fields; mode becomes dual")
    target_set_p.add_argument("--project", required=True, help="Control workspace directory")
    target_set_p.add_argument("--game", required=True, metavar="DIR", help="Game root (UE project)")
    target_set_p.add_argument("--engine", default=None, metavar="DIR", help="Engine root (optional)")
    target_set_p.add_argument("--vcs", default=None, choices=("git", "p4", "none"),
                              help="Target VCS (informational, optional)")
    target_set_p.add_argument("--uproject", default=None, metavar="FILE",
                              help="Explicit .uproject (game-relative or absolute; default: unique discovery)")
    for action in ("clear", "show", "on", "off"):
        help_text = (
            "Remove dual config; explicit workspace configuration is required to dispatch" if action == "clear"
            else "Print the resolved config" if action == "show"
            else "Switch active mode to dual (v2 files; the dual block must exist)" if action == "on"
            else "Park dual mode: active → single, dual block kept (v2 files)"
        )
        p = target_sub.add_parser(action, help=help_text)
        p.add_argument("--project", required=True, help="Control workspace directory")

    target_skills_p = target_sub.add_parser("skills-sync", help="Sync the active dual project's skill copies")
    target_skills_p.add_argument("--project", required=True, help="Control workspace directory")

    target_vcs_p = target_sub.add_parser(
        "vcs", help="Show or update only the dual project's VCS mode (p4|git|none|local)"
    )
    target_vcs_p.add_argument("vcs_value", nargs="?", default=None, choices=("p4", "git", "none", "local"),
                              help="VCS mode to write (omit to show current VCS)")
    target_vcs_p.add_argument("--project", required=True, help="Control workspace directory")

    partition_p = sub.add_parser(
        "partition",
        help="Partition-workspace target config: split a big project into an independent partition dir",
    )
    partition_sub = partition_p.add_subparsers(dest="partition_action", required=True)
    partition_set_p = partition_sub.add_parser(
        "set", help="Configure + activate the partition block (migrates a v1 target.yml to v2)"
    )
    partition_set_p.add_argument("--project", required=True, help="Control workspace directory")
    partition_set_p.add_argument("--parent", default=None, metavar="DIR",
                                 help="Parent project root (required; extended writable workspace for the partition)")
    partition_set_p.add_argument("--partition", default=None, metavar="DIR",
                                 help="Independent partition directory = worker cwd (default: the control root)")
    partition_set_p.add_argument("--root", action="append", default=None, metavar="NAME=DIR",
                                 help="Named additional root (repeatable; name must match [A-Za-z0-9_-]+)")
    partition_set_p.add_argument("--vcs", default=None, choices=("git", "p4", "none"),
                                 help="Target VCS (informational, optional)")
    for action in ("show", "clear", "on", "off"):
        help_text = {
            "show": "Print the resolved partition view",
            "clear": "Remove the partition block (delete target.yml when no mode block remains)",
            "on": "Switch active mode to partition (v2 files; the partition block must exist)",
            "off": "Park partition mode: active → single, partition block kept (v2 files)",
        }[action]
        p = partition_sub.add_parser(action, help=help_text)
        p.add_argument("--project", required=True, help="Control workspace directory")

    thinking_p = sub.add_parser(
        "thinking", help="Worker thinking levels: show, set or clear defaults and role overrides",
    )
    thinking_p.add_argument("--project", default=".", help="Control project directory (default: current directory)")
    thinking_p.add_argument("--global", dest="global_scope", action="store_true",
                            help="Read/write user-global defaults (~/.mw/dispatch.yml)")
    thinking_sub = thinking_p.add_subparsers(dest="thinking_action")
    thinking_show_p = thinking_sub.add_parser("show", help="Print effective levels and their sources")
    thinking_set_p = thinking_sub.add_parser("set", help="Set the default or one worker role")
    thinking_set_p.add_argument("target", metavar="DEFAULT|ROLE")
    thinking_set_p.add_argument("level", metavar="LEVEL")
    thinking_clear_p = thinking_sub.add_parser("clear", help="Clear the default, one role, or all thinking settings")
    thinking_clear_p.add_argument("target", metavar="DEFAULT|ROLE|all")
    for thinking_leaf in (thinking_show_p, thinking_set_p, thinking_clear_p):
        thinking_leaf.add_argument("--project", default=argparse.SUPPRESS, help="Control project directory")
        thinking_leaf.add_argument("--global", dest="global_scope", action="store_true",
                                   default=argparse.SUPPRESS,
                                   help="Read/write user-global defaults (~/.mw/dispatch.yml)")

    model_p = sub.add_parser(
        "model",
        help="Configure dispatch model defaults, override priority and fallback chains",
    )
    model_p.add_argument("--global", dest="global_scope", action="store_true",
                         help="Read/write user-global defaults (~/.mw/dispatch.yml)")
    model_sub = model_p.add_subparsers(dest="model_action", required=True)
    model_set_p = model_sub.add_parser("set", help="Set a role default (e.g. mw model set review timi/glm-5.3-air)")
    model_set_p.add_argument("--project", help="Project directory (required unless --global)")
    model_set_p.add_argument("--global", dest="global_scope", action="store_true", default=argparse.SUPPRESS,
                             help="Write to user-global defaults (~/.mw/dispatch.yml)")
    model_set_p.add_argument("role", choices=mw_common.DISPATCH_ROLES, metavar="ROLE",
                             help=f"One of: {', '.join(mw_common.DISPATCH_ROLES)}")
    model_set_p.add_argument("value", metavar="PROVIDER/MODEL",
                             help="Model with provider prefix (e.g. timi/glm-5.3, claude/claude-sonnet-5, codex_cli/gpt-5.6-sol)")
    model_set_p.add_argument("--force", action="store_true",
                             help="Skip the image-capability check when setting the 'vision' role")
    model_clear_p = model_sub.add_parser("clear", help="Remove one role (or 'all')")
    model_clear_p.add_argument("--project", help="Project directory (required unless --global)")
    model_clear_p.add_argument("--global", dest="global_scope", action="store_true", default=argparse.SUPPRESS,
                               help="Edit user-global defaults (~/.mw/dispatch.yml)")
    model_clear_p.add_argument("role", metavar="ROLE|all",
                               help=f"One of: {', '.join(mw_common.DISPATCH_ROLES)} — or 'all'")
    model_show_p = model_sub.add_parser("show", help="Print the configured roles and the effective resolution")
    model_show_p.add_argument("--project", help="Project directory (required unless --global)")
    model_show_p.add_argument("--global", dest="global_scope", action="store_true", default=argparse.SUPPRESS,
                              help="Show user-global defaults (~/.mw/dispatch.yml)")
    model_strict_p = model_sub.add_parser("strict", help="Set whether worker role models override task models")
    model_strict_p.add_argument("--project", help="Project directory (required unless --global)")
    model_strict_p.add_argument("--global", dest="global_scope", action="store_true", default=argparse.SUPPRESS,
                                help="Edit user-global defaults (~/.mw/dispatch.yml)")
    model_strict_p.add_argument("value", choices=("on", "off"))
    model_setfb_p = model_sub.add_parser(
        "set-fallback",
        help="Set a task type's ordered fallback chain (1..4 models, tried in order once the primary exhausts)",
    )
    model_setfb_p.add_argument("--project", help="Project directory (required unless --global)")
    model_setfb_p.add_argument("--global", dest="global_scope", action="store_true", default=argparse.SUPPRESS,
                               help="Edit user-global defaults (~/.mw/dispatch.yml)")
    model_setfb_p.add_argument(
        "role",
        choices=sorted(mw_common.FALLBACK_TASK_TYPES),
        metavar="TASK_TYPE",
        help=f"Task type (not a role): {', '.join(sorted(mw_common.FALLBACK_TASK_TYPES))}",
    )
    model_setfb_p.add_argument(
        "value",
        metavar="PREFIX/MODEL[,PREFIX/MODEL...]",
        help="Comma-separated fallback chain, tried in order (e.g. timi/deepseek-v4.1-flash,zai/glm-5.3)",
    )
    model_clearfb_p = model_sub.add_parser(
        "clear-fallback",
        help="Remove a task type's fallback chain (drops the top-level block when it was the last one)",
    )
    model_clearfb_p.add_argument("--project", help="Project directory (required unless --global)")
    model_clearfb_p.add_argument("--global", dest="global_scope", action="store_true", default=argparse.SUPPRESS,
                                 help="Edit user-global defaults (~/.mw/dispatch.yml)")
    model_clearfb_p.add_argument(
        "role",
        choices=sorted(mw_common.FALLBACK_TASK_TYPES),
        metavar="TASK_TYPE",
        help=f"Task type: {', '.join(sorted(mw_common.FALLBACK_TASK_TYPES))}",
    )

    autopilot_p = sub.add_parser(
        "autopilot",
        help="Autopilot configuration (xkey verification channel)",
    )
    autopilot_sub = autopilot_p.add_subparsers(dest="autopilot_action", required=True)
    gates_p = autopilot_sub.add_parser(
        "gates",
        help="Read-only gate queue view (pending gates; --json = machine exit)",
    )
    gates_p.add_argument("--project", required=True, help="Project directory")
    gates_p.add_argument(
        "--json", action="store_true", dest="as_json",
        help="Emit the doctor gate segment as JSON (layer-C machine exit)",
    )
    answer_p = autopilot_sub.add_parser(
        "answer",
        help="Write one human gate answer (reject is destructive and needs --confirm-destructive)",
    )
    answer_p.add_argument("--project", required=True, help="Project directory")
    answer_p.add_argument("--gate-id", required=True, help="Gate id, e.g. gate-0001")
    answer_decision = answer_p.add_mutually_exclusive_group(required=True)
    answer_decision.add_argument("--approve", action="store_true", help="Approve the gate")
    answer_decision.add_argument(
        "--reject", action="store_true",
        help="Reject the gate (destructive; needs --confirm-destructive)",
    )
    answer_p.add_argument("--note", default=None, help="Single-line answer note")
    answer_p.add_argument(
        "--answered-by", default=None,
        help="Audit identity written to answered_by (default: mw-cli@host)",
    )
    answer_p.add_argument(
        "--confirm-destructive", action="store_true", dest="confirm_destructive",
        help="Second confirmation required to actually write a reject (AC-009)",
    )
    gate_p = autopilot_sub.add_parser(
        "gate",
        help="PM H01-H05 decision gate entry (prepare a trigger, consume its answer)",
    )
    gate_sub = gate_p.add_subparsers(dest="gate_action", required=True)
    gate_prepare_p = gate_sub.add_parser(
        "prepare", help="Bind one unresolved conductor trigger to the PM's prepared book")
    gate_prepare_p.add_argument("--project", required=True, help="Project directory")
    gate_prepare_p.add_argument("--key", required=True, help="The current claimed PM key")
    gate_prepare_p.add_argument("--trigger", required=True, help="Unresolved conductor gate id")
    gate_prepare_p.add_argument("--book", required=True, help="Prepared dp-gate-approve book JSON")
    gate_consume_p = gate_sub.add_parser(
        "consume", help="Apply one answered prepared gate through its real object adapter")
    gate_consume_p.add_argument("--project", required=True, help="Project directory")
    gate_consume_p.add_argument("--key", required=True, help="The current claimed PM key")
    gate_consume_p.add_argument("--gate-id", required=True, help="Answered prepared gate id")
    gate_consume_p.add_argument("--book", default=None,
                                help="Optional prepared book; must match the persisted submission")
    gate_run_p = gate_sub.add_parser(
        "run", help="Prepare, request one model answer and consume the bounded result")
    gate_run_p.add_argument("--project", required=True, help="Project directory")
    gate_run_p.add_argument("--key", required=True, help="The current claimed PM key")
    gate_run_p.add_argument("--trigger", required=True, help="Unresolved conductor gate id")
    gate_run_p.add_argument("--book", required=True, help="Prepared dp-gate-approve book JSON")
    family_p = autopilot_sub.add_parser(
        "family",
        help="PM H06/H07/H08 family entry (prepare/consume/run from a prepared book)")
    family_sub = family_p.add_subparsers(dest="family_action", required=True)
    for _name in ("prepare", "consume", "run"):
        _p = family_sub.add_parser(
            _name,
            help="Prepare the real family gate, consume it, or run both once")
        _p.add_argument("--project", required=True, help="Project directory")
        _p.add_argument("--key", required=True, help="The current claimed PM key")
        _p.add_argument(
            "--family", required=True,
            choices=("goal-adoption", "contract-refreeze", "cross-key-repair"),
            help="Family business entry")
        if _name == "consume":
            _p.add_argument("--gate-id", required=True, help="Answered family gate id")
            _p.add_argument("--book", default=None,
                            help="Optional prepared book; must match the persisted submission")
        else:
            _p.add_argument("--book", required=True, help="Prepared family book JSON")
    halted_p = autopilot_sub.add_parser(
        "halted-recovery",
        help="PM H11 halted-stage recovery (run a bounded recovery, read its view, consume one action)")
    halted_sub = halted_p.add_subparsers(dest="recovery_action", required=True)
    halted_run_p = halted_sub.add_parser(
        "run", help="Prepare the real stalled gate and run one bounded H11 recovery")
    halted_run_p.add_argument("--project", required=True, help="Project directory")
    halted_run_p.add_argument("--key", required=True, help="The current claimed PM key")
    halted_run_p.add_argument("--input", required=True, help="PM note/preparation JSON file")
    halted_view_p = halted_sub.add_parser(
        "view", help="Read the bounded recovery view without changing any object")
    halted_view_p.add_argument("--project", required=True, help="Project directory")
    halted_view_p.add_argument("--key", required=True, help="The current claimed PM key")
    halted_consume_p = halted_sub.add_parser(
        "consume", help="Record at most one bounded observation action for the current view")
    halted_consume_p.add_argument("--project", required=True, help="Project directory")
    halted_consume_p.add_argument("--key", required=True, help="The current claimed PM key")
    stage_material_p = autopilot_sub.add_parser(
        "stage-close-material",
        help="Submit the PM's CURRENT stage-close material (invalid/stale writes nothing)")
    stage_material_p.add_argument("--project", required=True, help="Project directory")
    stage_material_p.add_argument("--stage", type=int, required=True, help="Stage number")
    stage_material_p.add_argument("--key", required=True, help="The current claimed PM key")
    stage_material_p.add_argument("--input", required=True, help="Submission JSON file")
    contract_guard_p = autopilot_sub.add_parser(
        "contract-guard",
        help="Read-only G3 check: frozen AC/VC text vs answered approval records",
    )
    contract_guard_p.add_argument("--project", required=True, help="Project directory")
    contract_guard_p.add_argument(
        "--key", default=None,
        help="Single key (default: every key that carries a freeze sidecar)",
    )
    contract_guard_p.add_argument(
        "--json", action="store_true", dest="as_json",
        help="Emit the machine-readable verdict (stable sort, no timestamp)",
    )
    contract_freeze_p = autopilot_sub.add_parser(
        "contract-freeze",
        help="Explicitly write the G3 AC/VC anchor sidecar (--force re-freezes changes)",
    )
    contract_freeze_p.add_argument("--project", required=True, help="Project directory")
    contract_freeze_p.add_argument("--key", required=True, help="Key to anchor (one key only)")
    contract_freeze_p.add_argument(
        "--block", choices=("ac", "vc", "all"), default="all",
        help="Which acceptance block to freeze (default: all)",
    )
    contract_freeze_p.add_argument(
        "--force", action="store_true",
        help="Re-freeze a block whose text changed since it was frozen",
    )
    contract_freeze_p.add_argument(
        "--json", action="store_true", dest="as_json",
        help="Emit the machine-readable per-block receipt (stable sort)",
    )
    verify_p = autopilot_sub.add_parser(
        "verify", help="Per-project xkey verification command (set/show/clear)"
    )
    verify_sub = verify_p.add_subparsers(dest="verify_action", required=True)
    verify_set_p = verify_sub.add_parser(
        "set", help="Set the verification argv (dry-run validated under the config lock)"
    )
    verify_set_p.add_argument("--project", required=True, help="Project directory")
    verify_set_p.add_argument(
        "--timeout", type=int, default=None, metavar="SEC",
        help="Verification subprocess timeout in seconds (xkey_verify_timeout_s, >= 1)",
    )
    verify_set_p.add_argument(
        "argv", nargs=argparse.REMAINDER, metavar="ARGV",
        help="Verification argv after '--' (stored verbatim, no shell)",
    )
    verify_show_p = verify_sub.add_parser(
        "show", help="Print effective values, origins and the expanded argv/cwd"
    )
    verify_show_p.add_argument("--project", required=True, help="Project directory")
    verify_show_p.add_argument(
        "--json", action="store_true", dest="as_json", help="Emit machine-readable JSON"
    )
    verify_clear_p = verify_sub.add_parser(
        "clear", help="Remove the four xkey keys (never deletes the file)"
    )
    verify_clear_p.add_argument("--project", required=True, help="Project directory")

    review_split_p = sub.add_parser(
        "review-split",
        help="Review claim-splitting switch: print the effective mode or persist it "
             "(env MW_REVIEW_SPLIT > .mw/review-split.json > off)",
    )
    review_split_sub = review_split_p.add_subparsers(
        dest="review_split_action", required=True
    )
    review_split_status_p = review_split_sub.add_parser(
        "status", help="Print the effective mode + source (pure read: never writes)"
    )
    review_split_status_p.add_argument("--project", default=".", metavar="DIR",
                                       help="Project directory (default: current)")
    review_split_status_p.add_argument("--json", action="store_true", dest="as_json",
                                       help="Emit {mode,source,config_path,invalid_env,invalid}")
    review_split_set_p = review_split_sub.add_parser(
        "set", help="Persist a mode atomically (temp file + os.replace)"
    )
    review_split_set_p.add_argument("--project", default=".", metavar="DIR",
                                    help="Project directory (default: current)")
    review_split_set_p.add_argument(
        "mode", metavar="MODE",
        help=f"{' | '.join(_REVIEW_SPLIT_MODES)} (case-insensitive)",
    )

    init_p = sub.add_parser("init", help="Initialize project and install Extension + framework")
    init_p.add_argument("--project", required=True)
    init_p.add_argument("--no-framework", action="store_true",
                        help="Skip installing the AgenticTask framework (.claude/ + .agents/skills)")
    init_p.add_argument("--codex-scope", choices=("project", "user"), default="project",
                        help="Where to install the codex/pi skill (default: project-local .agents/skills)")
    init_p.add_argument("--sync-agentictask", default=None, metavar="SOURCE_DIR",
                        help="Install the framework from SOURCE_DIR, overriding automatic "
                             "source resolution (checkout framework repo > .tmp cache)")

    pull_p = sub.add_parser("pull-agentictask",
                            help="Clone/update the AgenticTask framework repo into the local .tmp clone")
    pull_p.add_argument("--from", dest="source", default=_DEFAULT_AGENTICTASK_REMOTE,
                        metavar="SOURCE",
                        help="Git URL to clone/update, or a local dir to copy (default: %(default)s)")
    pull_p.add_argument("--branch", default=_DEFAULT_AGENTICTASK_BRANCH,
                        help="Branch to clone/track (default: %(default)s)")
    pull_p.add_argument("--force", action="store_true",
                        help="git reset --hard to the remote branch, or replace a non-git cache")

    push_p = sub.add_parser("push-agentictask",
                            help="Commit+push local framework changes from the .tmp clone to its remote")
    push_p.add_argument("-m", "--message", default=None,
                        help="Commit message for uncommitted changes before pushing")
    push_p.add_argument("--branch", default=_DEFAULT_AGENTICTASK_BRANCH,
                        help="Branch to push (default: %(default)s)")

    setup_p = sub.add_parser("setup",
                             help="One-time machine bootstrap: clone framework + install extension globally")
    setup_p.add_argument("--from", dest="source", default=_DEFAULT_AGENTICTASK_REMOTE,
                         metavar="SOURCE",
                         help="Git URL to clone, or a local dir to copy (default: %(default)s)")
    setup_p.add_argument("--branch", default=_DEFAULT_AGENTICTASK_BRANCH,
                         help="Branch to clone/track (default: %(default)s)")
    setup_p.add_argument("--force", action="store_true", help="Refresh an existing clone (reset --hard)")
    setup_p.add_argument("--build", action="store_true",
                         help="Rebuild the extension bundle (bash-free) before installing")

    bootstrap_p = sub.add_parser(
        "bootstrap",
        help="Fresh-machine one-shot: prereqs → npm ci → build → link pi → setup → init → start → doctor",
    )
    bootstrap_p.add_argument("--project", default=None, metavar="DIR",
                             help="Project directory to init/start (default: this repo root)")
    bootstrap_p.add_argument("--from", dest="source", default=_DEFAULT_AGENTICTASK_REMOTE,
                             metavar="SOURCE",
                             help="AgenticTask framework source forwarded to setup "
                                  "(default: %(default)s)")
    bootstrap_p.add_argument("--branch", default=_DEFAULT_AGENTICTASK_BRANCH,
                             help="Framework branch to clone/track (default: %(default)s)")
    bootstrap_p.add_argument("--fast", action="store_true",
                             help="Skip npm install + repo build (credential-fix re-run; "
                                  "requires a previous full bootstrap)")
    bootstrap_p.add_argument("--no-start", dest="no_start", action="store_true",
                             help="Do not start the service (steps 1-6 + doctor only)")
    bootstrap_p.add_argument("--allow-dirty", dest="allow_dirty", action="store_true",
                             help="Run the root build despite uncommitted changes under packages/*/src")

    build_p = sub.add_parser("build",
                             help="Rebuild the extension bundle with esbuild (bash-free, cwd-independent)")
    build_p.add_argument("--install", action="store_true",
                         help="Also install the freshly built bundle into the global extensions dir")
    build_p.add_argument("--no-dist", dest="no_dist", action="store_true",
                         help="Skip rebuilding packages/coding-agent/dist (the npm-link pi runtime); "
                              "by default --install also rebuilds it")
    build_p.add_argument("--allow-dirty", dest="allow_dirty", action="store_true",
                         help="Install despite uncommitted changes under packages/coding-agent/src "
                              "(the artifacts may embed unreviewed source)")

    update_env_p = sub.add_parser(
        "update-env",
        help="Incremental self-check over the update anchors (UPDATE.md): bundle/dist/serve/"
             "framework propagation; --apply runs the safe fixes",
    )
    update_env_p.add_argument("--project", required=True)
    update_env_p.add_argument("--apply", action="store_true",
                              help="Execute the auto-fixable actions (build+install, cache pull, "
                                   "framework reinstall, serve restart) then re-check")
    update_env_p.add_argument("--json", action="store_true", help="Emit the JSON report")
    update_env_p.add_argument("--fetch", action="store_true",
                              help="git fetch origin in the framework cache + skill clone first "
                                   "(refresh the origin refs the behind/ahead counts use)")

    worktree_p = sub.add_parser(
        "worktree",
        help="Linked-worktree lifecycle with reparse-point safety: add (no junction "
             "by default), rm (six-step transaction; no step-skipping switch), "
             "list (registry + git worktree list merged view)",
    )
    worktree_sub = worktree_p.add_subparsers(dest="worktree_action", required=True)
    wt_add_p = worktree_sub.add_parser(
        "add",
        help="Create a detached linked worktree; --link-deps creates and registers "
             "the <path>/node_modules junction instead of installing dependencies",
    )
    wt_add_p.add_argument("path", metavar="PATH", help="Worktree path to create")
    wt_add_p.add_argument("--project", default=None, metavar="DIR",
                          help="Control workspace for the registry (default: this repo root)")
    wt_add_p.add_argument("--ref", default="HEAD", metavar="REF",
                          help="Commit-ish to check out (default: %(default)s)")
    wt_add_p.add_argument("--link-deps", dest="link_deps", action="store_true",
                          help="Junction <path>/node_modules -> <repo>/node_modules instead of "
                               "installing; the link is registered (AC-008)")
    wt_add_p.add_argument("--dry-run", dest="dry_run", action="store_true",
                          help="Print the plan and exit without writing anything")
    wt_add_p.add_argument("--json", action="store_true", help="Emit the machine-readable result")
    wt_rm_p = worktree_sub.add_parser(
        "rm",
        help="Remove a linked worktree via the fixed six-step transaction "
             "(enumerate, validate, unlink, recheck, remove, report); an abort "
             "preserves the scene and there is no --force/--continue switch",
    )
    wt_rm_p.add_argument("path", metavar="PATH", help="Linked worktree path to remove")
    wt_rm_p.add_argument("--project", default=None, metavar="DIR",
                         help="Control workspace for the registry (default: this repo root)")
    wt_rm_p.add_argument("--json", action="store_true", help="Emit the machine-readable six-step report")
    wt_list_p = worktree_sub.add_parser(
        "list", help="Read-only merged view: registry entries + git worktree list --porcelain")
    wt_list_p.add_argument("--project", default=None, metavar="DIR",
                           help="Control workspace for the registry (default: this repo root)")
    wt_list_p.add_argument("--json", action="store_true", help="Emit the merged view as JSON")

    deploy_p = sub.add_parser("ue-deploy", help="Review, freeze and execute a dual-workspace deployment")
    deploy_p.add_argument("deploy_action", choices=("diff", "plan", "history", "execute"))
    deploy_p.add_argument("--project", required=True, help="Control workspace directory")
    deploy_p.add_argument("--cl", default=None, help="Existing numbered P4 changelist to reuse (p4 mode only)")
    deploy_p.add_argument("--cl-desc", default=None,
                          help="Description for a newly created pending CL when --cl is omitted (p4 mode only)")
    deploy_p.add_argument("--branch", default=None, help="Expected git branch name (git mode only)")
    deploy_p.add_argument("--stage", action="store_true", default=None,
                          help="Stage deployed files with git add (git mode only; never commits)")
    deploy_p.add_argument("--toolchain", default=None, help="Configured toolchain command (frozen in plan)")
    deploy_p.add_argument("--plan", default=None, help="Frozen deployment plan id")
    deploy_p.add_argument("--reconcile-from", default=None, help="Successful deployment history id")
    deploy_p.add_argument("--limit", type=int, default=20, help="History row limit")
    deploy_p.add_argument("--stat", action="store_true", help="Only render the diff stat")
    deploy_p.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    ue_build_p = sub.add_parser(
        "ue-build",
        help="Dual-mode UE coalescing build queue (active + single next slot) with done receipts",
    )
    ue_build_sub = ue_build_p.add_subparsers(dest="build_action", required=True)
    ub_submit_p = ue_build_sub.add_parser("submit", help="Enqueue a build (starts active or coalesces into next)")
    ub_submit_p.add_argument("--project", required=True, help="Control workspace directory")
    ub_submit_p.add_argument("--key", required=True, help="Owning project key")
    ub_submit_p.add_argument("--toolchain", required=True, help="Configured toolchain.<NAME> command")
    ub_submit_p.add_argument("--args", default=None, help="Extra arguments forwarded to ue-toolchain run")
    ub_submit_p.add_argument("--timeout-sec", type=float, default=None, metavar="SECONDS",
                             help="Hard execution deadline (positive finite seconds) for this batch's whole "
                                  "process tree, forwarded to ue-toolchain run --timeout-sec. "
                                  "0/negative/NaN/Inf are rejected before anything is enqueued. "
                                  "Requests with a different deadline never share a queue slot")
    ub_submit_p.add_argument("--prepare", default=None, metavar="MODE",
                             help="Preparation-only intent. Always refused before the queue is "
                                  "resolved/created/mutated or a runner is spawned: no native "
                                  "UE5.9 preparation entry point is proven to bound its side "
                                  "effects, so it is never treated as a safe export")
    ub_submit_p.add_argument("--watch", action="append", default=[], help="Source file path(s) forwarded to ue-toolchain run --watch (deduped across coalesced batches)")
    ub_submit_p.add_argument("--no-spawn", action="store_true", help=argparse.SUPPRESS)
    ub_submit_p.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    ub_status_p = ue_build_sub.add_parser("status", help="Show active/next queue slots and recent done receipts")
    ub_status_p.add_argument("--project", required=True, help="Control workspace directory")
    ub_status_p.add_argument("--toolchain", required=True, help="Configured toolchain.<NAME> command")
    ub_status_p.add_argument("--key", default=None, help="Filter recent done receipts by key")
    ub_status_p.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    ub_wait_p = ue_build_sub.add_parser("wait", help="Wait for a queued build receipt by --key or --batch")
    ub_wait_p.add_argument("--project", required=True, help="Control workspace directory")
    ub_wait_p.add_argument("--toolchain", required=True, help="Configured toolchain.<NAME> command")
    ub_wait_p.add_argument("--key", default=None, help="Wait for the batch covering this key")
    ub_wait_p.add_argument("--batch", default=None, help="Wait for a specific batch_id")
    ub_wait_p.add_argument("--timeout", type=float, default=3600.0, help="Max wait seconds (default: 3600)")
    ub_wait_p.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    ub_run_p = ue_build_sub.add_parser("_run", help=argparse.SUPPRESS)
    ub_run_p.add_argument("--queue-dir", required=True, help=argparse.SUPPRESS)

    ue_verify_p = sub.add_parser(
        "ue-verify",
        help="Dual-mode UE verification runner (headless Automation Test + headed Editor Python driver)",
    )
    ue_verify_sub = ue_verify_p.add_subparsers(dest="verify_action", required=True)

    uv_status_p = ue_verify_sub.add_parser("status", help="Show physical-target verify slot, Editor process, and active build state")
    uv_status_p.add_argument("--project", required=True, help="Control workspace directory")
    uv_status_p.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    uv_auto_p = ue_verify_sub.add_parser("automation", help="Run headless UnrealEditor-Cmd Automation Tests with index.json parsing")
    uv_auto_p.add_argument("--project", required=True, help="Control workspace directory")
    uv_auto_p.add_argument("--filter", required=True, help="UE Automation test filter expression")
    uv_auto_p.add_argument("--out", required=True, help="Evidence output directory for this run")
    uv_auto_p.add_argument("--key", default=None, help="Owning project key (for --wait-build and lock metadata)")
    uv_auto_p.add_argument("--wait-build", default=None, help="Wait for mw ue-build receipt of this toolchain before running")
    uv_auto_p.add_argument("--build-batch", default=None, help="Specific ue-build batch_id to wait for")
    uv_auto_p.add_argument("--build-timeout", type=float, default=3600.0, help="Max seconds waiting for --wait-build")
    uv_auto_p.add_argument("--no-null-rhi", action="store_true", help="Omit -NullRHI (for rendering/GPU automation tests)")
    uv_auto_p.add_argument("--timeout", type=float, default=600.0, help="Max wall-clock test run seconds (default: 600)")
    uv_auto_p.add_argument("--idle-timeout", type=float, default=240.0, help="Kill if -abslog/stdout is silent for N seconds; 0 disables (default: 240)")
    uv_auto_p.add_argument("--watch", action="append", default=[], help="Source file path to hash before/after for drift detection")
    uv_auto_p.add_argument("--extra-args", default=None, help="Extra arguments appended to UnrealEditor-Cmd")
    uv_auto_p.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    uv_ed_p = ue_verify_sub.add_parser("editor", help="Run headed UnrealEditor.exe with -ExecCmds=PY <driver>, self-proof, and optional modal watchdog")
    uv_ed_p.add_argument("--project", required=True, help="Control workspace directory")
    uv_ed_p.add_argument("--driver", required=True, help="Python driver script path executed via -ExecCmds=PY")
    uv_ed_p.add_argument("--out", required=True, help="Evidence output directory for this run")
    uv_ed_p.add_argument("--key", default=None, help="Owning project key (for --wait-build and lock metadata)")
    uv_ed_p.add_argument("--wait-build", default=None, help="Wait for mw ue-build receipt of this toolchain before running")
    uv_ed_p.add_argument("--build-batch", default=None, help="Specific ue-build batch_id to wait for")
    uv_ed_p.add_argument("--build-timeout", type=float, default=3600.0, help="Max seconds waiting for --wait-build")
    uv_ed_p.add_argument("--modal-title", action="append", default=[], help="Exact Win32 modal dialog title to close via WM_CLOSE")
    uv_ed_p.add_argument("--expect-verify", action="append", default=[], help="Required log token/substring that must appear in run.log")
    uv_ed_p.add_argument("--timeout", type=float, default=900.0, help="Max wall-clock editor session seconds (default: 900)")
    uv_ed_p.add_argument("--idle-timeout", type=float, default=240.0, help="Kill if -abslog/stdout is silent for N seconds; 0 disables (default: 240)")
    uv_ed_p.add_argument("--watch", action="append", default=[], help="Source file path to hash before/after for drift detection")
    uv_ed_p.add_argument("--extra-args", default=None, help="Extra arguments appended to UnrealEditor.exe")
    uv_ed_p.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    toolchain_p = sub.add_parser(
        "ue-toolchain",
        help="Dual-mode UE toolchain discipline (practice guide; UE game dev: game repo + "
             "engine source repo, MSVC/UBT): run a configured command with evidence "
             "artifacts, discover UE build targets, EOL-normalized hashing",
    )
    toolchain_sub = toolchain_p.add_subparsers(dest="toolchain_action", required=True)
    tc_run_p = toolchain_sub.add_parser(
        "run",
        help="Execute toolchain.<name> from the control root; archives cmd.txt / run.log / "
             "exit.txt / errors.txt / meta.json under a fresh run dir. Error signatures "
             "(error C / LNK#### / 'error :') are the MSVC/UE set; the run-evidence "
             "discipline itself is toolchain-agnostic",
    )
    tc_run_p.add_argument("--project", required=True)
    tc_run_p.add_argument("name", metavar="NAME", help="toolchain.<NAME> command to run")
    tc_run_p.add_argument("--out", default=None, metavar="DIR",
                          help="Parent dir for the run dir (default: <control>/.mw/toolchain-runs; "
                               "point it at key evidence to archive the run)")
    tc_run_p.add_argument("--watch", action="append", default=None, metavar="PATH",
                          help="File hashed (EOL-normalized) before/after — drift proves someone "
                               "edited it while the command ran (repeatable)")
    tc_run_p.add_argument("--args", default=None, metavar="STR",
                          help="String appended verbatim to the rendered command. Use the equals "
                               "form (--args=\"-MaxParallelActions=16\") when the value starts "
                               "with '-' — argparse rejects it as an unknown flag otherwise")
    tc_run_p.add_argument("--timeout-sec", type=float, default=None, metavar="SECONDS",
                          help="Hard execution deadline (positive finite seconds) for the command's "
                               "whole process tree. On expiry the tree is killed and its exit "
                               "confirmed before the verdict is written (exit 124/timed_out). "
                               "Omit for the legacy unbounded run")
    tc_run_p.add_argument("--prepare", default=None, metavar="MODE",
                          help="Preparation-only intent. Always refused before the run dir is "
                               "created and before anything is spawned: no native UE5.9 "
                               "preparation entry point is proven to bound its side effects")
    tc_run_p.add_argument("--json", action="store_true", help="Also print meta.json to stdout")
    tc_targets_p = toolchain_sub.add_parser(
        "targets", help="List UE build target names from <game>/Source/*.Target.cs (read, never guess)")
    tc_targets_p.add_argument("--project", required=True)
    tc_hash_p = toolchain_sub.add_parser(
        "hash", help="EOL-normalized sha256 (freeze/drift checks that survive CRLF→LF flips)")
    tc_hash_p.add_argument("files", nargs="+", metavar="FILE")

    rag_p = sub.add_parser(
        "rag",
        help="RAG (MCP) knowledge-base config: list the merged server table, probe the "
             "enabled set, sync the mw-rag skill (explicit install - the pi session never writes it)",
    )
    rag_sub = rag_p.add_subparsers(dest="rag_action", required=True)
    rag_init_p = rag_sub.add_parser(
        "init", help="Zero-interaction template generator: write commented "
                     "rag-servers.yml / target.yml rag: / rag-roots.json examples")
    rag_init_p.add_argument("--project", required=True, help="Control workspace directory")
    rag_init_p.add_argument("--server", default=None, metavar="NAME",
                            help=f"Server name to template (default: {rag_templates.DEFAULT_SERVER})")
    rag_init_p.add_argument("--url", default=None, metavar="URL",
                            help=f"Example MCP url (default: {rag_templates.DEFAULT_MCP_URL})")
    rag_init_p.add_argument("--token-env", dest="token_env", default=None, metavar="VAR",
                            help="Example token env var NAME (default: "
                                 f"{rag_templates.DEFAULT_TOKEN_ENV})")
    rag_init_p.add_argument("--transport", choices=("mcp", "skill", "both"), default=None,
                            help="Which transport block stays active (default: mcp)")
    rag_init_p.add_argument("--enable", action="store_true",
                            help="Write enabled: [<server>] (and default_server) instead of enabled: []")
    rag_init_p.add_argument("--machine", action="store_true",
                            help="Also write the machine layer ~/.agents/rag-servers.yml")
    rag_init_p.add_argument("--only-machine", dest="only_machine", action="store_true",
                            help="Write only the machine layer (skip project files)")
    rag_init_p.add_argument("--no-roots", dest="no_roots", action="store_true",
                            help="Do not write <project>/.mw/rag-roots.json (then every citation "
                                 "audits as unverified)")
    rag_init_p.add_argument("--force", action="store_true",
                            help="Overwrite existing files; replace an existing rag: section in place")
    rag_init_p.add_argument("--dry-run", dest="dry_run", action="store_true",
                            help="Print the intended writes and exit without changing anything")
    rag_init_p.add_argument("--print", dest="print_templates", action="store_true",
                            help="Print the templates to stdout and exit without changing anything")
    rag_list_p = rag_sub.add_parser(
        "list", help="Merged per-field server table + origin annotations + enabled set")
    rag_list_p.add_argument("--project", required=True, help="Control workspace directory")
    rag_list_p.add_argument("--json", action="store_true", help="Emit the machine-readable config")
    rag_probe_p = rag_sub.add_parser(
        "probe", help="Probe each enabled server (5s each; diagnostics only — unreachable servers still "
                       "exit 0, a config error exits 1)")
    rag_probe_p.add_argument("--project", required=True, help="Control workspace directory")
    rag_probe_p.add_argument("--json", action="store_true", help="Emit the per-server probe results")
    rag_sync_p = rag_sub.add_parser(
        "sync", help="Install/remove <project>/.pi/skills/mw-rag.md (the only writer of that file)")
    rag_sync_p.add_argument("--project", required=True, help="Control workspace directory")
    rag_audit_p = rag_sub.add_parser(
        "audit", help="Read-only citation/require audit over <key>/rag/*.md and terminal "
                      "workers' output.md/trace.log (default: stdout only)")
    rag_audit_p.add_argument("--project", required=True, help="Control workspace directory")
    rag_audit_p.add_argument("--key", default=None,
                             help="Limit the scan to one AgenticTask key directory")
    rag_audit_p.add_argument("--json", action="store_true",
                             help="Emit the machine-readable audit report")
    rag_audit_p.add_argument("--out", default=None, metavar="FILE",
                             help="Write the JSON report to FILE (default: no file is written)")

    decide_p = sub.add_parser(
        "decide",
        help="Decision service: run a decision point, probe transports, show config, write config",
    )
    decide_sub = decide_p.add_subparsers(dest="decide_action", required=True)
    decide_sub.add_parser("capabilities", help="Report supported local decision request and diagnostic protocols")
    decide_prepare_p = decide_sub.add_parser("prepare", help="Advance or absorb a bounded preparation run")
    decide_prepare_p.add_argument("--project", default=".")
    decide_prepare_p.add_argument("--stdin", action="store_true", required=True)
    decide_run_p = decide_sub.add_parser(
        "run", help="Ask one decision point (JSON request on stdin or --request-file; state is never argv)"
    )
    decide_run_p.add_argument("--project", required=True, help="Project directory")
    decide_run_p.add_argument("--prepared-snapshot", help="Only send material matching this preview")
    draft_p = decide_sub.add_parser("draft", help="Inspect or repair local decision material without a model request")
    draft_p.add_argument("--project", required=True)
    draft_p.add_argument("--dp", required=True)
    decide_run_p.add_argument("--request-file", default=None, metavar="FILE",
                              help="JSON request file with 'state' and 'questions' (default: stdin)")
    decide_run_p.add_argument("--dp", default=None, metavar="NAME",
                              help="Registered decision point id; required when the request omits "
                                   "'questions' (a legacy request carrying 'questions' defaults to dp1)")
    decide_run_p.add_argument("--book", default=None, metavar="FILE",
                              help="Read state + decision_point from a decision book; the book is "
                                   "checked first and any failure refuses to send (zero HTTP)")
    decide_run_p.add_argument("--json", action="store_true", help="Emit compact machine-readable JSON")
    decide_run_p.add_argument(
        "dp_id",
        nargs="?",
        default=None,
        metavar="DP-ID",
        help="Registered decision point id (positional form of --dp)",
    )
    decide_run_p.add_argument(
        "--stdin",
        action="store_true",
        help="Read the local {material, meta} envelope from stdin (versioned record: "
        "record-start, logical_id/decision_id association, no duplicate send)",
    )
    decide_lifecycle_p = decide_sub.add_parser(
        "lifecycle",
        help="Record one consumed/executed/settled/signoff feedback fact (JSON on stdin)",
        description=(
            "Read {meta, decision_id, dp, stage, action?, outcome?, reason?, answer?, "
            "result?, evidence_path?, evidence_sha256?, event_id?} on stdin and call the "
            "single T02 lifecycle writer. Unknown fields/values are refused without "
            "echoing values. A received choice is only consumed; this command never "
            "executes or completes the decision."
        ),
        epilog=(
            "example:\n"
            "  echo '{\"meta\":{...},\"decision_id\":\"dp3-worker-clarify:<id>\","
            "\"dp\":\"dp3-worker-clarify\",\"stage\":\"consumed\"}' | "
            "mw decide lifecycle --project . --stdin --json\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    decide_lifecycle_p.add_argument("--project", required=True, help="Project directory")
    decide_lifecycle_p.add_argument(
        "--request-file", default=None, metavar="FILE", help="JSON request file (default: stdin)"
    )
    decide_lifecycle_p.add_argument(
        "--stdin", action="store_true", help="Read the request from stdin"
    )
    decide_lifecycle_p.add_argument("--json", action="store_true", help="Accepted (output is JSON)")
    decide_receipt_p = decide_sub.add_parser("receipt", help="Resume one PM receipt using the existing lifecycle ledger")
    decide_receipt_p.add_argument("--project", required=True, help="Project directory")
    decide_receipt_p.add_argument("--key", required=True, help="Key claimed by the calling PM")
    decide_receipt_p.add_argument("--stdin", action="store_true", required=True)
    decide_probe_p = decide_sub.add_parser(
        "probe", help="Probe candidate transports/endpoint shapes (diagnostic, never fails)"
    )
    decide_probe_p.add_argument("--project", required=True, help="Project directory")
    decide_probe_p.add_argument("--json", action="store_true", help="Emit the machine-readable probe matrix")
    decide_show_p = decide_sub.add_parser(
        "show", help="Print the effective config and the most recent evidence line"
    )
    decide_show_p.add_argument("--project", required=True, help="Project directory")
    decide_show_p.add_argument("--json", action="store_true", help="Emit the machine-readable config view")
    decide_set_p = decide_sub.add_parser(
        "set", help="Write .mw/decide.json atomically (pairs are KEY=VALUE; unknown keys are refused)"
    )
    decide_set_p.add_argument("--project", required=True, help="Project directory")
    decide_set_p.add_argument("pairs", nargs="*", metavar="KEY=VALUE",
                              help="Config updates, e.g. enabled=true points.dp1.enabled=true")
    decide_set_p.add_argument("--json", action="store_true", help="Emit the written config as JSON")

    decide_ask_p = decide_sub.add_parser(
        "ask",
        help="Submit one isolated human ask to the operator host, or read its result",
        description=(
            "Freeze one human-authored request (state + --noul/--choice/--score) to "
            "exact UTF-8 bytes and submit it to the registered operator host. The "
            "ordinary CLI never calls the model: the operator confirms the exact "
            "frozen bytes in that protected host, then --result <id> reads the "
            "original Ask shape (model/usage/latency_ms/answers). A missing host is "
            "reported with a concrete reason; there is no direct-send fallback and "
            "no --role/token/TTY value is treated as a human. This path never "
            "produces a decision_id, a sign-off, an authority or a business action."
        ),
        epilog=(
            "examples:\n"
            "  mw decide ask --state '提现失败3天' --noul urgent=是否紧急 \\\n"
            "      --choice dept=billing:支付,technical:技术 --score effort=小,中,大\n"
            "  mw decide ask --state-file ticket.txt --choice dept=billing,technical --json\n"
            "  mw decide ask --project . --result <32-hex-id> --json   # original Ask shape\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    decide_ask_p.add_argument("--project", default=".", help="Project directory (default: %(default)s)")
    decide_ask_p.add_argument("--result", default=None, metavar="PENDING-ID",
                              help="Read the result of one submitted ask (32-hex id); "
                                   "never sends to the model")
    decide_ask_p.add_argument("--state", default=None, metavar="TEXT|@FILE",
                              help="State to evaluate; '@<path>' reads that UTF-8 file "
                                   "(mutually exclusive with --state-file)")
    decide_ask_p.add_argument("--state-file", default=None, dest="state_file", metavar="FILE",
                              help="Read the state from FILE (UTF-8)")
    decide_ask_p.add_argument("--book", default=None, metavar="FILE",
                              help="Read the state (and context) from a decision book; the book is "
                                   "checked first and any failure refuses to send (zero HTTP)")
    decide_ask_p.add_argument("--noul", action="append", default=[], metavar="QID=TEXT",
                              help="Binary question: QID=TEXT (repeatable)")
    decide_ask_p.add_argument("--noul-criteria", action="append", default=[], dest="noul_criteria",
                              metavar="QID=true:TEXT;false:TEXT",
                              help="Optional noul criteria for a --noul question (repeatable)")
    decide_ask_p.add_argument("--choice", action="append", default=[],
                              metavar="QID=KEY[:TEXT][,KEY[:TEXT]...]",
                              help="Choice question: options in low->high order, TEXT optional "
                                   "(repeatable)")
    decide_ask_p.add_argument("--score", action="append", default=[],
                              metavar="QID=LOW,MID,HIGH",
                              help="Score question: 2..10 ordered levels (repeatable)")
    decide_ask_p.add_argument("--model", default=None, metavar="MODEL",
                              help="Decisions-class model (default: jev-latest / .mw/decide.json; "
                                   "an unknown value is sent as-is and reported by the server)")
    decide_ask_p.add_argument("--json", action="store_true",
                              help="Emit {model, usage, latency_ms, answers} as one JSON object")

    decide_book_p = decide_sub.add_parser(
        "book",
        help="Decision books: generate a skeleton from the registry / check one before sending",
        description=(
            "A decision book is the input file of the decide interface: "
            "{schema_version, decision_point, state, context?, notes}. `book new` generates "
            "the skeleton from decide_registry.json (key set and order come from the config), "
            "`book check` validates the closed key set, placeholders, context slots, evidence "
            "refs, the token/byte budget and credential-looking text. The checker only reports; "
            "it never fills a field in (exit 0 = all pass, 2 = any failure)."
        ),
        epilog=(
            "examples:\n"
            "  mw decide book new dp3-worker-clarify --out .agenticdoc/<key>/evidence/books/dp3.json\n"
            "  mw decide book check .agenticdoc/<key>/evidence/books/dp3.json --json\n"
            "  mw decide run --project . --book .agenticdoc/<key>/evidence/books/dp3.json\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    decide_book_sub = decide_book_p.add_subparsers(dest="book_action", required=True)
    decide_book_new_p = decide_book_sub.add_parser(
        "new", help="Print (or write with --out) the skeleton for one dp; no network, no repo scan"
    )
    decide_book_new_p.add_argument("dp", metavar="DP-ID", help="Registered decision point id")
    decide_book_new_p.add_argument("--out", default=None, metavar="FILE",
                                   help="Write the skeleton to FILE (default: print to stdout only)")
    decide_book_new_p.add_argument("--json", action="store_true",
                                   help="Emit one line of JSON (the book, or {dp,out,file_sha256,bytes} with --out)")
    decide_book_new_p.add_argument("--project", default=".", help="Project directory (default: %(default)s)")
    decide_book_check_p = decide_book_sub.add_parser(
        "check", help="Validate a decision book (report only; exit 2 on any failure)"
    )
    decide_book_check_p.add_argument("file", metavar="FILE",
                                     help="Book file (a {'books': {...}} bundle is checked book by book)")
    decide_book_check_p.add_argument("--json", action="store_true",
                                     help="Emit {path, sha256, ok, books[], issues[]}")
    decide_book_check_p.add_argument("--project", default=".",
                                     help="Project directory: budget gates + evidence path anchor (default: %(default)s)")

    decide_report_p = decide_sub.add_parser(
        "report",
        help="Fold decisions.jsonl into a phase review (human table / --json; never gates)",
    )
    decide_report_p.add_argument("--project", default=".", help="Project directory (default: %(default)s)")
    decide_report_p.add_argument("--key", default=None,
                                help="Only rows of this key (required with --write)")
    decide_report_p.add_argument("--phase", default="final", metavar="PHASE",
                                help="Phase named in decision-review-<phase>-<ts>.md (default: %(default)s)")
    decide_report_p.add_argument("--write", action="store_true",
                                help="Write .agenticdoc/<key>/evidence/review/decision-review-<phase>-<yyyymmdd-hhmm>.md")
    decide_report_p.add_argument("--json", action="store_true",
                                help="Emit the machine-readable metrics (fold counts, ratios, Wilson lower bound)")

    decide_sign_p = decide_sub.add_parser(
        "sign",
        help="Sign off this key: print the decision summary, then write evidence/review/sign-final.md",
        description=(
            "Three faces. Validator (`--validate <file>`): read-only typed "
            "validate_key_signoff over {material, current_evidence, "
            "expected_logical_id?, expected_snapshot?}; exit 0 only for a current "
            "active finalize whose matter/evidence/record match. Versioned "
            "(`<key> --stdin`): read the PM's dp-sign-key {material, meta} "
            "envelope (delivery_goal / actual_completion / verification_evidence "
            "/ unfinished_impact), snapshot it with the archive hash, and ask "
            "dp-sign-key for finalize|continue|user-confirm. finalize writes the "
            "valid <key>/evidence/review/sign-final.md atomically (fsync + "
            "replace, logical_id + snapshot, no second approval); "
            "continue/user-confirm hand off to PM with zero sign-off writes. The "
            "decision model is the only authority; signoff=disable never signs; "
            "--dry-run is a zero-write pre-judge; --retry-write only retries the "
            "file write of a persisted logical_id (zero new model calls)."
        ),
        epilog=(
            "examples:\n"
            "  mw decide sign <key> --project . --stdin --json < envelope.json\n"
            "  mw decide sign <key> --project . --validate validator-input.json --json\n"
            "  mw decide sign <key> --project . --retry-write <logical-id> --json\n"
            "  mw decide sign --project .agenticdoc/<key>            # legacy archive face\n"
            "  mw decide sign --project .agenticdoc/<key> --dry-run --json  # verdicts only, no write\n"
            "  mw decide sign --project . --disable                  # opt out of signing\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    decide_sign_p.add_argument("--project", default=".", help="Project directory (default: %(default)s)")
    decide_sign_p.add_argument("--prepared-snapshot", help="Only send material matching this preview")
    decide_sign_p.add_argument(
        "key_pos",
        nargs="?",
        default=None,
        metavar="KEY",
        help="AgenticTask key (positional form of --key)",
    )
    decide_sign_p.add_argument("--key", default=None,
                               help="AgenticTask key (default: the project dir name when it sits under .agenticdoc)")
    decide_sign_p.add_argument("--for-done", action="store_true",
                               help="Reuse current independent closure evidence for the default PM Done gate")
    decide_sign_p.add_argument("--auto", action="store_true",
                               help="Set signoff=auto in .mw/decide.json (default) and exit; "
                                    "it persists the mode only, never signs")
    decide_sign_p.add_argument("--disable", action="store_true",
                               help="Set signoff=disable in .mw/decide.json: never sign, and the "
                                    "done gate stops requiring sign-final.md")
    decide_sign_p.add_argument("--reason", default=None, metavar="TEXT",
                               help="One-line reason recorded in the sign-off file")
    decide_sign_p.add_argument("--allow-empty", action="store_true", dest="allow_empty",
                               help="Allow conclusion=continue with N=0 (recorded as allow_empty: true)")
    decide_sign_p.add_argument("--dry-run", action="store_true", dest="dry_run",
                               help="Zero-write pre-judge: facts + verdicts (every conclusion's "
                                    "{ok, problems}), no decision-model call and no sign-off file")
    decide_sign_p.add_argument("--json", action="store_true",
                               help="Emit JSON: legacy {conclusion, ok, problems, verdicts, facts, path}; "
                                    "versioned {logical_id, decision_id, conclusion, signoff_status, "
                                    "feedback_status, signoff_path, snapshot_sha256, handoff}")
    decide_sign_p.add_argument(
        "--validate",
        default=None,
        metavar="FILE",
        help="Read-only typed validator: FILE is {material, current_evidence, "
        "expected_logical_id?, expected_snapshot?}; prints the typed JSON result, "
        "writes nothing and never calls the model",
    )
    decide_sign_p.add_argument(
        "--stdin",
        action="store_true",
        help="Read the PM's dp-sign-key {material, meta} envelope from stdin: finalize "
        "writes the valid sign-off file directly (no second approval), "
        "continue/user-confirm hand off to PM with zero sign-off writes",
    )
    decide_sign_p.add_argument(
        "--retry-write",
        dest="retry_write",
        default=None,
        metavar="LOGICAL-ID",
        help="Retry only the sign-off file write of a persisted logical_id (zero new "
        "model calls; the material/evidence snapshot must be unchanged)",
    )

    decide_dp_p = decide_sub.add_parser(
        "dp",
        help="Decision-point table: list/show/on/off/set/refresh/check/apply/export (human write face)",
    )
    dp_sub = decide_dp_p.add_subparsers(dest="dp_action", required=True)

    def _dp_project(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--project", default=".", help="Project directory (default: %(default)s)")

    dp_list_p = dp_sub.add_parser(
        "list", help="List all dps: id/tier/enabled/mode/source/orphaned/P0-ON"
    )
    _dp_project(dp_list_p)
    dp_list_p.add_argument("--json", action="store_true", help="Emit the machine-readable table view")
    dp_show_p = dp_sub.add_parser("show", help="One dp: effective config + the last N archive rows")
    _dp_project(dp_show_p)
    dp_show_p.add_argument("dp", help="Decision point id")
    dp_show_p.add_argument("--rows", type=int, default=5, metavar="N",
                           help="How many archive rows to show (default: %(default)s)")
    dp_show_p.add_argument("--json", action="store_true", help="Emit the machine-readable detail")
    dp_on_p = dp_sub.add_parser("on", help="Enable one dp (P0 needs --i-understand-p0)")
    _dp_project(dp_on_p)
    dp_on_p.add_argument("dp", help="Decision point id")
    dp_on_p.add_argument("--i-understand-p0", action="store_true", dest="i_understand_p0",
                         help="Required to enable a P0 dp; without it nothing is written (exit 2)")
    dp_off_p = dp_sub.add_parser("off", help="Disable one dp")
    _dp_project(dp_off_p)
    dp_off_p.add_argument("dp", help="Decision point id")
    dp_set_p = dp_sub.add_parser("set", help="Update one dp row (tier|enabled|mode|note)")
    _dp_project(dp_set_p)
    dp_set_p.add_argument("dp", help="Decision point id")
    dp_set_p.add_argument("pairs", nargs="*", metavar="KEY=VALUE",
                          help="Row updates, e.g. mode=suggest note='trial phase'")
    dp_set_p.add_argument("--i-understand-p0", action="store_true", dest="i_understand_p0",
                         help="Required to set enabled=true on a P0 dp")
    dp_refresh_p = dp_sub.add_parser(
        "refresh", help="One-way merge registry -> table: add missing rows only (no-op when unchanged)"
    )
    _dp_project(dp_refresh_p)
    dp_refresh_p.add_argument("--json", action="store_true", help="Emit the added/kept/orphaned summary")
    dp_check_p = dp_sub.add_parser(
        "check", help="Table health: bad rows/orphans/tier conflicts (exit 0 clean / 1 warning / 2 error)"
    )
    _dp_project(dp_check_p)
    dp_check_p.add_argument("--json", action="store_true", help="Emit the machine-readable issue list")
    dp_export_p = dp_sub.add_parser(
        "export",
        help="Export the registry as decide_registry.json (generated points + hand-maintained wiring)",
    )
    _dp_project(dp_export_p)
    dp_export_p.add_argument("--json", action="store_true",
                             help="Print the whole snapshot (points + wiring)")
    dp_export_p.add_argument("--write", action="store_true",
                             help=f"Rewrite the packaged {_DP_EXPORT_NAME}; the wiring section is kept")
    dp_verify_p = dp_sub.add_parser(
        "verify",
        help="Contract probe: every dp's config reaches decide + the wire body (offline; "
             "--live hits jev-latest)",
    )
    _dp_project(dp_verify_p)
    dp_verify_p.add_argument("--json", action="store_true",
                             help="Emit the machine-readable per-dp verdicts")
    dp_verify_p.add_argument("--live", action="store_true",
                             help="Send the same minimal state to the real jev-latest endpoint "
                                  "one dp at a time (exit 1 when any dp is unavailable)")
    dp_verify_p.add_argument("--dp", action="append", dest="dp_filter", metavar="ID",
                             help="Only verify ID (repeatable)")
    dp_apply_p = dp_sub.add_parser(
        "apply",
        help="Apply an evidence/review/sign-final.md sign-off (validated, atomic; refused in agent sessions)",
    )
    _dp_project(dp_apply_p)
    dp_apply_p.add_argument("sign_file", metavar="SIGN-FILE", help="Sign-off markdown file")

    decide_monitor_p = decide_sub.add_parser(
        "monitor",
        help="Open the local decision dashboard app window; `monitor status|stop` manage that instance",
        description=(
            "Ensure one project-local monitor instance (127.0.0.1, port 43170..43269), "
            "mint a single-use boot code and open a Chromium `--app=` window. `status` is a "
            "read-only authenticated health view; `stop` is the authenticated shutdown of "
            "that instance only. status/stop never start a service and fail non-zero when "
            "no instance is recorded or the control root is unknown."
        ),
    )
    decide_monitor_p.add_argument(
        "monitor_action",
        nargs="?",
        default="open",
        choices=_MONITOR_ACTIONS,
        help="open (default: ensure + window) | status (read-only) | stop (authenticated shutdown)",
    )
    decide_monitor_p.add_argument("--project", default=".", help="Project directory (default: %(default)s)")
    decide_monitor_p.add_argument(
        "--no-open",
        action="store_true",
        dest="no_open",
        help="Ensure the monitor but do not launch a browser window (prints the URL)",
    )
    decide_monitor_p.add_argument(
        "--json", action="store_true", help="Emit one machine-readable JSON object"
    )

    dispatch_p = sub.add_parser(
        "dispatch",
        help="Conductor dispatch helpers: `check` validates a decision-worker card offline "
             "(required items, dp required_state_fields, allow-send authority)",
    )
    dispatch_sub = dispatch_p.add_subparsers(dest="dispatch_action")
    dispatch_check_p = dispatch_sub.add_parser(
        "check",
        help="Validate a decision card / dp / book send authority (exit 0 clean / 2 refused)",
    )
    dispatch_check_p.add_argument("--card", metavar="FILE",
                                  help="Card markdown (e.g. tasks/W9-decision.md)")
    dispatch_check_p.add_argument("--dp", metavar="ID",
                                  help="Override/replace the card's dp (registry-only probe)")
    dispatch_check_p.add_argument("--book", metavar="FILE",
                                  help="Decision book the caller intends to SEND (refused when allow-send is no)")
    dispatch_check_p.add_argument("--json", action="store_true",
                                  help="Emit the machine-readable issue list")

    run_detached_p = sub.add_parser(
        "run-detached",
        help="Detached background command runner: spawn CMD in a hidden console "
             "with heartbeat + marker evidence (win32 flag contract, posix "
             "start_new_session)",
    )
    run_detached_p.add_argument("--cwd", default=None, metavar="DIR",
                                help="Working directory for the command (default: current)")
    run_detached_p.add_argument("--run-dir", default=None, metavar="DIR",
                                help="Evidence run dir (default: <cwd>/.mw/runs/run-<timestamp>; "
                                     "an existing dir gets a -N suffix)")
    run_detached_p.add_argument("--timeout-min", type=float, default=None, metavar="MIN",
                                help="Kill the command tree after MIN minutes (marker rc=124, "
                                     "timed_out=true; default: no timeout)")
    run_detached_p.add_argument("--heartbeat-s", type=float, default=5, metavar="SEC",
                                help="Heartbeat write interval in seconds (default: %(default)s)")
    run_detached_p.add_argument("argv", nargs=argparse.REMAINDER, metavar="CMD",
                                help="Command argv after '--' (stored verbatim, no shell)")

    scope_review_p = sub.add_parser(
        "scope-review",
        help="Refresh the frozen sha256 of one already-approved task card (human write face)",
    )
    scope_review_p.add_argument("--project", default=".", help="Project directory (default: %(default)s)")
    scope_review_p.add_argument("--key", required=True, help="AgenticTask key owning the card")
    scope_review_p.add_argument("--approve-card", required=True, metavar="REF",
                                help="Card reference under tasks/, e.g. tasks/T-005-independent-review.md")

    settings_p = sub.add_parser(
        "settings",
        help="Open local Web UI to edit global (~/.mw/dispatch.yml) and project dispatch settings",
    )
    settings_p.add_argument("--project", default=None, help="Optional project directory for project-level override tab")
    settings_p.add_argument("--scope", choices=("global", "project"), default="global",
                            help="Initial tab (default: global)")
    settings_p.add_argument("--port", type=int, default=0, help="Loopback port (default: 0 = ephemeral free port)")
    settings_p.add_argument("--no-open", action="store_true", help="Print URL without auto-opening browser")

    return parser.parse_args(argv)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "_run_supervisor":
        # Internal detached-runner supervisor. Never registered as an argparse
        # subcommand (stays out of --help); console_run's CLI spawns it as
        # `python mw.py _run_supervisor --run-dir D ... -- <cmd...>`.
        sys.exit(console_run.run_supervisor_entry(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "_decide_monitor_starter":
        # Internal monitor starter (T08a). Never in --help; `mw decide monitor`
        # spawns it detached so the service outlives the user's command.
        sys.exit(_monitor_starter_entry(sys.argv[2:]))
    args = _parse_args()
    dispatch = {
        "serve": cmd_serve,
        "start": cmd_start,
        "stop": cmd_stop,
        "status": cmd_status,
        "stats": cmd_stats,
        "review-split": cmd_review_split,
        "doctor": cmd_doctor,
        "decide": cmd_decide,
        "dispatch": cmd_dispatch,
        "target": cmd_target,
        "partition": cmd_partition,
        "model": cmd_model,
        "thinking": cmd_thinking,
        "settings": cmd_settings,
        "autopilot": cmd_autopilot,
        "init": cmd_init,
        "ue-continue-develop-frame": cmd_ue_continue_develop_frame,
        "install-cli": cmd_install_cli,
        "pull-agentictask": cmd_pull_agentictask,
        "push-agentictask": cmd_push_agentictask,
        "setup": cmd_setup,
        "build": cmd_build,
        "bootstrap": cmd_bootstrap,
        "update-env": cmd_update_env,
        "ue-toolchain": cmd_toolchain,
        "ue-deploy": cmd_ue_deploy,
        "ue-build": cmd_ue_build,
        "ue-verify": cmd_ue_verify,
        "worktree": cmd_worktree,
        "rag": cmd_rag,
        "scope-review": cmd_scope_review,
        "run-detached": console_run.cmd_run_detached,
        "pm-state": pm_state.cmd_compact,
    }
    sys.exit(dispatch[args.subcommand](args))
