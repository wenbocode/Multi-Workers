"""autopilot/conductor.py — autonomous orchestration loop skeleton
(goal-autopilot T-09, design §5.1 / D-101 / D-113 / D-114).

The conductor is the third child of ``mw serve`` (D-101): serve owns its
lifecycle (spawn when the project config enables autopilot, terminate when
disabled, respawn within 1s on death). This module is the loop itself.

Per-tick contract (§5.1, in order):

1. Append a ``beat`` timeline event — always, even when disabled/paused
   (AC-019 liveness: any 60s window must hold >= 12 beats).
2. Load the config (mtime-cached); ``enabled && not paused`` gates the rest.
3. goal.md mtime change detection against the startup baseline (D-102):
   a change halts orchestration and opens ONE ``goal-change`` gate; the halt
   holds until the gate is answered, then the baseline is refreshed.
4. ``orchestrate()`` — the per-key phase machine / stage lifecycle /
   EXECUTE loop. Stub in this task; T-10/T-11/T-12 fill it in.

Fault tolerance (§9): a tick never kills the loop — any uncaught exception
becomes a timeline ``config`` event and the next tick proceeds.

Locks (D-113): the conductor's own lock wrapper steals locks whose file is
older than 30s (every conductor lock hold is milliseconds, so an older file
means the holder died). TS-side lock protocol is untouched.

AC-005: this module never writes pm-state.md Phase fields and never writes
goal.md — goal.md is only ever stat()ed, and every phase transition goes
through advance.advance() → advance_phase.py.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import datetime
import hashlib
import json
import os
import pathlib
import re
import signal
import socket
import subprocess
import sys
import threading
import uuid
import time
from collections.abc import Callable, Mapping

# Script-mode bootstrap (same rationale as state.py / dispatch.py).
_PARENT = pathlib.Path(__file__).resolve().parent.parent
if str(_PARENT) not in sys.path:
    sys.path.insert(0, str(_PARENT))

import mw_common  # noqa: E402  (path bootstrapped above)
import codex_pm
import decision_lifecycle as lifecycle
import decision
import decision_blocked
import decision_points
import decision_policy
import decision_signoff_result
import decision_validity as validity
import decision_wire
import operator_authority

from autopilot import advance, audit_evidence, closure, config, contract_guard, dispatch, effective_config, evidence, gates, index_parallel, roadmap, state, task_graph, timeline, write_face  # noqa: E402
from autopilot import gate_effects, xkey

# ── Phase machine constants (T-10) ──────────────────────────────────────────

PHASES = ("spec", "design", "plan", "tasks", "execute", "verify", "done")
# Dependency-satisfaction set (design D-005 red line). `pending-review` is
# deliberately absent: a deferred review is NOT a verdict, so it must never
# unlock its dependents (`_deps_satisfied` -> dependent dispatch, and
# `_xkey_aggregate`'s owner-terminal check). Adding it here is the red line
# VC-D2-01/02/12 lock.
_DEP_SATISFIED = frozenset({"done", "closed-legacy"})

# Key-statuses the per-key dispatch loop must never run (§5.1, AC-027).
# `pending-review` (T-08 / D-005) joins the historical terminal tuple here:
# a deferred review is a non-terminal state whose key must not be re-dispatched
# (that was the design's #1 failure mode: continue burning tokens + writing
# source files while the human has not ruled).
_DISPATCH_SKIP_STATUSES = ("done", "stalled", "closed-legacy", "pending-review")

# The stage-closure terminal set (design D-005, `_stage_closure:629-631`).
# FROZEN: `pending-review` is deliberately NOT terminal — a stage with a
# deferred review must never close (that would seal unreviewed work into a
# closed stage). Named so the closure predicate and the deferred-review
# precondition share ONE definition.
_STAGE_TERMINAL_STATUSES = ("done", "closed-legacy")

# ── Re-attest + destructive-reject confirmation (AC-008 / AC-009, T-15) ─────

# A re-attest is a NEW gate (never a reopened one): the link back to the
# original judgement rides in the existing `context_refs` dimension, exactly
# like `loop` / `request_id` do for `_gate_open` (RQ-2 §6.3 B1). Schema stays
# untouched, no kind is added, and gate ids are never reused because
# `gates.create` allocates `max(existing)+1`.
REATTEST_REF_PREFIX = "reattest-of:"

# Key statuses an APPROVED re-attest may reopen. `done` is deliberately absent
# (a completed key must never be silently re-dispatched) and `running` needs no
# write. The set deliberately does NOT require `stalled`: leaving
# `closed-legacy` / `pending-review` is the whole point of the independent
# consumer (AC-008; the `_apply_stalled_*` siblings hard-require `stalled`).
_REATTEST_REOPEN_STATUSES = frozenset({"stalled", "closed-legacy", "pending-review"})

# AC-009 accurate consequence statement, replacing the "选错就废掉一个 key"
# overstatement: a rejected `stalled` gate writes `closed-legacy`, which is
# irreversible *inside the state machine*, not a lost key. Recovery = one
# manual `_roadmap.md` edit (one more when the stage is already closed); the
# cost is 无审计痕迹（key-level revert 不落 trace）+ 轮次不退（another round
# needs a fresh stall -> approve cycle).
REJECT_CONSEQUENCE_STATEMENT = (
    "状态机内不可逆；恢复 = 人工改 `_roadmap.md` 一行（stage 已 closed 时再改一行）；"
    "代价 = 无审计痕迹 + 轮次不退"
)

# ── Paths ─────────────────────────────────────────────────────────────────────

STALE_LOCK_AGE_SEC = 30.0


def conductor_pid_file(project_root: pathlib.Path) -> pathlib.Path:
    return pathlib.Path(project_root) / ".mw" / "conductor.pid"


def gates_dir(project_root: pathlib.Path) -> pathlib.Path:
    return pathlib.Path(project_root) / ".agenticdoc" / "_autopilot" / "gates"


def goal_path(project_root: pathlib.Path) -> pathlib.Path:
    """goal.md path — READ-ONLY for the conductor (AC-005: never written)."""
    return pathlib.Path(project_root) / ".agenticdoc" / "goal.md"


def goal_mtime_ns(project_root: pathlib.Path) -> int | None:
    """goal.md mtime in ns, or None when absent (the polling watermark)."""
    try:
        return os.stat(goal_path(project_root)).st_mtime_ns
    except OSError:
        return None


# ── Effective (layered) config ────────────────────────────────────────────────

def _load_effective_config(project_root: pathlib.Path) -> dict:
    """Layered effective config for the conductor (T-06, design D-003).

    Returns the complete 13-key view. The project layer is loaded through
    ``config.cached_load`` — the conductor's single config seam, kept
    monkeypatchable because the per-tick fault tolerance (and its regression
    test) relies on a raised ``ConfigError`` becoming a ``config`` timeline
    event — over the built-in defaults, and the four machine-overridable xkey
    keys resolved by :mod:`autopilot.effective_config` win wherever the machine
    layer is the origin (the project value is absent or empty). A hand-written
    partial project file therefore never KeyErrors a conductor read. Strictly
    read-only: no directory is ever created."""
    values = config.default_config()
    values.update(config.cached_load(project_root))
    effective = effective_config.load_effective(project_root)
    for key in effective_config.EFFECTIVE_KEYS:
        if effective.origins.get(key) == "machine":
            values[key] = effective.values[key]
    return values


# ── Locks (D-113) ─────────────────────────────────────────────────────────────


class ConductorLockHeld(RuntimeError):
    """A lock younger than the stale threshold is genuinely held — the
    operation that wanted it must defer to a later tick."""


def lock_file(project_root: pathlib.Path, name: str) -> pathlib.Path:
    """Named conductor lock: workers / gates / roadmap / key-{key}."""
    return pathlib.Path(project_root) / ".mw" / f"{name}.lock"


def acquire_conductor_lock(
    project_root: pathlib.Path,
    name: str,
    tl: timeline.Timeline,
    *,
    stale_after: float = STALE_LOCK_AGE_SEC,
) -> None:
    """Acquire ``.mw/{name}.lock`` with stale steal (D-113).

    Fast acquire first; on exhaustion the lock file's age decides: older than
    ``stale_after`` → the holder is dead (conductor holds are milliseconds) —
    steal it (unlink + re-acquire) and record a timeline ``config`` event;
    younger → :class:`ConductorLockHeld` (a live holder — defer, never
    clobber). The TS-side protocol is untouched; this recovery exists only
    on the conductor side."""
    path = lock_file(project_root, name)
    try:
        mw_common.acquire_lock(path, retries=4, base_delay=0.02)
        return
    except (RuntimeError, OSError):
        pass  # held (or transient) — age check decides
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:
        # Vanished between failure and stat — plain acquire.
        mw_common.acquire_lock(path)
        return
    if age > stale_after:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        tl.append("config", detail=f"stale {name}.lock stolen (age {age:.0f}s > {stale_after:.0f}s)")
        mw_common.acquire_lock(path)
        return
    raise ConductorLockHeld(f"{name}.lock held by a live holder (age {age:.0f}s)")


# ── Synthetic claim: conductor-owned keys (T-16 / AC-014 route ①) ─────────────
#
# The conductor becomes the owner of "has work but no live claim" keys by
# writing a synthetic claim id (`autopilot@<host>:<pid>`, mw_common's claim
# axis) through `autopilot.index_parallel` — the single claim-cell writer. This
# section owns the lifecycle only:
#   create  — key has undispatched work, its claim cell is free/stale/dead and
#             it is not held by a live human claim (never a `done` key);
#   renew   — one heartbeat per `SYNTHETIC_CLAIM_HEARTBEAT_SEC` moving the
#             row's `Updated` cell (idempotent: no event per beat);
#   recycle — the bound identity is gone: host mismatch, dead pid, or a
#             `serve.meta` whose pid (or `started_at_ms`) proves the serve
#             instance restarted. Never a wall-clock TTL, never a human claim.
# The claim pid is the SERVE pid when `.mw/serve.meta` (T-13) carries a live
# one, else the conductor's own pid, so the identity face decides validity.

#: Heartbeat/renewal period of a synthetic claim (seconds).
SYNTHETIC_CLAIM_HEARTBEAT_SEC = 60.0

#: Whitespace trimmed off an index status cell before comparison.
_TRIM_STATUS = " \t\n\v\f\r"

#: Process start of this conductor (module import ≈ process start). Used to
#: detect an orphaned conductor whose serve has already been replaced.
_PROCESS_STARTED_MS = int(time.time() * 1000)
_SERVE_START_SLACK_MS = 5000


def synthetic_claim_owner(project_root: pathlib.Path) -> tuple[str, int]:
    """``(host, pid)`` this conductor binds its synthetic claims to.

    The pid is the running serve's pid whenever the T-13 identity face
    (`.mw/serve.meta`) names a live one, so a serve restart (pid changes)
    invalidates every older claim deterministically. A missing/dead meta
    falls back to this process's pid — liveness alone then decides, which is
    still deterministic (a new conductor recycles claims of the old pid).
    """
    host = socket.gethostname()
    identity = mw_common.read_serve_identity(project_root)
    if identity is not None and mw_common._is_alive(identity["pid"]):
        return host, identity["pid"]
    return host, os.getpid()


def _serve_instance_replaced(project_root: pathlib.Path) -> bool:
    """True when `serve.meta` describes a serve instance younger than THIS
    conductor — this process is a leftover of an older serve and must neither
    create nor renew synthetic claims."""
    identity = mw_common.read_serve_identity(project_root)
    if identity is None:
        return False
    started = identity.get("started_at_ms") or 0
    return bool(started) and started > _PROCESS_STARTED_MS + _SERVE_START_SLACK_MS


def _foreign_synthetic_claim(claim_id: str) -> bool:
    """Is this a synthetic claim owned by ANOTHER host's conductor (T-22/R-5)?

    Mirrors the TS takeover guard's positive verdict
    (`pm/ui-bridge.ts::claimState`): only `synthetic.host === os.hostname()`
    is `held-conductor`; every other host falls through to `held-live`. A
    foreign synthetic claim is therefore a live holder for this conductor -
    never recycled, never overwritten, never dispatched over - so two hosts
    cannot both hold the same key through the synthetic-claim mechanism.
    """
    parsed = mw_common.parse_synthetic_claim(claim_id)
    if parsed is None:
        return False
    host, _pid = parsed
    return host != socket.gethostname()


def _synthetic_claim_stale(project_root: pathlib.Path, claim_id: str) -> bool:
    """A synthetic claim that this conductor instance must recycle.

    Deterministic (pid/serve identity), never a wall-clock guess:
      * unparseable / non-positive pid => stale;
      * a FOREIGN-host synthetic claim => NEVER stale: it is another machine's
        conductor holding the key, so R-5 treats it as a live holder this
        conductor must not recycle or overwrite (`_foreign_synthetic_claim`;
        the caller also short-circuits it before this check);
      * a bound pid different from this instance's identity pid (serve
        restarted, another conductor owns it) => stale;
      * a `serve.meta` whose pid is gone => the owning serve disappeared =>
        stale (claim creation is refused in that state too);
      * `serve.meta.started_at_ms` postdating this process => this conductor
        is an orphan of a replaced serve => its claims are stale.
    """
    parsed = mw_common.parse_synthetic_claim(claim_id)
    if parsed is None:
        return True
    if _foreign_synthetic_claim(claim_id):
        return False  # R-5: another host's live holder, never ours to recycle
    _host, pid = parsed
    if pid <= 0:
        return True
    identity = mw_common.read_serve_identity(project_root)
    if identity is not None and not mw_common._is_alive(identity["pid"]):
        return True
    exp_host, exp_pid = synthetic_claim_owner(project_root)
    if _host != exp_host or pid != exp_pid:
        return True
    if not mw_common._is_alive(pid):
        return True
    return _serve_instance_replaced(project_root)


def _human_claim_blocks_synthetic(claim_id: str) -> bool:
    """Is a NON-synthetic claim cell off limits for the conductor?

    Requirement 3 of the card: a human takeover wins immediately and must not
    be fought back. A live local human claim is untouchable; a foreign-host
    claim cannot be verified here and is therefore ALSO untouchable (the
    conductor-side dispatch doctrine treats a foreign host as dead, but
    stomping a remote window's claim is not what an unattended-run repair is
    allowed to do). Legacy/unparseable claim ids (F9) and a local claim whose
    pid is gone stay claimable — that is exactly the C-35 "stale owner" case.
    """
    trimmed = (claim_id or "").strip()
    if not trimmed or trimmed in mw_common.CLAIM_PLACEHOLDERS:
        return False
    if mw_common.is_synthetic_claim(trimmed):
        return False
    m = re.match(r"^([^:@]+):(\d+)$", trimmed)
    if m is None:
        return False  # legacy id: stale by the F9 rule
    host, pid_text = m.group(1), m.group(2)
    pid = int(pid_text)
    if pid <= 0:
        return False
    if host != socket.gethostname():
        return True  # unverifiable foreign holder: never stomp it
    return mw_common._is_alive(pid)


def _key_undispatched_work(
    project_root: pathlib.Path, key: str, queued: set[str]
) -> list[str]:
    """Task keys of `key` that exist on disk with no dispatch and no product.

    The C-35 discriminator, mirrored from the TS scan's T-24 narrowing:
      * already in `_workers.parallel` (any status) => dispatched, not work;
      * `output.md` present => terminal product, history (T-24);
      * `origin: conductor` => D-104, the conductor already owns that duty;
      * a usable `run.json` (T-20 `evaluateRunIdentity`: terminal OR active) =>
        it already ran, so it is never re-dispatched candidate work.
    A bare directory with only `task.md` is work; a key with none is idle in the
    C-35 sense and must stay skipped (card requirement 1/7⑥).
    """
    workers = pathlib.Path(project_root) / ".agenticdoc" / key / "workers"
    if not workers.is_dir():
        return []
    out: list[str] = []
    for task_md in sorted(workers.glob("*/task.md")):
        task_key = task_md.parent.name
        if task_key in queued:
            continue
        if (task_md.parent / "output.md").is_file():
            continue
        labels = state.parse_task_labels(task_md)
        if (labels.get("origin") or "").strip() == mw_common.WORKER_ORIGIN_CONDUCTOR:
            continue
        if mw_common.read_run_status(task_md.parent) is not None:
            continue
        out.append(task_key)
    return out


def synthetic_claims_allowed(project_root: pathlib.Path) -> bool:
    """May this conductor create/renew synthetic claims right now?

    Fail-closed on every unresolvable identity: a `serve.meta` naming a dead
    serve means the owner process disappeared (recycle-only), and a serve that
    started after this process means this conductor is an orphan of an older
    serve (never claim). No `serve.meta` at all (a manually started conductor)
    keeps the previous behaviour: this process's pid plus pid liveness decide.
    """
    identity = mw_common.read_serve_identity(project_root)
    if identity is not None and not mw_common._is_alive(identity["pid"]):
        return False
    return not _serve_instance_replaced(project_root)


def maintain_synthetic_claims(
    project_root: pathlib.Path,
    st: ConductorState,
    rows: list[dict[str, str]],
) -> str:
    """Recycle/renew/create the conductor's synthetic claims (T-16/AC-014).

    Runs every `orchestrate()` tick BEFORE the stage gate, so a stale claim is
    recycled even while no stage is running. Returns the claim id this
    instance owns ("" when it must not claim, e.g. an orphaned conductor), for
    callers that need to read key states without tripping on their own claim.
    Never raises: a locked read/write failure just leaves the next tick to
    retry.

    Three phases, in order — every one idempotent across ticks and restarts:
      1. recycle: a synthetic claim that is not this instance's (stale
         identity, or no instance may claim at all) is cleared, once;
      2. adopt/renew: our own claim on disk is adopted silently (a conductor
         restart must not re-announce it) and heartbeated when due;
      3. yield/create: an observed human takeover is traced once and never
         fought for; an ownerless key with undispatched work is claimed once.
    """
    project_root = pathlib.Path(project_root)
    index_rows = state.read_index(project_root)
    allowed = synthetic_claims_allowed(project_root)
    own_id = ""
    if allowed:
        host, pid = synthetic_claim_owner(project_root)
        own_id = mw_common.synthetic_claim_id(host, pid)
    queued = {row.get("task_key", "") for row in rows}

    for row in index_rows:
        key = row.get("key", "")
        if not key:
            continue
        claim = (row.get("claim_id") or "").strip()
        if not mw_common.is_synthetic_claim(claim):
            if key in st.synthetic_claims:
                # A human/legacy claim replaced ours: yield immediately, once.
                st.synthetic_claims.pop(key, None)
                st.synthetic_renewed.pop(key, None)
                _trace_human_hold(st, key, claim)
            continue
        if claim == own_id:
            # Our live claim: adopt silently and heartbeat only when due.
            st.synthetic_claims[key] = own_id
            due = time.monotonic() - st.synthetic_renewed.get(key, 0.0)
            if due >= SYNTHETIC_CLAIM_HEARTBEAT_SEC and index_parallel.set_claim(
                project_root, key, claim_id=own_id, updated=mw_common.iso_now()
            ):
                st.synthetic_renewed[key] = time.monotonic()
            continue
        if _foreign_synthetic_claim(claim):
            # R-5: another HOST's conductor owns this synthetic claim. It is a
            # live holder (TS `claimState` -> held-live), so this conductor
            # neither recycles nor overwrites it - not even when its own serve
            # is gone (`allowed` False). Phase 3 traces the hold.
            continue
        if not allowed or _synthetic_claim_stale(project_root, claim):
            if index_parallel.clear_claim(project_root, key):
                st.timeline.append(
                    "reconcile",
                    key=key,
                    detail=f"stale synthetic claim recycled: {claim}",
                )
            st.synthetic_claims.pop(key, None)
            st.synthetic_renewed.pop(key, None)
            row["claim_id"] = mw_common.CLAIM_PLACEHOLDERS[1]

    if not own_id:
        return ""

    for row in index_rows:
        key = row.get("key", "")
        if not key:
            continue
        claim = (row.get("claim_id") or "").strip()
        if claim == own_id:
            continue
        if (row.get("status", "") or "idle").strip(_TRIM_STATUS).lower() == "done":
            continue  # closed key: history, never a takeover target
        if _foreign_synthetic_claim(claim):
            work = _key_undispatched_work(project_root, key, queued)
            if work:
                _trace_foreign_synthetic_hold(st, key, claim, work=len(work))
            continue
        if _human_claim_blocks_synthetic(claim):
            work = _key_undispatched_work(project_root, key, queued)
            if work:
                _trace_human_hold(st, key, claim, work=len(work))
            continue
        work = _key_undispatched_work(project_root, key, queued)
        if not work:
            continue  # C-35's other half: idle without product stays skipped
        if index_parallel.set_claim(
            project_root, key, claim_id=own_id, status="active", updated=mw_common.iso_now()
        ):
            st.synthetic_claims[key] = own_id
            st.synthetic_renewed[key] = time.monotonic()
            previous = (
                ""
                if claim in mw_common.CLAIM_PLACEHOLDERS
                else f" (previous claim {claim} was not live)"
            )
            st.timeline.append(
                "reconcile",
                key=key,
                detail=(
                    f"synthetic claim {own_id} accepted for "
                    f"{len(work)} undispatched task(s){previous}"
                ),
            )
    return own_id


def _trace_human_hold(
    st: ConductorState, key: str, claim: str, *, work: int | None = None
) -> None:
    """One durable trace per (key, human claim) for a human-held key.

    Reuses the existing `skip` event name (no new vocabulary). The "yielded"
    and "withheld" wordings share one dedup slot: a key the conductor yielded
    to must not also announce that its claim was withheld.
    """
    if claim and st.synthetic_yielded.get(key) == claim:
        return
    if claim and st.synthetic_blocked.get(key) == claim:
        return
    if claim:
        st.synthetic_yielded[key] = claim
    if work is None:
        detail = f"synthetic claim yielded to human claim {claim or '(released)'}"
    else:
        detail = (
            f"synthetic claim withheld: {work} undispatched task(s), "
            f"key held by human claim {claim or '(released)'}"
        )
    st.timeline.append("skip", key=key, detail=detail)


def _trace_foreign_synthetic_hold(
    st: ConductorState, key: str, claim: str, *, work: int | None = None
) -> None:
    """One durable `skip` trace per (key, foreign synthetic claim) (R-5).

    Same event name and dedup slots as `_trace_human_hold` - a foreign
    conductor's synthetic claim is a live holder, so the local conductor must
    neither recycle nor overwrite it (nor dispatch over it in `orchestrate`).
    The wording names the holder class so a reader can tell it apart from a
    human hold, without inventing a new event name.
    """
    if claim and st.synthetic_yielded.get(key) == claim:
        return
    if claim and st.synthetic_blocked.get(key) == claim:
        return
    if claim:
        st.synthetic_yielded[key] = claim
    if work is None:
        detail = (
            "synthetic claim withheld: key held by foreign synthetic claim "
            f"{claim} (another host)"
        )
    else:
        detail = (
            f"synthetic claim withheld: {work} undispatched task(s), key held "
            f"by foreign synthetic claim {claim} (another host)"
        )
    st.timeline.append("skip", key=key, detail=detail)


# ── Tick ──────────────────────────────────────────────────────────────────────


class ConductorState:
    """Mutable per-process loop state (goal baseline + halt flag)."""

    def __init__(self, tl: timeline.Timeline, goal_baseline: int | None) -> None:
        self.timeline = tl
        self.goal_baseline = goal_baseline  # mtime_ns snapshot (D-102)
        self.goal_halted = False  # goal-change gate open
        # Last accepted text, for presentation-only changes during this loop.
        # Persisted gate/consumption proof is still required after a goal halt.
        self.goal_text: str | None = None
        # key -> claim_id already skip-notified (event spam control only;
        # the skip decision itself re-derives from files every tick)
        self.skipped_claims: dict[str, str] = {}
        # T-16/AC-014 synthetic claims held/seen this session (event dedup +
        # self-identification only — every decision re-derives from disk):
        #   synthetic_claims  key -> the synthetic claim id this session wrote
        #   synthetic_renewed key -> monotonic time of the last heartbeat write
        #   synthetic_yielded key -> human claim id already traced as a yield
        #   synthetic_blocked key -> human claim id already traced as a block
        self.synthetic_claims: dict[str, str] = {}
        self.synthetic_renewed: dict[str, float] = {}
        self.synthetic_yielded: dict[str, str] = {}
        self.synthetic_blocked: dict[str, str] = {}


def open_goal_change_gate(project_root: pathlib.Path) -> bool:
    """Is the recorded goal change unresolved, including a rejected adoption?"""
    goal_gates = [g for g in gates.enumerate(gates_dir(project_root)) if g.kind == "goal-change"]
    try:
        text = goal_path(project_root).read_text(encoding="utf-8")
    except FileNotFoundError:
        text = None
    return bool(goal_gates) and _goal_change_approval(project_root, goal_gates, text) is None


def _goal_gate_matches(project: pathlib.Path, gate: gates.Gate, text: str | None) -> bool:
    if text is None or not gate.goal_sha256_after:
        return False
    if hashlib.sha256(text.encode("utf-8")).hexdigest() == gate.goal_sha256_after:
        return True
    if gate.historical:
        return (gate.goal_diff or {}).get("after_semantic_version") == validity.semantic_version("prose", text).render()
    sidecar = _read_json_file(_prepared_gate_sidecar(project, gate.id))
    if not isinstance(sidecar, Mapping) or not _pm_sidecar_binding_ok(sidecar, gate):
        return False
    payload = sidecar.get("payload")
    after = payload.get("after_text") if isinstance(payload, Mapping) else None
    return (
        isinstance(after, str)
        and hashlib.sha256(after.encode("utf-8")).hexdigest() == gate.goal_sha256_after
        and validity.compare_dependency_values("prose", after, text).status in ("identical", "equivalent")
    )


def _goal_change_approval(
    project: pathlib.Path, goal_gates: list[gates.Gate], text: str | None,
) -> gates.Gate | None:
    """Read the latest goal judgement against the actual current goal.

    A typed gate needs the existing canonical H06 completion chain, not its
    legacy pending status or an applied flag. A later goal judgement cannot
    be bypassed by replaying an earlier approval. No gate/history is rewritten.
    """
    if not goal_gates or text is None:
        return None
    gate = goal_gates[-1]
    if gate.historical:
        if (gate.status == "approved" and gate.answered_at and gate.answered_by
                and not gate.answer_source and not gate.answered_by.startswith("conductor-auto:")
                and _goal_gate_matches(project, gate, text)):
            return gate
        return None
    if (gate.transport != "answered" or gate.business != "approve"
            or gate.effect != "applied" or not gate.key):
        return None
    adopted = contract_guard.adopted_goal_binding(project, gate.key)
    if adopted.state != "present" or adopted.decision_ref != gate.decision_ref:
        return None
    sidecar = _read_json_file(_prepared_gate_sidecar(project, gate.id))
    if (not isinstance(sidecar, Mapping) or not _pm_sidecar_binding_ok(sidecar, gate)
            or sidecar.get("family") != "goal-adoption"):
        return None
    payload = sidecar.get("payload")
    if not isinstance(payload, Mapping) or not isinstance(payload.get("after_text"), str):
        return None
    after = payload["after_text"]
    if hashlib.sha256(after.encode("utf-8")).hexdigest() != gate.goal_sha256_after:
        return None
    try:
        matter = _family_matter(project, "goal-adoption", payload)
    except gate_effects.GateBlocked:
        return None
    if matter.matter_key != gate.matter_ref or matter.substantive_version != gate.substantive_version:
        return None
    if validity.compare_dependency_values("prose", after, text).status in ("identical", "equivalent"):
        return gate
    return None


def orchestrate(project_root: pathlib.Path, st: ConductorState) -> None:
    """Gate consumption + stage lifecycle + per-key phase machine
    (T-10/T-11, design §5.1).

    Zero private state: every decision re-derives from files (roadmap /
    _index.parallel / _workers.parallel / gates / task.md labels) each tick
    (D-102). Phase transitions go ONLY through advance.advance() ->
    advance_phase.py (AC-005); goal.md is never written here."""
    project_root = pathlib.Path(project_root)
    cfg = _load_effective_config(project_root)

    # T-07 §5.1 F0: the automatic-decision pass runs BEFORE consumption so a
    # live answer written this tick is applied by the same tick's step F.
    # `off` makes this a no-op (today's behaviour, byte for byte).
    auto_decide_gates(project_root, st, cfg)
    # T26: collect answered prepared decision gates for their bound PM
    # consumer. An ordinary tick only surfaces them; it never answers or
    # consumes as the PM.
    collect_prepared_gates(project_root, st)
    # T26: consume the current bounded H11 view for keys this process really
    # owns. An ordinary tick never creates a recovery request or resumes a
    # halted stage; it only records one bounded observation action.
    consume_halted_recoveries(project_root, st)

    # §5.1 F: consume answered gates first — a corrupt answer file skips
    # the whole tick (policy per gates.enumerate docstring).
    if not _consume_answered_gates(project_root, st, cfg):
        return

    # §5.1 F2: orphan reconciliation.
    reconcile_orphans(project_root, st)

    rm_path = roadmap.roadmap_path(project_root)
    rows = mw_common.parse_workers_file(mw_common.workers_path(project_root))

    # T-16/AC-014: synthetic claim lifecycle BEFORE the stage gate, so a stale
    # claim is recycled (and an ownerless key taken over) even while no stage is
    # running. The returned id is this conductor's own claim: reading key states
    # with it keeps the conductor from skipping the keys it just took over.
    synthetic_claim_self_id = maintain_synthetic_claims(project_root, st, rows)

    if not rm_path.is_file():
        # No roadmap yet — dispatch the roadmap-writer (fresh proposal).
        _dispatch_roadmap_writer(project_root, st, rows, stage_number=1)
        return
    try:
        rm = roadmap.load_roadmap(rm_path)
    except roadmap.RoadmapError as exc:
        _emit_roadmap_failure(
            project_root, st, exc,
            context="dispatch: roadmap unreadable, tick skipped",
        )
        return
    _emit_roadmap_warnings(project_root, st, rm)
    # AC-010 (mw-dynamic-concurrency M-02): the key-layer dependency graph is
    # validated INSIDE the tick (today only CLI/doctor ran `validate_roadmap`),
    # so a dangling/cyclic/forward dependency becomes operator-visible instead
    # of a silent permanent lock. Observation only: no problem here suppresses
    # or authorizes a dispatch, so the fail-closed behaviour is unchanged. The
    # audit reuses the existing `config` event + alarm channel (never a new
    # event name) and is deduplicated per problem so a 4s tick cannot flood.
    _emit_roadmap_validation(project_root, st, rm)

    # §5.1 G: stage branch. No running stage → activation work only; a
    # running stage releases the per-key machine below.
    if not _stage_activation(project_root, st, rm, rows):
        return

    key_states = state.read_key_states(project_root, self_id=synthetic_claim_self_id)
    rounds = state.used_rounds(_all_workers_dirs(project_root))

    # Cross-stage views: key -> deps, key -> status, key -> stage number.
    deps_of: dict[str, tuple[str, ...]] = {}
    status_of: dict[str, str] = {}
    stage_of: dict[str, int] = {}
    for stage in rm.stages:
        for entry in stage.keys:
            deps_of[entry.key] = entry.depends_on
            stage_of[entry.key] = stage.number
        for k, s in stage.key_status.items():
            status_of[k] = s

    # Stalled keys whose stalled gate was approved → resume (AC-004/AC-013).
    _apply_stalled_approvals(project_root, st, status_of, stage_of)

    # Stalled keys whose stalled gate was rejected → closed-legacy (F7).
    _apply_stalled_rejections(project_root, st, status_of, stage_of)

    # T-08 / D-006: pending-review keys whose deferred-review gate was answered
    # walk resume/rework -> running. This is the ONLY legal reopen path, it
    # touches key-status only (never a stage status), and it can never produce
    # `done` or `closed-legacy`. Runs after the stalled handlers, which skip
    # `pending-review` keys by construction (they require status == "stalled").
    _apply_review_decisions(project_root, st, status_of, stage_of)

    # AC-008 / T-15: answered re-attest gates (a NEW gate carrying
    # `reattest-of:<id>` in `context_refs`) reopen the judgement independently
    # of the key's current status. Runs after the single-purpose consumers
    # above, which keep their own semantics; already-consumed gates are skipped.
    _apply_reattests(project_root, st, status_of, stage_of)

    # Cross-key red aggregation (xkey-repair-mechanism D-010): fold the below
    # rounds' handoff registrations into the ledger, mint tickets and raise
    # xkey-authorize gates. Placed after _apply_stalled_* (status_of is this
    # tick's final key-status view, needed to judge the owner key) and before
    # the dispatch loop (gates/tickets raised here are visible this tick).
    # AC-008: the whole mechanism is opt-in, so a disabled project runs the
    # exact same control flow it always did.
    if cfg.get("xkey_repair", False):
        _xkey_aggregate(project_root, st, status_of, cfg)
        # Same gate, after the aggregator: an approve consumed by step F above
        # is immediately visible. T-08 runs first and dispatches the proposal
        # worker for an approved ticket with no proposal on disk (exactly
        # once); once the proposal lands this stage is a no-op and T-06's stage
        # below takes over (an approved ticket with a proposal walks
        # applied→verified→closed this very tick, AC-005/006/007).
        _xkey_proposal_stage(project_root, st, rows, cfg)
        _xkey_apply_stage(project_root, st, status_of, cfg)

    in_flight_keys = {
        key
        for key in deps_of
        if any(
            _is_in_flight(row) and _row_belongs_to(row, key) for row in rows
        )
    }

    for stage in rm.stages:
        if stage.status != "running":
            continue
        # T-08 / D-005: deferred review is a closure PRECONDITION, not a
        # terminal state. A `pending-review` key makes `_stage_closure`
        # withhold the close gate; the batch review is pushed (and the 48h
        # deadline enforced) here, in the same tick, before the close
        # predicate is consulted and before the dispatch loop below, whose
        # skip set now contains `pending-review`.
        _process_deferred_reviews(project_root, st, stage, status_of, rows)
        # §5.1 I/J: all keys terminal → closure dossier + stage-close gate
        # (same tick; the per-key loop below is a no-op for terminal keys).
        _stage_closure(project_root, st, stage, rm_path, status_of, rows)
        for entry in stage.keys:
            key = entry.key
            if status_of.get(key) in _DISPATCH_SKIP_STATUSES:
                continue
            ks = key_states.get(key)
            claim = ks.claim if ks is not None else state.CLAIM_FREE
            claim_id = ks.claim_id if ks is not None else ""
            if claim == state.CLAIM_LIVE:
                if st.skipped_claims.get(key) != (ks.claim_id if ks else ""):
                    st.timeline.append(
                        "skip", key=key, detail=f"live foreign claim {ks.claim_id if ks else ''}"
                    )
                    st.skipped_claims[key] = ks.claim_id if ks else ""
                continue
            if _foreign_synthetic_claim(claim_id):
                # R-5: another host's conductor holds this key through its
                # synthetic claim. Treat it as a live holder and do not
                # dispatch over it; the claim cell is never rewritten. The
                # hold reuses the existing `skip` event/dedup slot.
                _trace_foreign_synthetic_hold(st, key, claim_id)
                continue
            if not _deps_satisfied(entry.depends_on, status_of):
                continue
            if key in in_flight_keys:
                continue  # wait for the in-flight worker
            if len(in_flight_keys) >= max(1, int(cfg["max_parallel_keys"])):
                continue  # parallel cap — key starts on a later tick
            if _advance_key(project_root, st, key, rows, rounds, cfg, rm_path):
                in_flight_keys.add(key)


# ── Gate consumption + stage lifecycle (T-11, §5.1/§5.3) ─────────────────────

def _iso_ts(value: object) -> datetime.datetime | None:
    """Parse an ISO-8601 timestamp from a timeline event or a gate field.

    ``Z`` is normalized before ``fromisoformat`` because that only accepts the
    designator on Python 3.11+, while this package's floor is 3.10 (the same
    reason ``mw_common._parse_heartbeat_ts`` normalizes it). Naive values are
    pinned to UTC so an offset-less writer cannot make the comparison below
    crash on an aware/naive mix. An unparseable value yields None."""
    if not isinstance(value, str) or not value:
        return None
    probe = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.datetime.fromisoformat(probe)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def _consumed_gate_ids(project_root: pathlib.Path) -> set[str]:
    """Gate ids whose answer the conductor already applied.

    Gate-field-first (design D-004): a gate carrying ``consumed_at`` is
    consumed — the record lives in the gate file, so it survives timeline
    rotation and cannot leak onto a later gate that reuses the same id after
    archival. Timeline ``gate-answered`` events stay a READ-ONLY fallback for
    gates answered before the field existed; this function never rewrites
    history.

    The fallback is keyed on the composite ``(id, created_at)``: an event can
    only have consumed a gate that already existed, so it matches a live file
    only when the event's ``ts`` is not before that file's ``created_at``.
    Gate ids are reused across archival (FM ``gates/`` max=10 while the
    archive holds ``gate-0004..6687``), so a stale event must not judge the
    new gate consumed — that would silently swallow the new answer."""
    ids: set[str] = set()
    by_id: dict[str, gates.Gate] = {}
    try:
        disk_gates = gates.enumerate(gates_dir(project_root))
    except gates.GateFormatError:
        disk_gates = []  # the caller's own enumerate raises the tick-skip
    for gate in disk_gates:
        by_id[gate.id] = gate
        if gate.consumed_at is not None:
            ids.add(gate.id)
    try:
        events = timeline.query_events(timeline.timeline_path(project_root)).events
    except OSError:
        return ids
    for ev in events:
        if ev.get("ev") != "gate-answered":
            continue
        m = re.match(r"(gate-\d+)\b", str(ev.get("detail", "")))
        if m is None:
            continue
        gate_id = m.group(1)
        if gate_id in ids:
            continue
        gate = by_id.get(gate_id)
        if gate is None:
            ids.add(gate_id)  # archived record: no live file to disambiguate
            continue
        event_ts = _iso_ts(ev.get("ts"))
        created_at = _iso_ts(gate.created_at)
        if event_ts is None or created_at is None or event_ts >= created_at:
            ids.add(gate_id)
    return ids


def _rewrite_gate_consumed(
    path: pathlib.Path, consumed_at: str, consumed_seq: int | None
) -> None:
    """Set ``consumed_at``/``consumed_seq`` in one gate file's frontmatter.

    Only those two lines are touched: every other byte — the human body and
    whatever line ending the file already used — is preserved, matching the
    ``gate-writer.ts`` answer contract so an answer and a consumption mark can
    never fight over the file. Fields absent from a v1 file are appended at
    the end of the frontmatter, so the record is added in place. The write is
    atomic (tmp + replace)."""
    with open(path, "r", encoding="utf-8", newline="") as fh:
        text = fh.read()
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(newline)
    if not lines or lines[0].strip() != "---":
        raise gates.GateFormatError(f"{path}: frontmatter must open with a '---' line")
    close = next(
        (i for i in range(1, len(lines)) if lines[i].strip() == "---"), None
    )
    if close is None:
        raise gates.GateFormatError(f"{path}: frontmatter never closes with a '---' line")
    replacements = {
        "consumed_at": consumed_at,
        "consumed_seq": "" if consumed_seq is None else str(consumed_seq),
    }
    for name, value in replacements.items():
        idx = next(
            (i for i in range(1, close) if lines[i].startswith(f"{name}:")), None
        )
        line = f"{name}: {value}"
        if idx is None:
            lines.insert(close, line)
            close += 1
        else:
            lines[idx] = line
    tmp = pathlib.Path(str(path) + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(newline.join(lines))
    tmp.replace(path)


def _mark_gate_consumed(
    project_root: pathlib.Path,
    st: ConductorState,
    gate: gates.Gate,
    seq: int | None,
) -> None:
    """Persist the consumption record into the gate file (design D-004).

    Called after the transition and its ``gate-answered`` event landed: the
    event remains the read-only fallback witness, the gate field becomes the
    durable carrier that outlives timeline rotation. Idempotent — a gate that
    already carries ``consumed_at`` is left byte-identical (no rewrite, no new
    event). A contended lock or a failed write is recorded as a ``config``
    event and leaves the timeline fallback to carry this tick."""
    if gate.consumed_at is not None:
        return
    try:
        acquire_conductor_lock(project_root, "gates", st.timeline)
    except ConductorLockHeld:
        st.timeline.append(
            "config", key=gate.key,
            detail=f"{gate.id} consumption record deferred (gates lock held)",
        )
        return
    try:
        _rewrite_gate_consumed(gate.path, _iso_now(), seq)
        # T-07: the `consumed` snapshot closes the answer window; its sha256
        # diff set is the drift witness the reconciliation barrier reads.
        snapshot_gate_consumed(project_root, gate)
    except (OSError, gates.GateFormatError) as exc:
        st.timeline.append(
            "config", key=gate.key,
            detail=f"{gate.id} consumption record write failed: {exc!r}",
        )
    finally:
        mw_common.release_lock(lock_file(project_root, "gates"))


def _consume_answered_gates(
    project_root: pathlib.Path, st: ConductorState, cfg: dict | None = None
) -> bool:
    """§5.1 F: apply answered-gate transitions. Returns False when a corrupt
    gate file forces a tick skip (timeline config event appended).

    Idempotent by file truth: a transition fires (gate-answered event) only
    when it actually changes the roadmap, so an answered gate is consumed
    exactly once across ticks and conductor restarts. stalled-reject is
    consumed by _apply_stalled_rejections (it owns the key-status rewrite);
    budget-exhausted / goal-change gates are polled, not transitioned.

    ``xkey`` answered-authorization gates are folded here too (D-010): step F
    runs before ``_apply_stalled_approvals/_apply_stalled_rejections``, which
    only understand ``stalled`` keys — routing an xkey approval through them
    would leave the ticket frozen forever. The branch is gated by
    ``cfg["xkey_repair"]`` so a disabled project never touches the module."""
    try:
        all_gates = gates.enumerate(gates_dir(project_root))
    except gates.GateFormatError as exc:
        st.timeline.append("config", detail=f"gate file corrupt, tick skipped: {exc}")
        return False
    rm_path = roadmap.roadmap_path(project_root)
    if not rm_path.is_file():
        return True  # nothing to transition yet
    consumed = _consumed_gate_ids(project_root)
    for gate in all_gates:
        if gate.status == "pending":
            continue
        if _legacy_auto_answer(gate):
            _record_legacy_auto_ignored(
                project_root, st, gate, "reply is historical, not a current release")
            continue
        if gate.kind == "xkey-authorize":
            if (cfg or {}).get("xkey_repair", False) and gate.id not in consumed:
                _consume_xkey_gate(project_root, st, gate)
            continue
        if gate.stage is None:
            continue
        if gate.id in consumed:
            continue  # answer already applied (timeline consumption record)
        if gate.kind == "stage-confirm" and gate.status == "approved":
            if _set_stage_status(project_root, st, rm_path, gate.stage, "running"):
                seq = st.timeline.append(
                    "gate-answered", stage=gate.stage,
                    detail=f"{gate.id} approved → stage {gate.stage} running",
                )
                _mark_gate_consumed(project_root, st, gate, seq)
        elif gate.kind == "stage-close":
            if gate.status == "approved":
                if _set_stage_status(project_root, st, rm_path, gate.stage, "closed"):
                    seq = st.timeline.append(
                        "gate-answered", stage=gate.stage,
                        detail=f"{gate.id} approved → stage {gate.stage} closed",
                    )
                    st.timeline.append(
                        "stage-close", stage=gate.stage,
                        detail=f"stage {gate.stage} closed ({gate.id} approved)",
                    )
                    _ensure_next_stage_gate(project_root, st, rm_path, gate.stage + 1)
                    _mark_gate_consumed(project_root, st, gate, seq)
            elif gate.status == "rejected":
                if _set_stage_status(project_root, st, rm_path, gate.stage, "halted"):
                    seq = st.timeline.append(
                        "gate-answered", stage=gate.stage,
                        detail=f"{gate.id} rejected → stage {gate.stage} halted",
                    )
                    _mark_gate_consumed(project_root, st, gate, seq)
    return True


# Stage-status monotonicity (T-01 D4, AC-028). Rank order is
# ``pending/approved(0) < running(1) < {closed, closed-human, halted}(2)``;
# the terminal family is absorbing (no regress / cross-convert / downgrade).
_STAGE_STATUS_RANK: dict[str, int] = {
    "pending": 0,
    "approved": 0,
    "running": 1,
    "closed": 2,
    "closed-human": 2,
    "halted": 2,
}
_STAGE_TERMINAL_RANK = 2


def _stage_transition_allowed(current: str, new: str) -> bool:
    """Pure monotonic predicate for stage-status writes (T-01 D4).

    A same-status write is a no-op and is handled before this predicate is
    consulted. A terminal stage may not regress, cross-convert, or be
    downgraded; an unknown status fails closed. A forward write within a rank
    is allowed (the conductor's three call sites only ever advance)."""
    cur_rank = _STAGE_STATUS_RANK.get(current)
    new_rank = _STAGE_STATUS_RANK.get(new)
    if cur_rank is None or new_rank is None:
        return False
    if cur_rank == _STAGE_TERMINAL_RANK:
        return False
    return new_rank >= cur_rank


def _record_stage_reopen_refused(
    project_root: pathlib.Path,
    st: ConductorState,
    stage_number: int,
    current: str,
    new: str,
) -> None:
    """Durable, deduplicated record of a refused stage-status write (D4).

    Derived from file truth like :func:`_consumed_gate_ids` — no new state
    file. The dedup composite is ``(stage, from, to)``: the event's stage
    field/key plus the detail string. The event's own timeline ``seq`` marks
    the refusal but is not part of the match (it changes on every append)."""
    detail = f"stage {stage_number} {current} → {new} refused (non-monotonic)"
    if _timeline_has_event(
        project_root, "stage-reopen-refused", str(stage_number), detail
    ):
        return
    st.timeline.append("stage-reopen-refused", stage=stage_number, detail=detail)


def _set_stage_status(
    project_root: pathlib.Path,
    st: ConductorState,
    rm_path: pathlib.Path,
    stage_number: int,
    new_status: str,
) -> bool:
    """Rewrite one stage status line under the roadmap lock. Idempotent;
    returns True only when the file actually changed. Non-monotonic writes
    (terminal regress / cross-convert / downgrade) are refused, leaving one
    deduplicated ``stage-reopen-refused`` event (T-01 D4); stage reopens stay
    a human roadmap edit."""
    try:
        rm = roadmap.load_roadmap(rm_path)
        stage = roadmap.stage_by_number(rm, stage_number)
        if stage is None or stage.status == new_status:
            return False
        if not _stage_transition_allowed(stage.status, new_status):
            _record_stage_reopen_refused(
                project_root, st, stage_number, stage.status, new_status
            )
            return False
        text = rm_path.read_text(encoding="utf-8")
        new_text = roadmap.update_stage_status(text, stage_number, new_status)
        if new_text == text:
            return False
        acquire_conductor_lock(project_root, "roadmap", st.timeline)
        try:
            rm_path.write_text(new_text, encoding="utf-8", newline="\n")
        finally:
            mw_common.release_lock(lock_file(project_root, "roadmap"))
        return True
    except (roadmap.RoadmapError, OSError) as exc:
        st.timeline.append("config", detail=f"stage status write failed: {exc!r}")
        return False


def _ensure_next_stage_gate(
    project_root: pathlib.Path,
    st: ConductorState,
    rm_path: pathlib.Path,
    stage_number: int,
) -> None:
    """After a stage closes, open the next stage's confirm gate (if that
    stage exists and is still pending)."""
    try:
        rm = roadmap.load_roadmap(rm_path)
    except roadmap.RoadmapError:
        return
    nxt = roadmap.stage_by_number(rm, stage_number)
    if nxt is None or nxt.status != "pending":
        return
    if _gate_open(project_root, "stage-confirm", stage=stage_number):
        return
    _create_gate(
        project_root, st, "stage-confirm",
        f"Stage {stage_number}（{len(nxt.keys)} 个 key，目标：{nxt.goal}）已就绪——"
        f"确认启动该 stage？approve=启动并开始派发；reject=要求重新提案",
        stage=stage_number, refs=[f"stage-{stage_number}"],
    )


def _stage_activation(
    project_root: pathlib.Path,
    st: ConductorState,
    rm: roadmap.Roadmap,
    rows: list[dict],
) -> bool:
    """§5.1 G: is a stage running? When none is, run activation work
    (roadmap-writer dispatch / stage-confirm gate) and report False — no
    per-key dispatch happens before a stage-confirm approval (AC-002)."""
    if any(s.status == "halted" for s in rm.stages):
        return False  # stage-close rejected — pause until a human edits the roadmap
    if any(s.status == "running" for s in rm.stages):
        return True
    target = next((s for s in rm.stages if s.status == "pending"), None)
    if target is None:
        return False  # all closed / empty roadmap — nothing to activate
    _activate_pending_stage(project_root, st, target, rows)
    return False


def _activate_pending_stage(
    project_root: pathlib.Path,
    st: ConductorState,
    stage: roadmap.RoadmapStage,
    rows: list[dict],
) -> None:
    """Activation work for the first pending stage (AC-024):

    - a rejection exists and the roadmap is OLDER than it → the current
      proposal was already rejected: re-propose via roadmap-writer (max 2
      proposals total; both spent → stop and wait for a human edit);
    - the roadmap is NEWER than the latest rejection (the writer revised it,
      or a human edited it) → it is a fresh proposal: ensure one pending
      stage-confirm gate for it;
    - no rejection yet → ensure one pending stage-confirm gate."""
    rejected = _latest_rejected_confirm(project_root, stage.number)
    if rejected is not None:
        rm_path = roadmap.roadmap_path(project_root)
        rm_newer = rm_path.stat().st_mtime_ns > rejected.path.stat().st_mtime_ns
        if not rm_newer:
            _dispatch_roadmap_writer(
                project_root, st, rows, stage_number=stage.number,
                rejected_note=rejected.note or "",
            )
            return
        # fresh (revised or hand-edited) roadmap awaits confirmation
        if _gate_open(project_root, "stage-confirm", stage=stage.number):
            return
        _create_stage_confirm_gate(project_root, st, stage)
        return
    if _gate_open(project_root, "stage-confirm", stage=stage.number):
        return  # awaiting the human
    _create_stage_confirm_gate(project_root, st, stage)


def _create_stage_confirm_gate(
    project_root: pathlib.Path, st: ConductorState, stage: roadmap.RoadmapStage
) -> None:
    _create_gate(
        project_root, st, "stage-confirm",
        f"Stage {stage.number}（{len(stage.keys)} 个 key，目标：{stage.goal}）提案已写入"
        f" _roadmap.md——确认启动该 stage？approve=启动并开始派发；reject=要求重新提案",
        stage=stage.number, refs=[f"stage-{stage.number}"],
    )


def _latest_rejected_confirm(
    project_root: pathlib.Path, stage_number: int
) -> gates.Gate | None:
    """Most recently answered rejected stage-confirm gate for this stage."""
    latest: gates.Gate | None = None
    for gate in gates.enumerate(gates_dir(project_root)):
        if (
            gate.kind == "stage-confirm"
            and gate.status == "rejected"
            and gate.stage == stage_number
            and (latest is None or gate.path.stat().st_mtime_ns > latest.path.stat().st_mtime_ns)
        ):
            latest = gate
    return latest


def _roadmap_writer_loop(stage_number: int) -> str:
    return f"roadmap:stage-{stage_number}"


def _dispatch_roadmap_writer(
    project_root: pathlib.Path,
    st: ConductorState,
    rows: list[dict],
    *,
    stage_number: int,
    rejected_note: str = "",
) -> None:
    """Dispatch the roadmap-writer for one stage proposal (D-105 input
    list: goal.md + memory trio when present + _index.parallel key list +
    embedded schema template; read_scope limited to .agenticdoc reads, the
    only write target is _roadmap.md).

    Bounded: at most 2 proposals per stage (loop rounds = distinct
    attempts) — a second rejection (or a second failed writer run) stops
    auto-proposal and waits for a human roadmap edit (AC-024)."""
    loop = _roadmap_writer_loop(stage_number)
    for info in state.scan_worker_tasks(project_root):
        if info.loop != loop or info.origin != "conductor":
            continue
        if _row_exists(rows, info.task_key) and any(
            r["task_key"] == info.task_key and _is_in_flight(r) for r in rows
        ):
            return  # proposal still in flight
    used = state.used_rounds(_all_workers_dirs(project_root)).get(loop, 0)
    if used >= 2:
        return  # both proposals spent — wait for a human roadmap edit
    replan_issues = dispatch.roadmap_replan_issues(used, rejected_note)
    if replan_issues:
        detail = "roadmap re-plan withheld: " + _one_line("; ".join(replan_issues), 300)
        if not _timeline_has_event(project_root, "config", "", detail):
            st.timeline.append("config", detail=detail)
        return
    attempt = used + 1
    # T26-H10 / VC-033: before a controlled re-plan publishes a new writer
    # (whose prompt whole-file rewrites the only `_roadmap.md`), persist the
    # current rejected proposal's immutable bytes at the producer/dispatch
    # boundary. A fresh first proposal (attempt==1) has no prior version to
    # preserve; a re-plan whose only old version is absent has no bytes to
    # lose. Any real capture failure (unreadable old proposal, an existing
    # snapshot with different bytes, or a write error) fails closed: no new
    # queue is published.
    prior_link = ""
    rm_path = roadmap.roadmap_path(project_root)
    if attempt >= 2 and rm_path.is_file():
        ok, archive_rel = dispatch.preserve_roadmap_prior(
            project_root, rm_path, stage_number, used,
        )
        if not ok:
            st.timeline.append(
                "config",
                detail="roadmap re-plan withheld: prior proposal archive failed",
            )
            return  # fail closed: never publish without preserved old bytes
        prior_link = _roadmap_prior_link(archive_rel, used, rejected_note)
    result = dispatch.dispatch(
        project_root, dispatch.SCRATCH_OWNER,
        f"roadmap-s{stage_number}-a{attempt}", "roadmap-writer",
        _roadmap_writer_prompt(project_root, stage_number, rejected_note, prior_link),
        loop=loop, attempt=attempt,
        read_scope=[".agenticdoc"],
        timeline=st.timeline,
    )
    if not result.ok:
        st.timeline.append(
            "config", detail=f"roadmap-writer dispatch refused: {result.reason}"
        )


def _roadmap_prior_link(archive_rel: str, prior_attempt: int, rejected_note: str) -> str:
    """H10/VC-033: link the new proposal/version to the archived old source,
    the exact rejection reason, and the old attempt. Rendered into the a2
    task.md prompt; the archived bytes and old records are never rewritten."""
    return (
        "\n## Prior proposal (immutable archive - do not rewrite)\n\n"
        f"- old source: the prior `.agenticdoc/_autopilot/_roadmap.md` "
        f"(attempt {prior_attempt}) was archived byte-for-byte at "
        f"`{archive_rel}`; read it for the full rejected proposal.\n"
        f"- prior rejection reason (verbatim): {rejected_note}\n"
        f"- link: this is the controlled re-plan's new version "
        f"(attempt {prior_attempt + 1}); it must reference the old source / "
        "rejection reason / old attempt above. Never rewrite the archive "
        "file or any old worker/round record.\n"
    )


def _roadmap_writer_prompt(
    project_root: pathlib.Path, stage_number: int, rejected_note: str,
    prior_link: str = "",
) -> str:
    """D-105 roadmap-writer input list rendered into the task prompt.

    ``prior_link`` (T26-H10/VC-033) is the immutable-archive reference for a
    controlled re-plan; empty for a fresh first proposal keeps the a1 render
    byte-for-byte unchanged."""
    goal = "(missing)"
    goal_file = goal_path(project_root)
    if goal_file.is_file():
        goal = goal_file.read_text(encoding="utf-8").strip()[:4000]
    key_states = state.read_key_states(project_root)
    key_rows = [
        f"- {ks.key} (phase {ks.phase})" for ks in key_states.values()
    ] or ["- (no existing keys)"]
    memory = []
    for name in ("spec.md", "design.md", "plan.md"):
        candidates = sorted(
            (pathlib.Path(project_root) / ".agenticdoc").glob(f"*/{name}")
        )
        for cand in candidates:
            memory.append(f"- {cand.relative_to(project_root)}")
    revision = ""
    if rejected_note is not None and rejected_note != "":
        revision = (
            f"\n## 前次提案被 reject\n\n人工备注：{rejected_note}\n"
            "请针对备注修订后重写整个 _roadmap.md。\n"
        )
    return (
        f"# Roadmap proposal: stage {stage_number}\n\n"
        f"## goal.md\n\n```\n{goal}\n```\n\n"
        "## 记忆三件套（存在时，自行 read）\n\n"
        + ("\n".join(memory) if memory else "- (none)")
        + "\n\n## _index.parallel 现存 key 清单\n\n"
        + "\n".join(key_rows)
        + "\n\n## roadmap schema 模板（严格遵守）\n\n```markdown\n"
        "# Roadmap\n"
        "> generated_at: <iso>\n"
        "> goal_mtime: <ms>\n\n"
        f"## Stage {stage_number}: <标题>\n"
        "> goal: <阶段目标>\n"
        "> status: pending\n"
        "> key-status: <key>=running, ...\n"
        "### Keys\n"
        "| key | role | depends_on |\n"
        "|-----|------|-----------|\n"
        "| <key> | <role> | - 或逗号分隔依赖 |\n"
        "```\n\n"
        "校验要求：每 stage ≥1 个 key、goal 非空、依赖指向同 stage 或前序 stage 的 key、"
        "key-status 的 key 集与 Keys 表一致。\n\n"
        "## 写入目标\n\n"
        "唯一写入目标：`.agenticdoc/_autopilot/_roadmap.md`（整个文件重写）。"
        "读取仅限 .agenticdoc 下。\n"
        + revision
        + prior_link
    )


def _stage_closure(
    project_root: pathlib.Path,
    st: ConductorState,
    stage: roadmap.RoadmapStage,
    rm_path: pathlib.Path,
    status_of: dict[str, str],
    rows: list[dict] | None = None,
) -> None:
    """§5.1 I→J: every key terminal (done / closed-legacy; a stalled key
    with a pending gate blocks closure — AC-024) → write the closure
    dossier and open the stage-close gate (AC-003, same tick).

    ``status_of`` is the tick's live cross-stage view — closed-legacy
    rewrites applied earlier in this same tick already count as terminal.

    T-08 closure precondition: a `pending-review` key is not terminal, so it
    blocks closure exactly like `stalled`; additionally, when ``rows`` is
    given (the orchestrator always passes them), a stage whose keys still have
    an in-flight worker row does not close — the file truth must say "no work
    in flight" as well as "all keys terminal". Direct callers that omit
    ``rows`` keep the pre-T-08 predicate (the existing unit tests)."""
    terminal = _STAGE_TERMINAL_STATUSES
    if any(status_of.get(e.key) not in terminal for e in stage.keys):
        return
    if rows is not None and any(
        _is_in_flight(row) and _row_belongs_to(row, e.key)
        for row in rows
        for e in stage.keys
    ):
        return  # an in-flight worker still owns a key of this stage
    # T-07 / D-008: reconciliation barrier, immediately before the new
    # stage-close transition. `claimed_done AND not bound_meets` is a dispute:
    # emit one deduplicated `evidence-reconciliation` event per key and refuse
    # to open the close gate. History is warn-only, never rolled back.
    if evidence_reconciliation_blocks(project_root, st, stage, status_of):
        return
    if _gate_open(project_root, "stage-close", stage=stage.number):
        return  # already awaiting the human
    stages_dir = project_root / ".agenticdoc" / "_autopilot" / "stages"
    dossier = stages_dir / f"stage-{stage.number}-close.md"
    if not dossier.is_file():
        try:
            stages_dir.mkdir(parents=True, exist_ok=True)
            dossier.write_text(
                _closure_dossier_md(project_root, stage),
                encoding="utf-8", newline="\n",
            )
        except OSError as exc:
            st.timeline.append("config", detail=f"dossier write failed: {exc!r}")
            return
        st.timeline.append(
            "stage-close", stage=stage.number,
            detail=f"dossier stage-{stage.number}-close.md written",
        )
    # T26/H13: the close gate is opened only from the PM's CURRENT stage
    # submission. A key that the original rule requires a sign-off for must
    # still validate as a finalize against the matter and evidence submitted
    # now; a historical record.material copy can never satisfy it. Opening the
    # gate still neither closes the stage nor approves the next one.
    close_check = closure.stage_close_check(
        project_root, stage.number, [entry.key for entry in stage.keys]
    )
    if not close_check.ok:
        detail = f"stage {stage.number} close withheld: " + _one_line(
            "; ".join(close_check.issues), 300
        )
        dedupe_key = stage.keys[0].key if stage.keys else ""
        if not _timeline_has_event(project_root, "config", dedupe_key, detail):
            st.timeline.append("config", key=dedupe_key or None, detail=detail)
        return
    _create_gate(
        project_root, st, "stage-close",
        f"Stage {stage.number} 全部 key 已终态，闭环 dossier 已写入"
        f" .agenticdoc/_autopilot/stages/stage-{stage.number}-close.md——"
        "确认闭环？approve=标记 closed 并开放下一 stage；reject=halt 等待人工处理",
        stage=stage.number, refs=[f"stage-{stage.number}"],
    )


def _l3_verdict(key_dir: pathlib.Path) -> tuple[str, str]:
    """(verdict, report path) for one key: meets|below from l3-verdict.txt
    (written by the done transaction / stall path), else none."""
    verdict_file = key_dir / "l3-verdict.txt"
    if verdict_file.is_file():
        verdict = verdict_file.read_text(encoding="utf-8").strip().lower()
        if verdict in ("meets", "below"):
            report = key_dir / "l3-report.md"
            return verdict, str(report) if report.is_file() else "—"
    return "none", "—"


# ── L3 verdict persistence (feature-l3-verdict-freshness) ────────────────────
_VERDICT_VALUES = ("meets", "below")  # derived-record value domain (D-008)


def _persist_l3_verdict(
    key_dir: pathlib.Path, verdict: str, report_src: pathlib.Path | None,
    st: ConductorState | None = None, reason: str | None = None,
) -> None:
    """Refresh the key's **terminal** L3 verdict for the closure dossier:
    l3-verdict.txt + l3-report.md. Every terminal event (done-meets /
    stall-below) refreshes the derived record to that event's verdict;
    per-file content idempotence keeps repeated ticks and crash-retries
    zero-write, and the refresh is bidirectional so a done transaction that
    degrades back to below is not pinned at meets (D-002/D-003/D-004)."""
    if verdict not in _VERDICT_VALUES:
        return  # value domain is closed: never write a third state (D-008)
    key = key_dir.name
    verdict_file = key_dir / "l3-verdict.txt"
    current = (
        verdict_file.read_text(encoding="utf-8", errors="replace")
        if verdict_file.is_file() else None
    )
    before = current.strip().lower() if current is not None else None
    verdict_changed = before != verdict
    report_changed = False
    if report_src is not None and report_src.is_file():  # I-6: None -> skip report
        try:
            payload = report_src.read_bytes()
            report = key_dir / "l3-report.md"
            if not (report.is_file() and report.read_bytes() == payload):
                report.write_bytes(payload)  # D-004/D-005: report first
                report_changed = True
        except OSError:
            pass  # dossier keeps the existing report; the verdict still lands
    if verdict_changed:
        verdict_file.write_bytes((verdict + "\n").encode("utf-8"))
    if st is not None and (verdict_changed or report_changed):
        source = (
            report_src.parent.name
            if report_src is not None and report_src.is_file() else "-"
        )
        detail = f"l3-verdict {before or 'none'} -> {verdict} (report from {source}"
        if reason is not None:
            detail += f"; fail: {_one_line(reason, 80)}"
        st.timeline.append("config", key=key, detail=detail + ")")


def _iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _closure_dossier_md(
    project_root: pathlib.Path, stage: roadmap.RoadmapStage
) -> str:
    """Closure dossier schema: stage id / goal / per key {final phase,
    L3 verdict + report path, evidence refs} / generated_at."""
    key_states = state.read_key_states(project_root)
    lines = [
        f"# Stage {stage.number} Close Dossier",
        "",
        f"- stage: {stage.number}",
        f"- goal: {stage.goal}",
        f"- generated_at: {_iso_now()}",
        "",
        "## Keys",
        "",
        "| key | final phase | l3 verdict | l3 report | evidence |",
        "|-----|-------------|------------|-----------|----------|",
    ]
    for entry in stage.keys:
        key_dir = pathlib.Path(project_root) / ".agenticdoc" / entry.key
        ks = key_states.get(entry.key)
        final_phase = ks.phase if ks is not None else "—"
        verdict, report = _l3_verdict(key_dir)
        evidence = f".agenticdoc/{entry.key}/achieved.md"
        lines.append(
            f"| {entry.key} | {final_phase} | {verdict} | {report} | {evidence} |"
        )
    return "\n".join(lines) + "\n"


# ── Advance convergence guard (failure classes + bounded retry) ─────

# Failure classes (AC-002 / design D-3). Ordered probes, first match wins.
_INTERFACE_DRIFT_MARKERS = (
    "unknown phase", "has unknown phase", "valid: spec", "phase-line",
    "phase field", "unsupported framework", "framework version",
)
_GATE_BLOCKED_MARKERS = (
    "gate blocked", "gate fail", "missing:", "missing prerequisite",
    "缺少", "not met", "未满足",
)
_TIMEOUT_ENV_MARKERS = (
    "timeout", "timed out", "locate", "advanceerror", "no such file",
    "cannot find",
)


def _one_line(text: str, limit: int = 160) -> str:
    """Single-line, length-bounded text for timeline details and gate
    questions (``gates.create`` rejects multiline questions)."""
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _classify_advance_failure(text: str) -> str:
    """Classify one advance failure message (design D-3).

    ``interface-drift`` — the phase interface no longer parses (e.g. a
    pm-state.md Phase line carrying prose); ``gate-blocked`` — the framework
    gate refused; ``timeout-env`` — timeout / framework not locatable /
    missing script; ``other`` — anything else, including empty text.
    """
    low = str(text or "").lower()
    if any(marker in low for marker in _INTERFACE_DRIFT_MARKERS):
        return "interface-drift"
    if any(marker in low for marker in _GATE_BLOCKED_MARKERS):
        return "gate-blocked"
    if any(marker in low for marker in _TIMEOUT_ENV_MARKERS):
        return "timeout-env"
    return "other"


def _advance_stall_ticks(cfg: dict) -> int:
    """Consecutive-failure threshold (config ``advance_stall_ticks``)."""
    try:
        value = int(cfg.get("advance_stall_ticks", 5))
    except (TypeError, ValueError):
        return 5
    return max(1, value)


def _advance_failure_streak(
    project_root: pathlib.Path, key: str, edge: str
) -> tuple[int, dict[str, int], str]:
    """Consecutive ``edge`` failures for ``key`` + class histogram + last
    error snippet, derived from the timeline tail (design D-1; zero private
    state, restart-safe).

    Walking newest → oldest: ``beat`` is skipped; a failing ``advance`` event
    for the same (key, edge) counts; a successful advance of that edge stops
    the walk; a ``config`` event for the key supplies the error text; any
    other event for the key (dispatch / stalled / gate / stage …) proves
    progress and stops the walk. An ``advance`` event of a *different* edge is
    skipped, so a neighbouring boundary's success neither breaks this streak
    nor is counted into it. Read failures yield 0/empty — fail-open, so a
    missed stall degrades to the previous retry behaviour while a false
    stall would break healthy keys.

    The window is bounded (``timeline.tail_events``: 400 parsed events / 512
    KiB) but the streak only needs the events since the first failure of the
    run: a per-tick failure loop writes ≥2 events per tick (the failing
    ``advance`` + its ``config``), so the threshold-5 default spans ~10 events
    and ~20 s, two orders of magnitude inside the window. Beats interleaved
    between the failures (up to 100 per gap) are covered by
    ``test_beat_flood_does_not_break_streak``; shrinking the window below the
    threshold's own span would fail that test first, and a genuinely evicted
    run degrades to fail-open (0) rather than to a false stall.
    """
    try:
        events = timeline.tail_events(timeline.timeline_path(project_root))
    except OSError:
        return 0, {}, ""
    count = 0
    hist: dict[str, int] = {}
    snippet = ""
    error_text = ""
    for event in reversed(events):
        if str(event.get("key", "")) != key:
            continue
        name = str(event.get("ev", ""))
        if name == "beat":
            continue
        if name == "config":
            text = str(event.get("detail", ""))
            if "advance" in text and error_text == "":
                error_text = text
                snippet = _one_line(text.split(":", 1)[-1], 120)
            continue
        if name == "advance":
            matched = re.match(
                r"^(\S+) exit=(\d+)(?: class=(\S+))?$", str(event.get("detail", ""))
            )
            if matched is None or matched.group(1) != edge:
                continue
            if matched.group(2) == "0":
                break
            count += 1
            cls = matched.group(3) or _classify_advance_failure(error_text)
            hist[cls] = hist.get(cls, 0) + 1
            continue
        break  # other activity for this key → progress, the streak ends
    if count == 0:
        return 0, {}, ""  # no failures for this edge: the stray snippet would mislead
    return count, hist, snippet


def _plan_advance_gaps(target: str, code: int, stderr: str) -> list[dict[str, str]]:
    if target != "tasks" or code != 1:
        return []
    prefix = "PLAN CLOSURE: "
    return [
        {"item": line.removeprefix(prefix), "rule": "plan-closure", "severity": "blocking"}
        for line in closure.failure_lines(stderr) if line.startswith(prefix)
    ]


def _timed_advance(
    key: str,
    phase: str,
    project_root: pathlib.Path,
    *,
    summary: str,
) -> tuple[int, str, str, int]:
    """One `advance.advance()` call plus its wall-clock blocking cost (AC-013).

    The conductor compares the sum of these `ms` values against the sum of
    tick wall-clock time (`window_share = Σ advance_ms / Σ tick_ms`) to decide
    whether the synchronous subprocess is the concurrency bottleneck. Returns
    the historical `(code, out, err)` triple plus `ms`; an exception still
    propagates exactly as before (the callers' existing handling is unchanged).
    """
    started = time.monotonic()
    enforced = advance.recovery_enforced(project_root)
    if enforced:
        allowed, reason, failure = advance.advance_allowed(project_root, key, phase)
        if not allowed:
            ms = int(round((time.monotonic() - started) * 1000))
            return 1, "", reason, ms
    code, out, err = advance.advance(key, phase, project_root, summary=summary)
    ms = int(round((time.monotonic() - started) * 1000))
    if enforced and code != 0 and not _plan_advance_gaps(phase, code, err):
        # Native plan findings already have an L2 repair path. Recording a hard
        # failure here would lock out the retry after that repair succeeds.
        advance.record_failure(project_root, key, phase, code, out, err)
    return code, out, err, ms


def _record_advance_result(
    project_root: pathlib.Path,
    st: ConductorState,
    key: str,
    edge: str,
    code: int,
    err: str,
    cfg: dict,
    *,
    ms: int | None = None,
) -> None:
    """Log one advance attempt and bound the retry loop (AC-002/AC-003).

    Success keeps the historical ``"{edge} exit=0"`` detail; failure appends
    the machine-readable ``class=`` field and the raw error in a separate
    ``config`` event (human-readable). When the same (key, edge) has now
    failed ``advance_stall_ticks`` times in a row, the key is marked stalled —
    the four-artifact path freezes it (``orchestrate`` skips stalled keys), so
    the loop stops instead of retrying every tick until a human notices.
    """
    # AC-013 (mw-dynamic-concurrency M-02): the wall-clock cost of the
    # synchronous `advance.advance()` (advance.py subprocess, 120s timeout)
    # rides in the OPTIONAL structured `data` payload, never in `detail`.
    # The detail sentence is a frozen wire shape: `_advance_failure_streak`
    # parses it with an anchored `^(\S+) exit=(\d+)(?: class=(\S+))?$` and
    # the done-closure tests assert it byte-for-byte, so appending to it would
    # be a real regression. `data` is additive (the six-field line schema of
    # legacy events stays byte-identical) and needs no new event name.
    payload = {"ms": int(ms)} if ms is not None else None
    if code == 0:
        st.timeline.append("advance", key=key, detail=f"{edge} exit=0", data=payload)
        return
    cls = _classify_advance_failure(err)
    st.timeline.append(
        "advance", key=key, detail=f"{edge} exit={code} class={cls}", data=payload
    )
    st.timeline.append(
        "config", key=key, detail=f"advance {edge} failed: {_one_line(err, 200)}"
    )
    count, hist, snippet = _advance_failure_streak(project_root, key, edge)
    if count < _advance_stall_ticks(cfg):
        return
    dist = ", ".join(
        f"{name}x{seen}" for name, seen in sorted(hist.items(), key=lambda item: -item[1])
    )
    mark_stalled(
        project_root, st, key,
        _one_line(
            f"advance {edge} 连续 {count} 次失败（class={cls}；{dist}）: {snippet}", 300
        ),
        reason_code="advance-class",
    )


_ROLLING_PLAN_MODE_RE = re.compile(
    r"^\s*(?:>\s*|-\s*)?plan[_-]mode\s*[:：]\s*`?rolling`?\s*$",
    re.IGNORECASE,
)


def _is_rolling_plan_key(key_dir: pathlib.Path) -> bool:
    """True when key_dir declares plan_mode: rolling (plan-mode.json first, fallback plan.md header)."""
    cfg_path = key_dir / "plan-mode.json"
    if cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8-sig", errors="replace"))
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict) and isinstance(data.get("plan_mode"), str):
            mode = data["plan_mode"].strip().lower()
            if mode == "rolling":
                return True
            if mode == "upfront":
                return False
    plan_path = key_dir / "plan.md"
    if not plan_path.is_file():
        return False
    try:
        text = plan_path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return False
    cleaned = re.sub(r"<!--.*?(?:-->|\Z)", "", text, flags=re.DOTALL)
    fence = ""
    for line in cleaned.splitlines():
        stripped = line.lstrip()
        if fence:
            if stripped.startswith(fence) and not stripped[len(fence):].strip():
                fence = ""
            continue
        m_fence = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if m_fence:
            fence = m_fence.group(1)
            continue
        if re.match(r"^#{2,6}\s+", line):
            break
        if _ROLLING_PLAN_MODE_RE.match(line):
            return True
    return False


def _advance_key(
    project_root: pathlib.Path,
    st: ConductorState,
    key: str,
    rows: list[dict],
    rounds: dict[str, int],
    cfg: dict,
    rm_path: pathlib.Path,
) -> bool:
    """Run one key one step of the phase machine. Returns True when a worker
    was dispatched (the key is now in flight)."""
    key_states = state.read_key_states(project_root)
    ks = key_states.get(key)
    phase = _normalize_phase(ks.phase if ks is not None else "")
    key_dir = project_root / ".agenticdoc" / key

    if phase == "done":
        _mark_key_done(project_root, st, key, rm_path)
        return False
    if _is_rolling_plan_key(key_dir):
        mark_stalled(
            project_root,
            st,
            key,
            "plan_mode: rolling is mutually exclusive with Autopilot (interactive PM only)",
            reason_code="rolling-plan-unsupported",
        )
        return False
    if phase == "execute":
        return execute_loop(project_root, st, key, cfg, rows, rounds)
    if phase == "verify":
        return _verify_loop(project_root, st, key, cfg, rows, rounds)

    nxt = _next_phase(phase)
    if not _phase_artifact_present(key_dir, phase):
        # Missing artifact → phase-writer (generation, loop-unrelated label).
        stem = _next_gen_stem(rows, key, f"{phase}-writer")
        result = dispatch.dispatch(
            project_root, key, stem, "phase-writer",
            _phase_writer_prompt(key, phase, nxt),
            loop=f"gen:{key}:{phase}", attempt=1, timeline=st.timeline,
        )
        return result.ok

    # Artifact present → L1 audit (dossier).
    # The real native transition supplies plan findings here. The standalone
    # dossier can also inspect them read-only for operators and decision facts.
    dossier = audit_evidence.build_dossier(key, project_root, include_plan_gate=False)
    blocking = [g for g in dossier["gaps"] if g["severity"] == "blocking"]
    if phase == "tasks":
        # D-111: plan-referenced task files missing from tasks/ are synthetic
        # blocking gaps — the L2 loop adjudicates, budget escalation applies.
        blocking += _missing_plan_tasks(key_dir)
    if not blocking:
        summary = f"autopilot L1 clean at {phase}"
        code, _out, err, ms = _timed_advance(
            key, nxt, project_root, summary=summary
        )
        blocking = _plan_advance_gaps(nxt, code, err)
        if not blocking:
            _record_advance_result(
                project_root, st, key, f"{phase}->{nxt}", code, err, cfg, ms=ms
            )
            if code == 0 and nxt == "done":
                _mark_key_done(project_root, st, key, rm_path)
            return False

    # Gaps → L2 adjudication round (D-111 round units).
    edge = f"{phase}-to-{nxt}"
    loop = f"l2:{key}:{edge}"
    used = rounds.get(loop, 0)
    budget = max(1, int(cfg["round_budget"]))
    # A human-answered stalled gate grants one extra round (AC-013).
    limit = budget + _resume_credits(project_root, key)
    bonus = _budget_bonus(project_root, loop)
    allowed = used < limit or (bonus and used < limit + 1)

    fix_key = dispatch.task_key_for(key, f"l2-fix-{edge}-a{used}") if used else None
    if used and not _row_exists(rows, fix_key or ""):
        # The round-N verifier is terminal but the same-round evidence fix
        # (phase-writer, same loop+attempt → no extra round) was not sent yet.
        result = dispatch.dispatch(
            project_root, key, f"l2-fix-{edge}-a{used}", "phase-writer",
            _fix_writer_prompt(key, phase, nxt, blocking, project_root, used),
            loop=loop, attempt=used, timeline=st.timeline,
        )
        return result.ok

    if not allowed:
        # Resolution order at exhaustion: a rejected budget gate stalls the
        # key; a spent bonus round stalls directly (超限一律升级, no second
        # gate); otherwise one pending budget-exhausted gate for this loop.
        if _budget_gate_rejected(project_root, loop):
            mark_stalled(
                project_root, st, key, f"L2 budget gate rejected at {loop}",
                reason_code="l2-budget-rejected", loop=loop,
                used_rounds=used, round_limit=budget, credits_used=limit - budget,
            )
            return False
        if bonus and used >= limit + 1:
            mark_stalled(
                project_root, st, key, f"L2 bonus round exhausted at {loop}",
                reason_code="l2-bonus-exhausted", loop=loop,
                used_rounds=used, round_limit=budget, credits_used=limit - budget,
            )
            return False
        if not _gate_open(project_root, "budget-exhausted", loop=loop):
            gate = _create_gate(
                project_root, st, "budget-exhausted",
                f"L2 回路 {loop} 已达 {limit} 轮上限且仍有缺口——追加一轮修复，还是标记 stalled？",
                key=key, refs=[loop],
            )
            if gate is None:
                st.timeline.append("config", key=key, detail="budget gate lock-held; retry next tick")
        return False

    attempt = used + 1
    result = dispatch.dispatch(
        project_root, key, f"l2-{edge}-a{attempt}", "verifier",
        _verifier_prompt(key, phase, nxt, blocking),
        loop=loop, attempt=attempt,
        read_scope=[f".agenticdoc/{key}", ".agenticdoc/goal.md"],
        timeline=st.timeline,
    )
    if not result.ok:
        mark_stalled(
            project_root, st, key,
            f"L2 dispatch refused at {loop} attempt {attempt}",
            reason_code="l2-dispatch-refused", loop=loop,
            used_rounds=attempt - 1, round_limit=budget, credits_used=limit - budget,
        )
    return result.ok


# ── EXECUTE task loop (D-111, T-12) ─────────────────────────────────────────

def _family_rows(rows: list[dict], key: str, base: str) -> list[dict]:
    """Queue rows of one stem family: the bare stem (attempt 1) plus its
    -a<N> retry rows (D-111 task identity + attempt-suffixed retries, same
    loop label — used_rounds counts each retry dir's task.md attempt)."""
    anchor = re.escape(dispatch.task_key_for(key, base))
    pat = re.compile(rf"^{anchor}(-a\d+)?$")
    return [r for r in rows if pat.match(str(r.get("task_key", "")))]


def _plan_text(key_dir: pathlib.Path) -> str:
    plan = key_dir / "plan.md"
    if not plan.is_file():
        return ""
    try:
        return plan.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _plan_task_order(
    stems: list[str],
    plan: str,
    deps_by_stem: dict[str, tuple[str, ...]] | None = None,
) -> list[str]:
    """Execution order: plan appearance order when parseable, else stem
    lexicographic; plan-unmentioned (orphan) tasks go last (D-111).

    ``deps_by_stem`` (mw-dynamic-concurrency M-02) is the validated task
    dependency graph from :mod:`autopilot.task_graph`. When given, the
    plan/orphan order is refined by a STABLE topological sort (a prerequisite
    precedes its dependents; the plan/orphan position is the tie-break), so
    frontier consumption never starts a dependent before its prerequisite. A
    cycle (already a V-problem, so normally unreachable) degrades to the
    historical plan order. Omitting the argument keeps the two-argument
    behaviour byte-for-byte."""
    base = _plan_task_order_base(stems, plan)
    if not deps_by_stem:
        return base
    return _stable_dependency_order(base, deps_by_stem)


def _plan_task_order_base(stems: list[str], plan: str) -> list[str]:
    """Plan appearance order, orphan-last (the historical D-111 order)."""
    if not plan:
        return sorted(stems)
    mentioned = [(plan.find(s), s) for s in stems if s in plan]
    mentioned.sort()
    orphans = sorted(s for s in stems if s not in plan)
    return [s for _, s in mentioned] + orphans


def _stable_dependency_order(
    order: list[str], deps_by_stem: dict[str, tuple[str, ...]]
) -> list[str]:
    """Kahn topological sort that keeps ``order`` as the tie-break.

    Only edges between two declared stems count (an unknown prerequisite
    cannot block here; the graph validator owns that judgement). A cycle
    returns ``order`` unchanged — fail-closed to the historical plan order
    rather than an arbitrary permutation."""
    position = {stem: index for index, stem in enumerate(order)}
    known = set(position)
    indegree = {stem: 0 for stem in order}
    dependents: dict[str, list[str]] = {stem: [] for stem in order}
    for stem in order:
        for dep in deps_by_stem.get(stem, ()):
            dep = str(dep)
            if dep in known and dep != stem:
                indegree[stem] += 1
                dependents[dep].append(stem)
    ready = sorted(
        (stem for stem in order if indegree[stem] == 0),
        key=lambda stem: position[stem],
    )
    out: list[str] = []
    while ready:
        stem = ready.pop(0)
        out.append(stem)
        for dependent in dependents[stem]:
            indegree[dependent] -= 1
            if indegree[dependent] == 0:
                ready.append(dependent)
                ready.sort(key=lambda item: position[item])
    if len(out) != len(order):
        return list(order)  # cycle: already a V-problem; stay on plan order
    return out


def _read_task_cards(
    tasks_dir: pathlib.Path, stems: list[str]
) -> tuple[dict[str, str], bool]:
    """Card text per stem for the dependency parser.

    ``read_failed`` is True when any card is unreadable: that is missing
    dependency data, so the caller fails closed to serial (AC-003), never
    silently treats the card as dependency-free."""
    cards: dict[str, str] = {}
    read_failed = False
    for stem in stems:
        try:
            cards[stem] = (tasks_dir / f"{stem}.md").read_text(
                encoding="utf-8", errors="replace"
            )
        except OSError:
            cards[stem] = ""
            read_failed = True
    return cards, read_failed


#: Dispatch refusals that mean "wait for the next tick", not "author error":
#: these are the **dispatch-wait class** refusals. Two sources feed it: the
#: write-face gate's serial-only / overlap limiter (mw-write-face-guard W-03,
#: `dispatch._write_face_verdict`), which refuses because a same-owner worker is
#: in flight, and the identity-level duplicate-dispatch guard (MDC M-04,
#: `dispatch.dispatch`), which refuses because this `task_key` already has a
#: non-terminal row. `execute_loop` waits for the next tick instead of stalling
#: the key; the parse-time write-face refusals (`write-face-empty` /
#: `-invalid-entry` / `-escape` / `-outside-base`) stay author errors and keep
#: the historical stall path.
_WRITE_FACE_WAIT_REFUSALS = ("write-face-overlap", "write-face-undeclared", "duplicate-dispatch")


#: (tasks dir, key) -> problem signatures already announced this session.
_TASK_GRAPH_ALARM_SEEN: dict[tuple[str, str], set[str]] = {}


def _write_face_wait_reason(reason: str) -> bool:
    """True when a dispatch refusal is the write-face serial-only/overlap
    limiter rather than an author error."""
    return str(reason).startswith(_WRITE_FACE_WAIT_REFUSALS)


def _declared_write_face(
    project_root: pathlib.Path, key: str, stem: str
) -> write_face.WriteFace | None:
    """The card's declared write face, or ``None`` when it declares none.

    WFG D-003 + plan §6 (mw-dynamic-concurrency): a card without a declared
    face is **serial-only** and must never be treated as "no overlap".  The
    declaration is read with WFG's own seam (``dispatch``'s card section ->
    ``render_write_face_line`` -> ``write_face.parse_write_face``), never a
    re-implementation; the overlap judgement itself stays in
    ``dispatch._write_face_verdict``.  A present-but-unparseable declaration
    also yields ``None`` (serial, fail-closed)."""
    extract = getattr(dispatch, "_card_write_face_entries", None)
    if extract is None:  # the WFG private seam moved: do not guess, stay serial
        return None
    card = dispatch.dispatch_card(pathlib.Path(project_root), key, stem)
    entries = extract(card)
    if not entries:
        return None  # no section, or present-but-empty -> undeclared
    parsed = dispatch.parse_workspace_write_face(pathlib.Path(project_root), dispatch.render_write_face_line(entries))
    return parsed if isinstance(parsed, write_face.WriteFace) else None


def _audit_task_graph_problems(
    project_root: pathlib.Path,
    st: ConductorState,
    key: str,
    graph: task_graph.TaskGraph,
    read_failed: bool,
) -> int:
    """Announce each unusable-task-graph problem once, then stop repeating.

    AC-003/AC-009 (mw-dynamic-concurrency M-02): any V1-V7 problem, any
    ambiguity, or an unreadable card makes the whole key fall back to serial
    (the caller enforces the "start one" part). The damage must be visible
    (an audit line) but must never become a per-tick flood, so the same
    problem is announced once and only re-announced after it was fixed and
    recurred. Reuses the existing `config` event through `_emit_alarm` — no
    new timeline event name."""
    path = str(pathlib.Path(project_root) / ".agenticdoc" / key / "tasks")
    seen_key = (path, key)
    problems: list[str] = []
    if read_failed:
        problems.append("unreadable task card: dependency data unavailable")
    for problem in graph.problems:
        token = problem.token or problem.snippet
        problems.append(f"{problem.kind}:{problem.card_id}@{problem.line}:{token}")
    seen = _TASK_GRAPH_ALARM_SEEN.get(seen_key, set())
    emitted = 0
    for detail in problems:
        if detail in seen:
            continue
        _emit_alarm(
            st,
            f"task graph unusable for {key}: {detail}; "
            "falling back to serial (plan order)",
            key=key,
        )
        emitted += 1
    if problems:
        _TASK_GRAPH_ALARM_SEEN[seen_key] = set(problems)
    else:
        _TASK_GRAPH_ALARM_SEEN.pop(seen_key, None)
    return emitted


def _exec_prompt(key: str, stem: str) -> str:
    return (
        f"执行任务 {stem}（key {key}）:\n"
        f"- 任务书：.agenticdoc/{key}/tasks/{stem}.md（先完整阅读）\n"
        "- 按任务书执行；验证步骤用 [VERIFY] VC-NNN: key=value 行记录到 output.md\n"
        "- 完成后更新任务文件的执行记录节；只碰任务书列出的文件"
    )


def execute_loop(
    project_root: pathlib.Path,
    st: ConductorState,
    key: str,
    cfg: dict,
    rows: list[dict],
    rounds: dict[str, int],
) -> bool:
    """EXECUTE task loop (D-111 + D-102/D-104).

    - task identity = the tasks/ file stem; queue key ``ap-{key}-{stem}``
      (attempt 1), retries ``ap-{key}-{stem}-a<N>`` — same loop label
      ``exec:{key}:{stem}``, so used_rounds counts real attempts
    - the task dependency graph (card header ``deps:``, M-01 module) decides
      which stems are READY; the per-key upper bound decides how many may run
      at once: ``started = min(max_workers_per_key, |frontier|)`` (D-102).
      The write-face gate stays the parallel-safety source of truth: a
      dispatch it refuses as serial-only/overlap simply ends this tick's
      batch (wait), never a stall.
    - any V1-V7 problem / ambiguity / unreadable card folds the WHOLE key back
      to serial (start exactly one, in plan order) and is announced once
      (AC-003/AC-009) — no partial activation, no default amplification
    - completion = every family row with status done; failure (exit≠0 /
      watchdog / spawn, AC-023) consumes the loop budget and escalates to
      stalled when spent
    - all tasks done → advance execute→verify (the framework gate re-checks
      tasks/ non-empty)
    """
    key_dir = pathlib.Path(project_root) / ".agenticdoc" / key
    tasks_dir = key_dir / "tasks"
    files = sorted(tasks_dir.glob("*.md")) if tasks_dir.is_dir() else []
    if not files:
        return False  # nothing to execute — the tasks→execute gate owns this
    stems = [f.stem for f in files]
    budget = max(1, int(cfg["round_budget"]))
    # Human approvals of a stalled gate grant one extra attempt each (AC-013).
    credits = _resume_credits(project_root, key)
    plan = _plan_text(key_dir)
    # D-102: per-key upper bound. A missing key (older materialized config)
    # degrades gracefully to 4; the floor 1 is the kill switch (AC-006).
    cap = max(1, int(cfg.get("max_workers_per_key", 4)))

    # D-104 / AC-003/AC-009: validate the task graph first. Any problem (or an
    # unreadable card = missing dependency data) is fail-closed: the whole key
    # runs serially this tick, announced once per distinct problem.
    cards, read_failed = _read_task_cards(tasks_dir, stems)
    graph = task_graph.validate_task_graph(cards, stems)
    deps_by_stem: dict[str, tuple[str, ...]] | None
    if graph.plan_is_serializable and not read_failed:
        deps_by_stem = graph.deps_by_id
        cap_used = cap
    else:
        _audit_task_graph_problems(project_root, st, key, graph, read_failed)
        deps_by_stem = None
        cap_used = 1  # serial fallback: exactly one task starts

    order = _plan_task_order(stems, plan, deps_by_stem)
    done_stems = {
        stem for stem in stems
        if any(r["status"] == "done" for r in _family_rows(rows, key, stem))
    }
    if len(done_stems) == len(stems):
        code, _out, err, ms = _timed_advance(
            key, "verify", project_root,
            summary="autopilot EXECUTE tasks complete",
        )
        _record_advance_result(
            project_root, st, key, "execute->verify", code, err, cfg, ms=ms
        )
        return False

    inflight_stems = {
        stem for stem in stems
        if any(_is_in_flight(r) for r in _family_rows(rows, key, stem))
    }
    # The parallel task frontier: dependency-ready, not terminal, not already
    # in flight, consumed in the validated order. `cap_used == 1` when the
    # graph is unusable, which makes the same loop the serial fallback.
    ready = (
        set(task_graph.frontier(deps_by_stem, done_stems))
        if deps_by_stem is not None
        else set(stems)  # fail-closed: unusable dependency data → plan order
    )
    frontier = [
        stem for stem in order
        if stem in ready and stem not in done_stems and stem not in inflight_stems
    ]
    if deps_by_stem is not None and frontier:
        # Plan §6 / AC-003: an undeclared (or unparseable) write face is
        # serial-only, so it never enters the parallel frontier — otherwise an
        # undeclared card could start first and a later declared card would be
        # allowed to join it (the gate cannot prove an overlap against an
        # undeclared side). If nothing on the frontier declares a usable face,
        # run serially (start one), never amplify.
        declared = [
            stem for stem in frontier
            if _declared_write_face(project_root, key, stem) is not None
        ]
        if declared:
            frontier = declared
        else:
            cap_used = 1
    limit = min(cap_used, len(frontier))
    if len(inflight_stems) >= limit:
        return False  # at the effective cap (or nothing ready) — wait a tick

    dispatched_any = False
    for stem in frontier:
        if len(inflight_stems) >= cap_used:
            break  # upper bound reached
        loop = f"exec:{key}:{stem}"
        used = rounds.get(loop, 0)
        if used >= budget + credits:
            mark_stalled(
                project_root, st, key,
                f"exec task {stem} exhausted {used}/{budget + credits} attempts",
                reason_code="exec-exhausted", loop=loop,
                used_rounds=used, round_limit=budget, credits_used=credits,
            )
            return dispatched_any
        retry = used > 0
        stem_arg = f"{stem}-a{used + 1}" if retry else stem
        result = dispatch.dispatch(
            project_root, key, stem_arg, "phase-writer",  # coding tool set
            _exec_prompt(key, stem),
            loop=loop, attempt=used + 1, timeline=st.timeline,
        )
        if not result.ok:
            if _write_face_wait_reason(result.reason):
                # Write-face serial-only / overlap: this stem cannot run beside
                # an in-flight same-owner worker. Wait for the next tick; the
                # gate already wrote its own audit event, and stalling here
                # would manufacture a permanent failure for a normal cap.
                return dispatched_any
            mark_stalled(
                project_root, st, key,
                f"exec dispatch refused at {stem} attempt {used + 1}",
                reason_code="exec-dispatch-refused", loop=loop,
                used_rounds=used, round_limit=budget, credits_used=credits,
            )
            return False
        if plan and stem not in plan:
            st.timeline.append(
                "config", key=key,
                detail=f"orphan task {stem} (not referenced by plan.md) dispatched",
            )
        inflight_stems.add(stem)
        dispatched_any = True
    return dispatched_any


# ── VERIFY: L3 review loop + done transaction (D-108/D-112, T-12) ────────────


def _md_section(text: str, header: str) -> str | None:
    """One markdown section (header line to the next ## header); None when
    the section is missing."""
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if l.strip() == header), None)
    if start is None:
        return None
    out = [lines[start]]
    for line in lines[start + 1:]:
        if line.startswith("## "):
            break
        out.append(line)
    return "\n".join(out)


def _parse_l3_output(project_root: pathlib.Path, key: str, attempt: int) -> str:
    """meets | below from the L3 reviewer's output.md (D-108: missing
    section or any FAIL row → below)."""
    output = (
        pathlib.Path(project_root) / ".agenticdoc" / key / "workers"
        / dispatch.task_key_for(key, f"l3-a{attempt}") / "output.md"
    )
    if not output.is_file():
        return "below"
    try:
        text = output.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "below"
    qg = _md_section(text, "## Quality Gate Report")
    achieved = _md_section(text, "## Achieved")
    if qg is None or achieved is None:
        return "below"
    if re.search(r"\|\s*FAIL\b", qg):
        return "below"
    return "meets"


def _l3_prompt(key: str, attempt: int) -> str:
    return (
        f"L3 质检复评（key {key}，第 {attempt} 轮）:\n"
        "- 审查 EXECUTE 期 worker 在 output.md 与 evidence/ 中记录的 [VERIFY] 输出"
        "（证据记录制：不重跑命令）\n"
        "- 需要重跑才能确认的验证命令标记 needs-rerun 并计入遗留\n"
        "- 你的 output.md 必含两节：\n"
        "  ## Quality Gate Report（VC 断言表逐条 PASS/FAIL + needs-rerun + 证据引用；"
        "如发现跨 key 红，本行内须含一行机器行："
        "cross_key_test=<path>::<test_id> owner=<key> handoff=registered "
        "not_fixed_by_this_key=True）\n"
        "- 逐项审查冻结 AC、FLOW 和 VC。每行格式为 | ID | PASS/FAIL | 项目相对证据路径@文件SHA256 | 复核说明 |。\n"
        "  ## Achieved（达成摘要：做了什么 / 目标收益 / 遗留什么）\n"
        "- 两节承载于 output.md（首选）；长报告可置于 report.md 作为**文档化回退源**"
        "（判定按 output.md → report.md 优先级读取，"
        "任一份的任意行出现 FAIL 标记（表格单元格 / 项目符 / 结论行）即 below）\n"
        "- 判定源取证：output.md / report.md 须属于本轮（由同轮 trace.log 锚定）；"
        "事后补写的判定源会被标记 suspect 并按 below 处理"
    )


# ── G3 contract-change hard constraint (T-10, AC-010 / VC-013) ───────────────
# ONE literal, appended verbatim to every prompt that can touch spec/design
# (repair / phase-writer / fix-writer). It is deliberately a separate string
# from anything in `contract_guard.py`: the VC-013 lock test asserts the three
# prompts carry this exact text, so the wording must not drift. It also must
# stay free of the engineering vocabulary the closure VC-003 scanner rejects.
_CONTRACT_CONSTRAINT = (
    "- 硬约束：不得修改已锁定 AC/VC 的生效文本（spec.md §3 AC 表、design.md §7 VC 断言块）；\n"
    "  确需变更必须走重开流程，并在 evidence/contract-change-<ts>.md 写明「变更清单 + 授权源 gate id」；\n"
    "  未获授权的改写会被 advance done 前检查拒绝（fail-closed）。"
)


def _repair_prompt(
    key: str, attempt: int, report_rel: str, fail_line: str | None = None
) -> str:
    lines = [
        f"修复 L3 裁决 below 的问题（key {key}，第 {attempt} 轮）:\n",
        f"- L3 报告：{report_rel}（FAIL 项与 needs-rerun 遗留）\n",
    ]
    if fail_line is not None:
        lines.append(f"- 首个 FAIL 行：{fail_line}（修复目标）\n")
    lines.append(
        "- 逐项修复并补充 [VERIFY] 证据到 evidence/；不重写无关 artifact\n"
        "- 只读约束：workers/*-l3-*/ 下的 output.md 与 report.md 属 reviewer 本轮产物（L3 判定源）\n"
        "- 禁止改动 workers/*-l3-*/ 判定源（只读输入）；判定源错位的唯一纠错路径 = 由框架派发新一轮 reviewer（re-review）\n"
        + _CONTRACT_CONSTRAINT
    )
    return "".join(lines)


# ── L3 verdict source fallback (feature-l3-verdict-source-fallback) ──────────
# Documented fallback priority for the L3 round verdict. output.md stays the
# preferred carrier; report.md is the harness-first-class fallback (the
# reviewer writes its long report there). report-<slug>.md is deliberately NOT
# a fallback source (AC-021; extending the scope needs its own key).
_L3_SOURCE_ORDER = ("output.md", "report.md")
# Strict superset of the frozen `\|\s*FAIL\b`: catches `| **FAIL** |` (31 live
# cells) while never dropping a plain `| FAIL |` match (I-8).
_L3_FAIL_RE = re.compile(r"\|\s*\**\s*FAIL\b")
# Line-level forms (D-001): a FAIL bullet at line start and a prose line
# whose FAIL is followed by a dash. `_L3_FAIL_ZERO_RE` is the token-local
# zero-value exemption, always applied with `match(line, token_pos)`.
_L3_FAIL_BULLET_RE = re.compile(r"^\s*[-*]\s*\**\s*FAIL\b")
_L3_FAIL_PROSE_RE = re.compile(r"^[^|\n]*?\**\s*FAIL\s*[—–-]")
_L3_FAIL_ZERO_RE = re.compile(r"FAIL\s*\**\s*[：:=]?\s*\**\s*0\b")


def _l3_fail_marker_line(text: str) -> str | None:
    """First line carrying a FAIL marker (verbatim), else ``None`` (D-001).

    The scan walks the whole document line by line. A line fires when the
    pipe rule or the line-start prose rule matches anywhere in it, or when
    the bullet rule matches without the token-local zero-value exemption.
    The exemption is anchored at the matched FAIL token's start, never a
    whole-line search: ``- FAIL 9 项，其中 FAIL：0`` fires on its first
    token."""
    for line in text.splitlines():
        if _L3_FAIL_RE.search(line) or _L3_FAIL_PROSE_RE.search(line):
            return line
        match = _L3_FAIL_BULLET_RE.match(line)
        if match is None:
            continue
        token_pos = match.start() + match.group(0).rindex("FAIL")
        if _L3_FAIL_ZERO_RE.match(line, token_pos) is None:
            return line
    return None


# ── L3 verdict provenance guard (feature-verdict-provenance-guard D-003..D-006) ─
# Module constants — NEVER read from config (GC-4).
_PROVENANCE_FILENAME = "l3-verdict-provenance.json"
_L3_TRACE_NAME = "trace.log"
_PROVENANCE_SLACK_SEC = 60.0


def _l3_source_paths(key_dir: pathlib.Path, task_key: str) -> list[pathlib.Path]:
    """Ordered candidate source paths (existence is not judged here)."""
    return [key_dir / "workers" / task_key / name for name in _L3_SOURCE_ORDER]


def _l3_read_source(path: pathlib.Path) -> str | None:
    """Readable source text; missing / ``OSError`` -> ``None`` (D-005)."""
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _l3_qualifies(text: str) -> bool:
    """A source qualifies when both L3 sections are present (DF-8)."""
    return (
        _md_section(text, "## Quality Gate Report") is not None
        and _md_section(text, "## Achieved") is not None
    )


# ── L3 stream-abort fingerprint (mw-gate-verdict-hardening D-001..D-004) ────
# A provider stream closed before `response.completed`, so the reviewer never
# rendered a verdict while the harness still wrote a placeholder output.md.
# The marker is matched as a SUBSTRING: its byte-exact origin is outside this
# repo (the gateway emits `stream closed before response.completed`; upstream pi
# may prefix it with `WebSocket `). The 64 KiB tail window mirrors the existing
# `mw_common.parse_end_exit` precedent (`_TRACE_TAIL_BYTES`) — one tail-read
# semantic, not a second one.
_L3_ABORT_MARKER = "stream closed before response.completed"
_L3_ABORT_TAIL_BYTES = 64 * 1024
_L3_ABORT_DONE_ZERO_RE = re.compile(r"\[worker\] done exit=0\b")


def _l3_worker_log_tail(worker_log: pathlib.Path) -> str:
    """Decoded tail (64 KiB) of a round's ``worker.log``; missing file or
    ``OSError`` -> ``""`` (no fingerprint, fail-closed). Mirrors the
    stat + tail-read shape of ``mw_common.parse_end_exit`` so polling stays
    cheap and the window has a single definition."""
    try:
        with worker_log.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - _L3_ABORT_TAIL_BYTES))
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _l3_stream_aborted(key_dir: pathlib.Path, task_key: str) -> bool:
    """Provider stream-abort fingerprint for one round (D-001): the tail
    64 KiB of the round's ``worker.log`` carries the abort marker AND no
    readable L3 source has both sections. The marker alone is not enough (a
    qualifying source always wins), which keeps the three-way classification
    — wrong carrier / stream abort / real FAIL — a partition (AC-002, AC-004).
    """
    worker_log = key_dir / "workers" / task_key / "worker.log"
    if _L3_ABORT_MARKER not in _l3_worker_log_tail(worker_log):
        return False
    for path in _l3_source_paths(key_dir, task_key):
        text = _l3_read_source(path)
        if text is not None and _l3_qualifies(text):
            return False
    return True


def _l3_output_bytes(key_dir: pathlib.Path, task_key: str) -> int | None:
    """Size of the round's ``output.md`` (D-002 payload), or ``None`` when the
    carrier is absent: the abort round's placeholder is small, so the size is
    what distinguishes "template written" from "no file at all"."""
    try:
        return (key_dir / "workers" / task_key / "output.md").stat().st_size
    except OSError:
        return None


def _l3_resolve_source(
    sources: list[tuple[pathlib.Path, str]],
) -> tuple[str, pathlib.Path | None, str | None]:
    """Fail-closed resolution over existing sources in priority order (I-2):
    the first readable source (qualifying or not) whose full text carries a
    FAIL marker -> below + that source + its first marker line; else the
    first qualifying source -> meets + that source + None; else below + None
    + None (D-002/D-003: the veto covers unqualified sources too)."""
    for path, text in sources:
        fail_line = _l3_fail_marker_line(text)
        if fail_line is not None:
            return "below", path, fail_line
    qualifying = [(p, t) for p, t in sources if _l3_qualifies(t)]
    if qualifying:
        return "meets", qualifying[0][0], None
    return "below", None, None


def _l3_round_verdict(
    project_root: pathlib.Path,
    rows: list[dict],
    key: str,
    attempt: int,
    registration_out: dict | None = None,
) -> tuple[str, str, pathlib.Path | None, str | None]:
    """(verdict, worker status, deciding source, fail line) for one L3 round.

    The verdict slot domain is ``meets | below | no-verdict | aborted``: an
    ``aborted`` round is a provider stream abort (D-001) and is fingerprinted
    *before* the status gate below.

    A round whose worker row is terminal-failed never rendered a verdict: the
    worker harness writes a placeholder ``output.md`` even when the process
    died (observed live: a reviewer killed by a provider 403 left a 181-byte
    template), so the status gate is checked BEFORE any source file (I-4).
    The availability gate follows (I-5): with no readable candidate source the
    round has ``no-verdict``; otherwise ``_l3_resolve_source`` decides over the
    documented priority order ``output.md`` -> ``report.md`` (D-108).

    The return shape is frozen (4-tuple, pinned by the provenance guard's
    ``test_frozen_anchors_and_criteria_unchanged``), so the cross-key handoff
    registrations (D-001, xkey-repair-mechanism) are handed to the caller
    through the optional ``registration_out`` sink instead: when given, the
    merged registration for the round's sources is stored under
    ``registration_out["registration"]`` (a dict, or ``None`` when the round
    mentions a cross-key handoff but its fields cannot be resolved)."""
    task_key = dispatch.task_key_for(key, f"l3-a{attempt}")
    status = next(
        (str(row.get("status", "")) for row in rows if row.get("task_key") == task_key),
        "",
    )
    key_dir = pathlib.Path(project_root) / ".agenticdoc" / key
    # D-001: the fingerprint is checked BEFORE the status gate. The live abort
    # rounds carry queue status `failed` (the launcher writes the real exit
    # code back), so a fingerprint after this gate would never fire (6/6 leak).
    if _l3_stream_aborted(key_dir, task_key):
        return "aborted", status or "no-row", None, None
    if status in ("failed", "needs-clarification"):
        return "no-verdict", status, None, None
    sources = [
        (path, text)
        for path in _l3_source_paths(key_dir, task_key)
        if (text := _l3_read_source(path)) is not None
    ]
    if not sources:
        return "no-verdict", status or "no-row", None, None
    if registration_out is not None:
        # D-001 read side: scan ALL sources (the corpus splits (file,test_id)
        # and owner= across output.md/report.md), reusing the same fail-closed
        # "first readable source wins" spirit as _l3_resolve_source. A
        # marker-bearing but unresolvable round records `registration: None`
        # so the aggregator raises an escalation record (AC-002) instead of
        # dropping the red; a round with no marker at all leaves the key
        # absent (not a cross-key red → zero footprint).
        if _XKEY_MARKER_RE.search("\n".join(text for _path, text in sources)):
            registration_out["registration"] = _xkey().collect_registrations(
                [(path.name, text) for path, text in sources]
            )
    verdict, source, fail_line = _l3_resolve_source(sources)
    return verdict, status, source, fail_line


# ── L3 verdict provenance guard (D-001..D-013) ───────────────────────────────

# Sentinel: "the caller did not opt into cross-key registration recording"
# (switch off ⇒ the sidecar stays byte-identical, AC-008) versus an explicit
# `registration=None` (marker present but unresolvable ⇒ AC-002 escalation).
# NEVER read from config (GC-4).
_REGISTRATION_UNSET = object()


def _l3_provenance_record(
    key_dir: pathlib.Path,
    task_key: str,
    deciding_source: pathlib.Path,
    raw_verdict: str,
    fail_line: str | None = None,
    registration: object = _REGISTRATION_UNSET,
) -> dict:
    """Read-only provenance record for one L3 round (D-004..D-006).

    The same-round ``trace.log`` end (mtime) anchors the round; with no
    readable anchor the round abstains (``suspect=False``,
    ``anchor_path=None``, GC-13) instead of guessing. T1 flags a deciding
    source written after the round ended (+ slack); T2 additionally flags an
    ``output.md`` whose two L3 sections are byte-equal to the same round's
    ``report.md`` but written later (the post-hoc rewrite signature). The
    record's ``verdict`` is the effective fail-closed verdict:
    ``suspect ∧ raw=meets`` -> ``below``. Never writes (D-001/GC-12)."""
    key_dir = pathlib.Path(key_dir)
    round_name = task_key
    prefix = f"ap-{key_dir.name}-"
    if task_key.startswith(prefix):
        round_name = task_key[len(prefix):]
    try:
        deciding_rel = deciding_source.relative_to(key_dir).as_posix()
    except ValueError:
        deciding_rel = deciding_source.name
    record = {
        "round": round_name,
        "task_key": task_key,
        "deciding_source": deciding_rel,
        "source_mtime_ns": None,
        "anchor_path": None,
        "anchor_mtime_ns": None,
        "suspect": False,
        "reasons": [],
        "raw_verdict": raw_verdict,
        "verdict": raw_verdict,
        "fail_line": fail_line,
        "recorded_at": _iso_now(),
    }
    if registration is not _REGISTRATION_UNSET:
        record["registration"] = registration
    trace = key_dir / "workers" / task_key / _L3_TRACE_NAME
    try:
        if not trace.is_file():
            return record
        source_ns = deciding_source.stat().st_mtime_ns
        anchor_ns = trace.stat().st_mtime_ns
    except OSError:
        return record  # no readable anchor/source -> abstain (GC-13)
    record["source_mtime_ns"] = source_ns
    record["anchor_path"] = f"workers/{task_key}/{_L3_TRACE_NAME}"
    record["anchor_mtime_ns"] = anchor_ns
    slack_ns = int(_PROVENANCE_SLACK_SEC * 1e9)
    reasons: list[str] = []
    if source_ns > anchor_ns + slack_ns:
        reasons.append(
            f"{deciding_source.name} mtime is "
            f"{(source_ns - anchor_ns) / 1e9:.1f}s AFTER {_L3_TRACE_NAME} end"
        )
    if deciding_source.name == "output.md" and source_ns > anchor_ns:
        # T2 time fingerprint first: only a later-than-round output.md can be
        # the rewritten copy, so the report stat + reads are spent only there.
        report = deciding_source.parent / "report.md"
        try:
            report_ns = report.stat().st_mtime_ns
        except OSError:
            report_ns = None
        if report_ns is not None and source_ns > report_ns + slack_ns:
            try:
                out_text = deciding_source.read_text(
                    encoding="utf-8", errors="replace"
                )
                rep_text = report.read_text(encoding="utf-8", errors="replace")
            except OSError:
                pass
            else:
                equal = True
                for header in ("## Quality Gate Report", "## Achieved"):
                    out_sec = _md_section(out_text, header)
                    if out_sec is None or out_sec != _md_section(rep_text, header):
                        equal = False
                        break
                if equal:
                    reasons.append(
                        "output.md sections byte-equal report.md but written later"
                    )
    record["reasons"] = reasons
    record["suspect"] = bool(reasons)
    if record["suspect"] and raw_verdict == "meets":
        record["verdict"] = "below"
    return record


def _persist_l3_provenance(
    key_dir: pathlib.Path, record: dict, st: ConductorState | None = None
) -> bool:
    """Append one provenance record (append-only, deduped by ``task_key``,
    ``tmp`` + ``os.replace`` atomic; returns True iff a new record landed).
    A corrupt sidecar is never overwritten (returns False + an optional
    timeline ``config`` event) — audit history outranks the new record
    (D-006/GC-9/AC-020)."""
    import json  # local: conductor carries no module-level json dependency

    key_dir = pathlib.Path(key_dir)
    path = key_dir / _PROVENANCE_FILENAME
    entries: list = []
    if path.is_file():
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            parsed = None
        if not isinstance(parsed, list):
            if st is not None:
                st.timeline.append(
                    "config", key=key_dir.name,
                    detail=f"l3-provenance sidecar corrupt, not overwritten: {path.name}",
                )
            return False
        entries = parsed
    task_key = record.get("task_key")
    for entry in entries:
        if isinstance(entry, dict) and entry.get("task_key") == task_key:
            return False  # same round already recorded -> zero-write (AC-020)
    try:
        tmp = path.parent / (path.name + ".tmp")
        tmp.write_text(
            json.dumps(entries + [record], ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8", newline="\n",
        )
        os.replace(tmp, path)
    except OSError as exc:
        if st is not None:
            st.timeline.append(
                "config", key=key_dir.name,
                detail=f"l3-provenance write failed: {exc!r}",
            )
        return False
    if st is not None:
        st.timeline.append(
            "config", key=key_dir.name,
            detail=(
                f"l3-provenance {record.get('round')} "
                f"suspect={record.get('suspect')} "
                f"source={record.get('deciding_source')}"
            ),
        )
    return True


def _done_credentials_present(
    project_root: pathlib.Path, key: str
) -> tuple[bool, list[str]]:
    """(ok, missing) over the five persisted done-transaction derivatives
    (D-008/DF-14): a bare index pointer must never flip roadmap key-status to
    ``done``. Only on-disk derivatives are judged (not the full
    ``check_gate("done")`` vocabulary) so the existing conductor fixtures
    stay valid (R-3). Read-only."""
    key_dir = pathlib.Path(project_root) / ".agenticdoc" / key
    missing: list[str] = []
    verdict_file = key_dir / "l3-verdict.txt"
    try:
        verdict = (
            verdict_file.read_text(encoding="utf-8").strip().lower()
            if verdict_file.is_file() else ""
        )
    except OSError:
        verdict = ""
    if verdict != "meets":
        missing.append("l3-verdict.txt=meets")
    report = key_dir / "l3-report.md"
    try:
        if not (report.is_file() and report.stat().st_size > 0):
            missing.append("l3-report.md")
    except OSError:
        missing.append("l3-report.md")
    if not any((key_dir / "evidence").glob("quality-gate-report-*.md")):
        missing.append("quality-gate-report")
    achieved = key_dir / "achieved.md"
    try:
        if not (achieved.is_file() and achieved.stat().st_size >= 200):
            missing.append("achieved.md>=200B")
    except OSError:
        missing.append("achieved.md>=200B")
    pm_state = key_dir / "pm-state.md"
    try:
        has_pass = pm_state.is_file() and "PASS" in pm_state.read_text(
            encoding="utf-8", errors="replace"
        )
    except OSError:
        has_pass = False
    if not has_pass:
        missing.append("pm-state.md PASS")
    return (not missing, missing)


def _timeline_has_event(
    project_root: pathlib.Path, ev: str, key: str, detail: str
) -> bool:
    """Bounded-tail dedupe for refusal logging (D-009): a refusal is
    recorded once, and the window is re-read from file truth (zero private
    state)."""
    try:
        events = timeline.tail_events(
            timeline.timeline_path(project_root), limit=200
        )
    except OSError:
        return False
    return any(
        event.get("ev") == ev
        and event.get("key") == key
        and str(event.get("detail", "")) == detail
        for event in events
    )


def _verify_loop(
    project_root: pathlib.Path,
    st: ConductorState,
    key: str,
    cfg: dict,
    rows: list[dict],
    rounds: dict[str, int],
) -> bool:
    """VERIFY→done convergence: L3 reviewer rounds, repair on below, and
    the mechanical done transaction on meets (D-108/D-112).

    Loop labels: ``l3:{key}`` (review rounds, budget 2) and ``repair:{key}``
    (repairs, budget = round_budget). A malformed L3 output (missing
    sections) or a <200B achieved draft both degrade to below — the repair
    path, never padded (D-108 后验)."""
    key_dir = pathlib.Path(project_root) / ".agenticdoc" / key
    l3_loop = f"l3:{key}"
    # D-003: stream-abort rerolls get their own loop label so they never
    # consume the shared L3 budget; the round stem still shares one numbering
    # space (`l3-a{used + abort_used}`) so the newest round is always the
    # terminal `l3-a{N}` and `_l3_round_verdict` keeps reading it.
    l3_abort_loop = f"l3abort:{key}"
    # Three loop families share round_budget (spec §2.2 / AC-011):
    # L1↔L2, L3 convergence, task retry. Default 2 preserves AC-010's
    # 复评总轮数 ≤ 2. Approved stalled gates add one round each (AC-013).
    l3_budget = max(1, int(cfg["round_budget"]))
    l3_limit = l3_budget + _resume_credits(project_root, key)
    abort_limit = max(0, int(cfg.get("l3_abort_retry_limit", 1)))
    used = rounds.get(l3_loop, 0)
    abort_used = rounds.get(l3_abort_loop, 0)
    round_no = used + abort_used
    l3_report_src = (
        key_dir / "workers" / dispatch.task_key_for(key, f"l3-a{round_no}")
        / "output.md"
    )
    for prefix in (f"ap-{key}-l3-", f"ap-{key}-repair-"):
        if any(_is_in_flight(r) for r in rows if r["task_key"].startswith(prefix)):
            return False  # wait for the in-flight review/repair
    if round_no == 0:
        result = dispatch.dispatch(
            project_root, key, "l3-a1", "reviewer",
            _l3_prompt(key, 1),
            loop=l3_loop, attempt=1,
            read_scope=[f".agenticdoc/{key}", ".agenticdoc/goal.md"],
            timeline=st.timeline,
        )
        return result.ok
    registration_out: dict = {}
    verdict, worker_status, l3_source, fail_line = _l3_round_verdict(
        project_root, rows, key, round_no,
        registration_out=registration_out if cfg.get("xkey_repair", False) else None,
    )
    round_key = dispatch.task_key_for(key, f"l3-a{round_no}")
    l3_source_rel = (
        l3_source.relative_to(pathlib.Path(project_root)).as_posix()
        if l3_source is not None
        else (pathlib.Path(".agenticdoc") / key / "workers"
              / dispatch.task_key_for(key, f"l3-a{round_no}") / "output.md").as_posix()
    )
    if verdict == "aborted":
        # D-001/D-002/D-004: bounded dedicated reroll; the shared `l3_limit`
        # is untouched (the `used >= l3_limit` checks below still govern
        # ordinary rounds only). Budget spent => stall with the machine code
        # `l3-aborted` so `proposition_stalled` finds `reason_code == cause`.
        log_tail = _l3_worker_log_tail(
            key_dir / "workers" / round_key / "worker.log"
        )
        st.timeline.append(
            "l3-aborted", key=key,
            detail=(
                f"{round_key} worker status={worker_status} stream-closed"
                + (
                    f" → reroll {abort_used + 1}/{abort_limit}"
                    if abort_used < abort_limit
                    else f" → reroll budget exhausted {abort_used}/{abort_limit}"
                )
            ),
            data={
                "round": round_no,
                "task_key": round_key,
                "worker_status": worker_status,
                "output_bytes": _l3_output_bytes(key_dir, round_key),
                "done_exit_zero": bool(_L3_ABORT_DONE_ZERO_RE.search(log_tail)),
                "retry_used": abort_used,
                "retry_limit": abort_limit,
                "recorded_at": _iso_now(),
            },
        )
        if abort_used < abort_limit:
            result = dispatch.dispatch(
                project_root, key, f"l3-a{round_no + 1}", "reviewer",
                _l3_prompt(key, round_no + 1),
                loop=l3_abort_loop, attempt=abort_used + 1,
                read_scope=[f".agenticdoc/{key}", ".agenticdoc/goal.md"],
                timeline=st.timeline,
            )
            return result.ok
        _persist_l3_verdict(key_dir, "below", l3_report_src, st=st)
        mark_stalled(
            project_root, st, key,
            f"L3 流中止（{round_key}）重掷 {abort_used}/{abort_limit} 次仍未裁决",
            reason_code="l3-aborted", loop=l3_abort_loop,
            used_rounds=abort_used, round_limit=abort_limit, credits_used=0,
        )
        return False
    if verdict == "no-verdict":
        # The reviewer never rendered a verdict (crash / no output). Repairing
        # against a missing report is pointless and reporting `below` would pin
        # the real cause on the wrong layer (AC-012).
        round_key = dispatch.task_key_for(key, f"l3-a{round_no}")
        st.timeline.append(
            "l3-no-verdict", key=key,
            detail=f"l3-a{round_no} worker status={worker_status} → re-review",
        )
        if used >= l3_limit:
            _persist_l3_verdict(key_dir, "below", l3_report_src, st=st)
            mark_stalled(
                project_root, st, key,
                f"L3 无裁决（worker {worker_status}: {round_key}）达 {used}/{l3_limit} 轮",
                reason_code="l3-no-verdict", loop=l3_loop,
                used_rounds=used, round_limit=l3_budget,
                credits_used=l3_limit - l3_budget,
            )
            return False
        result = dispatch.dispatch(
            project_root, key, f"l3-a{round_no + 1}", "reviewer",
            _l3_prompt(key, round_no + 1),
            loop=l3_loop, attempt=used + 1,
            read_scope=[f".agenticdoc/{key}", ".agenticdoc/goal.md"],
            timeline=st.timeline,
        )
        return result.ok
    if l3_source is not None:
        record = _l3_provenance_record(
            key_dir, round_key, l3_source, verdict, fail_line=fail_line,
            registration=registration_out.get("registration", _REGISTRATION_UNSET),
        )
        _persist_l3_provenance(key_dir, record, st=st)
        if record["suspect"] and verdict == "meets":
            # fail-closed (D-002/D-007): a suspect meets-round never reaches
            # the done transaction; the only correction path is a fresh
            # reviewer round — never the repair path.
            st.timeline.append(
                "l3-source-suspect", key=key,
                detail=f"{record['round']}: " + "; ".join(record["reasons"]),
            )
            if used >= l3_limit:
                _persist_l3_verdict(key_dir, "below", l3_source, st=st)
                mark_stalled(
                    project_root, st, key,
                    f"L3 判定源取证可疑（{record['round']}）达 {used}/{l3_limit} 轮",
                    reason_code="l3-suspect", loop=l3_loop,
                    used_rounds=used, round_limit=l3_budget,
                    credits_used=l3_limit - l3_budget,
                )
                return False
            result = dispatch.dispatch(
                project_root, key, f"l3-a{round_no + 1}", "reviewer",
                _l3_prompt(key, round_no + 1),
                loop=l3_loop, attempt=used + 1,
                read_scope=[f".agenticdoc/{key}", ".agenticdoc/goal.md"],
                timeline=st.timeline,
            )
            return result.ok
    if verdict == "meets" and l3_source is not None:
        # I-1/I-2: a meets verdict always has a deciding source; the guard is
        # fail-closed redundancy (an impossible branch falls through to the
        # below path — no exception, no spin)
        dt_verdict, done_err = _done_transaction(project_root, st, key, l3_source)
        if dt_verdict != "below":
            flines = closure.failure_lines(done_err) if done_err else []
            if closure.has_achieved_failure(flines):
                # D-005 branch 2: gate-blocked on the achieved evidence draft.
                # Re-prompt the reviewer with the verbatim rejection lines
                # under a self-owned budget (a dispatch event interrupts the
                # advance streak, so the streak cannot bound this loop).
                if used >= l3_limit:
                    mark_stalled(
                        project_root, st, key,
                        f"closure reprompt exhausted {used}/{l3_limit} "
                        "(gate-blocked on evidence draft)",
                        reason_code="l3-reprompt-exhausted", loop=l3_loop,
                        used_rounds=used, round_limit=l3_budget,
                        credits_used=l3_limit - l3_budget,
                    )
                    # The L3 quality verdict and the done-gate vocabulary
                    # failure are orthogonal: keep the persisted verdict
                    # `meets` (writing below here would falsify the dossier).
                    return False
                st.timeline.append(
                    "l3-reprompt", key=key,
                    detail=(
                        f"gate-blocked on evidence draft; reprompt "
                        f"l3-a{round_no + 1} ({len(flines)} lines)"
                    ),
                )
                result = dispatch.dispatch(
                    project_root, key, f"l3-a{round_no + 1}", "reviewer",
                    closure.compose_reprompt_prompt(
                        _l3_prompt(key, round_no + 1), flines
                    ),
                    loop=l3_loop, attempt=used + 1,
                    read_scope=[f".agenticdoc/{key}", ".agenticdoc/goal.md"],
                    timeline=st.timeline,
                )
                return result.ok
            # advanced, or gated for a non-vocabulary reason (PASS lock /
            # OSError / index mismatch) — retried next tick via the
            # advance-stall streak (AC-006)
            return False
        # meets-but-short achieved draft → same repair path as below
    if used >= l3_limit:
        _persist_l3_verdict(key_dir, "below", l3_source, st=st, reason=fail_line)
        mark_stalled(
            project_root, st, key,
            f"L3 below {l3_limit} rounds (budget {l3_budget}, credits {l3_limit - l3_budget})"
            + (f"; fail: {_one_line(fail_line, 80)}" if fail_line is not None else ""),
            reason_code="l3-below", loop=l3_loop,
            used_rounds=used, round_limit=l3_budget,
            credits_used=l3_limit - l3_budget,
        )
        return False
    repair_base = f"repair-a{round_no}"
    fam = _family_rows(rows, key, repair_base)
    if not any(r["status"] == "done" for r in fam):
        repair_used = rounds.get(f"repair:{key}", 0)
        if any(_is_in_flight(r) for r in fam):
            return False
        if repair_used >= max(1, int(cfg["round_budget"])) + _resume_credits(project_root, key):
            _persist_l3_verdict(key_dir, "below", l3_source, st=st, reason=fail_line)
            mark_stalled(
                project_root, st, key,
                f"repair exhausted {repair_used} attempts at L3 round {used}"
                + (f"; fail: {_one_line(fail_line, 80)}" if fail_line is not None else ""),
                reason_code="l3-repair-exhausted", loop=f"repair:{key}",
                used_rounds=repair_used, round_limit=max(1, int(cfg["round_budget"])),
                credits_used=_resume_credits(project_root, key),
            )
            return False
        retry = repair_used > 0
        stem_arg = f"{repair_base}-a{repair_used + 1}" if retry else repair_base
        result = dispatch.dispatch(
            project_root, key, stem_arg, "repair",
            _repair_prompt(key, round_no, l3_source_rel, fail_line=fail_line),
            loop=f"repair:{key}", attempt=repair_used + 1,
            timeline=st.timeline,
        )
        return result.ok
    # repair for this round done → next L3 review round
    result = dispatch.dispatch(
        project_root, key, f"l3-a{round_no + 1}", "reviewer",
        _l3_prompt(key, round_no + 1),
        loop=l3_loop, attempt=used + 1,
        read_scope=[f".agenticdoc/{key}", ".agenticdoc/goal.md"],
        timeline=st.timeline,
    )
    return result.ok


def _append_pass_line(
    project_root: pathlib.Path, st: ConductorState, key: str, qg_path: pathlib.Path
) -> bool:
    """pm-state.md PASS evidence line under .mw/key-{key}.lock (atomic
    rewrite; idempotent — a PASS already present is not duplicated)."""
    project_root = pathlib.Path(project_root)
    pm_state = project_root / ".agenticdoc" / key / "pm-state.md"
    try:
        acquire_conductor_lock(project_root, f"key-{key}", st.timeline)
    except ConductorLockHeld:
        return False
    try:
        text = ""
        if pm_state.is_file():
            text = pm_state.read_text(encoding="utf-8", errors="replace")
        rel = qg_path.relative_to(project_root).as_posix()
        affected = qg_path.name.startswith("quality-gate-report-contract-")
        if any("PASS" in line and (not affected or rel in line)
               for line in text.splitlines()):
            return True
        line = f"- PASS: L3 quality gate meets — {rel} (autopilot {_iso_now()})"
        pm_state.parent.mkdir(parents=True, exist_ok=True)
        pm_state.write_text(
            text + ("" if text.endswith("\n") or text == "" else "\n") + line + "\n",
            encoding="utf-8", newline="\n",
        )
        return True
    except OSError as exc:
        st.timeline.append("config", key=key, detail=f"pm-state PASS write failed: {exc!r}")
        return False
    finally:
        mw_common.release_lock(lock_file(project_root, f"key-{key}"))


def _set_index_phase(project_root: pathlib.Path, key: str, phase: str) -> tuple[int, str]:
    """Rerun the framework's update_index.py set-phase (advance post-check
    repair, D-108 增补 2)."""
    try:
        script = advance.locate_platform_dir(project_root) / "scripts" / "update_index.py"
        proc = subprocess.run(
            [sys.executable, str(script), "set-phase", key, phase],
            cwd=str(project_root), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60,
        )
        return proc.returncode, (proc.stderr or "").strip()
    except (advance.AdvanceError, OSError, subprocess.TimeoutExpired) as exc:
        return 1, repr(exc)


def _contract_reverification_source(
    project: pathlib.Path, key: str, task_key: str, *, admit: bool = True,
) -> tuple[dict, object]:
    """Read pinned provenance; check live spend only for a new execution."""
    claim = _pm_owner(project, key)
    codex_pm.identifier(task_key)
    task_dir = codex_pm.child(project, ".agenticdoc", key, "workers", task_key)
    task_path = codex_pm.child(task_dir, "task.md")
    text = task_path.read_text(encoding="utf-8")
    rows = [row for row in codex_pm.queue(project)
            if row.get("task_key") == task_key]
    if (len(rows) != 1 or rows[0].get("status") != "done"
            or mw_common.worker_owner_key(rows[0]) != key
            or pathlib.Path(rows[0]["task_path"]).resolve() != task_path
            or mw_common.read_run_status(task_dir) != "done"):
        raise gate_effects.GateBlocked("needs-rerun: no completed original dispatched task source")
    binding = codex_pm.run_binding(task_dir)
    role = mw_common.read_task_header_scalar(text, "type")
    run_path = codex_pm.child(task_dir, "run.json")
    run = _read_json_file(run_path)
    if (not isinstance(run, dict) or run.get("schema") != 1
            or run.get("task_key") != task_key or run.get("owner_key") != key
            or run.get("kind") != role or run.get("status") != "done"
            or type(run.get("exit")) is not int or run["exit"] != 0
            or not isinstance(run.get("run_id"), str)
            or not run["run_id"].startswith(task_key + "@")):
        raise gate_effects.GateBlocked(
            "needs-rerun: original completed run identity unavailable or mismatched")
    face = dispatch.parse_workspace_write_face(project, text)
    if binding is None or role not in ("coding", "research") or not isinstance(
            face, write_face.WriteFace):
        raise gate_effects.GateBlocked(
            "needs-rerun: original role/write face/output binding unavailable")
    argv = codex_pm.acceptance_argv(text)
    card_ref = mw_common.read_task_header_scalar(text, "card_path")
    card_sha = mw_common.read_task_header_scalar(text, "card_sha256")
    if (not isinstance(card_ref, str) or not card_ref.startswith("tasks/")
            or pathlib.PurePosixPath(card_ref).parts != ("tasks", pathlib.PurePosixPath(card_ref).name)
            or not isinstance(card_sha, str)
            or re.fullmatch(r"[0-9a-f]{64}", card_sha) is None):
        raise gate_effects.GateBlocked("needs-rerun: original dispatched card identity unavailable")
    card_path = codex_pm.child(project, ".agenticdoc", key, *pathlib.PurePosixPath(card_ref).parts)
    card_text = card_path.read_text(encoding="utf-8")
    entries = dispatch._card_write_face_entries({"extras": dispatch.extract_card_extras(card_text)})
    card_face = dispatch.parse_workspace_write_face(project, dispatch.render_write_face_line(entries or []))
    if (dispatch.card_digest(card_path) != card_sha
            or codex_pm.acceptance_argv(card_text) != argv
            or mw_common.read_task_header_scalar(card_text, "type") != role
            or not isinstance(card_face, write_face.WriteFace)
            or card_face != face):
        raise gate_effects.GateBlocked("needs-rerun: dispatched card command/role/write face changed")
    coverage = set()
    for field, prefix in (("ac_refs", "AC"), ("vc_refs", "VC")):
        declared = mw_common.read_task_header_scalar(card_text, field)
        if declared is not None:
            coverage.update(re.findall(rf"\b{prefix}-\d{{3}}\b", declared))
    affected = contract_guard.contract_reverification_binding(
        project / ".agenticdoc" / key)
    if affected.get("status") == "pending":
        uncovered = set(affected["versions"]) - coverage
        if uncovered:
            raise gate_effects.GateBlocked(
                "needs-rerun: pinned card coverage missing " + ", ".join(sorted(uncovered)))
    cwd = pathlib.Path(mw_common.workspace_root(
        mw_common.load_target_config(project))).resolve()
    pinned = re.findall(r"^PM verification cwd: (.+)$", text, re.MULTILINE)
    if len(pinned) != 1 or pathlib.Path(json.loads(pinned[0])).resolve() != cwd:
        raise gate_effects.GateBlocked("needs-rerun: original dispatched acceptance cwd unavailable or changed")
    authority = operator_authority.verify_pm_authority(
        operator_authority.read_pm_authority(project, key))
    if authority.claim_id != claim or not authority.policy_sha256:
        raise gate_effects.GateBlocked("needs-rerun: original claimed authority unproven")
    usage, spend, reasons = contract_guard._pm_usage_reading(authority, project, key)
    loaded = decision_policy.load_policy(project)
    if reasons or not loaded.usable or loaded.policy is None:
        raise gate_effects.GateBlocked("needs-rerun: current hard budget unproven")
    for limit in loaded.policy.hard_limits if admit else ():
        used = usage.get(limit.usage_source)
        if (type(used) is not int or not 0 <= used < limit.limit
                or not decision_policy.check_spend(
                    loaded, unit=limit.unit, amount=spend[limit.unit],
                    usage={limit.unit: used}).allowed):
            raise gate_effects.GateBlocked("needs-rerun: current hard budget exhausted")
    timeout_text = mw_common.read_task_header_scalar(text, "timeout")
    if timeout_text is not None and (not timeout_text.isdecimal() or int(timeout_text) <= 0):
        raise gate_effects.GateBlocked("needs-rerun: invalid original task timeout")
    timeout_s = int(timeout_text) * 60 if timeout_text is not None else 3600
    return {
        "key": key, "task_key": task_key, "claim_id": claim,
        "binding": binding, "role": role,
        "run_sha256": _family_file_sha(run_path),
        "card_path": card_ref, "card_sha256": card_sha,
        "write_face": list(face.allow_entries),
        "write_face_deny": list(face.deny_entries),
        "argv": argv, "cwd": str(cwd), "timeout_s": timeout_s,
        "policy_sha256": authority.policy_sha256,
        **({"usage": usage, "spend": spend} if admit else {}),
    }, authority


def run_contract_reverification(
    project_root: pathlib.Path | str, key: str, *, task_key: str,
) -> dict:
    """Run only the original dispatched acceptance argv against current adoption.

    No command or authority is accepted from the caller or reverification_plan.
    Each attempt retains its raw outputs and receipt in a fresh directory.
    """
    project = pathlib.Path(project_root).resolve()
    key_dir = project / ".agenticdoc" / codex_pm.identifier(key)
    before = contract_guard.contract_reverification_binding(key_dir)
    if before.get("status") == "unaffected":
        return before
    if before.get("status") != "pending":
        return {"status": "needs-rerun", "reason": before.get("reason")}
    try:
        # Serialize admission and durable spending only; never hold this lock
        # while the original acceptance subprocess runs.
        with _family_lock(lock_file(project, f"contract-reverification-{key}")):
            source, authority = _contract_reverification_source(project, key, task_key)
            folder = codex_pm.child(key_dir, "evidence", "contract-reverification")
            folder.mkdir(parents=True, exist_ok=True)
            for previous in folder.glob("*/receipt.json"):
                observed = _read_json_file(previous)
                if observed is None or observed.get("status") == "incomplete":
                    raise gate_effects.GateBlocked(
                        "needs-rerun: unresolved prior execution; inspect before retry")
            run_dir = folder / uuid.uuid4().hex
            run_dir.mkdir()
            receipt = {
                "schema": 1, "status": "incomplete", "source": source,
                "before": before, "started_at": _iso_now(),
                "started_ns": time.time_ns(),
            }
            destination = run_dir / "receipt.json"
            _write_json_atomic(destination, receipt)
    except (OSError, ValueError, RuntimeError, operator_authority.AuthorityError) as exc:
        return {"status": "needs-rerun", "reason": str(exc)}
    try:
        result = xkey.run_verification(
            source["argv"], cwd=source["cwd"], run_dir=str(run_dir),
            timeout=source["timeout_s"])
        after = contract_guard.contract_reverification_binding(key_dir)
        fresh, _fresh_authority = _contract_reverification_source(
            project, key, task_key, admit=False)
        provenance = {name: value for name, value in source.items()
                      if name not in ("usage", "spend")}
        operator_authority.verify_pm_authority(authority)
        counts = result.get("red_counts") or {}
        receipt.update({
            "after": after, "result": result,
            "stdout_sha256": _family_file_sha(run_dir / "stdout.txt"),
            "stderr_sha256": _family_file_sha(run_dir / "stderr.txt"),
            "finished_at": _iso_now(),
        })
        receipt["status"] = ("passed" if before == after and provenance == fresh
            and type(counts.get("returncode")) is int
            and counts["returncode"] == 0 and counts.get("timed_out") is False
            else "needs-rerun")
    except (OSError, ValueError, RuntimeError, operator_authority.AuthorityError) as exc:
        receipt.update(status="needs-rerun", reason=str(exc), finished_at=_iso_now())
    with contract_guard.contract_publication_lock(key_dir):
        if contract_guard.contract_reverification_binding(key_dir) != before:
            receipt.update(status="needs-rerun",
                           reason="adopted contract changed before receipt publication")
        _write_json_atomic(destination, receipt)
    return {**receipt, "receipt_path": str(destination)}


def _current_contract_reverification(project: pathlib.Path, key: str) -> dict:
    """Consume retained execution receipts against the current original source."""
    key_dir = project / ".agenticdoc" / key
    current = contract_guard.contract_reverification_binding(key_dir)
    if current.get("status") != "pending":
        return current
    folder = key_dir / "evidence" / "contract-reverification"
    attempts = []
    for candidate in folder.glob("*/receipt.json"):
        record = _read_json_file(candidate)
        if (not isinstance(record, dict)
                or type(record.get("started_ns")) is not int
                or record["started_ns"] <= 0):
            return {**current, "reason": "reverification attempt ordering unproven"}
        attempts.append((record["started_ns"], candidate))
    latest = max((stamp for stamp, _path in attempts), default=None)
    selected = [path for stamp, path in attempts if stamp == latest]
    if len(selected) != 1:
        return {**current, "reason": "single latest reverification attempt unproven"}
    for path in selected:
        receipt = _read_json_file(path)
        if (receipt is None or receipt.get("schema") != 1
                or receipt.get("status") != "passed"
                or receipt.get("before") != current or receipt.get("after") != current):
            continue
        source = receipt.get("source")
        result = receipt.get("result")
        if not isinstance(source, dict) or not isinstance(result, dict):
            continue
        try:
            fresh, _authority = _contract_reverification_source(
                project, key, source.get("task_key"), admit=False)
            provenance = {name: value for name, value in source.items()
                          if name not in ("usage", "spend")}
            if fresh != provenance or path.resolve() != path:
                continue
            counts = result.get("red_counts")
            if (not isinstance(counts, dict)
                    or type(counts.get("returncode")) is not int
                    or counts["returncode"] != 0 or counts.get("timed_out") is not False):
                continue
            stdout = path.parent / "stdout.txt"
            stderr = path.parent / "stderr.txt"
            if (result.get("stdout_path") != str(stdout)
                    or not receipt.get("stdout_sha256")
                    or not receipt.get("stderr_sha256")
                    or _family_file_sha(stdout) != receipt["stdout_sha256"]
                    or _family_file_sha(stderr) != receipt["stderr_sha256"]):
                continue
            raw = stdout.read_bytes()
            header, separator, payload = raw.partition(b"\n")
            match = re.fullmatch(rb"# xkey-run .+ bytes=(\d+) sha256=([0-9a-f]{64})", header)
            if not separator or match is None:
                continue
            size = int(match.group(1))
            digest = hashlib.sha256(payload[:size]).hexdigest()
            if (len(payload) < size or payload[size:] not in (b"", b"\n")
                    or digest != match.group(2).decode("ascii")
                    or digest != result.get("sha256")):
                continue
            return {**current, "status": "verified",
                    "receipt_path": str(path), "receipt_sha256": _family_file_sha(path)}
        except (OSError, ValueError, TypeError, RuntimeError, operator_authority.AuthorityError):
            continue
    return {**current, "reason": "current admitted successful execution receipt missing or stale"}


def current_contract_done_problems(key_dir: pathlib.Path) -> list[str]:
    """Shared read-only receipt/QG consumer for native and conductor closure."""
    key_dir = pathlib.Path(key_dir).resolve()
    project = key_dir.parent.parent
    current = _current_contract_reverification(project, key_dir.name)
    if current.get("status") == "unaffected":
        return []
    if current.get("status") != "verified":
        return ["needs-rerun: " + str(current.get("reason") or
                "current adopted-contract execution proof required")]
    try:
        pm = (key_dir / "pm-state.md").read_text(encoding="utf-8")
        for path in (key_dir / "evidence").glob("quality-gate-report-contract-*.md"):
            content = path.read_text(encoding="utf-8")
            rows = re.findall(r"^- current_binding: (.+)$", content, re.MULTILINE)
            if len(rows) != 1:
                continue
            binding = json.loads(rows[0])
            if not isinstance(binding, dict) or binding.get("reverification") != current:
                continue
            canonical = json.dumps(binding, ensure_ascii=False, sort_keys=True,
                                   separators=(",", ":"))
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            if path.name != f"quality-gate-report-contract-{digest}.md":
                continue
            source = codex_pm.child(project, *pathlib.PurePosixPath(
                binding["l3_source"]).parts)
            text = source.read_text(encoding="utf-8")
            qg = _md_section(text, "## Quality Gate Report")
            if (hashlib.sha256(text.encode("utf-8")).hexdigest() != binding.get("l3_sha256")
                    or qg is None or current["receipt_sha256"] not in qg):
                continue
            expected = (f"# Quality Gate Report: {key_dir.name}\n\n"
                        f"- current_binding: {canonical}\n\n{qg}\n")
            rel = path.relative_to(project).as_posix()
            if content == expected and any("PASS" in line and rel in line
                                            for line in pm.splitlines()):
                if _current_contract_reverification(project, key_dir.name) == current:
                    return []
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return ["needs-rerun: current contract QG binding unreadable or malformed"]
    return ["needs-rerun: current execution receipt lacks matching L3/QG/PASS proof"]


def _done_transaction(
    project_root: pathlib.Path,
    st: ConductorState,
    key: str,
    l3_output: pathlib.Path,
) -> tuple[str, str]:
    """meets → mechanical done transaction (D-108 增补 1). Returns
    ``(verdict, err)`` with verdict advanced | below | gated; ``err`` carries
    the full advance stderr only on the gate-blocked advance-failure path
    (empty otherwise, D-001). Every step is check-before-write, so a crash
    mid-transaction resumes cleanly on the next tick (AC-022).

    G3 (T-10 / AC-011): the contract check is the FIRST check-before-write.
    Frozen AC/VC text that changed without an approval record refuses the
    advance (machine-classified `contract-refused` event + a
    `contract-unauthorized` stall gate) before any QG/achieved/pm-state
    write. No freeze sidecar => no identity anchor => no refusal, so keys
    from before this feature behave exactly as before (AC-013)."""
    project_root = pathlib.Path(project_root)
    key_dir = project_root / ".agenticdoc" / key
    # Refreezing authorizes the contract change; it does not prove that the
    # affected acceptance checks passed against the adopted versions. Check
    # this before even the crash-after-advance shortcut or any derived write.
    reverification = _current_contract_reverification(project_root, key)
    if reverification.get("status") not in ("unaffected", "verified"):
        detail = "contract reverification needs-rerun: " + str(
            reverification.get("reason") or "current affected verification receipt required")
        if not _timeline_has_event(project_root, "config", key, detail):
            st.timeline.append("config", key=key, detail=detail)
        return "gated", detail
    ks = state.read_key_states(project_root).get(key)
    if ks is not None and ks.phase.strip().upper() == "DONE":
        return "advanced", ""  # crash-after-advance resume
    contract = contract_guard.evaluate(
        key_dir, gates_dir(project_root), key=key
    )
    if not contract.ok:
        freeze_rel = contract_guard.freeze_path(key_dir).relative_to(
            project_root
        ).as_posix()
        changed = ", ".join(contract.changed_ids)
        st.timeline.append(
            "contract-refused", key=key,
            detail=f"AC/VC text changed without authorization: {changed}",
            data={
                "changed_ids": list(contract.changed_ids),
                "freeze_rel": freeze_rel,
                "carrier": contract.carrier,
            },
        )
        mark_stalled(
            project_root, st, key,
            f"AC/VC 生效文本被未授权改写（{changed}；freeze {freeze_rel}）"
            "——需人应答带 authorizes: [\"contract-change\"] 的门或回退文本",
            reason_code="contract-unauthorized",
        )
        return "gated", ""
    try:
        text = l3_output.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "below", ""
    qg = _md_section(text, "## Quality Gate Report")
    achieved = _md_section(text, "## Achieved")
    if qg is None or achieved is None:
        return "below", ""
    if reverification.get("status") == "verified":
        # An old L3 PASS cannot be relabelled with a fresh execution receipt.
        # The submitted QG section must explicitly review that exact receipt.
        receipt_sha = reverification["receipt_sha256"]
        if receipt_sha not in qg:
            return "gated", "needs-rerun: L3 QG does not reference the current reverification receipt SHA256"
    try:
        if _current_contract_reverification(project_root, key) != reverification:
            return "gated", "needs-rerun: contract verification changed before QG materialization"
        evidence_dir = key_dir / "evidence"
        evidence_dir.mkdir(parents=True, exist_ok=True)
        # Affected contracts reuse only the artifact bound to this actual
        # L3 source and current successful execution receipt. Historical QG
        # files remain byte-identical. Unaffected keys retain original reuse.
        if reverification.get("status") == "verified":
            qg_binding = {
                "reverification": reverification,
                "l3_source": l3_output.relative_to(project_root).as_posix(),
                "l3_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            }
            binding_text = json.dumps(qg_binding, ensure_ascii=False,
                                      sort_keys=True, separators=(",", ":"))
            binding_sha = hashlib.sha256(binding_text.encode("utf-8")).hexdigest()
            qg_path = evidence_dir / f"quality-gate-report-contract-{binding_sha}.md"
            content = (f"# Quality Gate Report: {key}\n\n"
                       f"- current_binding: {binding_text}\n\n{qg}\n")
            if qg_path.exists():
                if qg_path.read_text(encoding="utf-8") != content:
                    return "gated", "current QG artifact binding/content changed"
            else:
                with contract_guard.contract_publication_lock(key_dir):
                    if _current_contract_reverification(project_root, key) != reverification:
                        return "gated", "needs-rerun: proof changed before QG publication"
                    qg_path.write_text(content, encoding="utf-8", newline="\n")
        elif list(evidence_dir.glob("quality-gate-report-*.md")):
            qg_path = next(iter(sorted(evidence_dir.glob("quality-gate-report-*.md"))))
        else:
            qg_path = evidence_dir / (
                f"quality-gate-report-{time.strftime('%Y%m%d-%H%M%S')}.md"
            )
            qg_path.write_text(
                f"# Quality Gate Report: {key}\n\n"
                f"- generated_by: autopilot L3 (meets)\n"
                f"- generated_at: {_iso_now()}\n"
                f"- source: {l3_output.relative_to(project_root).as_posix()}\n\n"
                f"{qg}\n",
                encoding="utf-8", newline="\n",
            )
        # 1b. persist the L3 verdict for the closure dossier (AC-003):
        # l3-verdict.txt + l3-report.md, written once (check-before-write)
        if _current_contract_reverification(project_root, key) != reverification:
            return "gated", "needs-rerun: contract verification changed before L3 persistence"
        _persist_l3_verdict(key_dir, "meets", l3_output, st=st)
        # 2. achieved.md draft: write when absent/short; a ≥200B draft is
        #    replaced only when the persisted bad-draft marker authorizes it
        #    (D-003/D-004). Written atomically (tmp + os.replace) under the
        #    per-key lock, same scope as the marker deletion.
        achieved_path = key_dir / "achieved.md"
        new_draft = achieved.rstrip() + "\n"
        try:
            acquire_conductor_lock(project_root, f"key-{key}", st.timeline)
        except ConductorLockHeld:
            return "gated", ""  # lock held — retry next tick
        try:
            if _current_contract_reverification(project_root, key) != reverification:
                return "gated", "needs-rerun: contract verification changed before achieved materialization"
            current = (
                achieved_path.read_bytes() if achieved_path.is_file() else None
            )
            overwrite = current is not None and closure.overwrite_authorized(
                closure.read_bad_draft_marker(key_dir), current, []
            )
            if current is None or len(current) < 200 or overwrite:
                tmp = achieved_path.parent / (achieved_path.name + ".tmp")
                tmp.write_text(new_draft, encoding="utf-8", newline="\n")
                os.replace(tmp, achieved_path)
                if overwrite:
                    closure.delete_bad_draft_marker(key_dir)
        finally:
            mw_common.release_lock(lock_file(project_root, f"key-{key}"))
        # 3. 后验 ≥200B — short draft = L3 output quality issue → below path
        if achieved_path.stat().st_size < 200:
            st.timeline.append(
                "config", key=key,
                detail="L3 achieved draft < 200B → below (repair path, no padding)",
            )
            return "below", ""
        # H08 and receipt publication share this short check-and-publish boundary.
        with contract_guard.contract_publication_lock(key_dir):
            if _current_contract_reverification(project_root, key) != reverification:
                return "gated", "needs-rerun: contract verification changed before PASS materialization"
            if not _append_pass_line(project_root, st, key, qg_path):
                return "gated", ""  # lock held — retry next tick
        # 5. Both closure paths consume the same current receipt/QG binding.
        problems = current_contract_done_problems(key_dir)
        if problems:
            return "gated", "; ".join(problems)
        if _current_contract_reverification(project_root, key) != reverification:
            return "gated", "needs-rerun: contract verification changed before advance"
        try:
            decision_signoff_result.prepare_reviewed_done(key_dir, key)
        except (OSError, ValueError, RuntimeError) as exc:
            return "gated", str(exc)
        code, _out, err, ms = _timed_advance(
            key, "done", project_root, summary="autopilot L3 meets"
        )
        _record_advance_result(
            project_root, st, key, "verify->done", code, err,
            _load_effective_config(project_root), ms=ms,
        )
        if code != 0:
            # Failure scene: declare the rejected draft so a later round may
            # replace it only with authorization (D-003). Lock held → skip the
            # write (W1-shaped degradation); the gated return is unchanged.
            try:
                acquire_conductor_lock(project_root, f"key-{key}", st.timeline)
            except ConductorLockHeld:
                return "gated", err
            try:
                try:
                    closure.write_bad_draft_marker(
                        key_dir, closure.failure_lines(err)
                    )
                except OSError as exc:
                    st.timeline.append(
                        "config", key=key,
                        detail=f"bad-draft marker write failed: {exc!r}",
                    )
            finally:
                mw_common.release_lock(lock_file(project_root, f"key-{key}"))
            return "gated", err
        # advance exit=0 → lazily clear a marker left behind by a draft that
        # was repaired outside the transaction (bytes no longer match)
        try:
            acquire_conductor_lock(project_root, f"key-{key}", st.timeline)
        except ConductorLockHeld:
            pass
        else:
            try:
                closure.delete_bad_draft_marker(key_dir)
            finally:
                mw_common.release_lock(lock_file(project_root, f"key-{key}"))
        # 6. advance 后验 index：exit 0 后回读 phase 列；失配重跑 set-phase
        ks = state.read_key_states(project_root).get(key)
        if ks is None or ks.phase.strip().upper() != "DONE":
            st.timeline.append(
                "config", key=key,
                detail="index phase mismatch after advance done; rerunning set-phase",
            )
            code2, err2 = _set_index_phase(project_root, key, "DONE")
            ks = state.read_key_states(project_root).get(key)
            if code2 != 0 or ks is None or ks.phase.strip().upper() != "DONE":
                mark_stalled(
                    project_root, st, key,
                    f"index phase mismatch persists after set-phase rerun "
                    f"(exit {code2}: {err2[:150]})",
                    reason_code="index-phase-mismatch",
                )
                return "gated", ""
        return "advanced", ""
    except OSError as exc:
        st.timeline.append("config", key=key, detail=f"done transaction IO failed: {exc!r}")
        return "gated", ""


# ── Phase helpers ──────────────────────────────────────────────────────────

def _normalize_phase(raw: str) -> str:
    value = (raw or "").strip().lower()
    return value if value in PHASES else "spec"


def _next_phase(phase: str) -> str:
    return PHASES[min(PHASES.index(phase) + 1, len(PHASES) - 1)]


def _phase_artifact_present(key_dir: pathlib.Path, phase: str) -> bool:
    if phase in ("spec", "design", "plan"):
        return (key_dir / f"{phase}.md").is_file()
    if phase == "tasks":
        return any((key_dir / "tasks").glob("*.md"))
    if phase == "verify":
        return (key_dir / "achieved.md").is_file()
    return True  # execute (T-12 loop) / done (terminal)


def _plan_task_file_stems(plan_id: str) -> list[str]:
    """Candidate ``tasks/*.md`` stems for a plan-referenced ``T-NN-slug`` id.

    D-111 makes the tasks/ file stem the task identity; a plan may name that
    stem directly (``T-001-board-params-config-errors.md``) or document the
    id→file mapping as a prefix strip (plan §3 example:
    ``T-001-board-params-config-errors`` → ``tasks/001-board-params-config-errors.md``).
    Both name the same task, so both are candidates; the id is only missing
    when *neither* candidate has a file.
    """
    stems = [plan_id]
    if re.match(r"^T-\d{2,3}-", plan_id):
        stems.append(plan_id[2:])
    return stems


def _missing_plan_tasks(key_dir: pathlib.Path) -> list[dict]:
    """Plan-referenced T-NN-slug ids with no tasks/ file — synthetic
    blocking gaps for the tasks→execute boundary (D-111).

    Existence is judged against the id's candidate file stems
    (:func:`_plan_task_file_stems`), so a key that maps the plan id to a
    prefix-stripped file name — the shape 20+ keys in this workspace use —
    is not flagged as missing."""
    tasks_dir = key_dir / "tasks"
    present = {f.stem for f in tasks_dir.glob("*.md")} if tasks_dir.is_dir() else set()
    plan = _plan_text(key_dir)
    if not plan:
        return []
    try:
        retained = advance.inspect_plan(key_dir.parents[1], key_dir.name, roster_only=True)
    except advance.AdvanceError as exc:
        return [{"item": f"无法读取保留任务表：{exc}", "rule": "execute-gate"}]
    referenced = retained if retained is not None else sorted(set(re.findall(r"\bT-\d{2,3}-[A-Za-z0-9][A-Za-z0-9-]*", plan)))
    gaps = [
        {"item": f"plan 任务 {stem} 在 tasks/ 缺失", "rule": "execute-gate"}
        for stem in referenced
        if not (present & set(_plan_task_file_stems(stem)))
    ]
    if retained is not None:
        allowed = {stem for task in retained for stem in _plan_task_file_stems(task)}
        gaps.extend(
            {"item": f"tasks/{stem}.md 不在已复核的保留任务表", "rule": "execute-gate"}
            for stem in sorted(present - allowed)
        )
    return gaps


def _phase_writer_prompt(key: str, phase: str, nxt: str) -> str:
    return (
        f"为 key {key} 生成 {phase} 阶段 artifact（推进到 {nxt} 需要）:\n"
        f"- 遵循 AgenticTask 框架的 {phase} 产出规范（.agents/skills/agentic-task）\n"
        f"- 产出到 .agenticdoc/{key}/ 下对应文件\n"
        f"- 需要的证据留底写入 .agenticdoc/{key}/evidence/\n"
        + _plan_phase_instructions(phase)
        + _CONTRACT_CONSTRAINT
    )


def _plan_phase_instructions(phase: str) -> str:
    if phase == "spec":
        return (
            "在 spec.md 的 §0 写 ### spec_goal，正文依次两行（总长 ≤400 字）："
            "Goal ID: <key>/GOAL-01 与 目标: …。"
            "用一两句话写清能指导全部任务的主线目标，不列预定义不碰清单、不写静态停止条件或复述 AC；"
            "过程中对照主线做“缺了能不能正确跑通”剪枝并禁止发散。"
            "从规格事实提取。缺少依据的字段标记 [NEEDS-CONFIRMATION]。\n"
        )
    design_rule = (
        "在 design.md 的 Function Flow 中添加“### 必要功能路径”表，逐行写"
        " | FLOW-001 | 真实入口或触发 | 可观察结果 | 逗号分隔的 VC |。"
        "列全必需的正常路径和异常路径，并引用已定义的验证断言。"
    )
    if phase == "design":
        return design_rule + "\n"
    if phase == "plan":
        return (
            design_rule + " 若旧设计缺此表，在原 Function Flow 补列必要路径，保持已锁定 AC/VC。\n"
            "对照 goal.md、spec.md 的 AC 和 design.md 的功能流，在 plan.md 移除次要项并合并重复项。"
            "用“## 计划裁剪”记录理由，用“## 保留任务”表逐行写 | T-001-slug | 产出 |。"
            "在“## 闭环覆盖”表为每个 AC 和 FLOW 写一行"
            " | AC-001 或 FLOW-001 | 逗号分隔的保留任务 ID，或 existing: evidence/文件 | 逗号分隔的 VC |。"
            "引用已有能力前执行最小验证，将命令和结果写入引用文件。"
            "在 scope-review.json 记录逐项范围复核，引用真实 AC/FLOW，写明省略后会失败的入口及最小工作。"
            "越界或必要性未确认的工作从保留任务移出。通过 PLAN → TASKS 门禁后再拆卡。\n"
        )
    if phase == "tasks":
        return (
            "按 plan.md 的“保留任务”表生成任务卡，逐项承接其覆盖的 AC、FLOW 和 VC。"
            "范围复核覆盖整张卡；在 scope-review.json 的 cards 中按卡路径记录复核和 SHA-256。\n"
        )
    return ""


def _verifier_prompt(key: str, phase: str, nxt: str, blocking: list[dict]) -> str:
    gap_lines = "\n".join(
        f"- {g['item']} (rule={g['rule']})" for g in blocking
    )
    return (
        f"L2 验证 key {key} 的 {phase}-> {nxt} 边界证据。L1 机械审计报告缺口:\n"
        f"{gap_lines}\n"
        f"请逐项裁决：缺口是否真实、需要什么证据文件能闭合；"
        f"结论与证据指针写入你的 output.md。"
        + ("核对目标、设计的主路径和必要失败路径，指出可裁剪任务与覆盖缺口。" if phase == "plan" else "")
    )


def _fix_writer_prompt(
    key: str, phase: str, nxt: str, blocking: list[dict], project_root: pathlib.Path, attempt: int
) -> str:
    gap_lines = "\n".join(
        f"- {g['item']} (rule={g['rule']})" for g in blocking
    )
    verifier_out = (
        project_root / ".agenticdoc" / key / "workers"
        / dispatch.task_key_for(key, f"l2-{phase}-to-{nxt}-a{attempt}") / "output.md"
    )
    return (
        f"补证 key {key} 的 {phase}-> {nxt} 边界（L2 回合 {attempt} 修复动作）:\n"
        f"L1 缺口:\n{gap_lines}\n"
        f"verifier 裁决（如已产出）: {verifier_out}\n"
        f"生成/补齐证据文件使机械审计可闭合，不改动无关 artifact。\n"
        + _plan_phase_instructions(phase)
        + _CONTRACT_CONSTRAINT
    )


# ── G2 pending-gate reminders (mw-gate-verdict-hardening D-005..D-008) ──────
#
# The judgment lives only in Python (D-005): a gate pending past its next
# threshold with no non-terminal `_workers.parallel` row gets one
# `gate-reminder` timeline event plus one `phase:"remind"` ledger row. The
# count lives in the append-only ledger because the timeline's 200-event tail
# (~20 min) is far shorter than the second reminder's 60-min interval (D-006);
# the extension side (T-09) only relays the event and never re-judges.

GATE_REMINDER_EVENT = "gate-reminder"
_REMIND_PHASE = "remind"

# Suppression records (T-11 / AC-004): when a reminder is withheld the gate
# still gets one durable, readable record — a `phase:"remind-suppressed"`
# ledger row plus a `config` timeline event and a stderr line (the one
# fail-loud channel pair, `_emit_alarm`). The reason strings are exactly
# T-10's closed enum values for the three state suppressors, so the Python
# emitter and the TS status face can never disagree on the label. `not-due`
# is NOT a suppression (nothing was withheld) and `gate-queue-unreadable` is
# a queue-level fact, not a per-gate reason.
_REMIND_SUPPRESSED_PHASE = "remind-suppressed"
_SUPPRESS_KEY_IN_FLIGHT = "key-in-flight"
_SUPPRESS_CAP = "cap-reached"
_SUPPRESS_STAGE_TERMINAL = "stage-terminal"


def _reminder_count(rows: list[dict], gate_id: str) -> int:
    """Reminders already recorded for one gate (ledger truth, D-006).

    The existing ledger consumers all enter through `phase == "decide"`, so
    a `remind` row is invisible to the auto-decision machinery; this is the
    one reader that counts them."""
    return sum(
        1
        for row in rows
        if row.get("phase") == _REMIND_PHASE
        and str(row.get("gate_id")) == gate_id
    )


def pending_gate_reminders(
    pending: list[gates.Gate],
    rows: list[dict],
    reminder_counts: dict[str, int],
    now: float,
    after_min: int,
    max_reminders: int,
    stage_status: dict[int, str] | None = None,
    stage_of_key: dict[str, int] | None = None,
    silenced: list[tuple[gates.Gate, int, str]] | None = None,
) -> list[tuple[gates.Gate, int]]:
    """Pure decision (D-007/D-008 + T-11/AC-002): the `(gate, n)` pairs to
    remind about now.

    The conditions are checked in funnel order — that order IS the attribution
    priority the status face reports (AC-003), so the first condition that
    silences a gate is the reason attached to its record:

      1. the gate's OWN key has in-flight work (per-key, AC-002). An empty or
         unresolvable key is never silenced this way: the historical
         JCodingAss `gate-0007`/`gate-0008` are `stage-close` gates with an
         empty key and must stay remindable (fail-open, D-015);
      2. `n <= gate_reminder_max`. Past the cap no further INTERRUPT is sent —
         the cap is an interruption budget, not a silence switch (AC-004); the
         status face keeps the gate pending and marks "已达打断上限，仍待处理";
      3. the gate does not provably belong to a terminal autopilot stage
         (AC-002). The gate→stage resolution is two-level: the gate's own
         `stage` snapshot first, then `stage_of_key` on the gate's `key`. A
         gate whose stage cannot be resolved (a global gate, a key off the
         roadmap, a dangling stage number, an unknown status) is NOT
         suppressed — a missing record must never silence a reminder. The
         terminal family is `rank >= _STAGE_TERMINAL_RANK`, the very rank the
         stage-status write guard consumes, so the family has one definition;
      4. `age >= n * after_min` minutes, anchored on the gate's own
         `created_at` — never `expires_at` (every historical v1 gate lacks it).
    `stage_status`/`stage_of_key` are optional keyword inputs: when absent the
    judgment has no stage facts, condition 3 never fires, and every pre-AC-002
    caller stays byte-identical (fail-open, D-015).
    `silenced` (T-11/AC-004) is an optional observation sink: when passed, each
    gate skipped by conditions 1-3 appends `(gate, n, reason)`, `reason` drawn
    from the closed enum above. It carries no state and changes no decision —
    the IO shell uses it to leave one visible record per silenced gate, and it
    keeps the funnel written exactly once so a reason can never drift from the
    condition that actually fired.
    `pending` comes from `gates.pending_gates` (`status == "pending"`), so an
    answered gate drops out on the next tick with zero residual state (AC-006).
    """
    due: list[tuple[gates.Gate, int]] = []
    for gate in pending:
        n = reminder_counts.get(gate.id, 0) + 1
        key = gate.key or ""
        if key and any(_is_in_flight(row) and _row_belongs_to(row, key) for row in rows):
            if silenced is not None:
                silenced.append((gate, n, _SUPPRESS_KEY_IN_FLIGHT))
            continue
        if n > max_reminders:
            if silenced is not None:
                silenced.append((gate, n, _SUPPRESS_CAP))
            continue
        stage_number: int | None = gate.stage
        if stage_number is None and stage_of_key is not None and key:
            stage_number = stage_of_key.get(key)
        if stage_status is not None and stage_number is not None:
            rank = _STAGE_STATUS_RANK.get(stage_status.get(stage_number, ""))
            if rank is not None and rank >= _STAGE_TERMINAL_RANK:
                if silenced is not None:
                    silenced.append((gate, n, _SUPPRESS_STAGE_TERMINAL))
                continue
        anchor = mw_common._gate_created_epoch(gate.created_at)  # noqa: SLF001 — same-package private (doctor precedent)
        if anchor is None or (now - anchor) < n * after_min * 60:
            continue
        due.append((gate, n))
    return due


# ── Roadmap parse alarms (T-20) ──────────────────────────────────────────
#
# A broken keys-table row must never disable a capability that has nothing to
# do with that row. The E2Feature incident: one unescaped '|' inside a cell
# split a 3-column row into 4, the whole roadmap was judged unavailable, and
# that single failure silently disabled stage-terminal suppression AND (through
# `orchestrate`) every dispatch for two days. `roadmap.load_roadmap` now
# recovers or skips the damaged row; these helpers turn its `RoadmapWarning`s
# and any remaining structural `RoadmapError` into ONE operator-visible alarm
# per (file, line, kind) per conductor session, on the two existing visible
# channels: stderr (`.mw/conductor.log` under `mw serve`) and the timeline
# `config` event (replayed by `/autopilot timeline`, surfaced by the panel).
# No new log file is invented.

#: (file, line, kind) already announced this session (process lifetime).
_ROADMAP_ALARM_SEEN: set[tuple[str, int, str]] = set()


def _emit_alarm(
    st: ConductorState,
    detail: str,
    *,
    ev: str = "config",
    key: str | None = None,
    stage: int | None = None,
    data: dict | None = None,
) -> None:
    """The single fail-loud alarm channel pair (T-11/D4, T-20 precedent).

    One operator-visible record on BOTH existing channels: stderr (`mw serve`
    redirects the conductor's streams to `.mw/conductor.log`) and the timeline
    (replayed by `/autopilot timeline`, surfaced by the panel). Every roadmap
    alarm and every gate reminder/suppression goes through here, so an alarm
    can never silently pick only one of the two, and no second channel is
    invented (the `config` event name is existing vocabulary — a new name
    would break the cross-language EVENT_TYPES parity lock).
    """
    print(f"[conductor] {detail}", file=sys.stderr, flush=True)
    st.timeline.append(ev, key=key, stage=stage, detail=detail, data=data)


def _roadmap_alarm_line(exc_text: str) -> int:
    """Line number named inside a RoadmapError, or -1 when it names none."""
    match = re.search(r"line (\d+)", exc_text)
    return int(match.group(1)) if match else -1


def _emit_roadmap_failure(
    project_root: pathlib.Path, st: ConductorState, exc: Exception, *, context: str
) -> None:
    """One deduplicated operator-visible alarm for a structural roadmap failure
    (file path + line + reason + fix), delivered on stderr and the timeline."""
    path = str(roadmap.roadmap_path(project_root))
    key = (path, _roadmap_alarm_line(str(exc)), "structural")
    if key in _ROADMAP_ALARM_SEEN:
        return
    _ROADMAP_ALARM_SEEN.add(key)
    detail = (
        f"{context}: {path} - {exc} - fix: repair the reported line in {path} "
        f"(check: python autopilot/roadmap_check.py --project {project_root})"
    )
    _emit_alarm(st, detail)


def _emit_roadmap_warnings(
    project_root: pathlib.Path, st: ConductorState, rm: roadmap.Roadmap
) -> int:
    """Announce each recovered/skipped keys-table row once per session.

    Returns the number of newly announced warnings. The damage stays a fact
    (never swallowed): every recovered or skipped row gets one operator-visible
    alarm carrying file path + line + reason + fix."""
    emitted = 0
    for warning in rm.warnings:
        path = warning.path or str(roadmap.roadmap_path(project_root))
        key = (path, warning.lineno, warning.kind)
        if key in _ROADMAP_ALARM_SEEN:
            continue
        _ROADMAP_ALARM_SEEN.add(key)
        detail = f"roadmap parse warning: {warning.message()}"
        _emit_alarm(st, detail)
        emitted += 1
    return emitted


#: (roadmap path, problem text) already announced this session (process lifetime).
_ROADMAP_VALIDATION_SEEN: set[tuple[str, str]] = set()


def _emit_roadmap_validation(
    project_root: pathlib.Path, st: ConductorState, rm: roadmap.Roadmap
) -> int:
    """Announce each roadmap SEMANTIC problem once (AC-010, M-02).

    `roadmap.validate_roadmap` (dangling / self / forward-stage / cycle /
    duplicate key / empty goal / key-status mismatch) is the same validator the
    CLI and doctor run; until now the conductor never called it, so a broken key
    graph was a silent permanent lock. This is observation only — it never
    suppresses or authorizes a dispatch, so the fail-closed direction is
    unchanged. Parse warnings are skipped here because
    :func:`_emit_roadmap_warnings` already surfaces them (no double alarm).

    Deduplicated per (path, problem): a 4s tick cannot flood; a problem that is
    fixed and later recurs is announced again. Returns the number of newly
    announced problems.
    """
    path = str(roadmap.roadmap_path(project_root))
    problems = [
        problem for problem in roadmap.validate_roadmap(rm)
        if not problem.startswith("roadmap parse warning:")
    ]
    current = {(path, problem) for problem in problems}
    for seen in [item for item in _ROADMAP_VALIDATION_SEEN if item[0] == path]:
        if seen not in current:
            _ROADMAP_VALIDATION_SEEN.discard(seen)  # fixed: allow a recurrence
    emitted = 0
    for problem in problems:
        item = (path, problem)
        if item in _ROADMAP_VALIDATION_SEEN:
            continue
        _ROADMAP_VALIDATION_SEEN.add(item)
        _emit_alarm(st, f"roadmap validation: {problem}")
        emitted += 1
    return emitted


def _gate_stage_context(
    project_root: pathlib.Path,
    st: ConductorState,
) -> tuple[dict[int, str] | None, dict[str, int] | None]:
    """The stage facts one reminder pass needs, read from the roadmap ONCE
    (AC-002 / DD-11): `(stage_status, stage_of_key)`.

    A missing or structurally-unparseable roadmap degrades to `(None, None)`,
    which the pure judgment reads as "no suppression" (fail-open, D-015). The
    degraded state is announced once per (file, line) on stderr and the
    timeline — `mw serve` redirects the conductor's streams to
    `.mw/conductor.log`, and `/autopilot timeline` replays the config event —
    so it is visible rather than silent, and the tick never raises.

    Row-level keys-table damage is NOT structural anymore (T-20):
    `roadmap.load_roadmap` recovers an unescaped '|' row and skips an
    unrecoverable one, so a single bad row can no longer disable
    stage-terminal suppression. Only `roadmap.RoadmapError` (missing file,
    no stages, missing header, bad enum, ...) degrades the facts."""
    try:
        rm = roadmap.load_roadmap(roadmap.roadmap_path(project_root))
    except roadmap.RoadmapError as exc:
        _emit_roadmap_failure(
            project_root, st, exc,
            context=(
                "gate reminders: roadmap unavailable, "
                "stage-terminal suppression disabled this tick"
            ),
        )
        return None, None
    # The document IS usable: announce recovered/skipped rows without
    # disabling anything that is unrelated to them (T-20 degradation
    # localization).
    _emit_roadmap_warnings(project_root, st, rm)
    return (
        {stage.number: stage.status for stage in rm.stages if stage.status is not None},
        roadmap.stage_of_key(rm),
    )


def _gate_waited_seconds(gate: gates.Gate, now: float) -> int | None:
    """Seconds since the gate's own `created_at`, or None when unparsable.

    The reminder anchor is always the gate's `created_at` (never `expires_at`,
    absent on every historical v1 gate); None stays an honest "unknown" and is
    never rendered as a number."""
    anchor = mw_common._gate_created_epoch(gate.created_at)  # noqa: SLF001 — same-package private (doctor precedent)
    return None if anchor is None else max(0, int(now - anchor))


def _silence_bucket(gate: gates.Gate, now: float, after_min: int) -> int:
    """Rate-limit ordinal for one suppression record (T-11/AC-004).

    `floor(age_min / after_min)` — at most one record per gate per reminder
    window. This is spam control only: the suppression itself, the gate's
    pending state and the cap counter are all untouched, so a long silence can
    never become invisible."""
    waited_s = _gate_waited_seconds(gate, now)
    if waited_s is None or after_min <= 0:
        return 0
    return (waited_s // 60) // after_min


def _gate_action_hint(gate: gates.Gate) -> str:
    """The actionable tail of every reminder/suppression emission (AC-004)."""
    return f"-> act: /autopilot gate {gate.id} approve|reject --note <text>"


def _remind_pending_gates(
    project_root: pathlib.Path, st: ConductorState, cfg: dict
) -> None:
    """IO shell for the pure reminder decision: read the queue / gate / ledger
    facts, then (a) leave one visible record per silenced gate and (b) append
    one ledger row + one `gate-reminder` per due gate.

    Every emission goes through `_emit_alarm` (stderr + timeline), so neither a
    reminder nor a suppression can be silent (T-11 requirements 2/3/5). Earlier
    impls returned `[]` project-wide when ANY key had in-flight work, and the
    withheld reminders left zero trace; the reason is now per-key and every
    withheld reminder leaves a `remind-suppressed` row carrying gate id,
    reason and waited time.

    A corrupt gate queue is skipped here (the same policy as `orchestrate`);
    `tick`'s own goal check records the accompanying config event."""
    try:
        pending = gates.pending_gates(gates_dir(project_root))
    except gates.GateFormatError:
        return
    if not pending:
        return
    rows = mw_common.parse_workers_file(mw_common.workers_path(project_root))
    ledger = auto_decision_rows(project_root)
    counts = {gate.id: _reminder_count(ledger, gate.id) for gate in pending}
    seen_suppressed = {
        (str(row.get("gate_id")), str(row.get("reason")), row.get("bucket"))
        for row in ledger
        if row.get("phase") == _REMIND_SUPPRESSED_PHASE
    }
    stage_status, stage_of_key = _gate_stage_context(project_root, st)
    now = time.time()
    after_min = max(1, int(cfg.get("gate_reminder_after_min", 30)))
    max_reminders = max(1, int(cfg.get("gate_reminder_max", 2)))
    silenced: list[tuple[gates.Gate, int, str]] = []
    due = pending_gate_reminders(
        pending, rows, counts, now, after_min, max_reminders,
        stage_status=stage_status,
        stage_of_key=stage_of_key,
        silenced=silenced,
    )
    for gate, n, reason in silenced:
        bucket = _silence_bucket(gate, now, after_min)
        if (gate.id, reason, bucket) in seen_suppressed:
            continue
        waited_s = _gate_waited_seconds(gate, now)
        waited_min = None if waited_s is None else waited_s // 60
        waited = "?" if waited_min is None else f"{waited_min}m"
        detail = (
            f"gate reminder suppressed: {gate.id} {gate.kind} "
            f"key={gate.key or '-'} pending {waited} reason={reason}"
            + (" (已达打断上限，仍待处理)" if reason == _SUPPRESS_CAP else "")
            + f" {_gate_action_hint(gate)}"
        )
        _append_auto_decision_row(project_root, {
            "phase": _REMIND_SUPPRESSED_PHASE,
            "gate_id": gate.id,
            "gate_kind": gate.kind,
            "gate_key": gate.key or "",
            "reason": reason,
            "bucket": bucket,
            "reminder_n": n,
            "waited_min": waited_min,
            "suppressed_at": _iso_now(),
            "detail": detail,
        })
        _emit_alarm(
            st, detail,
            key=gate.key or None,
            stage=gate.stage,
            data={
                "gate_id": gate.id,
                "gate_kind": gate.kind,
                "gate_key": gate.key or "",
                "reason": reason,
                "waited_min": waited_min,
                "bucket": bucket,
                "suppressed": True,
            },
        )
    for gate, n in due:
        waited_s = _gate_waited_seconds(gate, now)
        waited_min = 0 if waited_s is None else waited_s // 60
        detail = (
            f"gate reminder: {gate.id} {gate.kind} key={gate.key or '-'} "
            f"pending {waited_min}m (reminder {n}/{max_reminders}) "
            f"reason=- {_gate_action_hint(gate)}"
        )
        _append_auto_decision_row(project_root, {
            "phase": _REMIND_PHASE,
            "gate_id": gate.id,
            "gate_kind": gate.kind,
            "gate_key": gate.key or "",
            "reminder_n": n,
            "reminded_at": _iso_now(),
            "detail": f"pending {waited_min}m >= {n * after_min}m",
        })
        _emit_alarm(
            st,
            detail,
            ev=GATE_REMINDER_EVENT,
            key=gate.key,
            stage=gate.stage,
            data={
                "gate_id": gate.id,
                "gate_kind": gate.kind,
                "gate_key": gate.key or "",
                "reminder_n": n,
                "waited_s": 0 if waited_s is None else waited_s,
                "after_min": after_min,
            },
        )


# ── G3 contract anchor first-sight freeze (T-23 / AC-025, VC-047) ──────────
#
# T-04 built the freeze-library and T-10 the done-gate consumer, but nothing in
# production ever CREATED the sidecar, so `evaluate` always read `no_anchor`
# and AC-011 could never refuse (G3 dormant). This step is the missing
# producer: the two acceptance boundaries (`design` accepts the AC text,
# `plan` accepts the VC text) anchor the identity exactly once. Historical keys
# are never backfilled (P-018) - their anchor needs the explicit
# `mw autopilot contract-freeze`.

#: `_index.parallel` phase -> (`block` name, freeze sidecar family) frozen at
#: first sight. Every other phase (spec/tasks/execute/verify/done/empty) is
#: deliberately absent: no retroactive anchoring.
_FIRST_SIGHT_BLOCKS: dict[str, tuple[str, str]] = {
    "design": ("ac", "spec"),
    "plan": ("vc", "design"),
}

_CONTRACT_FROZEN_EVENT = "contract-frozen"
_FIRST_SIGHT_SOURCE = "conductor-first-sight"


def _read_contract_text(path: pathlib.Path) -> str:
    """UTF-8 text of one acceptance artifact; ``""`` when it is absent.

    A boundary whose artifact is not on disk yet is simply not anchored, so a
    missing file is not an error here. Any other OSError (an unreadable file)
    propagates to the caller's single degrade path.
    """
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def _freeze_contract_first_sight(
    project_root: pathlib.Path, st: ConductorState, cfg: dict
) -> None:
    """Anchor the AC/VC identity at the design/plan acceptance boundaries.

    For every key whose ``_index.parallel`` phase is ``design`` (freeze the AC
    block) or ``plan`` (freeze the VC block): while that block is still empty,
    merge the freshly extracted family into the existing sidecar and write it
    ONCE. A non-empty block is never rewritten - the fast path is then a single
    ``read_freeze`` call with zero write and zero text parse (the tick runs at
    high frequency). A non-boundary phase is never touched (P-018: no
    backfill), and every failure is swallowed into a degraded
    ``contract-frozen`` event - this step must never break the tick (§9).
    """
    try:
        key_states = state.read_key_states(project_root)
    except (OSError, ValueError) as exc:
        # The unreadable index is an already-reported degraded state; record
        # the skip and let the tick proceed to orchestrate().
        st.timeline.append(
            _CONTRACT_FROZEN_EVENT,
            detail=f"first-sight skipped: index unreadable ({exc!r})",
            data={
                "block": "",
                "phase": "",
                "source": _FIRST_SIGHT_SOURCE,
                "freeze_rel": "",
                "ids": [],
            },
        )
        return
    for key in sorted(key_states):
        phase = (key_states[key].phase or "").strip().lower()
        block = _FIRST_SIGHT_BLOCKS.get(phase)
        if block is None:
            continue
        _freeze_block_first_sight(project_root, st, key, phase, block[0], block[1])


def _freeze_block_first_sight(
    project_root: pathlib.Path,
    st: ConductorState,
    key: str,
    phase: str,
    block: str,
    family: str,
) -> None:
    """One key's first-sight freeze of one family (never raises)."""
    key_dir = pathlib.Path(project_root) / ".agenticdoc" / key
    freeze_rel = contract_guard.freeze_path(key_dir).relative_to(project_root).as_posix()
    data = {
        "block": block,
        "phase": phase,
        "source": _FIRST_SIGHT_SOURCE,
        "freeze_rel": freeze_rel,
        "ids": [],
    }
    try:
        existing = contract_guard.read_freeze(key_dir)
        if existing is not None and existing.get(family):
            return  # anchored: one read, zero write, zero reparse
        source_name = (
            contract_guard.SPEC_FILE_NAME
            if family == "spec"
            else contract_guard.DESIGN_FILE_NAME
        )
        if not (key_dir / source_name).is_file():
            return  # no acceptance artifact to anchor (not an error)
        fresh = contract_guard.build_freeze(
            key,
            _read_contract_text(key_dir / contract_guard.SPEC_FILE_NAME),
            _read_contract_text(key_dir / contract_guard.DESIGN_FILE_NAME),
        )
        entries = fresh.get(family)
        if not isinstance(entries, dict) or not entries:
            return  # artifact present but no ids: nothing to anchor
        # Merge: keep the other family exactly as frozen, replace only the
        # target family with the current text. A non-empty target was returned
        # above, so a first-sight write never rewrites an existing block.
        merged = dict(fresh)
        for other in ("spec", "design"):
            if other == family:
                continue
            other_block = existing.get(other) if existing is not None else None
            merged[other] = dict(other_block) if isinstance(other_block, dict) else {}
        merged[family] = dict(sorted(entries.items()))
        contract_guard.write_freeze(key_dir, merged)
        st.timeline.append(
            _CONTRACT_FROZEN_EVENT,
            key=key,
            detail=f"{block} block frozen ({len(merged[family])} ids) from {source_name}",
            data={**data, "ids": sorted(merged[family])},
        )
    except (OSError, ValueError) as exc:
        # `read_freeze`/`extract_contract` are total, but the sidecar write can
        # fail (read-only checkout, disk full) and a racing directory removal
        # can raise OSError. Record the degradation and keep ticking.
        st.timeline.append(
            _CONTRACT_FROZEN_EVENT,
            key=key,
            detail=f"{block} block freeze failed: {exc!r}",
            data=data,
        )


def tick(project_root: pathlib.Path, st: ConductorState) -> str:
    """One conductor tick. Returns a short status word for logging/tests:
    idle | ok | halted-goal-change | lock-held | error. Never raises (§9)."""
    project_root = pathlib.Path(project_root)
    try:
        # 1. Beat first — liveness even when disabled (AC-019).
        st.timeline.append("beat")

        # 2. Enabled gate (layered effective config).
        cfg = _load_effective_config(project_root)
        if not cfg["enabled"] or cfg["paused"]:
            return "idle"

        # 2b. G2 pending-gate reminders (D-007): before the goal detection so
        # an open goal-change gate — which early-returns below — still reminds.
        _remind_pending_gates(project_root, st, cfg)

        # 2c. G3 first-sight contract anchor (AC-025/T-23): the design/plan
        # acceptance boundaries create the sidecar the done gate consumes.
        _freeze_contract_first_sight(project_root, st, cfg)

        # 3. A polling watermark is not a business approval. Reconcile the
        # actual goal with its bound judgement/consumption before dispatch.
        current = goal_mtime_ns(project_root)
        try:
            text = goal_path(project_root).read_text(encoding="utf-8")
        except FileNotFoundError:
            text = None
        try:
            goal_gates = [g for g in gates.enumerate(gates_dir(project_root)) if g.kind == "goal-change"]
        except gates.GateFormatError as exc:
            # Corrupt gate file (expected degraded state, e.g. a bad hand
            # edit): skip the tick + config event — the policy gates.enumerate
            # documents; the loop survives.
            st.timeline.append("config", detail=f"gate file corrupt, tick skipped: {exc}")
            return "ok"
        approved = _goal_change_approval(project_root, goal_gates, text)
        same_text = (
            st.goal_text is not None and text is not None
            and validity.compare_dependency_values("prose", st.goal_text, text).status in ("identical", "equivalent")
        )
        changed = current != st.goal_baseline or (st.goal_text is not None and not same_text)
        presentation_only = not goal_gates and not st.goal_halted and same_text
        if approved is not None or presentation_only:
            if st.goal_halted or changed:
                st.timeline.append(
                    "goal-snapshot",
                    detail=f"baseline refreshed to mtime_ns {current} after "
                    + (f"bound goal approval {approved.id}" if approved else "presentation-only goal change"),
                )
            st.goal_baseline = current
            st.goal_text = text
            st.goal_halted = False
        elif goal_gates or st.goal_halted or changed:
            try:
                acquire_conductor_lock(project_root, "gates", st.timeline)
            except ConductorLockHeld:
                return "lock-held"
            try:
                # Re-check under the lock. An answer arriving concurrently is
                # reconciled next tick; never overwrite it or mint another gate.
                latest = [g for g in gates.enumerate(gates_dir(project_root)) if g.kind == "goal-change"]
                if _goal_change_approval(project_root, latest, text) is not None:
                    return "ok"
                existing = latest[-1] if latest else None
                waiting = existing is not None and (
                    _goal_gate_matches(project_root, existing, text)
                    or (not existing.goal_sha256_after and existing.status in ("pending", "rejected"))
                )
                if not waiting:
                    goal_gate = gates.create(
                        gates_dir(project_root),
                        "goal-change",
                        "goal.md changed while autopilot is active — review the "
                        "new goal and approve resuming, or reject to stay halted.",
                        context_refs=[str(goal_path(project_root))],
                    )
                    if text is not None:
                        _rewrite_gate_fields(goal_gate, {
                            "goal_sha256_after": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                            "goal_diff": json.dumps({
                                "after_semantic_version": validity.semantic_version("prose", text).render(),
                            }),
                        })
                    # T-18: this site creates the gate directly (not through
                    # `_create_gate`), so it must stamp the time-effectiveness
                    # defaults itself — and BEFORE the `created` snapshot, or
                    # the T-06 `gate_file.sha256` replay binding breaks. T-20:
                    # `goal-change` is a pure human-decision gate, so the
                    # machine renders no judgement and there is NO reason_code
                    # to write; T-18's invented `goal-md-mtime-moved` was
                    # outside the frozen `REASON_CODES` set and is reverted.
                    dropped = _stamp_gate_defaults(goal_gate)
                    if dropped:
                        _log_dropped_gate_fields(st, goal_gate, dropped)
                    snapshot_gate_created(project_root, goal_gate)
                    st.timeline.append(
                        "goal-halt",
                        detail=f"goal.md mtime_ns {st.goal_baseline} -> {current}",
                    )
            finally:
                mw_common.release_lock(lock_file(project_root, "gates"))
            st.goal_halted = True
            return "halted-goal-change"
        else:
            st.goal_text = text

        # 4. Orchestration (T-10/T-11/T-12).
        orchestrate(project_root, st)
        return "ok"
    except gates.GateQueueUnreadable as exc:
        # AC-003/R-4: an unreadable gate queue (path is a regular file, EACCES,
        # ...) must be SAID, never folded into "0 pending". One `config` event
        # per tick keeps the degradation visible with no new event name.
        st.timeline.append("config", detail=f"gate queue unreadable: {exc}")
        return "error"
    except Exception as exc:  # noqa: BLE001 — §9: a tick never kills the loop
        st.timeline.append("config", detail=f"tick error: {exc!r}")
        return "error"


# ── Queue row helpers ──────────────────────────────────────────────────────

def _all_workers_dirs(project_root: pathlib.Path) -> list[pathlib.Path]:
    """Every */workers dir under .agenticdoc (keys + _scratch)."""
    base = pathlib.Path(project_root) / ".agenticdoc"
    if not base.is_dir():
        return []
    return [d for d in base.iterdir() if d.is_dir() for d in [d / "workers"] if d.is_dir()]


def _is_in_flight(row: dict) -> bool:
    return row.get("status", "") not in mw_common._TERMINAL_STATUSES  # noqa: SLF001 — same-package private (state.py precedent)


def _row_belongs_to(row: dict, key: str) -> bool:
    """Single canonical owner predicate (T-12/AC-021): delegate to
    `mw_common.row_belongs_to`; no local prefix/path rule may exist here."""
    return mw_common.row_belongs_to(row, key)


def _row_exists(rows: list[dict], task_key: str) -> bool:
    return any(row.get("task_key") == task_key for row in rows)


def _next_gen_stem(rows: list[dict], key: str, base: str) -> str:
    """Generation phase-writer stem: base-a<N>, N = existing rows + 1."""
    prefix = f"ap-{key}-{base}"
    count = sum(1 for row in rows if str(row.get("task_key", "")).startswith(prefix))
    return f"{base}-a{count + 1}"


def _deps_satisfied(deps: tuple[str, ...], status_of: dict[str, str]) -> bool:
    return all(status_of.get(dep) in _DEP_SATISFIED for dep in deps)


# ── Gate helpers (conductor is the sole gate creator, D-105) ──────────────

_PM_OPERATION = {
    "stage-confirm": "stage:open",
    "stage-close": "stage:close",
    "stalled": "key:resume",
    "budget-exhausted": "extension:soft-round",
}


def _pm_owner(project: pathlib.Path, owner: str) -> str:
    rows = [row for row in state.read_index(project) if row["key"] == owner]
    if len(rows) != 1 or rows[0]["status"] != "active" or os.environ.get("PI_WORKER_TASK"):
        raise gate_effects.GateBlocked("current PM does not own this key")
    claim = rows[0]["claim_id"]
    ids = {f"{socket.gethostname()}:{pid}" for pid in (os.getpid(), os.getppid())}
    parsed = mw_common.parse_synthetic_claim(claim)
    identity = f"{parsed[0]}:{parsed[1]}" if parsed else claim
    if identity not in ids or state.claim_state(claim) != state.CLAIM_LIVE:
        raise gate_effects.GateBlocked("current process is not the claimed PM host")
    return claim


def _current_pm_trigger(project: pathlib.Path, gate_id: str) -> gates.Gate:
    if not gates.GATE_ID_RE.fullmatch(gate_id):
        raise gate_effects.GateBlocked("invalid trigger gate id")
    path = gates_dir(project) / (gate_id + ".md")
    if path.resolve() != path:
        raise gate_effects.GateBlocked("redirected trigger gate")
    trigger = gates.parse(path)
    if trigger.id != gate_id or not trigger.historical or trigger.status != "pending" or trigger.kind not in _PM_OPERATION:
        raise gate_effects.GateBlocked("expected an unresolved H01-H05 conductor trigger")
    snapshots = (evidence.read_sidecar(path.parent, gate_id) or {}).get("snapshots", [])
    created = [row for row in snapshots if row.get("reason") == "created"]
    if len(created) != 1 or (created[0].get("gate_file") or {}).get("sha256") != _gate_file_sha256(path):
        raise gate_effects.GateBlocked("missing or changed original conductor trigger evidence")
    return trigger


def _pm_gate_matter(project, owner, trigger, material, preparation):
    if decision_points.entry_material_issues("dp-gate-approve", material):
        raise gate_effects.GateBlocked("incomplete gate material or PM note")
    if decision_points.preparation_issues("dp-gate-approve", preparation, material):
        raise gate_effects.GateBlocked("incomplete prepared gate basis")
    root_goal = goal_path(project)
    rm_path = roadmap.roadmap_path(project)
    if any(p.resolve() != p or not p.is_file() for p in (root_goal, rm_path)):
        raise gate_effects.GateBlocked("missing or redirected project goal or roadmap")
    rm = roadmap.load_roadmap(rm_path)
    if roadmap.validate_roadmap(rm):
        raise gate_effects.GateBlocked("roadmap structural validation failed")
    number = trigger.stage or roadmap.stage_of_key(rm).get(trigger.key)
    stage = roadmap.stage_by_number(rm, number)
    if stage is None or owner not in stage.key_names or trigger.key not in (None, owner):
        raise gate_effects.GateBlocked("trigger has no matching claimed stage/key")
    action = _PM_OPERATION[trigger.kind]
    if trigger.key and stage.key_status.get(owner) == "pending-review":
        action = "review:resume"
    subject = f"stage-{stage.number}" if trigger.kind.startswith("stage-") else owner
    if action == "extension:soft-round":
        if len(trigger.context_refs) != 1:
            raise gate_effects.GateBlocked("missing unique budget loop")
        subject = trigger.context_refs[0]
    note = json.dumps(material["pm_note"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    goal = root_goal.read_text(encoding="utf-8").strip()
    if not goal or not stage.goal.strip():
        raise gate_effects.GateBlocked("missing project or stage goal; clarify the requested outcome")
    # Prepared_at and presentation metadata do not create new business matters.
    dependencies = [
        validity.DependencyState("goal", "prose", goal),
        validity.DependencyState("stage", "structured", {"number": stage.number, "goal": stage.goal,
            "keys": [dataclasses.asdict(key) for key in stage.keys]}),
        validity.DependencyState("gate_material", "structured", material),
        validity.DependencyState("basis", "structured", preparation["basis_catalog"]),
    ]
    matter = validity.matter_for(owner, subject, action, dependencies, matter_kind="gate-action",
                                 contract_version="1", authority_required=True)
    return stage, matter, note


def prepare_conductor_gate(project_root: pathlib.Path, trigger_gate_id: str, *, owner_key: str,
                           material: dict, preparation: dict) -> gates.Gate:
    """Bind a real unresolved conductor trigger to this PM's original material, once.

    Produces only a pending T17 gate. T23 owns the actual request, parent note
    and basis records; the separate consumer checks the effect and its scope.
    """
    project = pathlib.Path(project_root).resolve()
    cfg = config.load_config(project)
    if not cfg["enabled"] or cfg["paused"] or cfg["auto_gate_mode"] != "live":
        raise gate_effects.GateBlocked("live automation is unavailable")
    _pm_owner(project, owner_key)
    with gate_effects._lock(lock_file(project, "gates")):
        trigger = _current_pm_trigger(project, trigger_gate_id)
        stage, matter, note = _pm_gate_matter(project, owner_key, trigger, material, preparation)
        if trigger.kind == "stage-close":
            # H02: only the PM's CURRENT submission, with every required key
            # still a valid finalize against the matter/evidence submitted now,
            # can prepare a close decision. A historical material copy never
            # qualifies and no other phase gate is waived.
            check = closure.stage_close_check(project, stage.number, list(stage.key_names))
            if not check.ok:
                raise gate_effects.GateBlocked(
                    "stage-close material is not the current PM submission: "
                    + "; ".join(check.issues)
                )
        for prior in gates.enumerate(gates_dir(project)):
            if prior.matter_ref != matter.matter_key:
                continue
            if prior.substantive_version == matter.substantive_version:
                return prior
            if prior.effect in ("unknown", "in-progress"):
                raise gate_effects.GateBlocked("the previous matter version has an unresolved action")
        original = f"trigger:{trigger.id}"
        path = gates.create(gates_dir(project), trigger.kind, trigger.question,
                            stage=stage.number, key=trigger.key, context_refs=[original],
                            matter_ref=matter.matter_key, substantive_version=matter.substantive_version, pm_note=note)
        snapshot_gate_created(project, path)
        return gates.parse(path)


def _prepared_trigger(project: pathlib.Path, gate: gates.Gate) -> gates.Gate:
    """The one live conductor trigger a prepared gate was created from."""
    refs = [ref[len("trigger:"):] for ref in gate.context_refs if ref.startswith("trigger:")]
    if len(refs) != 1 or not refs[0]:
        raise gate_effects.GateBlocked("prepared gate is not bound to one conductor trigger")
    trigger = _current_pm_trigger(project, refs[0])
    # Key-level triggers carry no stage of their own; preparation resolves it
    # from the roadmap and writes the resolved stage on the prepared gate.
    if (trigger.kind, trigger.key) != (gate.kind, gate.key) or (
            trigger.stage is not None and trigger.stage != gate.stage):
        raise gate_effects.GateBlocked("prepared gate does not match its conductor trigger")
    return trigger


def consume_conductor_gate(project_root: pathlib.Path, gate_id: str, *, store: lifecycle.LifecycleStore,
                           meta: lifecycle.DecisionMeta, claim_id: str, material: dict, preparation: dict,
                           observe: Callable[[gates.Gate], gate_effects.GateFacts]) -> gate_effects.GateEffectResult:
    """Consume an answered gate only through its original H01-H05 trigger.

    The caller owns the object adapter and the trusted facts; this entry binds
    them back to the real conductor trigger, the PM's unchanged material and the
    current substantive matter version. A missing authority source is refused
    before the T18 consumer records anything.
    """
    project = pathlib.Path(project_root).resolve()
    try:
        cfg = config.load_config(project)
        if not cfg["enabled"] or cfg["paused"] or cfg["auto_gate_mode"] != "live":
            raise gate_effects.GateBlocked("live automation is unavailable")
        claim = _pm_owner(project, meta.key)
        if claim != claim_id:
            raise gate_effects.GateBlocked("caller is not the live PM claim for this key")
        if not isinstance(gate_id, str) or not gates.GATE_ID_RE.fullmatch(gate_id):
            raise gate_effects.GateBlocked("invalid prepared gate id")
        path = gates_dir(project) / (gate_id + ".md")
        if path.resolve() != path:
            raise gate_effects.GateBlocked("redirected prepared gate")
        gate = gates.parse(path)
        if gate.historical or gate.transport is None:
            raise gate_effects.GateBlocked("expected a prepared H01-H05 decision gate")
        if gate.key not in (None, meta.key):
            raise gate_effects.GateBlocked("prepared gate belongs to another key")
        trigger = _prepared_trigger(project, gate)
        # An already reserved/applied effect is reconciled from its ledger and
        # object receipts; a one-way transition (e.g. review:resume -> running)
        # must not make the original matter unreadable on replay.
        if gate.effect not in ("applied", "in-progress", "unknown"):
            stage, matter, note = _pm_gate_matter(project, meta.key, trigger, material, preparation)
            if (gate.stage, gate.pm_note, gate.matter_ref, gate.substantive_version) != (
                    stage.number, note, matter.matter_key, matter.substantive_version):
                raise gate_effects.GateBlocked("prepared gate no longer matches current material or version")

        def observed(current: gates.Gate) -> gate_effects.GateFacts:
            facts = observe(current)
            if not facts.authority_source:
                raise gate_effects.GateBlocked("no trusted authority_source for this gate")
            return facts

        return gate_effects.consume_gate(
            project, gate_id, store=store, meta=meta, claim_id=claim, observe=observed)
    except gate_effects.GateBlocked as exc:
        return gate_effects.GateEffectResult("blocked", str(exc))
# ── T26 pm gate entry: normal PM prepare/consume with real object adapters ───
#
# The PM window (or a direct child, which is how ``mw.py`` runs) is the only
# caller these entries accept: conductor triggers and prepared decision gates
# stay separate, ordinary ticks never impersonate the PM, and the deployed
# operator authority source is the only authority. The adapters below bind each
# trigger kind to its real project object (roadmap stage/key, the bounded
# soft-round budget ledger) and write an effect record only after the object's
# own lock/CAS succeeded, so the consumer can prove the actual bytes.

_PREPARED_GATE_DIR = pathlib.Path(".agenticdoc") / "_autopilot" / "prepared-gates"
_GATE_EFFECT_DIR = pathlib.Path(".agenticdoc") / "_autopilot" / "gate-effects"
_BUDGET_EXTENSIONS = pathlib.Path(".agenticdoc") / "_autopilot" / "budget-extensions.jsonl"
_PREPARED_GATE_SCHEMA = 1
_BUDGET_EXTENSION_SCHEMA = 1
_USAGE_ROUND_SOURCES = frozenset({"rounds", "round", "used_rounds", "attempts"})


def _prepared_gate_sidecar(project: pathlib.Path, gate_id: str) -> pathlib.Path:
    return project / _PREPARED_GATE_DIR / (gate_id + ".json")


def _effect_record_path(project: pathlib.Path, gate: gates.Gate) -> pathlib.Path:
    digest = hashlib.sha256(gate.decision_ref.encode("utf-8")).hexdigest()[:32]
    return project / _GATE_EFFECT_DIR / f"{gate.kind}-{digest}.json"


def _read_json_file(path: pathlib.Path) -> dict | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def _write_json_atomic(path: pathlib.Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n",
                   encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _pm_book_layers(book: object) -> tuple[dict, dict]:
    """Read the PM's prepared dp-gate-approve book (material + preparation)."""
    if not isinstance(book, Mapping):
        raise gate_effects.GateBlocked("prepared book must be an object")
    dp = book.get("dp") or "dp-gate-approve"
    if dp != "dp-gate-approve":
        raise gate_effects.GateBlocked("a gate entry only accepts dp-gate-approve material")
    body = book.get("book") if isinstance(book.get("book"), Mapping) else book
    material = body.get("material")
    preparation = body.get("preparation")
    if not isinstance(material, Mapping) or not isinstance(preparation, Mapping):
        raise gate_effects.GateBlocked("prepared book needs material and preparation")
    material = dict(material)
    preparation = dict(preparation)
    if decision_points.entry_material_issues("dp-gate-approve", material):
        raise gate_effects.GateBlocked("incomplete gate material or PM note")
    if decision_points.preparation_issues("dp-gate-approve", preparation, material):
        raise gate_effects.GateBlocked("incomplete prepared gate basis")
    return material, preparation


def _pm_sidecar_binding_ok(read: Mapping, gate: gates.Gate) -> bool:
    return (
        read.get("gate_id") == gate.id
        and read.get("matter_ref") == gate.matter_ref
        and read.get("substantive_version") == gate.substantive_version
        and read.get("pm_note_sha256") == hashlib.sha256((gate.pm_note or "").encode("utf-8")).hexdigest()
    )


def _pm_book_meta(book: object, owner_key: str) -> lifecycle.DecisionMeta:
    """The PM identity frozen in the prepared book (never inferred from argv)."""
    if not isinstance(book, Mapping):
        raise gate_effects.GateBlocked("prepared book must be an object")
    body = book.get("book") if isinstance(book.get("book"), Mapping) else book
    raw = body.get("meta")
    if not isinstance(raw, Mapping):
        raise gate_effects.GateBlocked(
            "prepared book identity is missing; a real request needs logical_id/key")
    role = raw.get("actor_role") or "unknown"
    key = raw.get("key")
    logical_id = raw.get("logical_id")
    task_key = raw.get("task_key")
    if role != "pm" or key != owner_key:
        raise gate_effects.GateBlocked(
            "prepared book identity is not the current claimed PM key")
    if not isinstance(logical_id, str) or not logical_id:
        raise gate_effects.GateBlocked(
            "prepared book identity is missing; a real request needs logical_id/key")
    if task_key is not None and not isinstance(task_key, str):
        raise gate_effects.GateBlocked("prepared book task_key must be a string")
    try:
        return lifecycle.DecisionMeta(
            key=key, logical_id=logical_id, initiator_role="pm", task_key=task_key)
    except lifecycle.LifecycleInputError as exc:
        raise gate_effects.GateBlocked(f"prepared book identity is invalid: {exc}") from exc


def _pm_meta_record(
    book: object, owner_key: str, trigger: gates.Gate, matter: validity.Matter
) -> dict[str, object]:
    """The stable PM identity stored with the frozen sidecar at prepare time.

    A book that carries its own ``meta`` keeps that real identity. An older book
    without one is bound once, deterministically, to this trigger/matter version
    so a repeated tick never invents a second decision for the same matter.
    """
    body = book.get("book") if isinstance(book, Mapping) and isinstance(book.get("book"), Mapping) else book
    raw = body.get("meta") if isinstance(body, Mapping) else None
    if isinstance(raw, Mapping):
        role = raw.get("actor_role") or "unknown"
        logical_id = raw.get("logical_id")
        task_key = raw.get("task_key")
        if role != "pm":
            raise gate_effects.GateBlocked("prepared book identity is not a PM identity")
        if isinstance(logical_id, str) and logical_id:
            if task_key is not None and not isinstance(task_key, str):
                raise gate_effects.GateBlocked("prepared book task_key must be a string")
            # The key cell is the real claimed PM; the book's logical id is the
            # prepared case's stable id and is never replaced by a fresh UUID.
            return {"actor_role": "pm", "key": owner_key,
                    "logical_id": logical_id, "task_key": task_key}
    digest = hashlib.sha256(
        f"{trigger.id}|{matter.matter_key}|{matter.substantive_version}".encode("utf-8")
    ).hexdigest()[:24]
    return {"actor_role": "pm", "key": owner_key, "logical_id": "gateprep-" + digest,
            "task_key": None}


def _pm_meta_from_sidecar(raw: object, owner_key: str) -> lifecycle.DecisionMeta:
    """Rebuild the frozen PM identity of a prepared sidecar (old ones refuse)."""
    if not isinstance(raw, Mapping):
        raise gate_effects.GateBlocked("prepared sidecar has no PM identity")
    if raw.get("actor_role") != "pm" or raw.get("key") != owner_key:
        raise gate_effects.GateBlocked("prepared sidecar identity is not the current claimed PM key")
    logical_id = raw.get("logical_id")
    task_key = raw.get("task_key")
    if not isinstance(logical_id, str) or not logical_id:
        raise gate_effects.GateBlocked("prepared sidecar has no stable logical_id")
    if task_key is not None and not isinstance(task_key, str):
        raise gate_effects.GateBlocked("prepared sidecar task_key must be a string")
    try:
        return lifecycle.DecisionMeta(
            key=owner_key, logical_id=logical_id, initiator_role="pm", task_key=task_key)
    except lifecycle.LifecycleInputError as exc:
        raise gate_effects.GateBlocked(f"prepared sidecar identity is invalid: {exc}") from exc


def _matter_record(matter: validity.Matter) -> dict:
    return {
        "subject": matter.subject, "object": matter.object, "action": matter.action,
        "matter_kind": matter.matter_kind, "contract_version": matter.contract_version,
        "authority_required": matter.authority_required,
        "dependencies": [
            {"name": dep.name, "kind": dep.kind, "value": dep.value}
            for dep in matter.dependencies
        ],
    }


def _matter_from_record(raw: object) -> validity.Matter:
    if not isinstance(raw, Mapping) or not isinstance(raw.get("dependencies"), list):
        raise gate_effects.GateBlocked("persisted matter is incomplete")
    try:
        deps = tuple(
            validity.DependencyState(str(item["name"]), str(item["kind"]), item.get("value"))
            for item in raw["dependencies"] if isinstance(item, Mapping)
        )
        return validity.matter_for(
            str(raw["subject"]), str(raw["object"]), str(raw["action"]), deps,
            matter_kind=str(raw["matter_kind"]), contract_version=str(raw["contract_version"]),
            authority_required=bool(raw.get("authority_required")),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise gate_effects.GateBlocked(f"persisted matter is invalid ({type(exc).__name__})") from exc


def prepare_pm_gate(
    project_root: pathlib.Path, trigger_gate_id: str, *, owner_key: str, book: object
) -> gates.Gate:
    """Prepare one H01-H05 decision gate from the PM's real book, once.

    The trigger must be a live unresolved conductor gate, ``owner_key`` must be
    the current claimed PM window and a stage-close preparation must already
    satisfy the current-evidence/sign-off check. The material is persisted next
    to the prepared gate so the later consumer binds the same submission; the
    historical trigger keeps its bytes and is never rewritten.
    """
    project = pathlib.Path(project_root).resolve()
    material, preparation = _pm_book_layers(book)
    _pm_owner(project, owner_key)
    trigger = _current_pm_trigger(project, trigger_gate_id)
    for prior in gates.enumerate(gates_dir(project)):
        if prior.historical or f"trigger:{trigger.id}" not in prior.context_refs:
            continue
        if prior.effect in ("applied", "in-progress", "unknown"):
            raise gate_effects.GateBlocked(
                f"trigger {trigger.id} already produced an executed decision ({prior.id}); "
                "a further action needs a new trigger"
            )
    if trigger.kind == "stage-close":
        rm = roadmap.load_roadmap(roadmap.roadmap_path(project))
        stage = roadmap.stage_by_number(rm, trigger.stage or roadmap.stage_of_key(rm).get(trigger.key))
        if stage is None:
            raise gate_effects.GateBlocked("stage-close trigger has no matching stage")
        check = closure.stage_close_check(project, stage.number, list(stage.key_names))
        if not check.ok:
            raise gate_effects.GateBlocked(
                "stage-close material is not the current PM submission: " + "; ".join(check.issues)
            )
    prepared = prepare_conductor_gate(
        project, trigger_gate_id, owner_key=owner_key, material=material, preparation=preparation
    )
    _stage, stored_matter, _note = _pm_gate_matter(project, owner_key, trigger, material, preparation)
    sidecar = _prepared_gate_sidecar(project, prepared.id)
    payload = {
        "schema_version": _PREPARED_GATE_SCHEMA,
        "gate_id": prepared.id,
        "trigger_id": trigger.id,
        "owner_key": owner_key,
        "meta": _pm_meta_record(book, owner_key, trigger, stored_matter),
        "matter_ref": prepared.matter_ref,
        "substantive_version": prepared.substantive_version,
        "pm_note_sha256": hashlib.sha256((prepared.pm_note or "").encode("utf-8")).hexdigest(),
        "prepared_at": preparation.get("prepared_at"),
        "material": material,
        "preparation": preparation,
        "matter": _matter_record(stored_matter),
    }
    # Compare and persist one canonical JSON value (asdict keeps tuples in
    # dependency values; the file round-trip must compare equal on replay).
    payload = json.loads(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    with gate_effects._lock(lock_file(project, "gates")):
        existing = _read_json_file(sidecar)
        if existing is not None and existing != payload:
            raise gate_effects.GateBlocked("prepared gate already has different material")
        if existing is None:
            _write_json_atomic(sidecar, payload)
    return prepared


def _pm_lifecycle_store(project: pathlib.Path) -> lifecycle.LifecycleStore:
    redactor = decision.credential_redactor(None)
    if redactor is None:
        raise gate_effects.GateBlocked("the capture filter is unavailable; refusing an unproven ledger")
    return lifecycle.LifecycleStore.production(project, redact=redactor)


def _answered_gate_meta(
    project: pathlib.Path, gate: gates.Gate, owner_key: str
) -> tuple[lifecycle.LifecycleStore, lifecycle.DecisionMeta]:
    """Rebuild the PM meta from the frozen record-start of this gate's decision."""
    store = _pm_lifecycle_store(project)
    read = lifecycle.read_lifecycle(store)
    if any(getattr(read.stats, key) for key in
           ("bad_json", "bad_utf8", "unknown_schema", "oversized_line", "incomplete_tail")):
        raise gate_effects.GateBlocked("incomplete decision ledger")
    logical_id = gate.decision_ref.partition(":")[2] if gate.decision_ref else ""
    starts = [
        row for row in read.events
        if row.get("kind") == "record-start" and row.get("logical_id") == logical_id
        and row.get("key") == owner_key and row.get("initiator_role") == "pm"
    ]
    if len(starts) != 1 or not logical_id:
        raise gate_effects.GateBlocked("missing or conflicting PM decision record")
    start = starts[0]
    meta = lifecycle.DecisionMeta(
        key=owner_key, logical_id=logical_id, initiator_role="pm",
        task_key=start.get("task_key"), record_version=start.get("record_version"),
        task_before=start.get("task_before"),
    )
    return store, meta


def _pm_authority_source(project: pathlib.Path, owner_key: str):
    """Read the deployed authority source through the read-only PM adapter.

    ``operator_authority.read_pm_authority`` is the normal claimed-PM face: it
    derives the project id from the caller's real path, requires the live claim
    of this process (or its direct bridge parent) and reuses only the deployed
    T07 records. The observation is re-read before it is handed to a consumer, so
    a source root/version change is refused instead of being cached as a bearer.
    """
    try:
        observed = operator_authority.read_pm_authority(project, owner_key)
        fresh = operator_authority.verify_pm_authority(observed)
        return dict(fresh.records), tuple(fresh.trusted_writers)
    except Exception:  # noqa: BLE001 - any failure means "no trusted source"
        return {}, ()


def _pm_gate_stage(project: pathlib.Path, trigger: gates.Gate) -> roadmap.RoadmapStage:
    rm = roadmap.load_roadmap(roadmap.roadmap_path(project))
    stage = roadmap.stage_by_number(
        rm, trigger.stage if trigger.stage is not None else roadmap.stage_of_key(rm).get(trigger.key))
    if stage is None:
        raise gate_effects.GateBlocked("trigger has no matching stage")
    return stage


def _pm_expected_status(matter: validity.Matter, stage: roadmap.RoadmapStage) -> tuple[str, str]:
    if matter.action == "stage:open":
        return "stage", "pending"
    if matter.action == "stage:close":
        return "stage", "running"
    if matter.action == "key:resume":
        return "key", "stalled"
    if matter.action == "review:resume":
        return "key", "pending-review"
    return "budget", "exhausted"


def _pm_hard_checks(
    project: pathlib.Path, trigger: gates.Gate, matter: validity.Matter, *, applied: bool = False
) -> dict[str, bool]:
    """Machine checks evaluated now; a DP approval can never waive one."""
    cfg = config.load_config(project)
    checks = {
        "live-automation": bool(cfg.get("enabled") is True and not cfg.get("paused")
                                and cfg.get("auto_gate_mode") == "live"),
        "bound-trigger": trigger.status == "pending",
        "goal-present": bool(goal_path(project).is_file()
                             and goal_path(project).read_text(encoding="utf-8").strip()),
    }
    rm_path = roadmap.roadmap_path(project)
    if not rm_path.is_file():
        checks["roadmap-valid"] = False
        checks["target-state"] = False
        return checks
    try:
        rm = roadmap.load_roadmap(rm_path)
        checks["roadmap-valid"] = not roadmap.validate_roadmap(rm)
    except roadmap.RoadmapError:
        checks["roadmap-valid"] = False
        checks["target-state"] = False
        return checks
    try:
        stage = _pm_gate_stage(project, trigger)
        kind, expected = _pm_expected_status(matter, stage)
        post = {"stage:open": "running", "stage:close": "closed",
                "key:resume": "running", "review:resume": "running"}.get(matter.action)
        allowed = {expected} | ({post} if applied and post else set())
        if kind == "stage":
            checks["target-state"] = stage.status in allowed
            if matter.action == "stage:close":
                checks["current-material"] = closure.stage_close_check(
                    project, stage.number, list(stage.key_names)).ok
        elif kind == "key":
            checks["target-state"] = stage.key_status.get(str(matter.object)) in allowed
        else:
            checks["target-state"] = trigger.status == "pending"
    except (roadmap.RoadmapError, gate_effects.GateBlocked):
        checks["target-state"] = False
    return checks


def _pm_usage(project: pathlib.Path, matter: validity.Matter) -> dict[str, int]:
    """Cumulative usage for the policy's declared sources (unknown stays absent)."""
    loaded = decision_policy.load_policy(project)
    if loaded.policy is None:
        return {}
    rounds = state.used_rounds(_all_workers_dirs(project))
    usage: dict[str, int] = {}
    for limit in loaded.policy.hard_limits:
        source = limit.usage_source
        if source in _USAGE_ROUND_SOURCES:
            usage[source] = int(rounds.get(str(matter.object), 0))
        elif source in ("credits", "credits_used"):
            usage[source] = 0
    return usage


def _pm_spend(matter: validity.Matter, loaded: decision_policy.PolicyLoad) -> dict[str, int]:
    if loaded.policy is None:
        return {}
    delta = 1 if matter.action == "extension:soft-round" else 0
    return {limit.unit: delta for limit in loaded.policy.hard_limits}


def _roadmap_effect_apply(
    project: pathlib.Path, stage_number: int, key: str | None,
    expected: str, target_status: str, gate: gates.Gate,
) -> None:
    rm_path = roadmap.roadmap_path(project)
    with gate_effects._lock(lock_file(project, "roadmap")):
        rm = roadmap.load_roadmap(rm_path)
        stage = roadmap.stage_by_number(rm, stage_number)
        if stage is None:
            raise gate_effects.ActionNotApplied()
        current = stage.key_status.get(key) if key else stage.status
        if current != expected:
            raise gate_effects.ActionNotApplied()
        text = rm_path.read_text(encoding="utf-8")
        new_text = (roadmap.update_key_status(text, stage_number, key, target_status)
                    if key else roadmap.update_stage_status(text, stage_number, target_status))
        if new_text == text:
            raise gate_effects.ActionNotApplied()
        gates._write_atomic(rm_path, new_text)
        data = rm_path.read_bytes()
        record = {
            "schema_version": 1,
            "decision_ref": gate.decision_ref,
            "gate_id": gate.id,
            "action": gate.business,
            "object_path": rm_path.relative_to(project).as_posix(),
            "object_sha256": hashlib.sha256(data).hexdigest(),
            "stage": stage_number,
            "key": key,
            "field": "key_status" if key else "stage_status",
            "from": current,
            "to": target_status,
        }
        _write_json_atomic(_effect_record_path(project, gate), record)


def _roadmap_effect_inspect(
    project: pathlib.Path, gate: gates.Gate, stage_number: int, key: str | None,
    target_status: str,
):
    record = _read_json_file(_effect_record_path(project, gate))
    if record is None or record.get("decision_ref") != gate.decision_ref:
        return None
    rm_path = roadmap.roadmap_path(project)
    if record.get("object_path") != rm_path.relative_to(project).as_posix():
        return None
    try:
        data = rm_path.read_bytes()
        if hashlib.sha256(data).hexdigest() != record.get("object_sha256"):
            return None
        stage = roadmap.stage_by_number(roadmap.load_roadmap(rm_path), stage_number)
    except (OSError, roadmap.RoadmapError):
        return None
    if stage is None:
        return None
    current = stage.key_status.get(key) if key else stage.status
    if current != target_status:
        return None
    return gate_effects.ObjectReceipt(gate.decision_ref, hashlib.sha256(data).hexdigest())


def _budget_extension_rows(project: pathlib.Path) -> list[dict]:
    path = project / _BUDGET_EXTENSIONS
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    rows: list[dict] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _budget_effect_apply(project: pathlib.Path, gate: gates.Gate, loop: str) -> None:
    path = project / _BUDGET_EXTENSIONS
    with gate_effects._lock(lock_file(project, "budget")):
        rows = _budget_extension_rows(project)
        if any(row.get("decision_ref") == gate.decision_ref for row in rows):
            raise gate_effects.ActionNotApplied()
        used = state.used_rounds(_all_workers_dirs(project)).get(loop, 0)
        row = {
            "schema_version": _BUDGET_EXTENSION_SCHEMA,
            "decision_ref": gate.decision_ref,
            "gate_id": gate.id,
            "loop": loop,
            "amount": 1,
            "used_rounds": used,
            "applied_at": gates._iso_now(),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _budget_effect_inspect(project: pathlib.Path, gate: gates.Gate, loop: str):
    path = project / _BUDGET_EXTENSIONS
    if not path.is_file():
        return None
    rows = [row for row in _budget_extension_rows(project)
            if row.get("decision_ref") == gate.decision_ref and row.get("loop") == loop]
    if len(rows) != 1 or rows[0].get("amount") != 1:
        return None
    return gate_effects.ObjectReceipt(gate.decision_ref, hashlib.sha256(path.read_bytes()).hexdigest())


def _pm_bound_action(
    project: pathlib.Path, trigger: gates.Gate, gate: gates.Gate, matter: validity.Matter
) -> gate_effects.BoundAction:
    stage = _pm_gate_stage(project, trigger)
    kind, expected = _pm_expected_status(matter, stage)
    key = str(matter.object) if kind == "key" else None
    if kind == "budget":
        loop = str(matter.object)
        return gate_effects.BoundAction(
            matter.action, _BUDGET_EXTENSIONS,
            lambda _gate: _budget_effect_apply(project, gate, loop),
            lambda _gate: _budget_effect_inspect(project, gate, loop),
            lifecycle_action="record",
        )
    target = {"stage:open": "running", "stage:close": "closed"}.get(
        matter.action, "running")
    return gate_effects.BoundAction(
        matter.action, roadmap.roadmap_path(project).relative_to(project),
        lambda _gate: _roadmap_effect_apply(project, stage.number, key, expected, target, gate),
        lambda _gate: _roadmap_effect_inspect(project, gate, stage.number, key, target),
        lifecycle_action="record",
    )


def _pm_gate_facts(
    project: pathlib.Path, trigger: gates.Gate, gate: gates.Gate, matter_record: object,
    owner_key: str,
) -> gate_effects.GateFacts:
    # The matter is the one recorded at preparation time: applying the effect
    # mutates the stage it depends on, so a fresh recomputation would make the
    # same substantive version unreadable on replay.
    matter = _matter_from_record(matter_record)
    if (matter.matter_key != gate.matter_ref or matter.substantive_version != gate.substantive_version):
        raise gate_effects.GateBlocked("persisted matter does not match the prepared gate")
    loaded = decision_policy.load_policy(project)
    authority, writers = _pm_authority_source(project, owner_key)
    settled = gate.effect in ("applied", "in-progress", "unknown")
    action = (_pm_bound_action(project, trigger, gate, matter)
              if gate.business == "approve" else None)
    scope = (matter.action,)
    return gate_effects.GateFacts(
        matter=matter,
        pm_note=gate.pm_note or "",
        scope=scope,
        authority_source=authority,
        trusted_writers=writers,
        hard_checks=_pm_hard_checks(project, trigger, matter, applied=settled),
        usage_by_source=_pm_usage(project, matter),
        spend_by_unit=_pm_spend(matter, loaded),
        action=action,
    )


def consume_pm_gate(
    project_root: pathlib.Path, gate_id: str, *, owner_key: str, book: object | None = None
) -> gate_effects.GateEffectResult:
    """Consume one answered prepared gate from the current claimed PM window.

    The gate, its persisted preparation and the live trigger must still agree;
    the real adapter and the deployed operator authority source are bound here,
    never taken from the request.
    """
    project = pathlib.Path(project_root).resolve()
    try:
        claim = _pm_owner(project, owner_key)
        if not isinstance(gate_id, str) or not gates.GATE_ID_RE.fullmatch(gate_id):
            raise gate_effects.GateBlocked("invalid prepared gate id")
        path = gates_dir(project) / (gate_id + ".md")
        if path.resolve() != path:
            raise gate_effects.GateBlocked("redirected prepared gate")
        gate = gates.parse(path)
        if gate.historical or gate.transport != "answered":
            raise gate_effects.GateBlocked("expected an answered prepared decision gate")
        if gate.key not in (None, owner_key):
            raise gate_effects.GateBlocked("prepared gate belongs to another key")
        sidecar = _read_json_file(_prepared_gate_sidecar(project, gate_id))
        if sidecar is None:
            raise gate_effects.GateBlocked("no persisted PM preparation for this gate")
        if not _pm_sidecar_binding_ok(sidecar, gate):
            raise gate_effects.GateBlocked("prepared gate changed after the PM submission")
        material = sidecar.get("material")
        preparation = sidecar.get("preparation")
        if not isinstance(material, Mapping) or not isinstance(preparation, Mapping):
            raise gate_effects.GateBlocked("persisted PM preparation is incomplete")
        if book is not None:
            supplied_material, supplied_preparation = _pm_book_layers(book)
            if (json.dumps(supplied_material, sort_keys=True) != json.dumps(dict(material), sort_keys=True)
                    or json.dumps(supplied_preparation, sort_keys=True)
                    != json.dumps(dict(preparation), sort_keys=True)):
                raise gate_effects.GateBlocked("supplied book differs from the persisted PM submission")
        trigger = _prepared_trigger(project, gate)
        store, meta = _answered_gate_meta(project, gate, owner_key)
        result = consume_conductor_gate(
            project, gate_id, store=store, meta=meta, claim_id=claim,
            material=dict(material), preparation=dict(preparation),
            observe=lambda current: _pm_gate_facts(
                project, trigger, current, sidecar.get("matter"), owner_key),
        )
        if result.state == "applied":
            st = ConductorState(timeline.Timeline(timeline.timeline_path(project)), None)
            st.timeline.append(
                "gate-answered", key=gate.key, stage=gate.stage,
                detail=f"prepared {gate.kind} {gate.id} applied by its claimed PM ({claim})",
            )
            if gate.kind == "stage-close" and gate.stage is not None:
                _ensure_next_stage_gate(
                    project, st, roadmap.roadmap_path(project), gate.stage + 1)
        return result
    except gate_effects.GateBlocked as exc:
        return gate_effects.GateEffectResult("blocked", str(exc))


def _pm_decision_client(project: pathlib.Path, decision_ref: str, meta: lifecycle.DecisionMeta):
    """The one production decision client for this project (never a mock face)."""
    cfg, error = decision.DecisionConfig.from_project(project)
    if error or not cfg.enabled or cfg.transport != "timi-decisions":
        raise gate_effects.GateBlocked("decision transport is unavailable")
    return decision.DecisionClient(
        cfg, project_root=project,
        wire_scope=decision_wire.production_scope(
            project, origin="pm-prepared-gate", decision_id=decision_ref,
            dp="dp-gate-approve", key=meta.key, task_key=meta.task_key,
        ),
        credential_snapshot=decision.credential_snapshot(cfg))


def request_prepared_gate(
    project_root: pathlib.Path,
    prepared: gates.Gate,
    *,
    owner_key: str,
    book: object | None = None,
    material: object | None = None,
    preparation: object | None = None,
    meta: lifecycle.DecisionMeta | None = None,
    client: object | None = None,
) -> dict:
    """Prepare -> one real prepared request -> the formal TS answer writer.

    This is the shared protocol behind the normal PM gate/family CLI and the
    normal automatic tick. The model answer, its basis and the authorization
    never come from CLI JSON: the book/sidecar supplies the PM material,
    preparation and identity, the transport produces the one business decision,
    and ``gate-writer.ts`` deposits it. A recorded start without a recorded
    request is an unknown outcome and is not re-sent; a recorded request is
    reused without a second model call.
    """
    blocked = gate_effects.GateBlocked
    project = pathlib.Path(project_root).resolve()
    gate = gates.parse(prepared.path)
    _pm_owner(project, owner_key)
    sidecar = _read_json_file(_prepared_gate_sidecar(project, gate.id))
    if (sidecar is None or not _pm_sidecar_binding_ok(sidecar, gate)
            or sidecar.get("owner_key") != owner_key):
        raise blocked("prepared request has no valid canonical sidecar")
    canonical_meta = _pm_meta_from_sidecar(sidecar.get("meta"), owner_key)
    if book is not None:
        supplied_material, supplied_preparation = _pm_book_layers(book)
        supplied_meta = _pm_book_meta(book, owner_key)
        if (supplied_meta.logical_id != canonical_meta.logical_id
                or supplied_meta.task_key != canonical_meta.task_key):
            raise blocked("same matter belongs to the original logical decision; inspect its canonical request")
        if (supplied_material != sidecar.get("material")
                or supplied_preparation != sidecar.get("preparation")):
            raise blocked("prepared book differs from the canonical submission")
    if meta is not None and (meta.logical_id != canonical_meta.logical_id
                             or meta.key != canonical_meta.key
                             or meta.task_key != canonical_meta.task_key):
        raise blocked("request identity differs from the canonical preparation")
    meta = canonical_meta
    material = sidecar.get("material")
    preparation = sidecar.get("preparation")
    stored_matter = _matter_from_record(sidecar.get("matter"))
    if (stored_matter.matter_key != gate.matter_ref
            or stored_matter.substantive_version != gate.substantive_version):
        raise blocked("canonical matter does not match the prepared gate")
    family = sidecar.get("family")
    if family is not None:
        payload = sidecar.get("payload")
        if family not in _FAMILY_KINDS or not isinstance(payload, Mapping):
            raise blocked("canonical family payload is incomplete")
        current_matter = _family_matter(project, family, payload)
        if (current_matter.matter_key != gate.matter_ref
                or current_matter.substantive_version != gate.substantive_version
                or _family_note(family, payload) != gate.pm_note):
            raise blocked("canonical family payload no longer matches the gate")
    if gate.transport == "answered":
        return {"stage": "request", "status": "already-answered",
                "decision_ref": gate.decision_ref}
    if gate.effect in ("in-progress", "unknown"):
        raise blocked("prepared gate has an unresolved effect; inspect before retrying")
    if book is not None:
        material, preparation = _pm_book_layers(book)
    if not isinstance(material, Mapping) or not isinstance(preparation, Mapping):
        raise blocked("prepared request needs material and preparation")
    if meta is None:
        if book is None:
            raise blocked("prepared request needs the frozen PM identity")
        meta = _pm_book_meta(book, owner_key)
    if not isinstance(meta, lifecycle.DecisionMeta) or meta.key != owner_key:
        raise blocked("prepared request identity does not match the claimed PM key")
    decision_ref = f"dp-gate-approve:{meta.logical_id}"
    if gate.decision_ref not in (None, "", decision_ref):
        raise blocked("prepared gate is bound to another logical decision")
    store = _pm_lifecycle_store(project)
    try:
        read = lifecycle.read_lifecycle(store)
    except (lifecycle.LifecycleInputError, OSError) as exc:
        raise blocked(f"lifecycle ledger is not readable: {exc}") from exc
    if any(getattr(read.stats, name) for name in
           ("bad_json", "bad_utf8", "unknown_schema", "oversized_line", "incomplete_tail")):
        raise blocked("incomplete decision ledger; inspect before retry")
    events = list(read.events)
    start = next((row for row in events if row.get("kind") == "record-start"
                  and row.get("logical_id") == meta.logical_id), None)
    request = next((row for row in reversed(events) if row.get("kind") == "request"
                    and row.get("logical_id") == meta.logical_id), None)
    if start is not None and request is None:
        raise blocked("decision start recorded but no request result; inspect before retry")
    if request is None:
        # Re-read the original authority and cumulative budget before transport.
        if family is not None:
            try:
                authority = operator_authority.verify_pm_authority(
                    operator_authority.read_pm_authority(project, owner_key))
            except operator_authority.AuthorityError as exc:
                raise blocked(f"authority-source:{exc.reason}") from exc
            typed = _family_typed_request(family, payload)
            scope = [stored_matter.action]
            if family == "cross-key-repair":
                approval_values = payload.get("approval")
                if not isinstance(approval_values, Mapping):
                    raise blocked("repair approval is missing")
                try:
                    approval = xkey.RepairApproval(**dict(
                        approval_values, files=tuple(approval_values.get("files") or ())))
                except (TypeError, ValueError) as exc:
                    raise blocked("repair approval is invalid") from exc
                if (approval.target_key != typed.target_key
                        or approval.action != typed.action
                        or set(approval.files) != set(typed.files)
                        or not typed.files):
                    raise blocked("repair approval target/action/files scope mismatch")
                authority_ref = approval.authority_ref
                scope.extend((f"xkey-action:{typed.action}",
                              *(f"xkey-file:{file}" for file in typed.files)))
            else:
                authority_ref = typed.authority_ref
                if family == "goal-adoption":
                    scope.append(f"goal-version:{typed.target_version}")
                elif family == "contract-refreeze":
                    scope.extend(f"contract-item:{item}" for item in typed.items)
            resolved = decision_policy._resolve_authority(
                authority_ref, authority.records, tuple(scope), authority.trusted_writers)
            if resolved.issues:
                raise blocked("current family authority refused: " +
                              ", ".join(issue.code for issue in resolved.issues))
            usage, spend, reasons = contract_guard._pm_usage_reading(
                authority, project, owner_key)
            if reasons:
                raise blocked("current family budget refused: " + ", ".join(reasons))
            supply = contract_guard.TrustedSupply(
                project_root=project, key=owner_key, gate_id=gate.id,
                decision_ref=decision_ref, matter_ref=gate.matter_ref,
                substantive_version=gate.substantive_version,
                authority_source=authority.records, trusted_writers=authority.trusted_writers,
                usage=usage, spend=spend)
            reasons = contract_guard._check_budget(supply, project)
            if reasons:
                raise blocked("current family budget refused: " + ", ".join(reasons))
        try:
            started = lifecycle.record_start(store, meta, decision_id=decision_ref)
        except lifecycle.LifecycleInputError as exc:
            raise blocked(f"decision start was refused: {exc}") from exc
        if started.status != "written":
            # A concurrent tick recorded the same start between our read and
            # this write. It owns the one request; never send a second model
            # call from here.
            raise blocked(
                "decision start is already recorded by another window; inspect before retry")
        try:
            noted = lifecycle.record_note(
                store, meta, decision_id=decision_ref, pm_note=gate.pm_note or "",
                prepared_at=str(preparation["prepared_at"]))
        except lifecycle.LifecycleInputError as exc:
            raise blocked(f"PM note was refused: {exc}") from exc
        if not noted.recorded:
            raise blocked("PM note could not be recorded")
        client = client or _pm_decision_client(project, decision_ref, meta)
        try:
            result = client.request_prepared(
                "dp-gate-approve", dict(material), dict(preparation),
                actor_role="pm", logical_id=meta.logical_id)
        except decision.DecisionInputError as exc:
            raise blocked(f"prepared request was refused: {exc}") from exc
        except Exception as exc:  # noqa: BLE001 - CLI boundary reports, never tracebacks
            raise blocked(
                f"prepared request failed ({type(exc).__name__}); no decision result") from exc
        if not isinstance(result, Mapping):
            raise blocked("the transport returned no prepared result")
        scope = getattr(client, "_wire_scope", None)
        if scope is not None:
            point = decision_points.require_active_dp("dp-gate-approve")
            capture = decision_points._DecisionCapture(intent="answer")
            capture.attach(scope, "production-scope", dp_id=point.id, decision_id=decision_ref,
                           questions_version=point.questions_version)
            trigger = decision_points.Trigger.from_mapping(
                material, trigger_id=meta.logical_id, key=meta.key, task_key=meta.task_key,
            )
            decision_points.capture_prepared_result(capture, client, point, trigger, result, "auto")
        if result.get("business_decisions") == 1 and result.get("prepared_at"):
            try:
                recorded = lifecycle.record_request(
                    store, meta, decision_id=decision_ref, result=dict(result),
                    material=dict(material), preparation=dict(preparation))
            except lifecycle.LifecycleInputError as exc:
                raise blocked(f"decision result could not be recorded: {exc}") from exc
            if not recorded.recorded:
                raise blocked("decision result could not be recorded")
        source = "transport"
    else:
        if request.get("decision_id") != decision_ref or request.get("dp") != "dp-gate-approve":
            raise blocked("recorded request does not belong to this prepared gate")
        if (start is None or start.get("key") != owner_key
                or start.get("task_key") != meta.task_key
                or start.get("initiator_role") != "pm"
                or request.get("key") != owner_key
                or request.get("task_key") != meta.task_key):
            raise blocked("recorded request identity does not match the canonical preparation")
        try:
            digest = lifecycle._preparation_provenance(
                store, request, material, preparation)
        except lifecycle.LifecycleInputError as exc:
            raise blocked("recorded request preparation is unproven") from exc
        if request.get("basis_catalog_sha256") != digest:
            raise blocked("recorded request belongs to another prepared revision")
        notes = [row for row in events if row.get("kind") == "note"
                 and row.get("logical_id") == meta.logical_id
                 and row.get("key") == owner_key
                 and row.get("task_key") == meta.task_key
                 and row.get("decision_id") == decision_ref]
        if (len(notes) != 1 or notes[0].get("pm_note") != gate.pm_note
                or notes[0].get("prepared_at") != preparation.get("prepared_at")):
            raise blocked("recorded request lacks the canonical PM note")
        result = request
        source = "recorded-request"
    choice = result.get("choice")
    basis_text = result.get("basis_text")
    if result.get("available") is not True or result.get("business_decisions") != 1 \
            or not isinstance(choice, str) or not choice or not isinstance(basis_text, str) \
            or not basis_text.strip():
        reason = result.get("reason")
        if isinstance(reason, str) and reason in decision.REASON_CODES:
            raise blocked(f"the prepared request has no business answer to deposit ({reason})")
        raise blocked("the prepared request has no business answer to deposit")
    claim = _pm_owner(project, owner_key)
    from . import decision_recovery
    written = decision_recovery._run_gate_writer({
        "gateFile": str(prepared.path),
        "lockFile": str(project / ".mw" / "gates.lock"),
        "answeredBy": claim,
        "decision": choice,
        "modelBasis": basis_text,
        "decisionRef": decision_ref,
        "matterRef": prepared.matter_ref,
        "substantiveVersion": prepared.substantive_version,
    })
    if written.get("ok") is not True:
        raise blocked(f"gate writer refused: {written.get('error')}")
    answered = gates.parse(prepared.path)
    if (answered.transport != "answered" or answered.business != choice
            or answered.decision_ref != decision_ref
            or answered.model_basis != basis_text
            or answered.matter_ref != prepared.matter_ref
            or answered.substantive_version != prepared.substantive_version
            or answered.answered_by != claim):
        raise blocked("gate answer does not match the deposited decision")
    return {"stage": "request", "status": "answered", "source": source,
            "choice": choice, "decision_ref": decision_ref,
            "basis_id": result.get("basis_id")}


def record_gate_block(
    project: pathlib.Path, *, source: str, stage: str, key: str | None,
    gate_id: str | None, detail: str, decision_ref: str | None = None,
) -> None:
    dp = "dp-gate-approve"
    prefix = f"{dp}:"
    decision_blocked.record(
        project, source=source, stage=stage, key=key, gate_id=gate_id,
        result={
            "dp": dp,
            "reason": "gate-blocked",
            "detail": detail,
            "decision_id": decision_ref,
            "logical_id": decision_ref[len(prefix):]
            if decision_ref and decision_ref.startswith(prefix) else None,
        },
    )


def _prepared_tick_blocked(
    project: pathlib.Path, st: ConductorState, gate: gates.Gate, detail: str,
    *, stage: str = "preflight",
) -> None:
    record_gate_block(
        project, source="autopilot-tick", stage=stage, key=gate.key, gate_id=gate.id,
        decision_ref=gate.decision_ref, detail=detail,
    )
    text = f"prepared gate {gate.id} not evaluated: {detail}"
    if _timeline_has_event(project, "config", gate.key, text):
        return
    st.timeline.append("config", key=gate.key, detail=text)


def _prepared_tick_ready(
    project: pathlib.Path, trigger: gates.Gate, gate: gates.Gate,
    sidecar: Mapping, owner_key: str,
) -> str | None:
    """The protected source/policy/hard-budget/machine checks before a request."""
    matter = _matter_from_record(sidecar.get("matter"))
    if (matter.matter_key != gate.matter_ref
            or matter.substantive_version != gate.substantive_version):
        raise gate_effects.GateBlocked("persisted matter does not match the prepared gate")
    facts = _pm_gate_facts(project, trigger, gate, sidecar.get("matter"), owner_key)
    failed = sorted(name for name, ok in facts.hard_checks.items() if not ok)
    if failed:
        return "hard checks failed: " + ", ".join(failed)
    if not facts.authority_source or not facts.trusted_writers:
        return "no trusted authority source"
    cfg = config.load_config(project)
    loaded = decision_policy.load_policy(project)
    granted = decision_policy.evaluate_gate(
        loaded, choice="approve", hard_checks=dict(facts.hard_checks),
        automation_enabled=bool(cfg.get("enabled") is True and not cfg.get("paused")
                                and cfg.get("auto_gate_mode") == "live"),
        required_scope=facts.scope, authority_source=facts.authority_source,
        trusted_writers=facts.trusted_writers,
    )
    issues = [f"{i.code}:{i.field}" for i in granted.reasons if i.code != "choice-not-approve"]
    if issues:
        return "policy refused release: " + ", ".join(issues)
    if not granted.allowed:
        return "policy refused release"
    if loaded.policy is None or not loaded.policy.hard_limits:
        return "missing verifiable hard budget"
    units = {limit.unit for limit in loaded.policy.hard_limits}
    if set(facts.spend_by_unit) != units:
        return "missing or unknown action budget units"
    for limit in loaded.policy.hard_limits:
        delta = facts.spend_by_unit[limit.unit]
        used = facts.usage_by_source.get(limit.usage_source)
        if type(delta) is not int or delta < 0 or type(used) is not int \
                or not 0 <= used <= limit.limit:
            return f"invalid or exhausted hard budget: {limit.unit}"
        if delta and not decision_policy.check_spend(
                loaded, unit=limit.unit, amount=delta, usage={limit.unit: used}).allowed:
            return f"hard budget exceeded: {limit.unit}"
    dcfg, error = decision.DecisionConfig.from_project(project)
    if error or not dcfg.enabled or dcfg.transport != "timi-decisions":
        return "decision transport unavailable"
    return None


def evaluate_prepared_gates(
    project_root: pathlib.Path, st: ConductorState, cfg: dict
) -> None:
    """The normal live tick evaluates one ready prepared gate as the claimed PM.

    The frozen sidecar is the only material/identity source; the calling
    process must be the live PM (or its direct parent bridge), the protected
    authority source, policy, hard budget and machine checks must pass, and the
    one transport request/writer/consumer chain then runs exactly once. Off and
    shadow keep zero new production requests; a background service without the
    PM claim only collects.
    """
    mode = str(cfg.get("auto_gate_mode", "off") or "off")
    if mode != "live" or cfg.get("enabled") is not True or cfg.get("paused"):
        return
    try:
        all_gates = gates.enumerate(gates_dir(project_root))
    except gates.GateFormatError:
        return
    for gate in all_gates:
        if gate.historical or gate.transport != "pending":
            continue
        if gate.effect not in (None, "not-started"):
            continue
        sidecar = _read_json_file(_prepared_gate_sidecar(project_root, gate.id))
        if sidecar is None:
            _prepared_tick_blocked(project_root, st, gate, "missing persisted PM preparation")
            continue
        if not _pm_sidecar_binding_ok(sidecar, gate):
            _prepared_tick_blocked(project_root, st, gate,
                                   "prepared gate changed after the PM submission")
            continue
        owner_key = sidecar.get("owner_key")
        if not isinstance(owner_key, str) or not owner_key:
            _prepared_tick_blocked(project_root, st, gate, "sidecar has no owner key")
            continue
        try:
            _pm_owner(project_root, owner_key)
            meta = _pm_meta_from_sidecar(sidecar.get("meta"), owner_key)
            material = sidecar.get("material")
            preparation = sidecar.get("preparation")
            if not isinstance(material, Mapping) or not isinstance(preparation, Mapping):
                raise gate_effects.GateBlocked("persisted PM preparation is incomplete")
            trigger = _prepared_trigger(project_root, gate)
            reason = _prepared_tick_ready(
                project_root, trigger, gate, sidecar, owner_key)
        except (gate_effects.GateBlocked, lifecycle.LifecycleInputError) as exc:
            _prepared_tick_blocked(project_root, st, gate, str(exc))
            continue
        if reason:
            _prepared_tick_blocked(project_root, st, gate, reason)
            continue
        stage = "request"
        try:
            request_prepared_gate(
                project_root, gate, owner_key=owner_key,
                material=dict(material), preparation=dict(preparation), meta=meta)
            stage = "consume"
            result = consume_pm_gate(project_root, gate.id, owner_key=owner_key)
            if result.state == "blocked":
                _prepared_tick_blocked(project_root, st, gate, result.reason, stage=stage)
        except gate_effects.GateBlocked as exc:
            _prepared_tick_blocked(project_root, st, gate, str(exc), stage=stage)
        except Exception as exc:  # noqa: BLE001 - one gate never kills the tick
            _prepared_tick_blocked(
                project_root, st, gate, f"prepared tick error: {type(exc).__name__}", stage=stage)


# ── T26 normal consumers: H06/H07/H08 family entry ───────────────────────────
#
# The same PM book/prepared request/T10/TS-writer chain as H01-H05, but the
# three-axis gate is created from the family's typed request and the current
# project object instead of a conductor trigger. Consumption binds the answer
# to the persisted preparation, re-records the source transfer in T10, and
# delegates the actual write to the already-accepted T20 protected-source
# writers. No second writer, ledger, approval or authority source is added.

_FAMILY_KINDS = {
    "goal-adoption": "goal-change",
    "contract-refreeze": "stage-close",
    "cross-key-repair": "xkey-authorize",
}
_FAMILY_QUESTIONS = {
    "goal-adoption": "Adopt the exact new goal version under the current PM source?",
    "contract-refreeze": "Re-freeze the exact approved contract items for this key?",
    "cross-key-repair": "Authorize the exact restricted cross-key repair write?",
}


def _family_payload(book: object) -> tuple[str, dict]:
    if not isinstance(book, Mapping):
        raise gate_effects.GateBlocked("prepared family book must be an object")
    body = book.get("book") if isinstance(book.get("book"), Mapping) else book
    if (body.get("dp") or "dp-gate-approve") != "dp-gate-approve":
        raise gate_effects.GateBlocked("a family entry only accepts dp-gate-approve material")
    family = body.get("family")
    payload = body.get("payload")
    if family not in _FAMILY_KINDS:
        raise gate_effects.GateBlocked("unknown family entry")
    if not isinstance(payload, Mapping):
        raise gate_effects.GateBlocked("family payload is missing")
    return family, dict(payload)


def _family_typed_request(family: str, payload: Mapping):
    request = payload.get("request")
    if not isinstance(request, Mapping):
        raise gate_effects.GateBlocked("family request is missing")
    try:
        if family == "goal-adoption":
            return contract_guard.GoalAdoptionRequest(**{
                name: request[name] for name in (
                    "key", "previous_version", "current_version", "target_version",
                    "necessity", "impact", "authority_ref", "reverification_plan",
                )
            })
        if family == "contract-refreeze":
            values = dict(request)
            values["items"] = tuple(values.get("items") or ())
            values["acceptance_reductions"] = tuple(
                values.get("acceptance_reductions") or ())
            return contract_guard.FreezeChangeRequest(**values)
        from autopilot import xkey
        values = dict(request)
        values["files"] = tuple(values.get("files") or ())
        return xkey.RepairRequest(**values)
    except (KeyError, TypeError, ValueError) as exc:
        raise gate_effects.GateBlocked(
            f"family request is invalid ({type(exc).__name__})") from exc


def _family_note(family: str, payload: Mapping) -> str:
    note = payload.get("note")
    if not isinstance(note, str) or not note.strip():
        raise gate_effects.GateBlocked("family PM note is missing")
    return note


def _family_matter(project: pathlib.Path, family: str, payload: Mapping):
    request = _family_typed_request(family, payload)
    deps = [validity.DependencyState("request", "structured", dataclasses.asdict(request))]
    if family == "goal-adoption":
        before = payload.get("before_text")
        after = payload.get("after_text")
        if not isinstance(before, str) or not isinstance(after, str):
            raise gate_effects.GateBlocked("goal texts are missing")
        deps.append(validity.DependencyState(
            "goal", "structured", {"before": before, "after": after}))
        subject = request.key
        action = f"goal-adopt:{request.key}"
        obj = request.key
    elif family == "contract-refreeze":
        key_dir = project / ".agenticdoc" / request.key
        deps.append(validity.DependencyState(
            "contract", "structured",
            {"before": dict(request.before_versions),
             "after": dict(request.after_versions), "items": list(request.items)}))
        subject = request.key
        action = f"contract-change:{request.key}"
        obj = str(contract_guard.freeze_path(key_dir).relative_to(project))
    else:
        deps.append(validity.DependencyState(
            "write_scope", "structured",
            {"files": list(request.files), "target_key": request.target_key}))
        subject = request.target_key
        action = f"xkey-repair:{request.target_key}"
        obj = request.target_key
    deps.append(validity.DependencyState("note", "structured", _family_note(family, payload)))
    return validity.matter_for(
        subject, obj, action, deps, matter_kind="gate-action",
        contract_version="family-v1", authority_required=True)


def _family_gate_fields(family: str, payload: Mapping) -> dict[str, str]:
    if family == "goal-adoption":
        return {
            "goal_sha256_before": hashlib.sha256(
                str(payload["before_text"]).encode("utf-8")).hexdigest(),
            "goal_sha256_after": hashlib.sha256(
                str(payload["after_text"]).encode("utf-8")).hexdigest(),
        }
    if family == "contract-refreeze":
        return {"authorizes": json.dumps(["contract-change"])}
    request = _family_typed_request(family, payload)
    return {"write_scope": json.dumps(list(request.files))}


def _family_gate(project: pathlib.Path, family: str) -> gates.Gate | None:
    for gate in gates.enumerate(gates_dir(project)):
        if gate.historical or f"family:{family}" not in gate.context_refs:
            continue
        return gate
    return None


def _family_effect_path(project: pathlib.Path, gate: gates.Gate) -> pathlib.Path:
    return contract_guard.family_effect_path(project, gate)


def _family_target(project: pathlib.Path, family: str, request, payload: Mapping) -> pathlib.Path:
    """The real object this family entry is allowed to change."""

    if family == "goal-adoption":
        baseline = payload.get("baseline_path")
        if not isinstance(baseline, str) or not baseline:
            raise gate_effects.GateBlocked("goal baseline path is missing")
        return pathlib.Path(baseline)
    if family == "contract-refreeze":
        return contract_guard.freeze_path(project / ".agenticdoc" / request.key)
    ticket = payload.get("ticket")
    frozen = ticket.get("frozen_block") if isinstance(ticket, Mapping) else None
    file_value = frozen.get("file") if isinstance(frozen, Mapping) else None
    if not isinstance(file_value, str) or not file_value:
        raise gate_effects.GateBlocked("repair ticket or replacement bytes are missing")
    return project / file_value


def _family_expected_sha(
    project: pathlib.Path, family: str, request, payload: Mapping
) -> str | None:
    """The exact post-write bytes where the original writer is deterministic."""

    if family == "goal-adoption":
        baseline = pathlib.Path(str(payload["baseline_path"]))
        try:
            loaded = json.loads(baseline.read_text(encoding="utf-8"))
        except FileNotFoundError:
            loaded = {}
        except (OSError, ValueError):
            return None
        if not isinstance(loaded, dict):
            return None
        updated = dict(loaded)
        updated["goal_version"] = request.target_version
        content = json.dumps(updated, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        return hashlib.sha256(content.encode("utf-8")).hexdigest()
    if family == "cross-key-repair":
        new_text = payload.get("new_text")
        ticket = payload.get("ticket")
        frozen = ticket.get("frozen_block") if isinstance(ticket, Mapping) else None
        if not isinstance(new_text, str) or not isinstance(frozen, Mapping):
            return None
        file_value = frozen.get("file")
        line_range = frozen.get("line_range")
        if not isinstance(file_value, str) or not isinstance(line_range, (list, tuple)):
            return None
        try:
            start, end = int(line_range[0]), int(line_range[1])
            data = (project / file_value).read_bytes()
        except (OSError, ValueError, TypeError, IndexError):
            return None
        from autopilot import xkey
        lines = xkey._split_bytes_lines(data)
        if start < 1 or end > len(lines):
            return None
        replacement = new_text.encode("utf-8")
        if replacement:
            last = lines[end - 1]
            ending = b"\r\n" if last.endswith(b"\r\n") else (
                b"\r" if last.endswith(b"\r") else (b"\n" if last.endswith(b"\n") else b""))
            if ending and not replacement.endswith((b"\n", b"\r")):
                replacement += ending
        updated = b"".join(lines[:start - 1]) + replacement + b"".join(lines[end:])
        return hashlib.sha256(updated).hexdigest()
    return None


def _family_file_sha(path: pathlib.Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _freeze_versions_current(project: pathlib.Path, request) -> dict[str, str]:
    freeze = contract_guard.read_freeze(project / ".agenticdoc" / request.key)
    if freeze is None:
        return {}
    return contract_guard._freeze_versions(freeze)


def _family_freeze_written(project: pathlib.Path, request, record: Mapping) -> bool:
    versions = _freeze_versions_current(project, request)
    if not request.items:
        return False
    if any(versions.get(item) != request.after_versions.get(item) for item in request.items):
        return False
    approval_ref = record.get("approval_ref")
    log_path = contract_guard.adoption_log_path(project / ".agenticdoc" / request.key)
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if (
            isinstance(row, dict)
            and row.get("approval_ref") == approval_ref
            and row.get("items") == list(request.items)
            and row.get("after_versions") == dict(request.after_versions)
        ):
            return True
    return False


def _family_inspect(
    project: pathlib.Path, family: str, request, record: Mapping
) -> str | None:
    """Prove the reserved action from its actual target, never a status word."""

    target_value = record.get("target")
    if not isinstance(target_value, str) or not target_value:
        return None
    target = pathlib.Path(target_value)
    actual = _family_file_sha(target)
    if actual is None:
        return None
    pre = record.get("pre_sha256")
    if family in ("goal-adoption", "cross-key-repair"):
        expected = record.get("expected_sha256")
        if not isinstance(expected, str) or actual != expected or actual == pre:
            return None
        return actual
    if family == "contract-refreeze":
        if not _family_freeze_written(project, request, record):
            return None
        return actual
    return None


def _family_set_effect(project: pathlib.Path, gate: gates.Gate, effect: str) -> gates.Gate:
    with gate_effects._lock(lock_file(project, "gates")):
        current = gates.parse(gate.path)
        if current.decision_ref != gate.decision_ref:
            raise gate_effects.GateBlocked("family gate changed during its effect")
        gate_effects._replace_effect(current, effect)
    return gates.parse(gate.path)


@contextlib.contextmanager
def _family_lock(path: pathlib.Path):
    """Wait for the one matter lock: concurrent replays serialize, never co-write."""

    try:
        mw_common.acquire_lock(path, retries=600, base_delay=0.01, deadline_s=60)
    except RuntimeError as exc:
        raise gate_effects.GateBlocked(f"family lock busy: {path.name}") from exc
    try:
        yield
    finally:
        mw_common.release_lock(path)


def _family_write_effect(path: pathlib.Path, payload: dict) -> None:
    _write_json_atomic(path, payload)


def prepare_pm_family_gate(
    project_root: pathlib.Path, family: str, *, owner_key: str, book: object
) -> gates.Gate:
    """Create one real pending family gate from a complete PM book, once."""
    project = pathlib.Path(project_root).resolve()
    if family not in _FAMILY_KINDS:
        raise gate_effects.GateBlocked("unknown family entry")
    _pm_owner(project, owner_key)
    material, preparation = _pm_book_layers(book)
    payload_family, payload = _family_payload(book)
    if payload_family != family:
        raise gate_effects.GateBlocked("book family does not match the requested entry")
    matter = _family_matter(project, family, payload)
    note = _family_note(family, payload)
    request = _family_typed_request(family, payload)
    gate_key = request.target_key if family == "cross-key-repair" else request.key
    # Serialize the complete publication, including the sidecar, by matter.
    # The gates lock remains short-lived and is never held over transport.
    preparation_lock = "family-prepare-" + hashlib.sha256(
        matter.matter_key.encode("utf-8")).hexdigest()[:32]
    with _family_lock(lock_file(project, preparation_lock)):
        return _publish_pm_family_gate(
            project, family, owner_key, book, material, preparation, payload,
            matter, note, gate_key)


def _publish_pm_family_gate(
    project, family, owner_key, book, material, preparation, payload,
    matter, note, gate_key,
) -> gates.Gate:
    with gate_effects._lock(lock_file(project, "gates")):
        for prior in gates.enumerate(gates_dir(project)):
            if (prior.historical or prior.kind != _FAMILY_KINDS[family]
                    or prior.matter_ref != matter.matter_key):
                continue
            if prior.substantive_version == matter.substantive_version:
                existing = _read_json_file(_prepared_gate_sidecar(project, prior.id))
                if (existing is None or not _pm_sidecar_binding_ok(existing, prior)
                        or existing.get("owner_key") != owner_key
                        or existing.get("family") != family):
                    raise gate_effects.GateBlocked("same-matter preparation is missing or corrupt; inspect before retry")
                _pm_meta_from_sidecar(existing.get("meta"), owner_key)
                return prior
            if prior.effect in ("in-progress", "unknown"):
                raise gate_effects.GateBlocked("an earlier matter version has an unresolved effect")
        created = gates.create(
            gates_dir(project), _FAMILY_KINDS[family],
            _FAMILY_QUESTIONS[family],
            context_refs=[f"family:{family}", f"key:{owner_key}"],
            key=gate_key, pm_note=note, matter_ref=matter.matter_key,
            substantive_version=matter.substantive_version,
        )
        _rewrite_gate_fields(created, _family_gate_fields(family, payload))
        gate = gates.parse(created)
        sidecar = _prepared_gate_sidecar(project, gate.id)
        record = {
            "schema_version": _PREPARED_GATE_SCHEMA,
            "gate_id": gate.id,
            "owner_key": owner_key,
            "family": family,
            "meta": _pm_meta_record(book, owner_key, gate, matter),
            "matter_ref": gate.matter_ref,
            "substantive_version": gate.substantive_version,
            "pm_note_sha256": hashlib.sha256((gate.pm_note or "").encode("utf-8")).hexdigest(),
            "prepared_at": preparation.get("prepared_at"),
            "material": material,
            "preparation": preparation,
            "payload": payload,
            "matter": _matter_record(matter),
        }
        record = json.loads(json.dumps(record, ensure_ascii=False, sort_keys=True))
        _write_json_atomic(sidecar, record)
    return gate


def _family_consumption(project: pathlib.Path, gate: gates.Gate, payload: Mapping,
                        owner_key: str):
    family = next((ref[len("family:"):] for ref in gate.context_refs
                   if ref.startswith("family:")), None)
    request = _family_typed_request(family, payload)
    note = _family_note(family, payload)
    if family == "goal-adoption":
        baseline = payload.get("baseline_path")
        if not isinstance(baseline, str) or not baseline:
            raise gate_effects.GateBlocked("goal baseline path is missing")
        return contract_guard.consume_goal_adoption(
            project, request.key, choice=gate.business, request=request,
            baseline_path=pathlib.Path(baseline),
            before_text=str(payload["before_text"]), after_text=str(payload["after_text"]),
            gate_id=gate.id, decision_ref=gate.decision_ref, note=note,
            expected_matter_ref=gate.matter_ref,
            expected_version=gate.substantive_version,
            affected_bindings=tuple(payload.get("affected_bindings") or ()),
            unaffected_bindings=tuple(payload.get("unaffected_bindings") or ()),
        )
    if family == "contract-refreeze":
        approval = payload.get("approval")
        if not isinstance(approval, Mapping):
            raise gate_effects.GateBlocked("freeze approval is missing")
        approval = dict(approval)
        approval["items"] = tuple(approval.get("items") or ())
        approval["acceptance_reductions"] = tuple(
            approval.get("acceptance_reductions") or ())
        try:
            typed = contract_guard.FreezeChangeApproval(**approval)
        except (KeyError, TypeError, ValueError) as exc:
            raise gate_effects.GateBlocked(
                f"freeze approval is invalid ({type(exc).__name__})") from exc
        return contract_guard.consume_freeze_change(
            project, project / ".agenticdoc" / request.key, request=request,
            approval=typed, gate_id=gate.id, decision_ref=gate.decision_ref,
            note=note, expected_matter_ref=gate.matter_ref,
            expected_version=gate.substantive_version)
    from autopilot import xkey
    approval_payload = payload.get("approval")
    claim_payload = payload.get("claim_request")
    if not isinstance(approval_payload, Mapping) or not isinstance(claim_payload, Mapping):
        raise gate_effects.GateBlocked("repair approval or claim request is missing")
    approval_values = dict(approval_payload)
    approval_values["files"] = tuple(approval_values.get("files") or ())
    try:
        approval = xkey.RepairApproval(**approval_values)
        claim_request = validity.ClaimRequest(
            actor=str(claim_payload["actor"]), task_key=str(claim_payload["task_key"]),
            files=tuple(claim_payload.get("files") or ()))
    except (KeyError, TypeError, ValueError) as exc:
        raise gate_effects.GateBlocked(
            f"repair claim/approval is invalid ({type(exc).__name__})") from exc
    prepared = xkey.prepare_repair_consumption(
        project, key=owner_key, request=request, approval=approval,
        claim_request=claim_request, actor=claim_request.actor, role="worker",
        gate_id=gate.id, decision_ref=gate.decision_ref, note=note,
        expected_matter_ref=gate.matter_ref, expected_version=gate.substantive_version)
    if prepared.status != "authorized" or gate.business != "approve":
        return prepared
    ticket = payload.get("ticket")
    new_text = payload.get("new_text")
    if not isinstance(ticket, Mapping) or not isinstance(new_text, str):
        raise gate_effects.GateBlocked("repair ticket or replacement bytes are missing")
    return xkey.apply_repair_consumption(prepared, dict(ticket), new_text.encode("utf-8"))


def _family_complete(
    project: pathlib.Path,
    gate: gates.Gate,
    gate_file: pathlib.Path,
    effect_path: pathlib.Path,
    family: str,
    record: Mapping,
    object_sha: str,
    receipt: Mapping,
    claim: str,
    store: lifecycle.LifecycleStore,
    meta: lifecycle.DecisionMeta,
    *,
    duplicate: bool,
) -> gate_effects.GateEffectResult:
    """Record the real, inspected write before the gate may say ``applied``."""

    logical = gate.decision_ref.partition(":")[2]
    rows = lifecycle.read_lifecycle(store).events
    executed_id, settled_id = "family-executed-" + logical, "family-settled-" + logical
    executed = [
        row for row in rows
        if row.get("kind") == "lifecycle" and row.get("lifecycle") == "executed"
        and row.get("decision_id") == gate.decision_ref and object_sha in str(row.get("result") or "")
    ]
    if not executed:
        recorded = lifecycle.record_executed(
            store, meta, decision_id=gate.decision_ref, dp="dp-gate-approve",
            action="direct-exec", result=json.dumps(dict(receipt), sort_keys=True)[:1000],
            reason=str(record.get("action") or family),
            actor=("system", claim), event_id=executed_id)
        if not recorded.recorded:
            return gate_effects.GateEffectResult(
                "unknown", "actual write lacks its lifecycle receipt", gate.decision_ref)
    settled = [
        row for row in lifecycle.read_lifecycle(store).events
        if row.get("kind") == "lifecycle" and row.get("lifecycle") == "settled"
        and row.get("decision_id") == gate.decision_ref
    ]
    if not settled:
        recorded = lifecycle.record_settled(
            store, meta, decision_id=gate.decision_ref, dp="dp-gate-approve",
            outcome="ok", reason="family object changed by its protected writer",
            actor=("system", claim), event_id=settled_id)
        if not recorded.recorded:
            return gate_effects.GateEffectResult(
                "unknown", "actual write lacks settlement evidence", gate.decision_ref)
    applied = {
        "schema_version": 1,
        "decision_ref": gate.decision_ref,
        "gate_id": gate.id,
        "family": family,
        "action": record.get("action"),
        "target": record.get("target"),
        "object_sha256": object_sha,
        "status": "applied",
        "receipt": dict(receipt),
        "recorded_at": _iso_now(),
    }
    _write_json_atomic(effect_path, applied)
    _family_set_effect(project, gate, "applied")
    return gate_effects.GateEffectResult(
        "applied", "", gate.decision_ref,
        receipt=json.dumps(dict(receipt), sort_keys=True), duplicate=duplicate)


def consume_pm_family_gate(
    project_root: pathlib.Path, gate_id: str, *, owner_key: str, book: object | None = None
) -> gate_effects.GateEffectResult:
    """Consume one answered family gate through the T20 protected-source writer.

    The order is the T17/T18 one: durable ``in-progress`` reservation and T10
    consumption first, then the original writer, then the actual target receipt
    before ``applied`` + executed/settled. An interruption therefore leaves a
    resumable reservation, never a fake release. Recovery only inspects the real
    object and never repeats the writer or the PM request.
    """
    project = pathlib.Path(project_root).resolve()
    try:
        claim = _pm_owner(project, owner_key)
        if not isinstance(gate_id, str) or not gates.GATE_ID_RE.fullmatch(gate_id):
            raise gate_effects.GateBlocked("invalid family gate id")
        path = gates_dir(project) / (gate_id + ".md")
        if path.resolve() != path:
            raise gate_effects.GateBlocked("redirected family gate")
        gate = gates.parse(path)
        if gate.historical or gate.transport != "answered":
            raise gate_effects.GateBlocked("expected an answered family gate")
        family = next((ref[len("family:"):] for ref in gate.context_refs
                       if ref.startswith("family:")), None)
        if family not in _FAMILY_KINDS:
            raise gate_effects.GateBlocked("gate is not a family entry")
        sidecar = _read_json_file(_prepared_gate_sidecar(project, gate_id))
        if sidecar is None:
            raise gate_effects.GateBlocked("no persisted family preparation")
        if not _pm_sidecar_binding_ok(sidecar, gate) or sidecar.get("family") != family:
            raise gate_effects.GateBlocked("family gate changed after the PM submission")
        payload = sidecar.get("payload")
        if not isinstance(payload, Mapping):
            raise gate_effects.GateBlocked("persisted family payload is incomplete")
        if book is not None:
            supplied_material, supplied_preparation = _pm_book_layers(book)
            if (json.dumps(supplied_material, sort_keys=True)
                    != json.dumps(dict(sidecar.get("material") or {}), sort_keys=True)
                    or json.dumps(supplied_preparation, sort_keys=True)
                    != json.dumps(dict(sidecar.get("preparation") or {}), sort_keys=True)):
                raise gate_effects.GateBlocked("supplied book differs from the persisted submission")

        request = _family_typed_request(family, payload)
        effect_path = _family_effect_path(project, gate)
        matter_lock = "family-" + hashlib.sha256(gate.matter_ref.encode("utf-8")).hexdigest()[:32]
        with _family_lock(lock_file(project, matter_lock)):
            # Re-read under the one matter lock: a concurrent consumer may have
            # completed, reserved or observed this exact action already.
            gate = gates.parse(path)
            recorded = _read_json_file(effect_path)
            if recorded is None and gate.effect in ("in-progress", "unknown", "applied"):
                return gate_effects.GateEffectResult(
                    "unknown",
                    "unresolved family gate effect has no reservation/effect record; inspect only",
                    gate.decision_ref, duplicate=True)
            if recorded is not None and recorded.get("decision_ref") == gate.decision_ref:
                status = str(recorded.get("status") or "")
                if status == "applied":
                    object_sha = _family_file_sha(pathlib.Path(str(recorded.get("target"))))
                    if object_sha is None or object_sha != recorded.get("object_sha256"):
                        return gate_effects.GateEffectResult(
                            "unknown", "applied record does not match the actual object",
                            gate.decision_ref, duplicate=True)
                    store, meta = _answered_gate_meta(project, gate, owner_key)
                    receipt = dict(recorded.get("receipt") or {})
                    receipt["object_sha256"] = object_sha
                    return _family_complete(
                        project, gate, path, effect_path, family,
                        dict(recorded, action=recorded.get("action") or family),
                        object_sha, receipt, claim, store, meta, duplicate=True)
                if status in ("in-progress", "unknown"):
                    store, meta = _answered_gate_meta(project, gate, owner_key)
                    object_sha = _family_inspect(project, family, request, recorded)
                    if object_sha is not None:
                        receipt = dict(recorded.get("receipt") or {})
                        receipt["object_sha256"] = object_sha
                        return _family_complete(
                            project, gate, path, effect_path, family,
                            dict(recorded, action=recorded.get("action") or family),
                            object_sha, receipt, claim, store, meta, duplicate=True)
                    if gate.effect == "in-progress":
                        _family_set_effect(project, gate, "unknown")
                    unresolved = dict(recorded)
                    unresolved.update({
                        "status": "unknown", "state": "unknown",
                        "reason": "reserved effect is not proven by the actual target; inspect only",
                    })
                    _write_json_atomic(effect_path, unresolved)
                    return gate_effects.GateEffectResult(
                        "unknown",
                        "reserved family effect is not proven by the actual target; inspect before retry",
                        gate.decision_ref, duplicate=True)
                # A terminal refusal is a settled observation, not a release.
                return gate_effects.GateEffectResult(
                    str(recorded.get("state") or "blocked"),
                    str(recorded.get("reason") or "family action was not applied"),
                    gate.decision_ref, receipt=recorded.get("receipt"), duplicate=True)

            peers = [g for g in gates.enumerate(gates_dir(project))
                     if g.matter_ref == gate.matter_ref]
            if any(g.substantive_version != gate.substantive_version
                   and g.effect in ("in-progress", "unknown") for g in peers):
                raise gate_effects.GateBlocked("an earlier version has an unresolved effect")
            same = [g for g in peers if g.substantive_version == gate.substantive_version
                    and g.transport == "answered"]
            if any(g.decision_ref != gate.decision_ref or g.business != gate.business for g in same):
                raise gate_effects.GateBlocked("conflicting approvals for the same substantive matter")
            owners = [g for g in same if g.id != gate.id
                      and g.effect in ("in-progress", "unknown", "applied")]
            if owners:
                raise gate_effects.GateBlocked(
                    f"same matter owned by {owners[0].id}")

            if gate.business != "approve":
                result = _family_consumption(project, gate, payload, owner_key)
                reasons = "; ".join(result.reasons or ())
                _write_json_atomic(effect_path, {
                    "schema_version": 1, "decision_ref": gate.decision_ref,
                    "gate_id": gate.id, "family": family,
                    "action": None, "target": None,
                    "status": "not-applied", "state": "blocked",
                    "reason": reasons or result.status,
                    "receipt": dict(result.receipt or {}),
                    "recorded_at": _iso_now(),
                })
                return gate_effects.GateEffectResult(
                    "blocked", reasons or result.status, gate.decision_ref,
                    receipt=json.dumps(dict(result.receipt or {}), sort_keys=True))

            store, meta = _answered_gate_meta(project, gate, owner_key)
            logical = gate.decision_ref.partition(":")[2]
            target = _family_target(project, family, request, payload)
            reservation = {
                "schema_version": 1,
                "decision_ref": gate.decision_ref,
                "gate_id": gate.id,
                "family": family,
                "action": str(request.action) if family == "cross-key-repair" else family,
                "target": str(target),
                "pre_sha256": _family_file_sha(target),
                "expected_sha256": _family_expected_sha(project, family, request, payload),
                "approval_ref": (payload.get("approval") or {}).get("approval_ref")
                if isinstance(payload.get("approval"), Mapping) else None,
                "matter_ref": gate.matter_ref,
                "substantive_version": gate.substantive_version,
                "status": "in-progress",
                "state": "in-progress",
                "reserved_at": _iso_now(),
                "reserved_by": claim,
                "receipt": {},
            }
            # Nothing about the original object may be written before this
            # durable intent. A crash here resumes by inspection only.
            _write_json_atomic(effect_path, reservation)
            gate = _family_set_effect(project, gate, "in-progress")
            accepted = lifecycle.record_consumed(
                store, meta, decision_id=gate.decision_ref, dp="dp-gate-approve",
                answer=gate.business, actor=("system", claim),
                event_id="family-received-" + logical)
            if not accepted.recorded and accepted.status != "duplicate":
                _write_json_atomic(effect_path, dict(
                    reservation, status="not-applied", state="failed",
                    reason="family source transfer was not recorded"))
                _family_set_effect(project, gate, "failed")
                raise gate_effects.GateBlocked("family source transfer was not recorded")

            try:
                result = _family_consumption(project, gate, payload, owner_key)
            except gate_effects.GateBlocked as exc:
                _write_json_atomic(effect_path, dict(
                    reservation, status="not-applied", state="blocked",
                    reason=str(exc), recorded_at=_iso_now()))
                _family_set_effect(project, gate, "blocked")
                lifecycle.record_settled(
                    store, meta, decision_id=gate.decision_ref, dp="dp-gate-approve",
                    outcome="pending", reason=str(exc),
                    actor=("system", claim), event_id="family-settled-" + logical)
                return gate_effects.GateEffectResult(
                    "blocked", str(exc), gate.decision_ref)
            except Exception as exc:  # noqa: BLE001 - reconcile, never retry the writer
                _write_json_atomic(effect_path, dict(
                    reservation, status="unknown", state="unknown",
                    reason=f"writer failed ({type(exc).__name__}); inspect the actual target"))
                _family_set_effect(project, gate, "unknown")
                return gate_effects.GateEffectResult(
                    "unknown",
                    f"writer failed ({type(exc).__name__}); inspect before retry",
                    gate.decision_ref)

            receipt = dict(result.receipt or {})
            if result.status == "applied":
                object_sha = _family_inspect(
                    project, family, request,
                    dict(reservation, receipt=receipt))
                if object_sha is None:
                    unresolved = dict(
                        reservation, status="unknown", state="unknown",
                        receipt=receipt,
                        reason="writer reported applied but the actual target does not prove it")
                    _write_json_atomic(effect_path, unresolved)
                    _family_set_effect(project, gate, "unknown")
                    return gate_effects.GateEffectResult(
                        "unknown", "writer reported applied without a real target receipt",
                        gate.decision_ref, receipt=json.dumps(receipt, sort_keys=True))
                receipt["object_sha256"] = object_sha
                return _family_complete(
                    project, gate, path, effect_path, family,
                    dict(reservation, receipt=receipt), object_sha, receipt, claim,
                    store, meta, duplicate=False)

            reasons = "; ".join(result.reasons or ())
            if _family_inspect(project, family, request,
                               dict(reservation, receipt=receipt)) is not None:
                _write_json_atomic(effect_path, dict(
                    reservation, status="unknown", state="unknown", receipt=receipt,
                    reason="writer reported a refusal but the target changed; inspect only"))
                _family_set_effect(project, gate, "unknown")
                return gate_effects.GateEffectResult(
                    "unknown", "writer refusal left an actual target change; inspect only",
                    gate.decision_ref, receipt=json.dumps(receipt, sort_keys=True))
            _write_json_atomic(effect_path, {
                "schema_version": 1, "decision_ref": gate.decision_ref,
                "gate_id": gate.id, "family": family,
                "action": None, "target": None,
                "status": "not-applied", "state": "blocked",
                "reason": reasons or result.status,
                "receipt": receipt,
                "recorded_at": _iso_now(),
            })
            _family_set_effect(project, gate, "blocked")
            lifecycle.record_settled(
                store, meta, decision_id=gate.decision_ref, dp="dp-gate-approve",
                outcome="pending", reason=reasons or result.status,
                actor=("system", claim), event_id="family-settled-" + logical)
            return gate_effects.GateEffectResult(
                "blocked", reasons or result.status, gate.decision_ref,
                receipt=json.dumps(receipt, sort_keys=True))
    except gate_effects.GateBlocked as exc:
        return gate_effects.GateEffectResult("blocked", str(exc))


# ── T26 H11: normal PM recovery and the conductor's one bounded action ───────

_HALTED_RECOVERY_ACTIONS = pathlib.Path(".agenticdoc") / "_autopilot" / "halted-recovery-actions.jsonl"


def _halted_recovery_actions(project_root: pathlib.Path) -> list[dict]:
    """Read-only history of the retired observation-only H11 writer.

    The current conductor never appends here: the real bounded action is
    executed by :func:`autopilot.decision_recovery.consume_bounded_halted_step`
    and witnessed by the original queue/task/budget objects and T10 receipts.
    """
    path = pathlib.Path(project_root) / _HALTED_RECOVERY_ACTIONS
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    rows: list[dict] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def prepare_pm_halted_recovery(
    project_root: pathlib.Path, key: str, *, note: object, preparation: object
) -> dict:
    """Create the one real stalled gate for the current halt, then return its submission."""
    from autopilot import decision_recovery
    project = pathlib.Path(project_root).resolve()
    _pm_owner(project, key)
    if not isinstance(note, Mapping) or not isinstance(preparation, Mapping):
        raise gate_effects.GateBlocked("halted-recovery note and preparation are required")
    note = dict(note)
    preparation = dict(preparation)
    facts = decision_recovery.halted_stage_facts(project)
    if note.get("stage_version") != facts["stage_version"]:
        raise gate_effects.GateBlocked("halted-recovery note names another stage version")
    if note.get("stop_reason") != facts["stop_reason"]:
        raise gate_effects.GateBlocked("halted-recovery note names another stop reason")
    if set(note.get("affected_keys") or ()) != set(facts["keys"]):
        raise gate_effects.GateBlocked("halted-recovery note names other affected keys")
    grant_ref = decision_recovery.pm_halted_recovery_ref(facts, note)
    matter = decision_recovery.halted_recovery_matter(key, facts, note, grant_ref)
    existing = None
    for gate in gates.enumerate(gates_dir(project)):
        if (gate.kind == "stalled" and gate.key == key and not gate.historical
                and gate.matter_ref == matter.matter_key
                and gate.substantive_version == matter.substantive_version):
            existing = gate
            break
    if existing is None:
        with gate_effects._lock(lock_file(project, "gates")):
            path = gates.create(
                gates_dir(project), "stalled",
                "Recover the halted stage from its protected PM authority?",
                stage=facts["stage"], key=key,
                pm_note=json.dumps(note, ensure_ascii=False, sort_keys=True),
                matter_ref=matter.matter_key,
                substantive_version=matter.substantive_version)
            gate = gates.parse(path)
    else:
        gate = existing
    return {
        "stage": facts["stage"],
        "stage_version": facts["stage_version"],
        "gate_id": gate.id,
        "pm_note": note,
        "preparation": preparation,
    }


def consume_halted_recovery(
    project_root: pathlib.Path, key: str, st: ConductorState
) -> dict:
    """Execute at most one real bounded dispatch from the approved H11 note.

    Delegates to the public :func:`decision_recovery.consume_bounded_halted_step`
    action consumer, which re-reads the live claim, protected authority, policy
    digest, cumulative hard budget and the original task/card/queue before it
    writes. The retired observation-only journal is read-only history now; a
    successful action is evidenced by the real task attempt, queue row, budget
    counter and the T10 executed/settled receipts. A note without a concrete
    ``bounded_action`` is refused, a replay only inspects, and a crash window
    stays ``unknown`` instead of dispatching a second round.
    """
    from autopilot import decision_recovery
    project = pathlib.Path(project_root).resolve()
    try:
        _pm_owner(project, key)
    except gate_effects.GateBlocked as exc:
        return {"state": "blocked", "reason": str(exc)}
    result = decision_recovery.consume_bounded_halted_step(project, key)
    if result.get("ok") is True:
        replay = bool(result.get("resumed"))
        state = "duplicate" if replay else "recorded"
        st.timeline.append(
            "halted-recovery-action", key=key,
            detail=(
                ("bounded dispatch already consumed for " if replay
                 else "one bounded dispatch queued for ")
                + str(result.get("task_key")) + " attempt "
                + str(result.get("attempt")) + " ("
                + str(result.get("decision_ref")) + ")"))
        return {
            "state": state,
            "decision_ref": result.get("decision_ref"),
            "task_key": result.get("task_key"),
            "attempt": result.get("attempt"),
            "used_rounds": result.get("used_rounds"),
            "receipt": result.get("receipt"),
            "action": result,
        }
    reason = str(result.get("reason") or "bounded-step-refused")
    state = "unknown" if reason == "bounded-step-unknown" else "blocked"
    st.timeline.append(
        "config", key=key, detail=f"halted-recovery refused: {reason}"
    )
    out = {"state": state, "reason": reason}
    for name in ("task_key", "decision_ref", "detail", "state_detail"):
        if result.get(name):
            out[name] = result[name]
    return out


def consume_halted_recoveries(project_root: pathlib.Path, st: ConductorState) -> None:
    """Ordinary tick: only keys this process actually owns can be consumed."""
    from autopilot import decision_recovery
    project = pathlib.Path(project_root).resolve()
    try:
        facts = decision_recovery.halted_stage_facts(project)
    except (decision_recovery.RecoveryBlocked, OSError, ValueError):
        return
    for key in facts.get("keys") or ():
        try:
            _pm_owner(project, str(key))
        except gate_effects.GateBlocked:
            continue
        consume_halted_recovery(project, str(key), st)


def collect_prepared_gates(project_root: pathlib.Path, st: ConductorState) -> None:
    """Daily tick: surface answered prepared gates; never consume as the PM."""
    try:
        all_gates = gates.enumerate(gates_dir(project_root))
    except gates.GateFormatError:
        return
    for gate in all_gates:
        if gate.historical or gate.transport != "answered":
            continue
        if gate.effect in ("applied", "in-progress", "unknown"):
            continue
        detail = (f"answered prepared gate {gate.id} awaits its bound PM consumer "
                  "(an ordinary tick cannot impersonate the PM)")
        if not _timeline_has_event(project_root, "gate-answered", gate.key, detail):
            st.timeline.append("gate-answered", key=gate.key, stage=gate.stage, detail=detail)


def submit_stage_close_material(
    project_root: pathlib.Path, number: int, *, owner_key: str, submission: object
) -> pathlib.Path:
    """Production PM entry: validate then atomically install current material."""
    project = pathlib.Path(project_root).resolve()
    _pm_owner(project, owner_key)
    if not isinstance(submission, Mapping):
        raise gate_effects.GateBlocked("stage-close submission must be an object")
    rm = roadmap.load_roadmap(roadmap.roadmap_path(project))
    stage = roadmap.stage_by_number(rm, int(number))
    if stage is None:
        raise gate_effects.GateBlocked("unknown stage number")
    issues = closure.stage_close_material_issues(
        project, int(number), submission, list(stage.key_names))
    if issues:
        raise gate_effects.GateBlocked("; ".join(issues))
    with gate_effects._lock(lock_file(project, "gates")):
        return closure.write_stage_close_material(project, int(number), dict(submission))


def _create_gate(
    project_root: pathlib.Path,
    st: ConductorState,
    kind: str,
    question: str,
    *,
    key: str | None = None,
    stage: int | None = None,
    refs: tuple[str, ...] | list[str] = (),
    machine_fields: dict[str, str] | None = None,
) -> pathlib.Path | None:
    """Create a gate under the gates lock; None when the lock is live-held
    (the caller retries next tick). Appends a gate-created timeline event.

    ``machine_fields`` are extra registered v2 frontmatter fields (e.g. the
    stalled `reason_code` + round counts) written before the `created`
    evidence snapshot, so the snapshot's `gate_file.sha256` matches the final
    file and the T-06 replay-binding check stays satisfied.

    T-08 [PM 追加]: this is also the SINGLE choke point where the two
    time-effectiveness defaults are stamped — ``default_action:
    escalate-to-human`` for every kind and ``expires_at = created_at + 48h``
    (design §4.2, D-005). They go through the same rewrite as `reason_code`,
    BEFORE :func:`snapshot_gate_created`; stamping after the snapshot would
    change the bytes and break T-06 replay binding. Caller ``machine_fields``
    win over the defaults."""
    try:
        acquire_conductor_lock(project_root, "gates", st.timeline)
    except ConductorLockHeld:
        return None
    try:
        path = gates.create(
            gates_dir(project_root), kind, question,
            context_refs=list(refs), stage=stage, key=key,
        )
        dropped = _stamp_gate_defaults(path, machine_fields)
        # T-07: the `created` evidence snapshot is taken here, inside the gates
        # lock (T-06 delivery item 2). No-op when auto_gate_mode is off.
        snapshot_gate_created(project_root, path)
    finally:
        mw_common.release_lock(lock_file(project_root, "gates"))
    st.timeline.append(
        "gate-created", key=key, stage=stage, detail=f"{path.stem} kind={kind}"
    )
    if dropped:
        _log_dropped_gate_fields(st, path, dropped, key=key, stage=stage)
    return path


def _stamp_gate_defaults(
    path: pathlib.Path, machine_fields: dict[str, str] | None = None
) -> list[str]:
    """Write the time-effectiveness defaults into a freshly created gate file.

    Thin shared helper so the default-value logic lives in exactly one place:
    both production creation sites — :func:`_create_gate` (the choke point) and
    the goal-change site in :func:`tick` — call it. It MUST run before
    :func:`snapshot_gate_created`; stamping after the snapshot changes the
    bytes and breaks T-06's `gate_file.sha256` replay binding. Caller
    ``machine_fields`` win over the defaults.

    T-20 write-side closed-set guard: a ``reason_code`` outside the frozen
    :data:`REASON_CODES` set is DROPPED (never written) and its name is
    returned so the caller can record a ``config`` timeline event. A bad code
    must not block gate creation (no raise) and an out-of-set value must never
    reach the file — this makes the frozen closed set an executable
    constraint, not a doc convention. The returned list is empty when nothing
    was dropped."""
    fields = _gate_default_fields(path)
    if machine_fields:
        fields.update({k: str(v) for k, v in machine_fields.items()})
    dropped: list[str] = []
    reason_code = fields.get("reason_code")
    if reason_code is not None and reason_code not in REASON_CODES:
        dropped.append("reason_code")
        del fields["reason_code"]
    # T-14 / AC-007: the same executable closed-set guard for blocker_class.
    # An out-of-set value is dropped (never written) rather than silently
    # reaching the file; an absent value is left absent (None = unclassified).
    blocker_class = fields.get("blocker_class")
    if blocker_class is not None and blocker_class not in gates.BLOCKER_CLASSES:
        dropped.append("blocker_class")
        del fields["blocker_class"]
    if fields:
        _rewrite_gate_fields(path, fields)
    return dropped


def _log_dropped_gate_fields(
    st: ConductorState,
    path: pathlib.Path,
    dropped: list[str],
    *,
    key: str | None = None,
    stage: int | None = None,
) -> None:
    """Record one `config` timeline event for gate fields the closed-set
    guard dropped (T-20). Never raises; the event is the audit trail, the
    drop itself already happened inside :func:`_stamp_gate_defaults`."""
    st.timeline.append(
        "config",
        key=key,
        stage=stage,
        detail=(
            f"gate {path.stem}: dropped out-of-set {', '.join(dropped)} "
            "(closed-set guard)"
        ),
    )


def _gate_default_fields(path: pathlib.Path) -> dict[str, str]:
    """The defaults every new gate must carry (AC-019; G3/T-10).

    ``expires_at`` is derived from the file's own ``created_at`` (just written
    by ``gates.create``) so the two can never disagree; it uses the same
    ISO-8601 rendering ``created_at`` uses. If ``created_at`` is unparseable
    the field is left out on purpose: the doctor then reports it missing
    instead of the creator inventing a deadline (fail-closed, matching the
    `unknown (no field)` semantics).

    ``authorizes: []`` is materialized here - not by ``gates.create``, whose
    13-key output is frozen - so a human can fill the value when answering the
    gate; an empty array means "not authorized" (fail-closed)."""
    fields = {"default_action": GATE_DEFAULT_ACTION, "authorizes": "[]"}
    try:
        gate = gates.parse(path)
    except gates.GateFormatError:
        return fields
    created = _iso_ts(gate.created_at)
    if created is not None:
        fields["expires_at"] = (
            created + datetime.timedelta(seconds=GATE_DEFAULT_TTL_SEC)
        ).isoformat()
    return fields


def _gate_open(
    project_root: pathlib.Path,
    kind: str,
    *,
    loop: str | None = None,
    stage: int | None = None,
    request_id: str | None = None,
) -> bool:
    """Is a matching gate already pending?

    ``request_id`` is the per-object dedup dimension the cross-key channel
    needs (D-010): one ``xkey-authorize`` gate per request, matched against
    ``context_refs`` exactly like ``loop``. Without it the conductor would
    raise a fresh gate every tick — the 6684-gates/12h flood the stalled-gate
    durable-consumption guard was added to stop."""
    for gate in gates.enumerate(gates_dir(project_root)):
        if gate.kind != kind or gate.status != "pending":
            continue
        if loop is not None and loop not in gate.context_refs:
            continue
        if stage is not None and gate.stage != stage:
            continue
        if request_id is not None and request_id not in gate.context_refs:
            continue
        return True
    return False


def _budget_bonus(project_root: pathlib.Path, loop: str) -> bool:
    """An approved budget-exhausted gate grants exactly one bonus round."""
    for row in _budget_extension_rows(pathlib.Path(project_root)):
        if row.get("loop") == loop and row.get("amount") == 1:
            return True
    for gate in gates.enumerate(gates_dir(project_root)):
        if (
            gate.kind == "budget-exhausted"
            and gate.status == "approved"
            and loop in gate.context_refs
            and not _legacy_auto_answer(gate)
        ):
            return True
    return False


def _budget_gate_rejected(project_root: pathlib.Path, loop: str) -> bool:
    """A rejected budget-exhausted gate stalls the loop's key."""
    for gate in gates.enumerate(gates_dir(project_root)):
        if (
            gate.kind == "budget-exhausted"
            and gate.status == "rejected"
            and loop in gate.context_refs
            and not _legacy_auto_answer(gate)
        ):
            return True
    return False


def _mark_key_done(
    project_root: pathlib.Path, st: ConductorState, key: str, rm_path: pathlib.Path
) -> None:
    """Roadmap key-status → done (idempotent; under the roadmap lock)."""
    ok, missing = _done_credentials_present(project_root, key)
    if not ok:
        detail = (
            "key-done refused (missing done credentials: "
            + ", ".join(missing) + ")"
        )
        if not _timeline_has_event(project_root, "config", key, detail):
            st.timeline.append("config", key=key, detail=detail)
        return
    try:
        rm = roadmap.load_roadmap(rm_path)
        stage = roadmap.stage_by_number(rm, roadmap.stage_of_key(rm).get(key, 0))
        if stage is None or stage.key_status.get(key) == "done":
            return
        text = rm_path.read_text(encoding="utf-8")
        new_text = roadmap.update_key_status(text, stage.number, key, "done")
        if new_text == text:
            return
        acquire_conductor_lock(project_root, "roadmap", st.timeline)
        try:
            rm_path.write_text(new_text, encoding="utf-8", newline="\n")
        finally:
            mw_common.release_lock(lock_file(project_root, "roadmap"))
        # terminal cleanup: no live bad-draft marker may outlive DONE
        closure.delete_bad_draft_marker(project_root / ".agenticdoc" / key)
    except (roadmap.RoadmapError, OSError) as exc:
        st.timeline.append("config", key=key, detail=f"key-done mark failed: {exc!r}")


def _resume_credits(project_root: pathlib.Path, key: str) -> int:
    """Extra rounds granted to ``key`` by a human (AC-013).

    One approved ``stalled`` gate grants one extra round on *every* loop that
    caps this key (L2 boundary, EXECUTE task retry, L3 convergence, L3
    repair) — the gate is answered once, before the conductor knows which of
    them caps next, and the panel/gate text says so. The credit is never
    reusable: each loop's ``used`` counter is monotone (derived from the
    dispatch rows, which are append-only), so after the extra round is spent
    the same loop caps again and needs a fresh human decision —
    ``test_one_credit_is_spent_by_one_round_per_loop`` pins that. The count is
    re-derived from the gate directory on every call (zero private state), so
    it survives conductor restarts and cannot drift. Rejecting the gate
    grants nothing — that path closes the key as closed-legacy instead.
    """
    return sum(
        1
        for gate in gates.enumerate(gates_dir(project_root))
        if gate.kind == "stalled" and gate.status == "approved" and gate.key == key
        and not _legacy_auto_answer(gate)
    )


def _apply_stalled_approvals(
    project_root: pathlib.Path,
    st: ConductorState,
    status_of: dict[str, str],
    stage_of: dict[str, int],
) -> None:
    """stalled gate approved → resume the key (AC-004).

    The symmetric half of :func:`_apply_stalled_rejections`: the gate question
    promises "人工介入后重试", so an approval rewrites key-status
    ``stalled`` → ``running`` under the roadmap lock, records the durable
    consumption event (``gate-answered``, the same protocol
    ``_consumed_gate_ids`` replays) plus a ``resume`` event, and mutates
    ``status_of`` in place so this same tick's per-key machine already sees
    the key as runnable. Idempotent by file truth: once key-status is
    ``running`` a second tick (or a restart) finds nothing to rewrite. The
    extra round itself comes from :func:`_resume_credits` — one extra round
    per capped loop, each consumed by that loop's own monotone ``used``
    counter (see there).
    """
    consumed = _consumed_gate_ids(project_root)
    for gate in gates.enumerate(gates_dir(project_root)):
        if gate.kind != "stalled" or gate.status != "approved":
            continue
        if _legacy_auto_answer(gate):
            _record_legacy_auto_ignored(project_root, st, gate, "stalled approval not applied")
            continue
        if gate.id in consumed:
            # 2026-09-24 (FeatureMigrator incident): consumption is durable — an
            # approved stalled gate whose answer was already applied must never
            # resume the key again. The key-status rewrite below is not a
            # sufficient guard: it only sees the state as of this tick's start,
            # so a key that re-stalls inside the same tick (or on the next one)
            # replayed the same human answer forever — and every replay
            # re-created a pending stalled gate. Measured: 6684 pending stalled
            # gates + 6685 stalled/gate-answered/resume events in ~12 h, all
            # from two approved gates, with the key oscillating
            # stalled→running→stalled every tick.
            continue
        key = gate.key
        if not key or status_of.get(key) != "stalled":
            continue
        stage_number = stage_of.get(key)
        if stage_number is None:
            continue
        try:
            rm_path = roadmap.roadmap_path(project_root)
            text = rm_path.read_text(encoding="utf-8")
            new_text = roadmap.update_key_status(text, stage_number, key, "running")
            if new_text == text:
                continue  # already resumed (or not present in that stage)
            acquire_conductor_lock(project_root, "roadmap", st.timeline)
            try:
                rm_path.write_text(new_text, encoding="utf-8", newline="\n")
            finally:
                mw_common.release_lock(lock_file(project_root, "roadmap"))
            seq = st.timeline.append(
                "gate-answered", key=key, detail=f"{gate.id} approved → {key} running"
            )
            st.timeline.append(
                "resume", key=key,
                detail=(
                    f"{key} resumed by {gate.id} "
                    "(one extra round per capped loop)"
                ),
            )
            status_of[key] = "running"
            _mark_gate_consumed(project_root, st, gate, seq)
        except (roadmap.RoadmapError, OSError) as exc:
            st.timeline.append("config", key=key, detail=f"resume mark failed: {exc!r}")


def _apply_stalled_rejections(
    project_root: pathlib.Path,
    st: ConductorState,
    status_of: dict[str, str],
    stage_of: dict[str, int],
) -> None:
    """stalled gate rejected → closed-legacy (遗留关闭, achieved.md 草稿保留).
    Mutates ``status_of`` in place so this tick's dependency checks already
    see the unblocked dependents.

    AC-009 wording correction (T-15): this is the ONLY writer of
    ``closed-legacy`` in the whole repository. The old "选错就废掉一个 key"
    framing overstated the loss — the accurate statement is
    :data:`REJECT_CONSEQUENCE_STATEMENT` (irreversible inside the state
    machine; recovery = one manual ``_roadmap.md`` edit; cost = 无审计痕迹 +
    轮次不退). Because it is destructive, the human answer path
    :func:`answer_gate_confirmed` refuses an unconfirmed ``reject`` before any
    byte is written.

    Consumption guard, symmetric with :func:`_apply_stalled_approvals`: a
    rejected gate whose answer was already applied must never rewrite
    key-status again. The ``closed-legacy → stalled`` loop referenced by the
    guard is code-level possible (``mark_stalled`` only short-circuits
    ``== "stalled"``) but has NO conductor-internal path: every one of
    ``mark_stalled``'s call sites sits behind the dispatch loop, which skips
    ``_DISPATCH_SKIP_STATUSES`` (done / stalled / closed-legacy /
    pending-review). Only an out-of-band ``_roadmap.md`` writer can put a
    closed-legacy key back into the dispatch set — real data: 0 instances
    (RQ-2 §2). The guard exists for that out-of-band case only."""
    consumed = _consumed_gate_ids(project_root)
    for gate in gates.enumerate(gates_dir(project_root)):
        if gate.kind != "stalled" or gate.status != "rejected":
            continue
        if _legacy_auto_answer(gate):
            _record_legacy_auto_ignored(project_root, st, gate, "stalled rejection not applied")
            continue
        if gate.id in consumed:
            continue  # answer already applied (timeline consumption record)
        key = gate.key
        if not key or status_of.get(key) != "stalled":
            continue
        try:
            rm_path = roadmap.roadmap_path(project_root)
            text = rm_path.read_text(encoding="utf-8")
            new_text = roadmap.update_key_status(text, stage_of[key], key, "closed-legacy")
            if new_text != text:
                acquire_conductor_lock(project_root, "roadmap", st.timeline)
                try:
                    rm_path.write_text(new_text, encoding="utf-8", newline="\n")
                finally:
                    mw_common.release_lock(lock_file(project_root, "roadmap"))
                seq = st.timeline.append("gate-answered", key=key, detail=f"{gate.id} rejected → {key} closed-legacy")
                st.timeline.append("stalled", key=key, detail=f"{key} closed-legacy (stalled gate rejected)")
                # terminal cleanup: no live bad-draft marker on closed-legacy
                closure.delete_bad_draft_marker(project_root / ".agenticdoc" / key)
                status_of[key] = "closed-legacy"
                _mark_gate_consumed(project_root, st, gate, seq)
        except (roadmap.RoadmapError, OSError) as exc:
            st.timeline.append("config", key=key, detail=f"closed-legacy mark failed: {exc!r}")


# ── Deferred review: case 2 / legal reopen (T-08, D-005 + D-006) ─────────
#
# `pending-review` is the non-terminal "待复核" state (design §2 state machine):
# a deferrable gate (stalled / budget-exhausted) that must not block the stage
# immediately is parked here instead of forcing a verdict. Three invariants,
# each machine-checked in test_autopilot_pending_review.py:
#
# 1. NON-terminal: it is not in the `_stage_closure` terminal set, so a stage
#    with a pending-review key never closes and never opens a `stage-close`
#    gate (VC-039). The review is a closure PRECONDITION, not a substitute.
# 2. NO dependency unlock: it is not in `_DEP_SATISFIED` (VC-D2-01/02).
# 3. NO dispatch: it is in `_DISPATCH_SKIP_STATUSES` (AC-027's #1 failure mode).
#
# Legal reopen (D-006): `review-decided{resume|rework|escalate}` rewrites ONLY
# key-status (resume/rework -> running, escalate -> stalled). There is NO `done`
# exit and NO `closed-legacy` exit, and the conductor NEVER reopens a stage —
# a stage-status regress goes through T-01's monotonic guard, which refuses it
# and records one deduplicated `stage-reopen-refused` event (VC-042).

PENDING_REVIEW_STATUS = "pending-review"
REVIEW_OUTCOMES: tuple[str, ...] = ("resume", "rework", "escalate")
# No `done` / `closed-legacy`: a review is not a proof of completion.
_REVIEW_STATUS_BY_OUTCOME: dict[str, str] = {
    "resume": "running",
    "rework": "running",
    "escalate": "stalled",
}
# Gate kinds whose answer is a review decision when the key is pending-review.
_REVIEW_GATE_KINDS = ("stalled", "budget-exhausted")

# Case-2 producer allowlist (T-19 / AC-027), frozen from design §2's three-way
# decision tree: "E(机器不能应答) --> 挡不可逆推进? 是 --> 当场人审 不给延后;
# 否 --> case 2 待复核 pending-review". `stalled` / `budget-exhausted` are
# recoverable and block no irreversible action, so a declined auto-decision may
# park them in `pending-review`. `stage-confirm`/`stage-close` gate an
# irreversible stage transition and `goal-change`/`xkey-authorize` are policy
# authorisations: they are NEVER deferred and stay case 3 = immediate review.
# Same frozen value as `_REVIEW_GATE_KINDS` above, but the answer side (T-08)
# and the deferral side (T-19) are separate contracts and evolve separately.
DEFERRABLE_GATE_KINDS = ("stalled", "budget-exhausted")
# design §2 / D-005 / design:208: the single 48h time-effectiveness constant.
# The gate's `expires_at` default and the review escalation deadline are the
# SAME 48h — deliberately no per-kind TTL table.
GATE_DEFAULT_TTL_SEC = 48 * 3600
REVIEW_DEADLINE_SEC = GATE_DEFAULT_TTL_SEC
# AC-019 / [PM 追加]: every gate carries this default action.
GATE_DEFAULT_ACTION = "escalate-to-human"


def _review_deadline(
    gate: gates.Gate | None,
) -> tuple[datetime.datetime | None, str, float | None]:
    """Deadline for one deferred review, from file truth only.

    Returns ``(deadline, source, age_s)``:

    * ``expires_at`` wins when present and parseable (T-08 [PM 追加]: the
      escalation must read the field the creator stamped);
    * otherwise ``created_at + 48h`` is recomputed from the gate;
    * with neither field the deadline stays ``None`` and ``source`` is
      ``"unknown"`` — the caller keeps the `unknown (no field)` semantics
      instead of inventing a deadline (fail-closed)."""
    if gate is None:
        return None, "unknown", None
    created = _iso_ts(gate.created_at)
    age_s = None if created is None else max(
        0.0, (datetime.datetime.now(datetime.timezone.utc) - created).total_seconds()
    )
    if gate.expires_at:
        expires = _iso_ts(gate.expires_at)
        if expires is not None:
            return expires, "expires_at", age_s
    if created is not None:
        return (
            created + datetime.timedelta(seconds=REVIEW_DEADLINE_SEC),
            "created_at+48h",
            age_s,
        )
    return None, "unknown", age_s


def review_gate_for_key(
    project_root: pathlib.Path, key: str
) -> gates.Gate | None:
    """The oldest pending deferrable gate for ``key`` — the review's handle.

    A deferred review is anchored by its gate (same rationale as the
    consumption record, D-004: the file is the truth and survives restarts).
    Oldest wins so the age/deadline of a review does not reset when a second
    deferral gate is somehow present."""
    best: gates.Gate | None = None
    best_created: datetime.datetime | None = None
    for gate in gates.enumerate(gates_dir(project_root)):
        if gate.status != "pending" or gate.key != key:
            continue
        if gate.kind not in _REVIEW_GATE_KINDS:
            continue
        created = _iso_ts(gate.created_at)
        if best is None or (
            created is not None
            and (best_created is None or created < best_created)
        ):
            best, best_created = gate, created
    return best


def _review_escalate(
    project_root: pathlib.Path,
    st: ConductorState,
    key: str,
    stage_number: int,
    gate: gates.Gate | None,
    trigger: str,
) -> bool:
    """Record one `review-escalated` (升级给人) and leave key-status UNTOUCHED.

    Deduplicated per ``(key, trigger, gate id)`` from timeline file truth so
    a long pending review does not flood the log every tick, while a fresh
    deferral (a new gate) may escalate again. Returns True when appended."""
    deadline, source, age_s = _review_deadline(gate)
    gate_id = gate.id if gate is not None else "-"
    detail = f"{key} review escalated ({trigger}) [{gate_id}]"
    if _timeline_has_event(project_root, "review-escalated", key, detail):
        return False
    st.timeline.append(
        "review-escalated",
        key=key,
        stage=stage_number,
        detail=detail,
        data={
            "key": key,
            "stage": stage_number,
            "age_s": age_s,
            "deadline_s": (
                None
                if deadline is None
                else int((deadline - datetime.datetime.now(datetime.timezone.utc)).total_seconds())
            ),
            "deadline_source": source,
            "gate_id": gate.id if gate is not None else None,
            "trigger": trigger,
            "default_action": (
                gate.default_action if gate is not None else GATE_DEFAULT_ACTION
            ),
        },
    )
    return True


def review_batch(
    stage: roadmap.RoadmapStage,
    status_of: dict[str, str],
    rows: list[dict],
) -> tuple[list[str], list[str]]:
    """Split a stage's `pending-review` keys for the closure precondition.

    Returns ``(pending, eligible)``:

    * ``pending`` — every key in the stage whose status is `pending-review`;
    * ``eligible`` — the subset with NO in-flight worker row (the AC-027
      "该 key 无 in-flight 行" clause).

    A batch review fires when the stage's OTHER keys are all terminal and every
    pending key is eligible; :func:`_process_deferred_reviews` then pushes all
    of them in the same tick (VC-040)."""
    pending = [
        e.key for e in stage.keys if status_of.get(e.key) == PENDING_REVIEW_STATUS
    ]
    if not pending:
        return [], []
    eligible = [
        key
        for key in pending
        if not any(_is_in_flight(row) and _row_belongs_to(row, key) for row in rows)
    ]
    return pending, eligible


def _process_deferred_reviews(
    project_root: pathlib.Path,
    st: ConductorState,
    stage: roadmap.RoadmapStage,
    status_of: dict[str, str],
    rows: list[dict],
) -> None:
    """Closure precondition + 48h fallback for one running stage (T-08).

    Two independent escalation-to-human signals, both `review-escalated`, both
    leaving key-status unchanged:

    * **deadline** (AC-027): a `pending-review` key with no in-flight row whose
      gate deadline (`expires_at`, else `created_at + 48h`) has passed;
    * **closure** (VC-039/VC-040): the stage cannot close because of the
      pending-review keys and every other key is terminal ⇒ push the WHOLE
      eligible batch this tick (the review is what the stage is waiting on).

    It NEVER closes the stage and NEVER rewrites a key: the human answers the
    key's gate, which :func:`_apply_review_decisions` turns into
    `review-decided`."""
    pending, eligible = review_batch(stage, status_of, rows)
    if not pending:
        return
    now = datetime.datetime.now(datetime.timezone.utc)
    for key in eligible:
        gate = review_gate_for_key(project_root, key)
        deadline, _source, _age = _review_deadline(gate)
        if deadline is not None and now >= deadline:
            _review_escalate(project_root, st, key, stage.number, gate, "deadline")
    others_terminal = all(
        status_of.get(e.key) in _STAGE_TERMINAL_STATUSES
        for e in stage.keys
        if status_of.get(e.key) != PENDING_REVIEW_STATUS
    )
    if others_terminal:
        for key in eligible:
            _review_escalate(
                project_root, st, key, stage.number,
                review_gate_for_key(project_root, key), "closure",
            )


def apply_review_decision(
    project_root: pathlib.Path,
    st: ConductorState,
    key: str,
    stage_number: int,
    outcome: str,
) -> bool:
    """Apply one legal review outcome to key-status (T-08 / D-006).

    ``resume``/``rework`` -> `running`; ``escalate`` -> `stalled`. There is no
    `done` and no `closed-legacy` exit, and the stage status is never touched —
    a stage regress would be refused by T-01's monotonic guard anyway. Writes
    under the roadmap lock, appends `review-decided`, and is idempotent by file
    truth (no write when the status already matches)."""
    if outcome not in REVIEW_OUTCOMES:
        raise ValueError(
            f"unknown review outcome {outcome!r} "
            f"(expected one of: {', '.join(REVIEW_OUTCOMES)})"
        )
    new_status = _REVIEW_STATUS_BY_OUTCOME[outcome]
    try:
        rm_path = roadmap.roadmap_path(project_root)
        text = rm_path.read_text(encoding="utf-8")
        new_text = roadmap.update_key_status(text, stage_number, key, new_status)
        if new_text == text:
            return False
        acquire_conductor_lock(project_root, "roadmap", st.timeline)
        try:
            rm_path.write_text(new_text, encoding="utf-8", newline="\n")
        finally:
            mw_common.release_lock(lock_file(project_root, "roadmap"))
    except (roadmap.RoadmapError, OSError) as exc:
        st.timeline.append(
            "config", key=key, detail=f"review decision write failed: {exc!r}"
        )
        return False
    st.timeline.append(
        "review-decided",
        key=key,
        stage=stage_number,
        detail=f"{key} reviewed → {outcome} ({new_status})",
        data={"key": key, "stage": stage_number, "outcome": outcome},
    )
    return True


def _apply_review_decisions(
    project_root: pathlib.Path,
    st: ConductorState,
    status_of: dict[str, str],
    stage_of: dict[str, int],
) -> None:
    """Consume answered deferrable gates for `pending-review` keys.

    approve -> `resume`, reject -> `rework` (both -> `running`). This is the
    symmetric half of the deferral: without it an answered review gate would
    sit pending forever, because :func:`_apply_stalled_approvals` /
    :func:`_apply_stalled_rejections` only understand `stalled` keys.

    The reject branch deliberately does NOT reuse `_apply_stalled_rejections`:
    the review path must never produce `closed-legacy`. Consumption is the
    standard `gate-answered` + `_mark_gate_consumed` protocol, so a replayed
    answer is ignored (T-01 D3 / JC `gate-0008`)."""
    consumed = _consumed_gate_ids(project_root)
    for gate in gates.enumerate(gates_dir(project_root)):
        if gate.kind not in _REVIEW_GATE_KINDS or gate.status == "pending":
            continue
        if _legacy_auto_answer(gate):
            _record_legacy_auto_ignored(project_root, st, gate, "review decision not applied")
            continue
        if gate.id in consumed:
            continue  # answer already applied (durable gate record / timeline)
        key = gate.key
        if not key or status_of.get(key) != PENDING_REVIEW_STATUS:
            continue
        stage_number = stage_of.get(key)
        if stage_number is None:
            continue
        outcome = "resume" if gate.status == "approved" else "rework"
        if not apply_review_decision(project_root, st, key, stage_number, outcome):
            # another engine (or a replay) already moved this key — consume the
            # answer anyway so it cannot be replayed onto a later state
            if status_of.get(key) == PENDING_REVIEW_STATUS:
                continue
        status_of[key] = _REVIEW_STATUS_BY_OUTCOME[outcome]
        seq = st.timeline.append(
            "gate-answered", key=key,
            detail=f"{gate.id} {gate.status} → {key} {outcome}",
        )
        _mark_gate_consumed(project_root, st, gate, seq)


# ── Re-attest: a new gate re-judging an old judgement (AC-008 / T-15) ─────
#
# The gate file is the append-only judgement record: an answered gate is never
# reopened (RQ-2 §6.2: clearing `consumed_at` cannot un-consume a gate, and
# overwriting a verdict breaks the AC lock protocol). Re-attest therefore mints
# a NEW gate that points back at the old one through `context_refs`
# (`reattest-of:<id>`); the original gate keeps its bytes and its WHO/WHEN
# audit. The new gate starts `pending`, so nothing is inherited — the automatic
# pass and/or a human re-evaluate it from today's evidence, which is what makes
# AC-008's "证据刷新 ⇒ 可重评" true.

def reattest_of(gate: gates.Gate) -> str | None:
    """The original gate id a gate re-attests, or None.

    Carrier = the D-005 `context_refs` list (schema unchanged); the first
    `reattest-of:` ref wins. `_gate_open` already uses `context_refs` as a
    dedup dimension, so no new field is needed."""
    for ref in gate.context_refs:
        if ref.startswith(REATTEST_REF_PREFIX):
            value = ref[len(REATTEST_REF_PREFIX):].strip()
            if value:
                return value
    return None


def reattest_gate(
    project_root: pathlib.Path,
    st: ConductorState,
    original_gate_id: str,
    *,
    question: str | None = None,
) -> pathlib.Path | None:
    """Create a new gate that re-attests ``original_gate_id`` (AC-008).

    Shape: same kind/stage/key as the original; ``context_refs`` = the
    original's refs plus ``reattest-of:<original id>``. Schema unchanged, no
    new kind, and `gates.create` allocates ``max(existing)+1`` so the gate id is
    never reused/recycled (AC lock protocol). The original gate file is not
    touched: its status/answered_by/answered_at/note remain the audit trail and
    the new gate links back to it; the original verdict is also quoted in the
    new gate's question, so the chain is readable without opening both files.

    Idempotent by file truth: a pending gate already carrying
    ``reattest-of:<id>`` is returned as-is (no duplicate gate). Returns None
    for an unknown/malformed original id (one existing ``config`` event) or a
    live-held gates lock (the caller retries).
    """
    try:
        all_gates = gates.enumerate(gates_dir(project_root))
    except gates.GateFormatError as exc:
        st.timeline.append("config", detail=f"re-attest skipped, gate queue corrupt: {exc}")
        return None
    original = next((g for g in all_gates if g.id == original_gate_id), None)
    if original is None:
        st.timeline.append(
            "config",
            detail=f"re-attest refused: unknown gate {original_gate_id!r}",
        )
        return None
    for gate in all_gates:
        if gate.status == "pending" and reattest_of(gate) == original_gate_id:
            return gate.path  # already re-attested; no duplicate gate
    if question is None:
        question = (
            f"{original.kind} re-attest of {original.id} "
            f"(original: {original.status}, answered_by={original.answered_by or '-'}) "
            "— evidence may have changed; judge again (approve to release, "
            "reject to keep the original verdict)"
        )
    refs = list(dict.fromkeys([
        *original.context_refs, f"{REATTEST_REF_PREFIX}{original.id}",
    ]))
    return _create_gate(
        project_root, st, original.kind, question,
        key=original.key, stage=original.stage, refs=refs,
    )


def _apply_reattests(
    project_root: pathlib.Path,
    st: ConductorState,
    status_of: dict[str, str],
    stage_of: dict[str, int],
) -> None:
    """Consume answered re-attest gates (AC-008).

    Independent of :func:`_apply_stalled_approvals` / :func:`_apply_stalled_rejections`:
    it identifies its answers by the ``reattest-of:<id>`` carrier, NOT by
    ``status == "stalled"`` — the same split :func:`_apply_review_decisions`
    makes for `pending-review`. On ``approved`` it reopens a blocked key
    (``stalled`` / ``closed-legacy`` / ``pending-review``) to ``running``; on
    ``rejected`` it leaves the key untouched (the original judgement stands).
    Either way the answer is recorded with the existing ``gate-answered``
    event plus the durable consumption record, so it is applied exactly once.

    Stage-level re-attests (no key) are left to :func:`_consume_answered_gates`
    and to the automatic pass, which already re-evaluate an approved
    stage-close gate against today's evidence (T-12's five clauses)."""
    consumed = _consumed_gate_ids(project_root)
    for gate in gates.enumerate(gates_dir(project_root)):
        if gate.status == "pending" or gate.id in consumed:
            continue
        if _legacy_auto_answer(gate):
            _record_legacy_auto_ignored(project_root, st, gate, "re-attest decision not applied")
            continue
        original_id = reattest_of(gate)
        if original_id is None:
            continue  # not a re-attest gate
        key = gate.key
        if not key:
            continue  # stage-level gate: the existing stage consumers own it
        stage_number = stage_of.get(key)
        if stage_number is None:
            stage_number = gate.stage
        if stage_number is None:
            continue
        current = status_of.get(key)
        if gate.status == "approved" and current in _REATTEST_REOPEN_STATUSES:
            try:
                rm_path = roadmap.roadmap_path(project_root)
                text = rm_path.read_text(encoding="utf-8")
                new_text = roadmap.update_key_status(text, stage_number, key, "running")
                if new_text != text:
                    acquire_conductor_lock(project_root, "roadmap", st.timeline)
                    try:
                        rm_path.write_text(new_text, encoding="utf-8", newline="\n")
                    finally:
                        mw_common.release_lock(lock_file(project_root, "roadmap"))
                    status_of[key] = "running"
                    seq = st.timeline.append(
                        "gate-answered", key=key,
                        detail=(
                            f"{gate.id} re-attest approved → {key} running "
                            f"({REATTEST_REF_PREFIX}{original_id})"
                        ),
                    )
                    st.timeline.append(
                        "resume", key=key,
                        detail=(
                            f"{key} resumed by re-attest {gate.id} "
                            f"(original {original_id}, was {current})"
                        ),
                    )
                    _mark_gate_consumed(project_root, st, gate, seq)
                    continue
            except (roadmap.RoadmapError, OSError) as exc:
                st.timeline.append(
                    "config", key=key,
                    detail=f"re-attest {gate.id} reopen failed: {exc!r}",
                )
                continue
        # No state change: rejected (original verdict stands), already
        # running/done, or the roadmap refused the write. Record the answer so
        # the gate is consumed exactly once and the judgement stays visible.
        seq = st.timeline.append(
            "gate-answered", key=key,
            detail=(
                f"{gate.id} re-attest {gate.status} → {key} unchanged "
                f"({current}) ({REATTEST_REF_PREFIX}{original_id})"
            ),
        )
        _mark_gate_consumed(project_root, st, gate, seq)


def defer_key_to_review(
    project_root: pathlib.Path,
    st: ConductorState,
    key: str,
    stage_number: int,
    *,
    kind: str = "stalled",
    question: str | None = None,
    refs: tuple[str, ...] | list[str] = (),
) -> pathlib.Path | None:
    """Case-2 entry: park ``key`` in `pending-review` and open its review gate.

    Idempotent by file truth: when the key is already `pending-review` (or a
    pending deferrable gate for it already exists) nothing is duplicated. The
    gate is the review handle the human answers; :func:`_apply_review_decisions`
    turns that answer into `review-decided`. The gate is created through
    :func:`_create_gate`, so it carries `reason_code`/`expires_at`/`default_action`
    and the 48h deadline reads a real field.

    The *producers* that decide a stalled/budget gate is deferrable live in
    `mark_stalled` / `_advance_key`, outside this card's write surface; this is
    the entry API they call."""
    if kind not in gates.GATE_KINDS:
        raise ValueError(f"unknown gate kind {kind!r}")
    if not question:
        question = (
            f"{key} 待复核：同 stage 其它 key 已终态——请复核 resume（继续）/ "
            "rework（补证重做）/ escalate（升级给人）"
        )
    if not refs:
        refs = [f"review:{key}"]
    try:
        rm_path = roadmap.roadmap_path(project_root)
        text = rm_path.read_text(encoding="utf-8")
        new_text = roadmap.update_key_status(
            text, stage_number, key, PENDING_REVIEW_STATUS
        )
        if new_text != text:
            acquire_conductor_lock(project_root, "roadmap", st.timeline)
            try:
                rm_path.write_text(new_text, encoding="utf-8", newline="\n")
            finally:
                mw_common.release_lock(lock_file(project_root, "roadmap"))
    except (roadmap.RoadmapError, OSError) as exc:
        st.timeline.append(
            "config", key=key, detail=f"pending-review mark failed: {exc!r}"
        )
        return None
    if review_gate_for_key(project_root, key) is not None:
        return None  # review already open; a second gate would be a duplicate
    return _create_gate(
        project_root, st, kind, question,
        key=key, stage=stage_number, refs=list(refs),
    )


# ── Cross-key red repair: mounting only (xkey-repair-mechanism D-010) ────
#
# The conductor MOUNTS the cross-key channel; every shape decision (parse /
# ledger / ticket / locate / boundary / apply / verify / evidence) lives in
# ``autopilot.xkey`` (T-01) and is imported, never redefined here. The module
# is pulled in lazily so an ``xkey_repair``-off conductor (AC-008 default)
# never imports it — the parallel wave that lands xkey.py cannot change the
# existing suite. Zero private state: candidates re-derive from the per-key
# provenance sidecars and the xkey ledger every tick, so a restart replays
# exactly the same (idempotent) work.

# Coarse "this round mentions a cross-key handoff" pre-filter. Field parsing
# itself is ``xkey.collect_registrations``; this only separates "marker present
# but unresolvable" (⇒ escalation record, AC-002) from "no cross-key content
# at all" (⇒ not a cross-key red, no record — D-001 Q4 rule 4).
_XKEY_MARKER_RE = re.compile(
    r"cross_?key|跨\s*key|\[XKEY\]|handoff\s*[=:]|交接|挂账|owner\s*在案|已登记",
    re.IGNORECASE,
)
# Ticket states in which exactly one ``xkey-authorize`` gate must be pending;
# any other state (approved/rejected/applied/closed/…) means the object moved
# on and the aggregator must not raise a new gate for it.
_XKEY_AWAITING = ("detected", "ticketed", "pending-auth")


def _xkey():
    """Lazy accessor for the cross-key module (T-01's frozen public surface)."""
    from autopilot import xkey
    return xkey


# The xkey channel has two roots (T-06, design D-008). The *coordination*
# root is the control/project root (ledger, tickets, evidence, runs, timeline)
# and never moves. The *workspace* root is where the verified artifacts and the
# worker cwd live: partition -> partition root, dual -> game root,
# single/legacy -> control root. The five workspace-relative anchors in this
# module plus the S4 verify cwd resolve against it; changing only one of them
# lets apply land on the wrong root (missing or same-named wrong file) and the
# verification then can never go green — hence "re-anchor the family together".

_CWD_SELECTOR_ORDER = ("control", "game", "engine", "partition", "parent")


def resolve_verify_cwd(selector: object, config: dict) -> str:
    """Resolve ``xkey_verify_cwd`` against a resolved target config (D-008).

    ``""`` = auto = ``mw_common.workspace_root(config)`` (partition ->
    partition root, dual -> game root, single/legacy -> control root). Any
    other selector must name a root configured for the mode: one of
    control/game/engine/partition/parent with a non-None value, or a
    ``partition.roots`` name. An unknown selector (or a configured-but-None
    root such as ``engine`` in a dual project without an engine) fails closed
    with kind ``invalid-config`` (no new kind) so callers refuse to guess a
    root and the verification never runs. The valid set is the same one the
    write side dry-runs against, so "written => consumable" holds."""
    values: dict[str, object] = {
        "control": config.get("control_root"),
        "game": config.get("game_root"),
        "engine": config.get("engine_root"),
        "partition": config.get("partition_root"),
        "parent": config.get("parent_root"),
    }
    roots = config.get("roots")
    if isinstance(roots, dict):
        for name, path in roots.items():
            if str(name) not in values:  # the fixed selectors win over roots
                values[str(name)] = path
    valid = [
        name
        for name in (
            *_CWD_SELECTOR_ORDER,
            *sorted(n for n in values if n not in _CWD_SELECTOR_ORDER),
        )
        if values.get(name) not in (None, "")
    ]
    if selector == "":
        return str(mw_common.workspace_root(config))
    if not isinstance(selector, str):
        raise mw_common.TargetConfigError(
            "invalid-config",
            f"xkey_verify_cwd: expected one of {', '.join(valid)}, got {selector!r}",
        )
    if selector in values and values.get(selector) not in (None, ""):
        return str(values[selector])
    raise mw_common.TargetConfigError(
        "invalid-config",
        f"xkey_verify_cwd: unknown root selector {selector!r} (valid: {', '.join(valid)})",
    )


def _xkey_target_root(
    project_root: pathlib.Path,
    cfg: dict,
    target_config: dict | None = None,
) -> pathlib.Path:
    """Workspace root for xkey target files + the verify cwd (T-06, D-008).

    Loads the target config when the caller has not already done so and
    resolves ``xkey_verify_cwd``. An unusable target.yml propagates its own
    ``TargetConfigError``; an unknown selector carries kind ``invalid-config``.
    Callers fail closed (no target write, no verify) on either."""
    if target_config is None:
        target_config = mw_common.load_target_config(project_root)
    return pathlib.Path(
        resolve_verify_cwd(cfg.get("xkey_verify_cwd", ""), target_config)
    )


def _xkey_verify_argv(cfg: dict, target_config: dict) -> list[str]:
    """Expanded verify argv (AC-014) for a resolved target config.

    ``render_argv`` fails closed (kind ``missing-field``) on an undefined or
    embedded placeholder, so an unusable command can never reach a ticket or a
    subprocess."""
    raw = [str(part) for part in (cfg.get("xkey_verify_cmd") or [])]
    return mw_common.render_argv(raw, target_config) if raw else []


def _xkey_ticket_relpath(request_id: str) -> str:
    """Ticket carrier path relative to the project root (D-003/D-004).

    Deterministic so a later tick can re-point a gate at an existing ticket
    (``context_refs`` needs the path, not the parsed dict)."""
    return f".agenticdoc/_autopilot/xkey/tickets/xkey-{request_id}.md"


def _xkey_below_records(
    project_root: pathlib.Path,
) -> list[tuple[pathlib.Path, dict]]:
    """(key_dir, provenance record) for every below round on disk.

    Read-only feed (D-001): the per-key ``l3-verdict-provenance.json`` sidecars
    are the only new-red source. A corrupt sidecar is skipped — the provenance
    writer never overwrites one, and audit history outranks this scan."""
    import json  # local: conductor carries no module-level json dependency

    base = pathlib.Path(project_root) / ".agenticdoc"
    found: list[tuple[pathlib.Path, dict]] = []
    if not base.is_dir():
        return found
    for key_dir in sorted(base.iterdir()):
        if not key_dir.is_dir():
            continue
        sidecar = key_dir / _PROVENANCE_FILENAME
        if not sidecar.is_file():
            continue
        try:
            parsed = json.loads(sidecar.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(parsed, list):
            continue
        for record in parsed:
            if not isinstance(record, dict):
                continue
            # The reviewer's own verdict is the red signal: a suspect `meets`
            # round (verdict flipped to below by the provenance guard) is an
            # evidence artifact, not a cross-key red. Fall back to the
            # effective `verdict` for records written without the raw field.
            raw = record.get("raw_verdict")
            if raw is None:
                raw = record.get("verdict")
            if raw == "below":
                found.append((key_dir, record))
    return found


def _xkey_aggregate(
    project_root: pathlib.Path,
    st: ConductorState,
    status_of: dict[str, str],
    cfg: dict,
) -> None:
    """Fold below-round registrations into ledger + tickets + gates (D-010).

    O(new verdicts): the ledger's ``dedup_key`` set gives idempotent dedup. A
    complete registration whose owner key is terminal opens a machine-readable
    ticket and exactly one ``xkey-authorize`` gate (request_id-guarded); an
    unresolvable marker, or an owner that is not terminal, only leaves an
    escalation ledger row and zero tickets (AC-002)."""
    xkey = _xkey()
    root = str(project_root)  # coordination root: ledger/tickets/evidence
    records = _xkey_below_records(project_root)
    if not records:
        return
    try:
        target_config = mw_common.load_target_config(project_root)
        target_root = _xkey_target_root(project_root, cfg, target_config)
        verify_argv = _xkey_verify_argv(cfg, target_config)
    except mw_common.TargetConfigError as exc:
        # Fail closed: an unusable target.yml or an unknown xkey_verify_cwd
        # must not fall back to the control root (that would silently edit a
        # same-named file in the wrong workspace). No ticket, no gate, no
        # target touch.
        st.timeline.append(
            "config",
            detail=f"xkey workspace root unusable ({exc.kind}): {exc}",
        )
        return
    ledger = xkey.ledger_load(root)
    rows = [row for row in ledger.get("rows", []) if isinstance(row, dict)]
    known = {row.get("dedup_key") for row in rows}
    by_pair: dict[tuple, dict] = {
        (row.get("file"), row.get("test_id")): row for row in rows
    }
    for key_dir, record in records:
        source_key = key_dir.name
        registration = record.get("registration", _REGISTRATION_UNSET)
        if registration is _REGISTRATION_UNSET:
            continue  # not a cross-key round / persisted with the switch off
        if not isinstance(registration, dict):
            _xkey_escalate(project_root, st, xkey, known, source_key, record, None)
            continue
        file = registration.get("file")
        test_id = registration.get("test_id")
        owner_key = registration.get("owner_key")
        if not (
            isinstance(file, str) and file
            and isinstance(test_id, str) and test_id
            and isinstance(owner_key, str) and owner_key
        ):
            _xkey_escalate(
                project_root, st, xkey, known, source_key, record, registration
            )
            continue
        if status_of.get(owner_key) not in _DEP_SATISFIED:
            # Owner not terminal: no cross-key ticket (scenario C, AC-002).
            _xkey_escalate(
                project_root, st, xkey, known, source_key, record, registration
            )
            continue
        existing = by_pair.get((file, test_id))
        if existing is not None:
            request_id = str(existing.get("request_id") or "")
            if request_id and str(existing.get("status") or "") in _XKEY_AWAITING:
                _xkey_ensure_gate(
                    project_root, st, request_id, owner_key,
                    _xkey_ticket_relpath(request_id), file, test_id,
                )
            continue
        block = xkey.locate_frozen_block(str(target_root), file, test_id)
        block_sha = ""
        if isinstance(block, dict):
            block_sha = str(block.get("old_block_sha256") or "")
        if not block_sha:
            block_sha = str(registration.get("frozen_block") or "")
        dedup_key = xkey.dedup_key(file, test_id, block_sha)
        request_id = "XKEY-" + hashlib.sha1(
            dedup_key.encode("utf-8")
        ).hexdigest()[:12]
        xkey.ledger_append(root, {
            "dedup_key": dedup_key,
            "source_key": source_key,
            "owner_key": owner_key,
            "test_id": test_id,
            "file": file,
            "frozen_block": block,
            "status": "detected",
            "request_id": request_id,
            "reason": record.get("fail_line"),
            "history": [{
                "ts": _iso_now(),
                "event": "detected",
                "detail": (
                    f"below {record.get('round')} registration "
                    f"→ ticket {request_id}"
                ),
            }],
        })
        known.add(dedup_key)
        by_pair[(file, test_id)] = {
            "file": file, "test_id": test_id,
            "request_id": request_id, "status": "ticketed",
        }
        st.timeline.append(
            "xkey-detected", key=owner_key,
            detail=f"{source_key} {file}::{test_id} → {request_id}",
        )
        if xkey.ticket_load(root, request_id) is None:
            ticket = {
                "schema_version": 1,
                "request_id": request_id,
                "created_by": "conductor",
                "created_at": _iso_now(),
                "status": "ticketed",
                "source_key": source_key,
                "owner_key": owner_key,
                "affected_keys": [source_key, owner_key],
                "dedup_key": dedup_key,
                "file": file,
                "test_id": test_id,
                "frozen_block": block,
                "handoff": registration.get("handoff"),
                "reason": record.get("fail_line"),
                "fail_line": record.get("fail_line"),
                "deciding_source": record.get("deciding_source"),
                "round": record.get("round"),
                "authorization_snapshot": (
                    block.get("old_block_sha256") if isinstance(block, dict) else None
                ),
                # T-06 anchors: the whole-file sha256 at ticket creation is the
                # zero-residue reference the verify-failed rollback must equal;
                # one `below` verdict is by construction one red before the fix.
                "target_file_sha256": _xkey_file_sha256(target_root, file),
                "red_before": 1,
                "verification": {
                    # Raw template kept for audit; argv/cwd are the values the
                    # conductor will actually execute (D-008, AC-014).
                    "command": list(cfg.get("xkey_verify_cmd", [])),
                    "argv": list(verify_argv),
                    "cwd": str(target_root),
                    "timeout_s": int(cfg.get("xkey_verify_timeout_s", 1800)),
                },
                "registration": registration,
                "decisions": [],
            }
            xkey.ticket_write(root, ticket)
            st.timeline.append(
                "xkey-ticketed", key=owner_key,
                detail=f"{request_id} {file}::{test_id}",
            )
        _xkey_ensure_gate(
            project_root, st, request_id, owner_key,
            _xkey_ticket_relpath(request_id), file, test_id,
        )


def _xkey_ensure_gate(
    project_root: pathlib.Path,
    st: ConductorState,
    request_id: str,
    owner_key: str,
    ticket_rel: str,
    file: str,
    test_id: str,
) -> None:
    """Raise one ``xkey-authorize`` gate per request_id (D-010 flood guard).

    ``_gate_open(request_id=…)`` matches ``context_refs``, so N ticks on the
    same pending ticket still produce exactly one gate (VC-012)."""
    if _gate_open(project_root, "xkey-authorize", request_id=request_id):
        return
    gate_path = _create_gate(
        project_root, st, "xkey-authorize",
        f"跨 key 红 {file}::{test_id}（owner {owner_key}）请求解冻授权："
        f"追认后由框架执行受限修复，拒绝则留账本。",
        key=owner_key,
        refs=[request_id, ticket_rel],
    )
    if gate_path is not None:
        st.timeline.append(
            "xkey-gate-raised", key=owner_key,
            detail=f"{request_id} → {ticket_rel}",
        )


def _xkey_escalate(
    project_root: pathlib.Path,
    st: ConductorState,
    xkey,
    known: set,
    source_key: str,
    record: dict,
    registration: dict | None,
) -> None:
    """Record one escalation (AC-002): a cross-key round whose registration
    cannot be resolved to a live ticket. Zero tickets, zero gates; the ledger
    row + timeline event are the durable, idempotent record."""
    rnd = record.get("round")
    dedup_key = f"escalated::{source_key}::{rnd}"
    if dedup_key in known:
        return
    reg = registration if isinstance(registration, dict) else {}
    missing = [name for name in ("file", "test_id", "owner_key") if not reg.get(name)]
    if not missing:
        missing = ["owner_not_terminal"]
    root = str(project_root)
    xkey.ledger_append(root, {
        "dedup_key": dedup_key,
        "source_key": source_key,
        "owner_key": reg.get("owner_key"),
        "test_id": reg.get("test_id"),
        "file": reg.get("file"),
        "frozen_block": None,
        "status": "escalated",
        "request_id": None,
        "reason": record.get("fail_line"),
        "unresolvable_fields": missing,
        "history": [{
            "ts": _iso_now(),
            "event": "escalated",
            "detail": "registration unresolvable or owner not terminal → human/PM",
        }],
    })
    known.add(dedup_key)
    st.timeline.append(
        "xkey-escalated", key=reg.get("owner_key") or source_key,
        detail=f"{source_key} {rnd} unresolvable={','.join(missing)}",
    )


def _consume_xkey_gate(
    project_root: pathlib.Path, st: ConductorState, gate: gates.Gate
) -> None:
    """Fold one answered ``xkey-authorize`` gate into ledger + ticket (D-010).

    Runs inside ``_consume_answered_gates`` (step F), i.e. before
    ``_apply_stalled_*``: an xkey approval is the only path that moves a
    ticketed red forward, and the stalled machinery only ever sees ``stalled``
    keys — routing this through it would leave the ticket frozen forever."""
    xkey = _xkey()
    request_id = gate.context_refs[0] if gate.context_refs else ""
    if not request_id:
        st.timeline.append(
            "config", detail=f"{gate.id} xkey-authorize without request_id ref"
        )
        return
    root = str(project_root)
    ticket = xkey.ticket_load(root, request_id)
    if ticket is None:
        st.timeline.append(
            "config", key=gate.key,
            detail=f"{gate.id} xkey-authorize ticket missing: {request_id}",
        )
        return
    status = "approved" if gate.status == "approved" else "rejected"
    dedup_key = ticket.get("dedup_key")
    if dedup_key:
        xkey.ledger_append(root, {
            "dedup_key": dedup_key,
            "source_key": ticket.get("source_key"),
            "owner_key": ticket.get("owner_key"),
            "test_id": ticket.get("test_id"),
            "file": ticket.get("file"),
            "frozen_block": ticket.get("frozen_block"),
            "status": status,
            "request_id": request_id,
            "decisions": [{
                "decision": status,
                "by": gate.answered_by,
                "at": gate.answered_at,
                "note": gate.note,
            }],
            "history": [{
                "ts": _iso_now(),
                "event": status,
                "detail": f"{gate.id} answered {gate.status}",
            }],
        })
    ticket["status"] = status
    xkey.ticket_write(root, ticket)
    seq = st.timeline.append(
        "gate-answered", key=gate.key,
        detail=f"{gate.id} {gate.status} → xkey {request_id} {status}",
    )
    _mark_gate_consumed(project_root, st, gate, seq)


# ── Cross-key red repair: proposal dispatch (T-08, D-005 path (b)) ──────────
#
# T-03 delivered detected → ticketed → gate → approved; T-06 consumes an
# approved ticket whose proposal is already on disk. This segment closes the
# gap between them: an approved ticket with no proposal file gets exactly one
# proposal-worker dispatch (phase-writer). The worker only ever writes
# ``evidence/<request_id>/proposal.md`` — the conductor applies nothing until
# T-06's boundary pre-check passes, so a wrong proposal is zero-residue by
# construction.
#
# Zero private state: the trigger (ticket status + proposal file absence), the
# dedup marker (ticket frontmatter: proposal_task_key / proposal_attempts) and
# the attempt bound all re-derive from disk every tick, so a restart replays
# exactly the same work (no in-memory cursor, D-010). A refused dispatch
# escalates (ledger history + escalation.md) and leaves the ticket approved;
# after _XKEY_PROPOSAL_MAX_ATTEMPTS the stage stops re-dispatching and records
# one durable exhaustion marker, never an unbounded retry loop.

_XKEY_PROPOSAL_MAX_ATTEMPTS = 2  # mirrors the roadmap-writer's 2-proposal cap


def _xkey_proposal_stage(
    project_root: pathlib.Path,
    st: ConductorState,
    rows: list[dict],
    cfg: dict | None = None,
) -> None:
    """T-08 mount: dispatch the proposal worker for approved tickets with no
    proposal on disk. Runs before ``_xkey_apply_stage`` in the same
    ``cfg["xkey_repair"]`` gate; per-ticket exceptions are isolated so a tick
    never dies and the ticket keeps its last good state."""
    xkey = _xkey()
    cfg = cfg if cfg is not None else _load_effective_config(project_root)
    try:
        target_root = _xkey_target_root(project_root, cfg)
    except mw_common.TargetConfigError as exc:
        st.timeline.append(
            "config",
            detail=f"xkey workspace root unusable ({exc.kind}): {exc}",
        )
        return
    try:
        tickets = xkey.tickets_iter(str(project_root))
    except Exception as exc:  # noqa: BLE001 — a corrupt ticket is skipped, not fatal
        st.timeline.append("config", detail=f"xkey tickets unreadable: {exc!r}")
        return
    for ticket in tickets:
        if not isinstance(ticket, dict):
            continue
        try:
            _xkey_proposal_one(project_root, st, xkey, ticket, rows, target_root)
        except Exception as exc:  # noqa: BLE001 — per-ticket isolation
            st.timeline.append(
                "config", key=ticket.get("owner_key"),
                detail=(
                    f"xkey proposal stage error for {ticket.get('request_id')}: "
                    f"{exc!r} (ticket kept at its last good state)"
                ),
            )


def _xkey_proposal_in_flight(
    rows: list[dict], source_key: str, base_stem: str
) -> bool:
    """A live dispatch already exists in the proposal stem family.

    Durable file truth (queue rows), so a conductor restart cannot re-dispatch
    an in-flight proposal worker; the same guard covers the ``-a<N>`` retry
    rows (D-111 task identity)."""
    if not source_key:
        return False
    anchor = re.escape(dispatch.task_key_for(source_key, base_stem))
    pat = re.compile(rf"^{anchor}(-a\d+)?$")
    return any(
        pat.match(str(row.get("task_key", ""))) and _is_in_flight(row)
        for row in rows
    )


def _xkey_proposal_escalate(
    project_root: pathlib.Path,
    st: ConductorState,
    xkey,
    ticket: dict,
    request_id: str,
    event: str,
    detail: str,
) -> None:
    """Durable failure record: ledger history + escalation.md + timeline.

    The ticket status is intentionally untouched (stays ``approved`` — a
    refused dispatch is a channel failure, not a repair failure)."""
    root = str(project_root)
    if ticket.get("dedup_key"):
        xkey.ledger_append(root, _xkey_ledger_row(
            ticket, str(ticket.get("status") or "approved"),
            [{"ts": _iso_now(), "event": event, "detail": detail}],
        ))
    _xkey_escalation_write(project_root, request_id, event, detail)
    st.timeline.append(
        "xkey-" + event.replace("_", "-"), key=ticket.get("owner_key"),
        detail=f"{request_id} {detail}",
    )


def _xkey_proposal_exhaust(
    project_root: pathlib.Path,
    st: ConductorState,
    xkey,
    ticket: dict,
    request_id: str,
    detail: str,
    *,
    dispatch_refused: bool = False,
) -> None:
    """Bound reached: verify the real attempts/artifacts, then record ONE marker.

    AC-030/031: the marker is only written from a verified terminal state
    (``exhausted``). An in-flight or unknown attempt keeps the ticket
    untouched except for the verified fact and an escalation, so no tick can
    redispatch or claim success from an unknown result. Existing failure
    counts, task keys and artifacts are recorded, never reset.
    """
    if ticket.get("proposal_exhausted_at"):
        return
    attempts = ticket.get("proposal_attempts")
    if isinstance(attempts, int) and attempts > 0:
        rows = mw_common.parse_workers_file(mw_common.workers_path(project_root))
        verified = dispatch.inspect_proposal_exhaustion(
            project_root, ticket, rows,
            proposal_path=_xkey_evidence_root(project_root, request_id) / _XKEY_PROPOSAL_NAME,
            max_attempts=_XKEY_PROPOSAL_MAX_ATTEMPTS,
        )
        if dispatch_refused and verified.state == "unknown" and not verified.task_keys:
            verified = dataclasses.replace(
                verified, state="exhausted",
                reason=verified.reason + "; the last attempt was refused before any dispatch row",
            )
        ticket["proposal_verified_state"] = verified.state
        ticket["proposal_verified_at"] = _iso_now()
        ticket["proposal_verified_reason"] = _one_line(verified.reason, 300)
        ticket["proposal_verified_task_keys"] = list(verified.task_keys)
        ticket["proposal_verified_artifacts"] = list(verified.artifacts)
        xkey.ticket_write(str(project_root), ticket)
        if verified.state != "exhausted":
            _xkey_proposal_escalate(
                project_root, st, xkey, ticket, request_id,
                "proposal_exhaustion_unverified",
                f"state={verified.state}: {verified.reason}; nothing cleared",
            )
            return
    ticket["proposal_exhausted_at"] = _iso_now()
    ticket["proposal_exhausted_detail"] = _one_line(detail, 200)
    xkey.ticket_write(str(project_root), ticket)
    _xkey_proposal_escalate(
        project_root, st, xkey, ticket, request_id,
        "proposal_dispatch_exhausted", detail,
    )


def _xkey_proposal_one(
    project_root: pathlib.Path,
    st: ConductorState,
    xkey,
    ticket: dict,
    rows: list[dict],
    target_root: pathlib.Path,
) -> None:
    """One ticket: dispatch at most one proposal worker attempt this tick.

    Trigger: status ``approved`` **and** ``evidence/<request_id>/proposal.md``
    absent. The dispatch marker + attempt count are written back into the
    ticket frontmatter (``xkey.ticket_write``) before the next tick can see
    them, and the in-flight row guard covers the crash gap between the queue
    write and the marker write."""
    request_id = ticket.get("request_id")
    if not isinstance(request_id, str) or not request_id:
        return
    if str(ticket.get("status") or "") != "approved":
        return
    proposal_path = (
        _xkey_evidence_root(project_root, request_id) / _XKEY_PROPOSAL_NAME
    )
    if proposal_path.is_file():
        return  # proposal on disk → T-06 takes over
    source_key = str(ticket.get("source_key") or "")
    if ticket.get("proposal_exhausted_at"):
        plan, _issues = dispatch.bounded_recovery_plan(ticket)
        if plan is None:
            return  # bound already recorded — no authorization to move it
        version = str(plan["version"])
        if ticket.get("proposal_recovery_used_at") == version:
            return  # this recovery version was already dispatched once
        attempts = _xkey_int(ticket.get("proposal_attempts"), 0)
        base_stem = f"xkey-{request_id}-proposal-r{version}"
        if _xkey_proposal_in_flight(rows, source_key, base_stem):
            return
        result = dispatch.dispatch(
            project_root, source_key, base_stem, "phase-writer",
            _xkey_proposal_prompt(project_root, ticket, target_root),
            loop=f"xkey-proposal:{request_id}", attempt=attempts + 1,
            timeline=st.timeline,
        )
        if not result.ok:
            _xkey_proposal_escalate(
                project_root, st, xkey, ticket, request_id,
                "proposal_recovery_refused",
                f"authorized recovery version {version} was refused: {result.reason}",
            )
            return
        ticket["proposal_attempts"] = attempts + 1
        ticket["proposal_recovery_used_at"] = version
        ticket["proposal_recovery_task_key"] = result.task_key
        ticket["proposal_recovery_dispatch_at"] = _iso_now()
        xkey.ticket_write(str(project_root), ticket)
        st.timeline.append(
            "xkey-proposal-dispatched", key=ticket.get("owner_key"),
            detail=f"{request_id} {result.task_key} recovered version {version}",
        )
        return
    if not source_key or source_key == dispatch.SCRATCH_OWNER:
        _xkey_proposal_exhaust(
            project_root, st, xkey, ticket, request_id,
            "ticket carries no dispatchable source_key",
        )
        return
    base_stem = f"xkey-{request_id}-proposal"
    if _xkey_proposal_in_flight(rows, source_key, base_stem):
        return  # a live dispatch in this stem family is never duplicated
    attempts = _xkey_int(ticket.get("proposal_attempts"), 0)
    if attempts >= _XKEY_PROPOSAL_MAX_ATTEMPTS:
        _xkey_proposal_exhaust(
            project_root, st, xkey, ticket, request_id,
            f"proposal dispatch bound reached ({attempts}/"
            f"{_XKEY_PROPOSAL_MAX_ATTEMPTS}); ticket stays approved",
        )
        return
    attempt = attempts + 1
    stem = base_stem if attempt == 1 else f"{base_stem}-a{attempt}"
    loop = f"xkey-proposal:{request_id}"
    result = dispatch.dispatch(
        project_root, source_key, stem, "phase-writer",
        _xkey_proposal_prompt(project_root, ticket, target_root),
        loop=loop, attempt=attempt, timeline=st.timeline,
    )
    ticket["proposal_task_key"] = result.task_key
    ticket["proposal_dispatch_at"] = _iso_now()
    ticket["proposal_attempts"] = attempt
    xkey.ticket_write(str(project_root), ticket)
    if result.ok:
        st.timeline.append(
            "xkey-proposal-dispatched", key=ticket.get("owner_key"),
            detail=f"{request_id} {result.task_key} attempt {attempt}",
        )
        return
    _xkey_proposal_escalate(
        project_root, st, xkey, ticket, request_id,
        "proposal_dispatch_refused",
        f"proposal dispatch refused at attempt {attempt}: {result.reason}",
    )
    if attempt >= _XKEY_PROPOSAL_MAX_ATTEMPTS:
        _xkey_proposal_exhaust(
            project_root, st, xkey, ticket, request_id,
            f"proposal dispatch bound reached ({attempt}/"
            f"{_XKEY_PROPOSAL_MAX_ATTEMPTS}); ticket stays approved",
            dispatch_refused=True,
        )


def _xkey_proposal_prompt(
    project_root: pathlib.Path, ticket: dict, target_root: pathlib.Path
) -> str:
    """Self-contained proposal-worker prompt (T-08, D-005 path (b)).

    The worker only ever writes ``evidence/<request_id>/proposal.md`` — the
    conductor applies nothing until T-06's boundary pre-check passes, so every
    fact the worker needs (absolute ticket path, frozen-block spec, allowed
    line set, untouchable list, output contract, prohibitions) is rendered
    here; the ticket file stays the authoritative fallback."""
    project_root = pathlib.Path(project_root)
    request_id = str(ticket.get("request_id") or "")
    frozen = ticket.get("frozen_block")
    if not isinstance(frozen, dict):
        frozen = {}
    file_rel = _xkey_norm_path(frozen.get("file") or ticket.get("file"))
    symbol = str(frozen.get("symbol") or "(not recorded)")
    line_range = _xkey_line_range(frozen.get("line_range"))
    if line_range is not None:
        start, end = line_range
        range_literal = f"[{start}, {end}]"
        allowed_text = ", ".join(str(n) for n in range(start, end + 1))
    else:
        range_literal = "(not recorded)"
        allowed_text = "(not recorded)"
    old_sha = str(frozen.get("old_block_sha256") or "(not recorded)")
    ticket_abs = project_root / _xkey_ticket_relpath(request_id)
    # Workspace-relative target: anchored to the resolved workspace root, not
    # the coordination root (T-06, D-008).
    target_abs = target_root / file_rel if file_rel else target_root
    proposal_abs = (
        _xkey_evidence_root(project_root, request_id) / _XKEY_PROPOSAL_NAME
    )
    forbidden = ticket.get("untouchable")
    if isinstance(forbidden, (list, tuple)) and forbidden:
        untouchable = "\n".join(f"- {item}" for item in forbidden)
    else:
        untouchable = (
            "- 目标文件中 line_range 以外的所有行（含同文件其它模块级常量）\n"
            "- 该用例的函数体 / 断言逻辑（本次只更新冻结期望/常量块）"
        )
    reason = _one_line(
        ticket.get("reason") or ticket.get("fail_line") or "(not recorded)", 300
    )
    return (
        f"# 跨 key 冻结块修复提案（request {request_id}）\n\n"
        "你是提案 worker：只产提案，不落地任何修复。conductor 会在人工追认后做"
        "边界预检并原子应用；提案越界 ⇒ 零写入、零残留。\n\n"
        "## 1. 工单（权威，先完整阅读）\n\n"
        f"- 工单文件：{ticket_abs}\n"
        "- 工单状态：approved（人工已追认）\n"
        f"- 红用例：{ticket.get('test_id') or '(not recorded)'}"
        f"（owner key：{ticket.get('owner_key') or '(not recorded)'}）\n"
        f"- 红的原因：{reason}\n\n"
        "## 2. 冻结块规格（逐字来自工单，不得改写）\n\n"
        f"- 目标文件：{file_rel or '(not recorded)'}"
        f"（绝对路径：{target_abs}）\n"
        f"- 符号：{symbol}\n"
        f"- 行范围（含端点，1-based）：{range_literal}\n"
        f"- old_block_sha256：{old_sha}\n"
        f"- 允许改的行集合：{{{allowed_text}}}\n\n"
        "## 3. untouchable（不可触碰）\n\n"
        f"{untouchable}\n"
        "- 除下方唯一写入目标外，不得修改任何其它文件\n\n"
        "## 4. 输出契约（唯一写入目标）\n\n"
        f"- 写入：{proposal_abs}\n"
        "- 文件格式（frontmatter + 一个围栏代码块）：\n\n"
        "```markdown\n"
        "---\n"
        f"file: {file_rel}\n"
        f"line_range: {range_literal}\n"
        f"old_block_sha256: {old_sha}\n"
        "changed_lines: <实际改动的行号，逗号分隔；必须是允许改的行集合的子集，可省略>\n"
        "---\n\n"
        "```python\n"
        "<新的冻结块内容：逐字、逐行，保留原缩进与行尾换行>\n"
        "```\n"
        "```\n\n"
        "- frontmatter 的 file / line_range / old_block_sha256 三键必须逐字等于工单值"
        "（大小写、空格、行范围写法都保持一致）；任何不一致会被判为 boundary "
        "violation，提案作废且零写入。\n"
        "- 围栏块内只放新的冻结块内容本身（不含差量标记、不含解释文字）；改动行范围"
        "必须恰好覆盖 line_range，其它行原样保留。\n"
        "- 新块内容按字节精确承载（D-012）：保持目标文件既有换行风格（CRLF/LF），"
        "不要在块内额外加空行。\n\n"
        "## 5. 明令禁止\n\n"
        "- 不得修改目标文件的断言主体 / 测试逻辑（只更新冻结期望/常量块）\n"
        "- 不得修改任何其它文件（含测试文件、其它 key 的产物、conductor/框架文件）\n"
        "- 不得执行 git 写入操作（commit / checkout / stash 等）\n\n"
        "## 6. 完成后必须报告\n\n"
        "- 你实际改动的行号集合（与 changed_lines 一致）\n"
        "- 旧的 old_block_sha256 与新的新块 sha256（如可计算）\n"
        "- 提案文件绝对路径\n"
    )


# ── Cross-key red repair: apply / verify / evidence / close (T-06) ──────────
#
# T-03 delivered detected → ticketed → gate → approved. This segment consumes
# an approved ticket that has a proposal on disk and walks it through
# applied → verified → closed (design D-005/D-006/D-007/D-012, AC-005/006/007).
#
# Every mechanical judgement stays in ``autopilot.xkey`` (check_boundary /
# apply_block_replace / run_verification / evidence_bundle_write); this block
# only sequences the stages and persists the state transitions. Three
# non-negotiables:
#   * S2 boundary violation → zero write (the target is never opened for
#     writing; the file sha stays exactly the ticket-creation value).
#   * S3 snapshot the whole target byte-exactly *before* applying
#     (runs/<ts>/pre-apply.bak), so any later failure can be undone by bytes.
#   * S4 verification not green → restore from that snapshot byte-exactly,
#     status ``verify_failed``, never close (the fail direction never
#     collapses into a closure).
#
# Zero private state: the entry condition (ticket status + proposal file) and
# every stage input re-derive from disk, so a restart replays exactly the same
# (idempotent) work. Per-ticket exceptions are caught so a tick never dies and
# the ticket keeps its last good state.

_XKEY_PROPOSAL_NAME = "proposal.md"
_XKEY_BAK_NAME = "pre-apply.bak"
_XKEY_RUN_MARKER_NAME = "run.json"
_XKEY_EVIDENCE_NAME = "escalation.md"
# Statuses that (re-)enter the stage. `applied`/`verified` resume rather than
# restart, so a conductor death between two stages never strands a modified
# file: the stage re-derives the run dir + shas from the ticket/run marker.
_XKEY_APPLY_ENTRIES = frozenset({"approved", "applied", "verified"})
# Rows that must never be re-opened by another stage pass.
_XKEY_TERMINAL_STATUSES = frozenset({
    "closed", "boundary_violation", "verify_failed", "rejected", "timed-out",
})
_XKEY_PROPOSAL_META = ("file", "line_range", "old_block_sha256")

_XKEY_FRONT_FENCE_RE = re.compile(
    rb"\A(?:\xef\xbb\xbf)?(?:[ \t]*\r?\n)*?[ \t]*---[ \t]*\r?\n"
)
_XKEY_FENCE_CLOSE_RE = re.compile(rb"(?m)^[ \t]*---[ \t]*\r?$")
_XKEY_CODE_FENCE_RE = re.compile(rb"(?m)^[ \t]*```[^\n]*\r?\n")
_XKEY_CODE_FENCE_END_RE = re.compile(rb"(?m)^[ \t]*```[ \t]*\r?$")


def _xkey_sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _xkey_file_sha256(project_root: pathlib.Path, file: object) -> str:
    """Whole-file byte sha256 ("" when the path is unusable) — the
    ticket-creation anchor AC-005/AC-007 measure zero-residue against."""
    rel = _xkey_norm_path(file)
    if not rel:
        return ""
    try:
        return _xkey_sha256_bytes((pathlib.Path(project_root) / rel).read_bytes())
    except OSError:
        return ""


def _xkey_norm_path(value: object) -> str:
    """Slash form without a leading ``./`` (proposal ↔ ticket comparison)."""
    text = str(value).strip().strip("`'\"")
    text = text.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def _xkey_line_range(value: object) -> list[int] | None:
    """``[s, e]`` / ``s-e`` / ``s,e`` → ordered inclusive pair, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            start, end = int(value[0]), int(value[1])
        except (TypeError, ValueError):
            return None
        return [start, end] if start >= 1 and end >= start else None
    if isinstance(value, str):
        match = re.fullmatch(
            r"\s*[\[(]?\s*(\d+)\s*(?:-|\.\.|,)\s*(\d+)\s*[\])]?\s*", value
        )
        if match is not None:
            start, end = int(match.group(1)), int(match.group(2))
            return [start, end] if start >= 1 and end >= start else None
    return None


def _xkey_line_list(value: str) -> list[int] | None:
    """A comma/space separated line list (proposal ``changed_lines``)."""
    parts = [part for part in re.split(r"[,\s]+", value.strip().strip("[]")) if part]
    out: set[int] = set()
    for part in parts:
        if not re.fullmatch(r"\d+", part):
            return None
        out.add(int(part))
    return sorted(out) or None


def _xkey_int(value: object, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _xkey_evidence_root(project_root: pathlib.Path, request_id: str) -> pathlib.Path:
    return (
        pathlib.Path(project_root)
        / ".agenticdoc" / "_autopilot" / "xkey" / "evidence" / request_id
    )


def _xkey_json_read(path: pathlib.Path) -> dict | None:
    import json  # local: keep the conductor module-level import surface small
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _xkey_json_write(path: pathlib.Path, payload: dict) -> None:
    import json
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = pathlib.Path(str(path) + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8", newline="\n",
    )
    os.replace(tmp, path)


def _xkey_run_stamp(runs_root: pathlib.Path) -> str:
    base = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    stamp = base
    index = 1
    while (runs_root / stamp).exists():
        index += 1
        stamp = f"{base}-{index}"
    return stamp


def _xkey_parse_proposal(raw: bytes) -> dict | None:
    """Parse ``proposal.md``: the S1 metadata triple + one fenced new block.

    Frontmatter carries ``file`` / ``line_range`` / ``old_block_sha256``
    (optional ``changed_lines`` / ``reason``); the first fenced code block is
    the byte-exact new block content (D-012). Any unusable shape returns
    ``None`` — the caller treats that as a boundary violation, never a repair."""
    head = _XKEY_FRONT_FENCE_RE.match(raw)
    if head is None:
        return None
    rest = raw[head.end():]
    close = _XKEY_FENCE_CLOSE_RE.search(rest)
    if close is None:
        return None
    try:
        front_text = rest[:close.start()].decode("utf-8")
    except UnicodeDecodeError:
        return None
    meta: dict[str, str] = {}
    for line in front_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            return None
        key, _, value = stripped.partition(":")
        cleaned = value.strip().strip("`'\"")
        if cleaned:
            meta[key.strip()] = cleaned
    if any(not meta.get(name) for name in _XKEY_PROPOSAL_META):
        return None
    line_range = _xkey_line_range(meta["line_range"])
    if line_range is None:
        return None
    body = rest[close.end():]
    open_fence = _XKEY_CODE_FENCE_RE.search(body)
    if open_fence is None:
        return None
    content_start = open_fence.end()
    end_fence = _XKEY_CODE_FENCE_END_RE.search(body[content_start:])
    if end_fence is None:
        return None
    proposal = {
        "file": meta["file"],
        "line_range": line_range,
        "old_block_sha256": meta["old_block_sha256"],
        "new_bytes": body[content_start:content_start + end_fence.start()],
    }
    changed = meta.get("changed_lines")
    if changed:
        parsed_lines = _xkey_line_list(changed)
        if parsed_lines:
            proposal["changed_lines"] = parsed_lines
    if meta.get("reason"):
        proposal["reason"] = meta["reason"]
    return proposal


def _xkey_proposal_matches(proposal: dict, frozen: dict) -> bool:
    """S1: the proposal metadata must equal the ticket frozen block verbatim"""
    if _xkey_norm_path(proposal.get("file")) != _xkey_norm_path(frozen.get("file")):
        return False
    if _xkey_line_range(proposal.get("line_range")) != _xkey_line_range(
        frozen.get("line_range")
    ):
        return False
    proposal_sha = proposal.get("old_block_sha256")
    frozen_sha = frozen.get("old_block_sha256")
    return bool(proposal_sha) and proposal_sha == frozen_sha


def _xkey_escalation_write(
    project_root: pathlib.Path, request_id: str, status: str, detail: str
) -> None:
    """Durable human-visible record for a fail-closed stage exit."""
    path = _xkey_evidence_root(project_root, request_id) / _XKEY_EVIDENCE_NAME
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        body = (
            f"# XKey escalation {request_id}\n\n"
            f"- status: {status}\n"
            f"- detail: {detail}\n"
            f"- at: {_iso_now()}\n"
            f"- ticket: {_xkey_ticket_relpath(request_id)}\n"
        )
        tmp = pathlib.Path(str(path) + ".tmp")
        tmp.write_text(body, encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    except OSError:
        pass  # the timeline event + ledger history remain the durable record


def _xkey_replay_run(
    runs_root: pathlib.Path, current_file_sha: str
) -> tuple[pathlib.Path, dict] | None:
    """Newest completed apply whose new file sha equals what is on disk.

    This is the crash-replay guard: a conductor death after the atomic write
    but before the ticket update must not read as sha-drift."""
    if not runs_root.is_dir():
        return None
    for entry in sorted(runs_root.iterdir(), reverse=True):
        if not entry.is_dir():
            continue
        record = _xkey_json_read(entry / _XKEY_RUN_MARKER_NAME)
        if record is None:
            continue
        if (
            record.get("phase") == "applied"
            and record.get("new_file_sha256") == current_file_sha
            and (entry / _XKEY_BAK_NAME).is_file()
        ):
            return entry, record
    return None


def _xkey_ledger_row(ticket: dict, status: str, history: list[dict]) -> dict:
    """One ledger update carrying the row identity the ledger merges on."""
    return {
        "dedup_key": ticket.get("dedup_key"),
        "source_key": ticket.get("source_key"),
        "owner_key": ticket.get("owner_key"),
        "test_id": ticket.get("test_id"),
        "file": ticket.get("file"),
        "frozen_block": ticket.get("frozen_block"),
        "status": status,
        "request_id": ticket.get("request_id"),
        "history": history,
    }


def _xkey_stage_fail(
    project_root: pathlib.Path,
    st: ConductorState,
    xkey,
    ticket: dict,
    request_id: str,
    status: str,
    detail: str,
) -> None:
    """Fail-closed exit (S2 boundary / S3 drift): status + ledger + escalation,
    zero writes to the affected file (it was never opened for writing)."""
    root = str(project_root)
    ticket[status] = {"detail": detail, "at": _iso_now()}
    ticket["status"] = status
    xkey.ticket_write(root, ticket)
    if ticket.get("dedup_key"):
        xkey.ledger_append(root, _xkey_ledger_row(ticket, status, [{
            "ts": _iso_now(), "event": status,
            "detail": detail,
        }]))
    _xkey_escalation_write(project_root, request_id, status, detail)
    st.timeline.append(
        "xkey-" + status.replace("_", "-"), key=ticket.get("owner_key"),
        detail=f"{request_id} {detail}",
    )


def _xkey_restore(
    target: pathlib.Path, run_dir: pathlib.Path
) -> tuple[bool, str]:
    """Restore the target from the byte snapshot; (restored, restored sha)."""
    bak = run_dir / _XKEY_BAK_NAME
    if not bak.is_file():
        return False, ""
    try:
        data = bak.read_bytes()
        tmp = pathlib.Path(str(target) + ".xkey-restore.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)
    except OSError:
        return False, ""
    return True, _xkey_sha256_bytes(data)


def _xkey_verify_failed(
    project_root: pathlib.Path,
    st: ConductorState,
    xkey,
    ticket: dict,
    request_id: str,
    target: pathlib.Path,
    applied: dict,
    red_before: int,
    red_after: int | None,
    detail: str,
    stdout_path: object = None,
) -> None:
    """S4 failure: byte-restore from the snapshot, never close."""
    root = str(project_root)
    restored, restored_sha = _xkey_restore(target, pathlib.Path(str(applied["run_dir"])))
    expected = str(ticket.get("target_file_sha256") or applied.get("old_file_sha256") or "")
    sha_ok = bool(expected) and restored_sha == expected
    ticket["verify"] = {
        "red_before": red_before, "red_after": red_after,
        "restored": restored, "restored_sha256": restored_sha,
        "expected_file_sha256": expected, "restore_sha_ok": sha_ok,
        "stdout_path": stdout_path, "detail": detail, "failed_at": _iso_now(),
    }
    ticket["status"] = "verify_failed"
    xkey.ticket_write(root, ticket)
    if ticket.get("dedup_key"):
        xkey.ledger_append(root, _xkey_ledger_row(ticket, "verify_failed", [{
            "ts": _iso_now(), "event": "verify_failed",
            "detail": f"{detail}; restored={restored} sha_ok={sha_ok}",
        }]))
    _xkey_escalation_write(project_root, request_id, "verify_failed", detail)
    st.timeline.append(
        "xkey-verify-failed", key=ticket.get("owner_key"),
        detail=f"{request_id} {detail}; restored={restored} sha_ok={sha_ok}",
    )


def _xkey_apply_block(
    project_root: pathlib.Path,
    st: ConductorState,
    xkey,
    ticket: dict,
    request_id: str,
    frozen: dict,
    proposal: dict,
    target: pathlib.Path,
    target_root: pathlib.Path,
) -> dict | None:
    """S3: snapshot, then ``xkey.apply_block_replace`` (atomic, drift-refusing).

    ``target_root`` is the resolved workspace root the ticket's relative file
    is anchored to (T-06, D-008); the run snapshot stays under the
    coordination root. Returns ``{"run_dir", "old_file_sha256",
    "new_file_sha256", "new_block_sha256"}`` or ``None`` (a fail-closed exit
    was recorded)."""
    root = str(project_root)  # coordination root: ticket/ledger writes
    runs_root = _xkey_evidence_root(project_root, request_id) / "runs"
    current_sha = _xkey_sha256_bytes(target.read_bytes())
    replay = _xkey_replay_run(runs_root, current_sha)
    if replay is not None:
        run_dir, record = replay
        applied = {
            "run_dir": str(run_dir),
            "old_file_sha256": str(record.get("old_file_sha256") or ""),
            "new_file_sha256": current_sha,
            "new_block_sha256": str(record.get("new_block_sha256") or ""),
        }
    else:
        old_bytes = target.read_bytes()
        old_sha = _xkey_sha256_bytes(old_bytes)
        run_dir = runs_root / _xkey_run_stamp(runs_root)
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / _XKEY_BAK_NAME).write_bytes(old_bytes)
        try:
            new_block_sha = xkey.apply_block_replace(
                str(target_root), ticket, proposal["new_bytes"]
            )
        except xkey.XKeyError as exc:
            _xkey_stage_fail(
                project_root, st, xkey, ticket, request_id, "boundary_violation",
                f"apply refused, no write: {exc}",
            )
            return None
        applied = {
            "run_dir": str(run_dir),
            "old_file_sha256": old_sha,
            "new_file_sha256": _xkey_sha256_bytes(target.read_bytes()),
            "new_block_sha256": new_block_sha,
        }
        _xkey_json_write(run_dir / _XKEY_RUN_MARKER_NAME, {
            "request_id": request_id,
            "phase": "applied",
            "old_block_sha256": frozen.get("old_block_sha256"),
            "applied_at": _iso_now(),
            **applied,
        })
    ticket["status"] = "applied"
    ticket["apply"] = applied
    xkey.ticket_write(root, ticket)
    if ticket.get("dedup_key"):
        xkey.ledger_append(root, _xkey_ledger_row(ticket, "applied", [{
            "ts": _iso_now(), "event": "applied",
            "detail": (
                f"block replace applied: file "
                f"{applied['old_file_sha256'][:12]}→{applied['new_file_sha256'][:12]}"
            ),
        }]))
    st.timeline.append(
        "xkey-applied", key=ticket.get("owner_key"),
        detail=(
            f"{request_id} {_xkey_norm_path(frozen.get('file'))} "
            f"{applied['old_file_sha256'][:12]}→{applied['new_file_sha256'][:12]}"
        ),
    )
    return applied


def _xkey_run_verify(
    project_root: pathlib.Path,
    st: ConductorState,
    xkey,
    ticket: dict,
    request_id: str,
    target: pathlib.Path,
    applied: dict,
    cfg: dict,
) -> dict | None:
    """S4: targeted rerun, red before→after; not green ⇒ rollback + no close.

    The subprocess cwd is the resolved *workspace* root (T-06, D-008: partition
    -> partition, dual -> game, single/legacy -> control) and the argv is the
    expanded template; ticket/ledger writes stay on the coordination root."""
    root = str(project_root)  # coordination root: ticket/ledger writes
    timeout_s = _xkey_int(cfg.get("xkey_verify_timeout_s"), 1800)
    red_before = _xkey_int(ticket.get("red_before"), 1)
    try:
        target_config = mw_common.load_target_config(project_root)
        workspace = _xkey_target_root(project_root, cfg, target_config)
        verify_cmd = _xkey_verify_argv(cfg, target_config)
    except mw_common.TargetConfigError as exc:
        # Fail closed without executing anything: an unusable target.yml or an
        # unknown xkey_verify_cwd selector must never fall back to a guessed
        # root (which would run the suite in the wrong workspace).
        _xkey_verify_failed(
            project_root, st, xkey, ticket, request_id, target, applied,
            red_before, None, f"xkey verify cwd unusable ({exc.kind}): {exc}",
        )
        return None
    if not verify_cmd:
        _xkey_verify_failed(
            project_root, st, xkey, ticket, request_id, target, applied,
            red_before, None, "xkey_verify_cmd is empty (cannot prove green)",
        )
        return None
    try:
        result = xkey.run_verification(
            verify_cmd, cwd=str(workspace),
            run_dir=str(applied["run_dir"]), timeout=timeout_s,
        )
    except Exception as exc:  # noqa: BLE001 — fail-closed, never close on doubt
        _xkey_verify_failed(
            project_root, st, xkey, ticket, request_id, target, applied,
            red_before, None, f"run_verification raised: {exc!r}",
        )
        return None
    counts = result.get("red_counts") or {}
    red_after = _xkey_int(counts.get("total"), 0)
    returncode = _xkey_int(counts.get("returncode"), 1)
    timed_out = bool(counts.get("timed_out"))
    if not (red_after == 0 and not timed_out and returncode == 0):
        _xkey_verify_failed(
            project_root, st, xkey, ticket, request_id, target, applied,
            red_before, red_after,
            (
                f"not green: red {red_before}->{red_after} "
                f"rc={returncode} timed_out={timed_out}"
            ),
            stdout_path=result.get("stdout_path"),
        )
        return None
    verify = {
        "red_before": red_before,
        "red_after": red_after,
        "returncode": returncode,
        "timed_out": timed_out,
        "stdout_path": result.get("stdout_path"),
        "stdout_sha256": result.get("sha256"),
        "verify_cmd": verify_cmd,
        "summary": counts.get("summary"),
        "verified_at": _iso_now(),
    }
    ticket["status"] = "verified"
    ticket["verify"] = verify
    xkey.ticket_write(root, ticket)
    if ticket.get("dedup_key"):
        xkey.ledger_append(root, _xkey_ledger_row(ticket, "verified", [{
            "ts": _iso_now(), "event": "verified",
            "detail": f"targeted rerun green: red {red_before}->{red_after}",
        }]))
    st.timeline.append(
        "xkey-verified", key=ticket.get("owner_key"),
        detail=f"{request_id} red {red_before}->{red_after}",
    )
    return verify


def _xkey_write_evidence(
    project_root: pathlib.Path,
    st: ConductorState,
    xkey,
    ticket: dict,
    request_id: str,
    applied: dict,
    verify: dict,
) -> bool:
    """S5: the AC-006 bundle; ``closed`` comes from the module, never guessed."""
    root = str(project_root)
    bundle = {
        "old_sha256": applied.get("old_file_sha256"),
        "new_sha256": applied.get("new_file_sha256"),
        "reason": (
            ticket.get("reason") or ticket.get("fail_line")
            or "cross-key frozen block refresh"
        ),
        "relaxed_assertion": False,
        "verify_cmd": verify.get("verify_cmd"),
        "stdout_path": verify.get("stdout_path"),
        "red_before": verify.get("red_before"),
        "red_after": verify.get("red_after"),
    }
    bundle_path = xkey.evidence_bundle_write(root, request_id, bundle)
    document = _xkey_json_read(pathlib.Path(bundle_path))
    closed = bool(document and document.get("closed") is True)
    ticket["evidence"] = {
        "bundle_path": bundle_path,
        "closed": closed,
        "missing": (document or {}).get("missing", []),
        "written_at": _iso_now(),
    }
    xkey.ticket_write(root, ticket)
    if not closed:
        _xkey_escalation_write(
            project_root, request_id, "evidence_incomplete",
            f"bundle not closed: missing={ticket['evidence']['missing']}",
        )
        st.timeline.append(
            "xkey-evidence-incomplete", key=ticket.get("owner_key"),
            detail=f"{request_id} missing={ticket['evidence']['missing']}",
        )
    return closed


def _xkey_close(
    project_root: pathlib.Path,
    st: ConductorState,
    xkey,
    ticket: dict,
    request_id: str,
    applied: dict,
    verify: dict,
) -> None:
    """S6: close the ledger row and annotate both affected keys *in the row*.

    D-004: a DONE key's files are never written and a cross-key red has no
    single owner, so the two closure annotations (the source handoff and the
    owner legacy) live in the ledger row itself."""
    root = str(project_root)
    source_key = ticket.get("source_key")
    owner_key = ticket.get("owner_key")
    ts = _iso_now()
    closures = [
        {
            "role": "source",
            "key": source_key,
            "annotation": (
                f"交接登记闭合（{source_key} 的跨 key 交接随 {request_id} 修复闭合）"
            ),
            "at": ts,
        },
        {
            "role": "owner",
            "key": owner_key,
            "annotation": (
                f"遗留登记闭合（{owner_key} 的遗留红随 {request_id} 修复闭合）"
            ),
            "at": ts,
        },
    ]
    ticket["status"] = "closed"
    ticket["closures"] = closures
    xkey.ticket_write(root, ticket)
    if ticket.get("dedup_key"):
        row = _xkey_ledger_row(ticket, "closed", [{
            "ts": ts, "event": "closed",
            "detail": (
                f"file {applied.get('old_file_sha256', '')[:12]}→"
                f"{applied.get('new_file_sha256', '')[:12]}; "
                f"red {verify.get('red_before')}->{verify.get('red_after')}"
            ),
        }])
        row["closures"] = closures
        xkey.ledger_append(root, row)
    st.timeline.append(
        "xkey-closed", key=owner_key,
        detail=f"{request_id} source={source_key} owner={owner_key}",
    )


def _xkey_apply_one(
    project_root: pathlib.Path,
    st: ConductorState,
    xkey,
    ticket: dict,
    row_status: dict[str, str],
    cfg: dict,
) -> None:
    """One ticket: S1 boundary → S2 check → S3 apply → S4 verify → S5
    evidence → S6 close, resuming from the persisted stage on re-entry."""
    request_id = ticket.get("request_id")
    if not isinstance(request_id, str) or not request_id:
        return
    status = str(ticket.get("status") or "")
    if status not in _XKEY_APPLY_ENTRIES:
        return
    if row_status.get(request_id) in _XKEY_TERMINAL_STATUSES:
        return  # the ledger's terminal row outranks a stale ticket write
    proposal_path = _xkey_evidence_root(project_root, request_id) / _XKEY_PROPOSAL_NAME
    if not proposal_path.is_file() and status == "approved":
        return  # approved but no proposal yet — wait for the proposal worker
    frozen = ticket.get("frozen_block")
    if not isinstance(frozen, dict):
        _xkey_stage_fail(
            project_root, st, xkey, ticket, request_id, "boundary_violation",
            "ticket carries no frozen_block (fail-closed)",
        )
        return
    try:
        target_root = _xkey_target_root(project_root, cfg)
    except mw_common.TargetConfigError as exc:
        # Fail closed before touching any file: an unusable target.yml or an
        # unknown xkey_verify_cwd selector must not silently anchor the target
        # to the control root (same-named wrong file) or run the verify.
        _xkey_stage_fail(
            project_root, st, xkey, ticket, request_id, "boundary_violation",
            f"xkey workspace root unusable ({exc.kind}): {exc}",
        )
        return
    target_rel = _xkey_norm_path(frozen.get("file"))
    target = target_root / target_rel
    if not target_rel or not target.is_file():
        _xkey_stage_fail(
            project_root, st, xkey, ticket, request_id, "boundary_violation",
            f"target file missing: {target_rel or frozen.get('file')!r}",
        )
        return

    if status == "approved":
        try:
            proposal = _xkey_parse_proposal(proposal_path.read_bytes())
        except OSError as exc:
            _xkey_stage_fail(
                project_root, st, xkey, ticket, request_id, "boundary_violation",
                f"proposal unreadable: {exc!r}",
            )
            return
        if proposal is None or not _xkey_proposal_matches(proposal, frozen):
            _xkey_stage_fail(
                project_root, st, xkey, ticket, request_id, "boundary_violation",
                "proposal metadata does not match the ticket frozen_block",
            )
            return
        if xkey.check_boundary(proposal, ticket) != "ok":
            _xkey_stage_fail(
                project_root, st, xkey, ticket, request_id, "boundary_violation",
                "check_boundary rejected the proposal (zero write)",
            )
            return
        applied = _xkey_apply_block(
            project_root, st, xkey, ticket, request_id, frozen, proposal, target,
            target_root,
        )
        if applied is None:
            return
    else:
        applied = ticket.get("apply")
        if not isinstance(applied, dict) or not applied.get("run_dir"):
            _xkey_stage_fail(
                project_root, st, xkey, ticket, request_id, "verify_failed",
                f"ticket status {status} without persisted apply state",
            )
            return

    if status == "verified":
        verify = ticket.get("verify")
        if not isinstance(verify, dict):
            _xkey_stage_fail(
                project_root, st, xkey, ticket, request_id, "verify_failed",
                "ticket status verified without persisted verify state",
            )
            return
    else:
        verify = _xkey_run_verify(
            project_root, st, xkey, ticket, request_id, target, applied, cfg
        )
        if verify is None:
            return

    if not _xkey_write_evidence(
        project_root, st, xkey, ticket, request_id, applied, verify
    ):
        return
    _xkey_close(
        project_root, st, xkey, ticket, request_id, applied, verify
    )


def _xkey_apply_stage(
    project_root: pathlib.Path,
    st: ConductorState,
    status_of: dict[str, str],
    cfg: dict,
) -> None:
    """T-06 mount: fold every approved ticket with a proposal through S1→S6.

    Entry re-derives from disk every tick (ticket status ∈ approved/applied/
    verified **and** ``evidence/<request_id>/proposal.md`` present), so a
    closed/failed ticket never re-enters — that is what makes the stage
    idempotent. ``status_of`` is accepted to keep the mount signature the
    design fixed; ownership terminality was already decided upstream by
    ``_xkey_aggregate``. Any exception is caught here: the tick survives and
    the ticket keeps its last good state."""
    del status_of  # part of the frozen mount signature; decided in _xkey_aggregate
    xkey = _xkey()
    root = str(project_root)
    try:
        ledger = xkey.ledger_load(root)
    except Exception as exc:  # noqa: BLE001 — a corrupt ledger never overwrites
        st.timeline.append("config", detail=f"xkey ledger unreadable: {exc!r}")
        return
    row_status = {
        str(row.get("request_id")): str(row.get("status") or "")
        for row in ledger.get("rows", [])
        if isinstance(row, dict) and row.get("request_id")
    }
    try:
        tickets = xkey.tickets_iter(root)
    except Exception as exc:  # noqa: BLE001 — a corrupt ticket is skipped, not fatal
        st.timeline.append("config", detail=f"xkey tickets unreadable: {exc!r}")
        return
    for ticket in tickets:
        if not isinstance(ticket, dict):
            continue
        try:
            _xkey_apply_one(project_root, st, xkey, ticket, row_status, cfg)
        except Exception as exc:  # noqa: BLE001 — per-ticket isolation
            st.timeline.append(
                "config", key=ticket.get("owner_key"),
                detail=(
                    f"xkey apply stage error for {ticket.get('request_id')}: "
                    f"{exc!r} (ticket kept at its last good state)"
                ),
            )


# ── Stalled marking (four artifacts, F7/AC-006) ─────────────────────────────

def _stall_blocker_class(project_root: pathlib.Path, key: str) -> str:
    """Classify a fresh stalled gate (T-14 / AC-007 materialize point).

    `paperwork` requires the achieved.md bad-draft marker to be present AND to
    record an achieved-failure line - the deterministic .mw-achieved-baddraft
    criterion AC-007 names. Every other state (no marker, malformed marker, no
    achieved failure) is `judgment`: the classification is never optimistic
    about a gate parked on a human decision. Never raises - a classification
    failure must not break `mark_stalled`."""
    try:
        marker = closure.read_bad_draft_marker(project_root / ".agenticdoc" / key)
        failures = marker.get("failures") if isinstance(marker, dict) else None
        if isinstance(failures, list) and closure.has_achieved_failure(failures):
            return "paperwork"
    except Exception:  # noqa: BLE001 - classification never breaks the stall path
        pass
    return "judgment"


def mark_stalled(
    project_root: pathlib.Path,
    st: ConductorState,
    key: str,
    reason: str,
    *,
    reason_code: str | None = None,
    loop: str | None = None,
    used_rounds: int | None = None,
    round_limit: int | None = None,
    credits_used: int | None = None,
) -> None:
    """Mark a key stalled: key-status + stalled gate + achieved.md legacy
    draft + pattern file. Idempotent (already-stalled keys are a no-op)."""
    project_root = pathlib.Path(project_root)
    rm_path = roadmap.roadmap_path(project_root)
    try:
        rm = roadmap.load_roadmap(rm_path)
        stage_number = roadmap.stage_of_key(rm).get(key)
        if stage_number is None:
            return
        if rm.stages:
            stage = roadmap.stage_by_number(rm, stage_number)
            if stage is not None and stage.key_status.get(key) == "stalled":
                return  # already marked
            text = rm_path.read_text(encoding="utf-8")
            new_text = roadmap.update_key_status(text, stage_number, key, "stalled")
            acquire_conductor_lock(project_root, "roadmap", st.timeline)
            try:
                rm_path.write_text(new_text, encoding="utf-8", newline="\n")
            finally:
                mw_common.release_lock(lock_file(project_root, "roadmap"))
    except (roadmap.RoadmapError, OSError) as exc:
        st.timeline.append("config", key=key, detail=f"stalled mark failed: {exc!r}")
        return

    machine_fields: dict[str, str] = {}
    # T-14 / AC-007 materialize point: the gate carries an explicit
    # blocker_class from the moment it is created. Legacy files lack the field
    # (parser keeps None); this only writes new gates.
    machine_fields["blocker_class"] = _stall_blocker_class(project_root, key)
    if reason_code is not None:
        machine_fields["reason_code"] = str(reason_code)
        if loop is not None:
            machine_fields["loop"] = str(loop)
        if used_rounds is not None:
            machine_fields["used_rounds"] = str(int(used_rounds))
        if round_limit is not None:
            machine_fields["round_limit"] = str(int(round_limit))
        if credits_used is not None:
            machine_fields["credits_used"] = str(int(credits_used))
    gate = _create_gate(
        project_root, st, "stalled",
        f"key {key} 已 stalled（{reason}）——遗留关闭（closed-legacy），还是人工介入后重试？",
        key=key, refs=[f".agenticdoc/{key}", reason],
        machine_fields=machine_fields or None,
    )

    key_dir = project_root / ".agenticdoc" / key
    key_dir.mkdir(parents=True, exist_ok=True)
    achieved = key_dir / "achieved.md"
    try:
        body = achieved.read_text(encoding="utf-8") if achieved.is_file() else "# Achieved\n\n"
        if "## 遗留问题" not in body:
            body += (
                f"\n## 遗留问题（stalled 草稿）\n\n"
                f"- {reason}（stalled at {timeline._iso_now()}；"
                f"gate {gate.stem if gate else 'creation pending'}）\n"
            )
            achieved.write_text(body, encoding="utf-8", newline="\n")
    except OSError as exc:
        st.timeline.append("config", key=key, detail=f"achieved draft failed: {exc!r}")

    pattern_dir = project_root / ".agenticdoc" / "patterns" / key
    pattern_file = pattern_dir / "stall-lesson.md"
    try:
        if not pattern_file.is_file():
            pattern_dir.mkdir(parents=True, exist_ok=True)
            pattern_file.write_text(
                "# Pattern: stall-lesson\n\n"
                "## 问题模式\n\n"
                f"key {key} 在自动化推进中停滞：{reason}\n\n"
                "## 推荐做法\n\n"
                "回路预算耗尽或连续不收敛时及时升级人工门禁，"
                "避免无界重试；遗留问题以草稿形式存档。\n\n"
                "## 适用场景\n\n"
                "任意 key 的 L2/L3/retry 回路达到上限且修复无效时。\n\n"
                "## 来源证据\n\n"
                f"- Evidence: .agenticdoc/{key}/achieved.md（遗留问题草稿）\n\n"
                "## 创建时间\n\n"
                f"{timeline._iso_now()}\n",
                encoding="utf-8",
                newline="\n",
            )
    except OSError as exc:
        st.timeline.append("config", key=key, detail=f"pattern file failed: {exc!r}")

    st.timeline.append("stalled", key=key, detail=reason)


# ── Orphan reconciliation (D-102) ─────────────────────────────────────────

def reconcile_orphans(project_root: pathlib.Path, st: ConductorState) -> None:
    """Re-insert orphaned conductor task dirs (task.md with origin:
    conductor, no queue row) as pending — same loop, same attempt, no new
    round consumed. Runs before the per-key machine so in-flight detection
    sees the healed rows in the same tick."""
    project_root = pathlib.Path(project_root)
    orphans = state.find_orphans(project_root)
    if not orphans:
        return
    wpath = mw_common.workers_path(project_root)
    try:
        acquire_conductor_lock(project_root, "workers", st.timeline)
    except ConductorLockHeld:
        return
    try:
        existing = {row.get("task_key") for row in mw_common.parse_workers_file(wpath)}
        now = mw_common.iso_now()
        for orphan in orphans:
            if orphan.task_key in existing:
                continue
            try:
                envelope = (orphan.task_dir / "task.md").read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            refusal = dispatch.dispatch_parent_refusal(project_root, orphan.owner, orphan.task_key, envelope)
            if refusal is not None:
                if mw_common.read_task_header_scalar(envelope, "deadline_successor") == "yes":
                    st.timeline.append("skip", key=orphan.owner, detail=f"orphan {orphan.task_key}: {refusal}")
                continue
            wpath.parent.mkdir(parents=True, exist_ok=True)
            with wpath.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(
                    mw_common.serialize_entry({
                        "task_key": orphan.task_key,
                        "status": "pending",
                        "cli": "pi",
                        "provider": "",
                        "task_path": str(orphan.task_dir / "task.md"),
                        "dispatched_at": now,
                        "updated_at": now,
                        "model": "",
                        # D-019/AC-021: the read side normalises a missing
                        # origin to `manual`, which would drop this re-created
                        # conductor row from slot accounting (`slotsUsed`
                        # under-counts, `manualRunning` over-counts). Stamp it
                        # exactly like dispatch.py does for fresh rows.
                        "origin": mw_common.WORKER_ORIGIN_CONDUCTOR,
                    })
                    + "\n"
                )
            st.timeline.append(
                "reconcile",
                key=(None if orphan.owner == dispatch.SCRATCH_OWNER else orphan.owner),
                detail=f"orphan reinserted: {orphan.task_key}",
            )
    except OSError as exc:
        st.timeline.append("config", detail=f"reconcile failed: {exc!r}")
    finally:
        mw_common.release_lock(lock_file(project_root, "workers"))


# ── Automatic gate decisions (mw-autopilot-slot-capacity T-07, D1/D5) ────
#
# This is the key's main deliverable: turn "what does a gate ask" from a
# tautology into a fact-plane proposition that CAN BE FALSE, then let an
# opt-in `auto_gate_mode` (off|shadow|live) answer a narrow, bounded subset of
# gates with a conductor-derived audit trail.
#
# Hard invariants (design D1/D5):
#   * `off` is byte-for-byte today's behaviour: no sidecar, no ledger, no
#     auto event, no reconciliation barrier. Every write below is gated on
#     the mode being shadow/live.
#   * A proposition whose subject IS the gate's own trigger condition is a
#     tautology: unfulfillable as a fact plane => auto is refused and the gate
#     routes to case 3 (human). `rule_falsifiable` is the machine check.
#   * `stage-confirm` / `stage-close` fact planes are **GUARDS ONLY**
#     (necessary, not sufficient). Passing the guard does NOT authorize
#     release — those two kinds never auto-answer; only a human policy
#     decision opens a stage or closes one.
#   * `goal-change` / `xkey-authorize` POLICY faces are never automatic. Only
#     their fact planes are evaluated (as guards).
#   * Authority fields are derived by the conductor (clock+seq, evidence
#     {path,sha256,mtime_ns}, code-constant rule_id/rule_version, switch
#     snapshot + config_sha256). `answered_by`/`answered_at` stay display-only
#     and are never read as an authority source.

AUTO_GATE_MODES: tuple[str, ...] = ("off", "shadow", "live")

GATE_AUTO_DECISION_EVENT = "gate-auto-decision"
GATE_AUTO_REVOKE_EVENT = "gate-auto-revoke"
EVIDENCE_RECONCILIATION_EVENT = "evidence-reconciliation"

# Closed set: the 14 `mark_stalled` call sites (D1 G14 mapping table).
STALL_REASON_CODES: tuple[str, ...] = (
    "advance-class",        # _record_advance_result :1091
    "l2-budget-rejected",   # _advance_key budget gate rejected :1177
    "l2-bonus-exhausted",   # _advance_key bonus spent :1182
    "l2-dispatch-refused",  # _advance_key verifier dispatch refused :1205
    "exec-exhausted",       # execute_loop task retries spent :1290
    "exec-dispatch-refused",# execute_loop dispatch refused :1308
    "l3-no-verdict",        # _verify_loop reviewer never rendered :1826
    "l3-suspect",           # _verify_loop provenance suspect :1855
    "l3-reprompt-exhausted",# _verify_loop evidence-draft reprompt spent :1881
    "l3-below",             # _verify_loop L3 below budget :1914
    "l3-repair-exhausted",  # _verify_loop repair budget spent :1928
    "l3-aborted",           # _verify_loop stream-abort reroll budget spent :2002
    "index-phase-mismatch", # _done_transaction set-phase rerun failed :2132
    "contract-unauthorized",# _done_transaction AC/VC changed w/o approval (T-10)
)

# Fact-plane predicate outcomes.
PREDICATE_REASON_CODES: tuple[str, ...] = (
    "stage-confirm-structural", "stage-confirm-goal-drift", "stage-confirm-ok",
    "stage-close-verdict", "stage-close-open-items", "stage-close-ok",
    # T-12 / AC-015: the auto-release proposition is recomputed from disk, so
    # every clause needs its own refusal code (missing record => never a pass).
    "stage-close-stage-unknown", "stage-close-not-terminal",
    "stage-close-in-flight", "stage-close-reconciliation",
    "stage-close-dossier-missing", "stage-close-credentials-missing",
    "stalled-reason-drift", "stalled-count-drift", "stalled-undecidable",
    "stalled-false-negative", "stalled-not-false-negative",
    "budget-count-drift", "budget-gaps-cleared", "budget-ok",
    "goal-sha-unchanged", "goal-non-normative", "goal-ok",
    "xkey-red-after", "xkey-rc", "xkey-timed-out", "xkey-test-id",
    "xkey-blast-radius", "xkey-ok",
)

# Engine-level refusals (never a silent pass).
ENGINE_REASON_CODES: tuple[str, ...] = (
    "tautology-rejected", "not-bound", "corrupt-sidecar", "replay-misbound",
    "evidence-drift", "breaker-tripped", "night-quota-exhausted",
    "key-quota-exhausted", "shadow-gate-not-met", "no-rule",
    # T-14 / AC-007: the blocker_class fail-closed prefix (a stalled gate with
    # no explicit `paperwork` classification is never auto-released).
    "blocker-class-not-paperwork",
    # T19: the only live business release is the prepared dp-gate-approve
    # contract; a legacy rule that would have approved is now a diagnosis.
    "gate-approve-contract-required",
)

# Gate kinds whose automatic approval is additionally gated by `blocker_class`
# (T-14 / AC-007, design D6). Only `stalled` carries a blocker_class producer
# today; kinds outside this set keep their existing rule plane untouched (the
# T-12 stage-close credential release is deliberately not gated by a field it
# never writes).
BLOCKER_CLASS_KINDS: frozenset[str] = frozenset({"stalled"})

REASON_CODES: frozenset[str] = frozenset(
    (*STALL_REASON_CODES, *PREDICATE_REASON_CODES, *ENGINE_REASON_CODES)
)

# Quota / breaker policy constants (design D5 F3b; shadow-phase calibration is
# T-12's business, these are the conservative code defaults).
AUTO_NIGHT_CAP = 6          # max automatic decisions per night window
AUTO_KEY_CAP = 2            # max automatic decisions per key per night window
AUTO_BURST_60S = 17         # FM flood peak rate (RQ-10/RQ-11)
AUTO_BURST_1H = 100         # secondary ceiling, far below the 585.8/h flood
AUTO_COOLDOWN_SEC = 30.0    # gate.created_at is the natural cooldown clock
AUTO_BREAKER_FILENAME = "auto-brake.md"

# Shadow-to-live gate (design D5 F5b / D-012).
SHADOW_MIN_NIGHTS = 5
SHADOW_MIN_DECISIONS = 20


def auto_decisions_path(project_root: pathlib.Path) -> pathlib.Path:
    """Append-only authority ledger (outlives the 2-generation timeline)."""
    return (
        pathlib.Path(project_root)
        / ".agenticdoc" / "_autopilot" / "auto-decisions.jsonl"
    )


def auto_brake_path(project_root: pathlib.Path) -> pathlib.Path:
    return pathlib.Path(project_root) / ".agenticdoc" / "_autopilot" / AUTO_BREAKER_FILENAME


@dataclasses.dataclass(frozen=True)
class PropositionResult:
    """Outcome of one fact-plane proposition. ``ok`` is the proposition's
    truth value (NOT an authorization to release)."""

    ok: bool
    reason_code: str
    detail: str = ""


def _prop_ok(reason_code: str, detail: str = "") -> PropositionResult:
    return PropositionResult(True, reason_code, detail)


def _prop_fail(reason_code: str, detail: str = "") -> PropositionResult:
    return PropositionResult(False, reason_code, detail)


# ── Fact-plane predicates (pure: facts in, proposition out) ────────────────

def proposition_stage_confirm(facts: dict) -> PropositionResult:
    """`structural_validation == [] AND goal_sha256 == sha256(current goal.md)`.

    GUARD ONLY: a true result is necessary, never sufficient — the conductor
    never auto-answers a stage-confirm gate."""
    structural = facts.get("structural_validation")
    if structural is None:
        return _prop_fail("stage-confirm-structural", "structural_validation absent")
    structural = list(structural)
    if structural:
        return _prop_fail(
            "stage-confirm-structural",
            f"roadmap validation non-empty: {structural[:3]}",
        )
    bound = facts.get("goal_sha256")
    current = facts.get("current_goal_sha256")
    if not bound or not current:
        return _prop_fail("stage-confirm-goal-drift", "goal sha binding missing")
    if bound != current:
        return _prop_fail(
            "stage-confirm-goal-drift",
            f"goal sha drift {str(bound)[:12]} != {str(current)[:12]}",
        )
    return _prop_ok("stage-confirm-ok")


def proposition_stage_close(facts: dict) -> PropositionResult:
    """`every key final verdict meets|closed-legacy AND open_items == []`.

    GUARD ONLY: passing it does not authorize closing the stage."""
    verdicts = facts.get("verdicts_final")
    if verdicts is None:
        return _prop_fail("stage-close-verdict", "verdicts_final absent")
    status_of = facts.get("status_of") or {}
    for entry in list(verdicts):
        if not isinstance(entry, dict):
            return _prop_fail("stage-close-verdict", f"malformed verdict entry {entry!r}")
        key = entry.get("key")
        verdict = entry.get("verdict")
        if verdict == "meets":
            continue
        if status_of.get(key) == "closed-legacy":
            continue
        return _prop_fail(
            "stage-close-verdict", f"{key}: verdict={verdict!r} not meets"
        )
    open_items = facts.get("open_items")
    if open_items is None:
        return _prop_fail("stage-close-open-items", "open_items absent")
    open_items = list(open_items)
    if open_items:
        return _prop_fail(
            "stage-close-open-items", f"{len(open_items)} open item(s)"
        )
    return _prop_ok("stage-close-ok")


def proposition_stage_close_credentials(facts: dict) -> PropositionResult:
    """T-12 / AC-015 release proposition for `stage-close`.

    All five clauses must hold together, and every one of them is recomputed
    from disk by :func:`_stage_close_facts` — the gate merely being open is
    never enough (the old `proposition_stage_close` guard read gate v2 fields
    that have no producer, so it could only ever refuse):

      1. the stage resolves on the roadmap;
      2. every stage key is terminal (`done` / `closed-legacy`);
      3. no in-flight worker row owns a stage key;
      4. no done key is in an evidence-reconciliation dispute;
      5. the close dossier is on disk and every key's terminal credentials
         are present (`_done_credentials_present`).

    Any missing record degrades to a FALSIFYING result (fail-closed); the
    `detail` string names the missing items so the refusal is auditable
    without a new ledger/event field."""
    if not facts.get("stage_known"):
        return _prop_fail(
            "stage-close-stage-unknown",
            f"stage {facts.get('stage')!r} not resolvable on the roadmap",
        )
    if not facts.get("keys_terminal"):
        keys = facts.get("not_terminal_keys") or []
        return _prop_fail(
            "stage-close-not-terminal",
            f"not terminal: {', '.join(keys) or '-'}",
        )
    if facts.get("in_flight_keys"):
        return _prop_fail(
            "stage-close-in-flight",
            f"in-flight worker row(s): {', '.join(facts['in_flight_keys'])}",
        )
    if facts.get("reconciliation_blocking"):
        missing = facts.get("missing_credentials") or {}
        parts: list[str] = []
        for key in facts.get("reconciliation_keys") or []:
            absent = missing.get(key)
            parts.append(
                f"{key} ({', '.join(absent)})" if absent else str(key)
            )
        return _prop_fail(
            "stage-close-reconciliation",
            "evidence not bound for: " + ("; ".join(parts) or "-"),
        )
    if not facts.get("dossier_written"):
        return _prop_fail(
            "stage-close-dossier-missing",
            f"missing {facts.get('dossier')}",
        )
    missing = facts.get("missing_credentials") or {}
    if missing:
        detail = "; ".join(
            f"{key} ({', '.join(items)})"
            for key, items in sorted(missing.items())
        )
        return _prop_fail("stage-close-credentials-missing", detail)
    return _prop_ok(
        "stage-close-ok", "stage terminal, no dispute, dossier + credentials present"
    )


def proposition_stalled(facts: dict) -> PropositionResult:
    """`reason_code == recomputed cause_class AND counts consistent AND
    false_negative_class != undecidable`."""
    reason = facts.get("reason_code_field")
    cause = facts.get("cause_class")
    if not reason or not cause:
        return _prop_fail("stalled-reason-drift", "reason_code/cause_class missing")
    if reason != cause:
        return _prop_fail(
            "stalled-reason-drift", f"reason_code {reason!r} != recomputed {cause!r}"
        )
    used = facts.get("used_rounds")
    limit = facts.get("round_limit")
    credits = facts.get("credits_used")
    if used is None or limit is None or credits is None:
        return _prop_fail("stalled-count-drift", "round counts missing")
    if used != limit + credits:
        return _prop_fail(
            "stalled-count-drift", f"used {used} != limit {limit} + credits {credits}"
        )
    klass = facts.get("false_negative_class")
    if klass in (None, "undecidable"):
        return _prop_fail("stalled-undecidable", f"false_negative_class={klass!r}")
    if klass == "proven-false-negative":
        return _prop_ok("stalled-false-negative")
    return _prop_ok("stalled-not-false-negative", f"class={klass}")


def proposition_budget_exhausted(facts: dict) -> PropositionResult:
    """`used == limit + credits AND blocking gaps non-empty`."""
    used = facts.get("used_rounds")
    limit = facts.get("round_limit")
    credits = facts.get("credits_used")
    if used is None or limit is None or credits is None:
        return _prop_fail("budget-count-drift", "round counts missing")
    if used != limit + credits:
        return _prop_fail(
            "budget-count-drift", f"used {used} != limit {limit} + credits {credits}"
        )
    gaps = facts.get("blocking_gap_count")
    if gaps is None:
        return _prop_fail("budget-count-drift", "blocking_gap_count unavailable")
    if int(gaps) <= 0:
        return _prop_fail(
            "budget-gaps-cleared", f"blocking_gap_count={gaps} (no work left)"
        )
    return _prop_ok("budget-ok")


def proposition_goal_change(facts: dict) -> PropositionResult:
    """`sha_before != sha_after AND goal_diff.normative_changed`."""
    before = facts.get("goal_sha256_before")
    after = facts.get("goal_sha256_after")
    if not before or not after:
        return _prop_fail("goal-sha-unchanged", "goal sha before/after missing")
    if before == after:
        return _prop_fail("goal-sha-unchanged", "content unchanged (mtime-only move)")
    if facts.get("normative_changed") is not True:
        return _prop_fail(
            "goal-non-normative",
            f"normative_changed={facts.get('normative_changed')!r}",
        )
    return _prop_ok("goal-ok")


def proposition_xkey_authorize(facts: dict) -> PropositionResult:
    """`red_after == 0 AND rc == 0 AND test_id bound AND
    blast_radius subset write_scope`."""
    if facts.get("red_after") != 0:
        return _prop_fail("xkey-red-after", f"red_after={facts.get('red_after')!r}")
    if facts.get("returncode") != 0:
        return _prop_fail("xkey-rc", f"returncode={facts.get('returncode')!r}")
    if facts.get("timed_out"):
        return _prop_fail("xkey-timed-out", "verification timed out")
    test_id = facts.get("test_id")
    if not test_id or facts.get("verify_test_id") != test_id:
        return _prop_fail(
            "xkey-test-id",
            f"verify bound to {facts.get('verify_test_id')!r} not {test_id!r}",
        )
    blast = facts.get("blast_radius")
    scope = facts.get("write_scope")
    if not isinstance(blast, dict) or not isinstance(scope, list) or not scope:
        return _prop_fail("xkey-blast-radius", "blast_radius/write_scope unavailable")
    files = {str(name) for name in (blast.get("files") or [])}
    allowed = {str(name) for name in scope}
    if not files <= allowed:
        return _prop_fail(
            "xkey-blast-radius", f"{sorted(files - allowed)} outside write_scope"
        )
    return _prop_ok("xkey-ok")


# ── Rule table + tautology self-check ───────────────────────────────────────

@dataclasses.dataclass(frozen=True)
class AutoRule:
    """One declarative rule. ``trigger_subject`` is what the conductor checks
    before it even raises the gate; ``proposition_subject`` is what the fact
    plane actually asserts. They must differ (otherwise the proposition is
    the trigger re-worded => tautology => no information => never automatic)."""

    rule_id: str
    rule_version: str
    gate_kind: str
    trigger_subject: str
    proposition_subject: str
    proposition: object  # Callable[[dict], PropositionResult]
    counterexample: object  # Callable[[], dict] yielding trigger AND not-P
    auto_action: str  # "approve" | "guard"
    approve_extra: object | None = None  # Callable[[dict], bool] | None
    approve_extra_reason: str | None = None


# Closed-enum rule id for the one stage-close release rule (T-12 / AC-015).
# It is the `<rule_id>` half of `answered_by="conductor-auto:<rule_id>"` and
# of the gate's `auto_policy_id`, so it is a code constant, never derived.
STAGE_CLOSE_AUTO_RULE_ID = "stage-close-credentials"

RULES: tuple[AutoRule, ...] = (
    AutoRule(
        rule_id="stage-confirm-fact-guard",
        rule_version="1",
        gate_kind="stage-confirm",
        trigger_subject="next stage is pending",
        proposition_subject="roadmap structural validation empty AND goal sha binding matches",
        proposition=proposition_stage_confirm,
        counterexample=lambda: {
            "structural_validation": ["depends_on names a missing key"],
            "goal_sha256": "a" * 64,
            "current_goal_sha256": "b" * 64,
        },
        auto_action="guard",
    ),
    AutoRule(
        rule_id=STAGE_CLOSE_AUTO_RULE_ID,
        rule_version="1",
        gate_kind="stage-close",
        trigger_subject="a stage-close gate is open",
        proposition_subject=(
            "every stage key terminal AND no in-flight worker row AND no "
            "reconciliation dispute AND dossier on disk AND every key's "
            "terminal credentials present"
        ),
        proposition=proposition_stage_close_credentials,
        counterexample=lambda: {
            "stage": 1,
            "stage_known": True,
            "keys": ["k1"],
            "keys_terminal": True,
            "not_terminal_keys": [],
            "in_flight_keys": [],
            "reconciliation_blocking": False,
            "reconciliation_keys": [],
            "dossier_written": True,
            "missing_credentials": {
                "k1": ["l3-verdict.txt=meets", "l3-report.md"]
            },
        },
        auto_action="approve",
    ),
    AutoRule(
        rule_id="stalled-false-negative",
        rule_version="1",
        gate_kind="stalled",
        trigger_subject="key-status just became stalled",
        proposition_subject="reason_code matches recomputed cause AND counts match AND false-negative class decidable",
        proposition=proposition_stalled,
        counterexample=lambda: {
            "reason_code_field": "l3-below",
            "cause_class": "l3-suspect",
            "used_rounds": 3,
            "round_limit": 2,
            "credits_used": 1,
            "false_negative_class": "proven-false-negative",
        },
        auto_action="approve",
        approve_extra=lambda facts: facts.get("false_negative_class") == "proven-false-negative",
        approve_extra_reason="stalled-not-false-negative",
    ),
    AutoRule(
        rule_id="budget-exhausted-bounded",
        rule_version="1",
        gate_kind="budget-exhausted",
        trigger_subject="round budget exhausted",
        proposition_subject="used == limit + credits AND blocking gaps remain",
        proposition=proposition_budget_exhausted,
        counterexample=lambda: {
            "used_rounds": 1,
            "round_limit": 2,
            "credits_used": 0,
            "blocking_gap_count": 2,
        },
        auto_action="approve",
    ),
    AutoRule(
        rule_id="goal-change-normative-guard",
        rule_version="1",
        gate_kind="goal-change",
        trigger_subject="goal.md mtime moved",
        proposition_subject="goal content sha changed AND only normative sections changed",
        proposition=proposition_goal_change,
        counterexample=lambda: {
            "goal_sha256_before": "c" * 64,
            "goal_sha256_after": "c" * 64,
            "normative_changed": True,
        },
        auto_action="guard",
    ),
    AutoRule(
        rule_id="xkey-authorize-s4-guard",
        rule_version="1",
        gate_kind="xkey-authorize",
        trigger_subject="a cross-key ticket is awaiting authorization",
        proposition_subject="targeted rerun is green AND bound to the ticket red AND blast radius inside write scope",
        proposition=proposition_xkey_authorize,
        counterexample=lambda: {
            "red_after": 1,
            "returncode": 0,
            "timed_out": False,
            "test_id": "t1",
            "verify_test_id": "t1",
            "blast_radius": {"files": ["a.py"]},
            "write_scope": ["a.py"],
        },
        auto_action="guard",
    ),
)

AUTO_RULE_BY_KIND: dict[str, AutoRule] = {rule.gate_kind: rule for rule in RULES}


def rule_falsifiable(rule: AutoRule) -> tuple[bool, str]:
    """Tautology self-check (AC-025 / VC-035, D1 F2).

    A rule is eligible for automatic decision only when (a) the proposition
    subject is not the trigger subject re-worded and (b) its declared
    counterexample fixture really does make the proposition false. A
    predicate that cannot be shown false carries zero information and would
    degrade automation into stamping; such a rule is refused and the gate
    routes to case 3."""
    if str(rule.proposition_subject).strip() == str(rule.trigger_subject).strip():
        return False, "proposition subject IS the trigger subject (tautology)"
    try:
        facts = rule.counterexample()
    except Exception as exc:  # noqa: BLE001 — a broken fixture is not a witness
        return False, f"counterexample fixture unusable: {exc!r}"
    result = rule.proposition(facts)
    if result.ok:
        return False, "declared counterexample does not falsify the proposition"
    return True, ""


def auto_decision_for_rule(
    rule: AutoRule, facts: dict
) -> tuple[str | None, str, PropositionResult]:
    """Pure decision for one rule: (decision|None, reason_code, proposition).

    ``None`` means "the guard passed and there is nothing to do" (a guard is
    necessary, not sufficient). Anything uncertain degrades to ``escalate``."""
    falsifiable, _why = rule_falsifiable(rule)
    result = rule.proposition(facts)
    if not falsifiable:
        return "escalate", "tautology-rejected", result
    if not result.ok:
        return "escalate", result.reason_code, result
    if rule.auto_action == "approve" and rule.gate_kind in BLOCKER_CLASS_KINDS:
        # T-14 / AC-007 fail-closed prefix: only an explicit `paperwork`
        # classification may reach an approve verdict. A missing field (None)
        # and `judgment` both refuse here, so an unclassified stalled gate is
        # never auto-released. The guard is one-way - it can veto but never
        # approve: `paperwork` still has to satisfy the rule's own proposition.
        if facts.get("blocker_class") != "paperwork":
            return "escalate", "blocker-class-not-paperwork", result
    if rule.auto_action == "guard":
        return None, result.reason_code, result
    extra = rule.approve_extra
    if extra is not None and not extra(facts):
        return "escalate", rule.approve_extra_reason or result.reason_code, result
    return "approve", result.reason_code, result


def _stall_family(gate: gates.Gate) -> str:
    loop = str(gate.loop or "")
    if loop.startswith("repair:"):
        return "repair"
    if loop.startswith("l3abort:"):
        return "l3"
    if loop.startswith("l3:"):
        return "l3"
    if loop.startswith("l2:"):
        return "l2"
    if loop.startswith("exec:"):
        return "exec"
    if not loop and gate.reason_code == "index-phase-mismatch":
        return "index"
    # G3 (T-10): the done transaction raises the contract refusal with no loop
    # label. Recompute it through the L3 branch, which checks G3 first, so
    # `reason_code == cause_class` stays true (missing this => advance-class
    # => `stalled-reason-drift`).
    if not loop and gate.reason_code == "contract-unauthorized":
        return "l3"
    return "advance"


def _last_provenance_record(key_dir: pathlib.Path) -> dict | None:
    import json  # local: conductor carries no module-level json dependency

    path = pathlib.Path(key_dir) / _PROVENANCE_FILENAME
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(parsed, list) or not parsed:
        return None
    last = parsed[-1]
    return last if isinstance(last, dict) else None


def recompute_stall_cause(
    project_root: pathlib.Path, gate: gates.Gate, status_of: dict | None = None
) -> str | None:
    """Independent recomputation of a stalled gate's cause code from disk.

    The fine reason code is the gate's claim; the family comes from the loop
    label and the L3 branch additionally re-derives the verdict from the
    terminal round, so `reason_code == cause_class` is a real (falsifiable)
    comparison rather than a field read-back."""
    del status_of  # family recomputation is label + terminal-round based
    family = _stall_family(gate)
    if family in ("l3", "repair"):
        return _recompute_l3_stall_code(project_root, gate)
    if family == "l2":
        loop = str(gate.loop or "")
        if loop and _budget_gate_rejected(project_root, loop):
            return "l2-budget-rejected"
        counts = (gate.used_rounds, gate.round_limit, gate.credits_used)
        if None not in counts and gate.used_rounds >= gate.round_limit + gate.credits_used + 1:
            return "l2-bonus-exhausted"
        return "l2-dispatch-refused"
    if family == "exec":
        counts = (gate.used_rounds, gate.round_limit, gate.credits_used)
        if None not in counts and gate.used_rounds >= gate.round_limit + gate.credits_used:
            return "exec-exhausted"
        return "exec-dispatch-refused"
    if family == "index":
        return "index-phase-mismatch"
    return "advance-class"


def _recompute_l3_stall_code(project_root: pathlib.Path, gate: gates.Gate) -> str:
    key = gate.key
    if not key:
        return "l3-no-verdict"
    key_dir = pathlib.Path(project_root) / ".agenticdoc" / key
    # G3 (T-10): a contract refusal comes from the done-transaction guard, not
    # from an L3 round. Recompute it independently by re-running the guard: it
    # is `contract-unauthorized` while the guard still refuses, else the claim
    # cannot be reproduced (`advance-class` => stalled-reason-drift).
    if gate.reason_code == "contract-unauthorized":
        verdict = contract_guard.evaluate(
            key_dir, gates_dir(project_root), key=key
        )
        return "advance-class" if verdict.ok else "contract-unauthorized"
    try:
        by_loop = state.used_rounds(_all_workers_dirs(project_root))
    except Exception:  # noqa: BLE001 — derivation failure is not a pass
        return "l3-no-verdict"
    # D-003: once abort rerolls share the stem space the terminal round is
    # `l3-a{used + abort_used}`; counting only `used` would re-derive an
    # earlier round and trip `stalled-reason-drift`.
    used = by_loop.get(f"l3:{key}", 0)
    round_no = used + by_loop.get(f"l3abort:{key}", 0)
    if round_no < 1:
        return "l3-no-verdict"
    try:
        rows = mw_common.parse_workers_file(mw_common.workers_path(project_root))
        verdict, _status, _src, _fail = _l3_round_verdict(
            project_root, rows, key, round_no
        )
    except Exception:  # noqa: BLE001
        return "l3-no-verdict"
    # The abort verdict describes the terminal round; a stale suspect record
    # from an earlier round must not shadow it (an abort round writes no
    # provenance record at all).
    if verdict == "aborted":
        return "l3-aborted"
    prov = _last_provenance_record(key_dir)
    if prov is not None and prov.get("suspect"):
        return "l3-suspect"
    if verdict == "no-verdict":
        return "l3-no-verdict"
    if _stall_family(gate) == "repair" and gate.used_rounds is not None:
        return "l3-repair-exhausted"
    return "l3-below"


def recompute_false_negative_class(
    project_root: pathlib.Path, gate: gates.Gate
) -> str:
    """Derived three-way class (NOT a gate field, so it cannot be claimed):
    `proven-false-negative` when the terminal round really meets while the
    persisted verdict says below, `proven-real-defect` when the terminal round
    fails with a concrete FAIL line, else `undecidable` (fail-closed)."""
    key = gate.key
    if not key:
        return "undecidable"
    key_dir = pathlib.Path(project_root) / ".agenticdoc" / key
    verdict_file = key_dir / "l3-verdict.txt"
    try:
        persisted = verdict_file.read_text(encoding="utf-8").strip().lower()
    except OSError:
        return "undecidable"
    if persisted not in _VERDICT_VALUES:
        return "undecidable"
    prov = _last_provenance_record(key_dir)
    if prov is not None and prov.get("suspect"):
        return "undecidable"
    try:
        by_loop = state.used_rounds(_all_workers_dirs(project_root))
        round_no = by_loop.get(f"l3:{key}", 0) + by_loop.get(f"l3abort:{key}", 0)
        if round_no < 1:
            return "undecidable"
        rows = mw_common.parse_workers_file(mw_common.workers_path(project_root))
        verdict, _status, _src, fail_line = _l3_round_verdict(
            project_root, rows, key, round_no
        )
    except Exception:  # noqa: BLE001 — cannot prove => undecidable
        return "undecidable"
    if verdict == "meets" and persisted != "meets":
        return "proven-false-negative"
    if verdict == "below" and fail_line is not None:
        return "proven-real-defect"
    return "undecidable"


# ── Facts assembly (the only IO the predicates never do themselves) ────────

def _goal_sha256(project_root: pathlib.Path) -> str | None:
    path = goal_path(project_root)
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _status_of_from_roadmap(project_root: pathlib.Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        rm = roadmap.load_roadmap(roadmap.roadmap_path(project_root))
    except (roadmap.RoadmapError, OSError):
        return out
    for stage in rm.stages:
        for key, value in stage.key_status.items():
            out[key] = value
    return out


def _blocking_gap_count(project_root: pathlib.Path, gate: gates.Gate) -> int | None:
    if not gate.key:
        return None
    try:
        dossier = audit_evidence.build_dossier(gate.key, project_root)
    except Exception:  # noqa: BLE001 — unable to prove the gaps is not "no gaps"
        return None
    return sum(
        1 for gap in dossier.get("gaps", []) if gap.get("severity") == "blocking"
    )


def _xkey_ticket_for_gate(project_root: pathlib.Path, gate: gates.Gate) -> dict | None:
    request_id = gate.context_refs[0] if gate.context_refs else ""
    if not request_id:
        return None
    try:
        return _xkey().ticket_load(str(project_root), request_id)
    except Exception:  # noqa: BLE001 — missing/corrupt ticket => facts unavailable
        return None


def _xkey_verify_facts(ticket: dict) -> dict:
    verify = ticket.get("verify")
    if not isinstance(verify, dict):
        verify = {}
    return {
        "test_id": ticket.get("test_id"),
        # No fallback: a verification record that does not name the red it
        # proves is not bound to it (fail-closed, guard only).
        "verify_test_id": verify.get("test_id"),
        "red_after": verify.get("red_after"),
        "returncode": verify.get("returncode"),
        "timed_out": verify.get("timed_out"),
    }


def _stage_close_facts(
    project_root: pathlib.Path, gate: gates.Gate, status_of: dict | None = None
) -> dict:
    """Machine facts for a `stage-close` gate (T-12 / AC-015).

    `_stage_closure` creates these gates with no `machine_fields`, so a fact
    plane that read the gate's own v2 fields would be permanently
    unavailable (the T-08 finding: every existing stage-close gate carries
    `verdicts_final: None`). Every clause is therefore recomputed from disk,
    and ANY read failure leaves the falsifying default in place (fail-closed,
    never a silent pass).

    `status_of` is the tick's cross-stage key-status view (same source the old
    stage-close branch used); when absent it is rederived from the roadmap.
    """
    facts: dict = {
        "stage": gate.stage,
        "stage_known": False,
        "keys": [],
        "keys_terminal": False,
        "not_terminal_keys": [],
        "in_flight_keys": [],
        "reconciliation_blocking": False,
        "reconciliation_keys": [],
        "dossier_written": False,
        "dossier": None,
        "missing_credentials": {},
    }
    if gate.stage is None:
        return facts  # a stage-level gate without a stage proves nothing
    try:
        rm = roadmap.load_roadmap(roadmap.roadmap_path(project_root))
        stage = roadmap.stage_by_number(rm, gate.stage)
    except (roadmap.RoadmapError, OSError):
        return facts
    if stage is None:
        return facts
    keys = [entry.key for entry in stage.keys]
    if not keys:
        return facts  # an empty stage is not a proof of closure either
    facts["stage_known"] = True
    facts["keys"] = keys
    status_map = (
        status_of if status_of is not None else _status_of_from_roadmap(project_root)
    )
    terminal = _STAGE_TERMINAL_STATUSES
    facts["not_terminal_keys"] = [
        key for key in keys if status_map.get(key) not in terminal
    ]
    facts["keys_terminal"] = not facts["not_terminal_keys"]
    try:
        rows = mw_common.parse_workers_file(mw_common.workers_path(project_root))
    except OSError:
        rows = []
    facts["in_flight_keys"] = [
        key
        for key in keys
        if any(
            _is_in_flight(row) and _row_belongs_to(row, key) for row in rows
        )
    ]
    # Terminal credentials per key (the D-008 five-article set) and, for the
    # keys the reconciliation barrier judges (`done`), the on-disk binding
    # resolution. `_key_evidence_resolution` is the barrier's own predicate
    # without its timeline side effect, so the fact plane stays read-only.
    missing_map: dict[str, list[str]] = {}
    reconciliation_keys: list[str] = []
    for key in keys:
        try:
            ok, absent = _done_credentials_present(project_root, key)
        except Exception as exc:  # noqa: BLE001 - unreadable is not a pass
            ok, absent = False, [f"credentials-unreadable:{exc!r}"]
        if not ok:
            missing_map[key] = list(absent)
        if status_map.get(key) != "done":
            continue
        try:
            resolution = _key_evidence_resolution(project_root, key)
            bound = resolution.auto_release
        except Exception:  # noqa: BLE001 - cannot prove => dispute
            bound = False
        if not bound:
            reconciliation_keys.append(key)
    facts["missing_credentials"] = missing_map
    facts["reconciliation_keys"] = reconciliation_keys
    facts["reconciliation_blocking"] = bool(reconciliation_keys)
    dossier = (
        pathlib.Path(project_root)
        / ".agenticdoc" / "_autopilot" / "stages"
        / f"stage-{gate.stage}-close.md"
    )
    facts["dossier"] = str(dossier)
    facts["dossier_written"] = dossier.is_file()
    return facts


def blocker_class_of(gate: gates.Gate) -> str:
    """Judgment-layer fold of `blocker_class` (T-14 / AC-007, design D6).

    The parser keeps the raw value (None when the field is absent) so
    "the file did not say" and "the file said judgment" stay distinguishable.
    This IS the only place the fail-safe fold happens: an explicit
    ``"paperwork"`` classifies as paperwork; every other value, including
    None, folds to ``"judgment"``. Never raises - a corrupt or unknown value
    must never turn into a health claim."""
    return (
        "paperwork"
        if getattr(gate, "blocker_class", None) == "paperwork"
        else "judgment"
    )


def gate_facts(
    project_root: pathlib.Path, gate: gates.Gate, status_of: dict | None = None
) -> dict:
    """Machine facts for one gate. Every predicate input is either a v2 gate
    field or recomputed from disk; nothing comes from `note`/`answered_*`."""
    kind = gate.kind
    if kind == "stage-confirm":
        return {
            "structural_validation": gate.roadmap_validation,
            "goal_sha256": gate.goal_sha256,
            "current_goal_sha256": _goal_sha256(project_root),
        }
    if kind == "stage-close":
        # T-12 / AC-015: recomputed from disk (`_stage_close_facts`), never a
        # read-back of the gate's own (producer-less) v2 fields.
        return _stage_close_facts(project_root, gate, status_of)
    if kind == "stalled":
        return {
            "reason_code_field": gate.reason_code,
            "cause_class": recompute_stall_cause(project_root, gate, status_of),
            "used_rounds": gate.used_rounds,
            "round_limit": gate.round_limit,
            "credits_used": gate.credits_used,
            "false_negative_class": recompute_false_negative_class(project_root, gate),
            # T-14 / AC-007: folded here (None -> judgment), consumed by
            # auto_decision_for_rule's fail-closed prefix.
            "blocker_class": blocker_class_of(gate),
        }
    if kind == "budget-exhausted":
        return {
            "used_rounds": gate.used_rounds,
            "round_limit": gate.round_limit,
            "credits_used": gate.credits_used,
            "blocking_gap_count": _blocking_gap_count(project_root, gate),
        }
    if kind == "goal-change":
        diff = gate.goal_diff
        return {
            "goal_sha256_before": gate.goal_sha256_before,
            "goal_sha256_after": gate.goal_sha256_after,
            "normative_changed": (
                diff.get("normative_changed") if isinstance(diff, dict) else None
            ),
        }
    if kind == "xkey-authorize":
        facts: dict = {
            "blast_radius": gate.blast_radius,
            "write_scope": gate.write_scope,
        }
        ticket = _xkey_ticket_for_gate(project_root, gate)
        if isinstance(ticket, dict):
            facts.update(_xkey_verify_facts(ticket))
        return facts
    return {}


# ── Evidence sidecar wiring (T-06 delivery interface) ──────────────────────

def _auto_mode_active(project_root: pathlib.Path) -> bool:
    """Cheap mode probe used by the sidecar hooks: `off` (and a config we
    cannot read) means zero new bytes — identical to today."""
    try:
        cfg = config.cached_load(project_root)
    except config.ConfigError:
        return False
    return str(cfg.get("auto_gate_mode", "off") or "off") in ("shadow", "live")


def _gate_evidence_pointers(
    project_root: pathlib.Path, gate: gates.Gate
) -> list[pathlib.Path]:
    """Last-round-only pointer set (T-06 item 3): terminal artifacts of the
    keys/stage involved, never a glob across every historical worker round."""
    root = pathlib.Path(project_root)
    doc = root / ".agenticdoc"
    out: list[pathlib.Path] = []
    if gate.kind == "goal-change":
        out.append(doc / "goal.md")
    elif gate.kind == "stage-confirm":
        out += [doc / "_autopilot" / "_roadmap.md", doc / "goal.md"]
    elif gate.kind == "stage-close":
        rm = None
        try:
            rm = roadmap.load_roadmap(roadmap.roadmap_path(project_root))
        except (roadmap.RoadmapError, OSError):
            rm = None
        stage = (
            roadmap.stage_by_number(rm, gate.stage)
            if rm is not None and gate.stage is not None else None
        )
        keys = [entry.key for entry in stage.keys] if stage is not None else []
        for key in keys:
            key_dir = doc / key
            out += [key_dir / "l3-verdict.txt", key_dir / "l3-report.md", key_dir / "achieved.md"]
        if gate.stage is not None:
            out.append(doc / "_autopilot" / "stages" / f"stage-{gate.stage}-close.md")
    elif gate.kind in ("stalled", "budget-exhausted"):
        out.append(doc / "goal.md")
        if gate.key:
            key_dir = doc / gate.key
            out += [key_dir / "l3-verdict.txt", key_dir / "l3-report.md", key_dir / "achieved.md"]
    elif gate.kind == "xkey-authorize":
        out.append(doc / "goal.md")
        request_id = gate.context_refs[0] if gate.context_refs else ""
        if request_id:
            out.append(_xkey_evidence_root(project_root, request_id) / _XKEY_PROPOSAL_NAME)
    return out


def snapshot_gate_created(
    project_root: pathlib.Path, gate_path: pathlib.Path
) -> bool:
    """Record the `created` evidence snapshot (caller holds `.mw/gates.lock`).

    Only runs when the auto subsystem is on, so `off` keeps today's zero
    sidecar footprint. Never raises: a snapshot failure degrades to `unbound`
    on the consumer side (which escalates), never to a crash."""
    if not _auto_mode_active(project_root):
        return False
    try:
        gate = gates.parse(gate_path)
        pointers = _gate_evidence_pointers(project_root, gate)
        records = evidence.snapshot([str(path) for path in pointers])
        return evidence.record_snapshot(
            gates_dir(project_root), gate.id,
            reason="created", kind=gate.kind,
            scope={"stage": gate.stage, "key": gate.key},
            gate_file=evidence.gate_file_record(
                str(gate_path), status=gate.status,
                answered_at=gate.answered_at, answered_by=gate.answered_by,
            ),
            evidence=records,
        )
    except Exception:  # noqa: BLE001 — a snapshot is never worth a tick death
        return False


def snapshot_gate_consumed(
    project_root: pathlib.Path, gate: gates.Gate
) -> bool:
    """Record the `consumed` evidence snapshot (caller holds the gates lock).

    Idempotent by reason inside :mod:`autopilot.evidence`; the sha256 diff set
    against `created` is the drift witness the reconciliation barrier reads."""
    if not _auto_mode_active(project_root):
        return False
    try:
        pointers = _gate_evidence_pointers(project_root, gate)
        records = evidence.snapshot([str(path) for path in pointers])
        return evidence.record_snapshot(
            gates_dir(project_root), gate.id,
            reason="consumed", kind=gate.kind,
            scope={"stage": gate.stage, "key": gate.key},
            gate_file=evidence.gate_file_record(
                str(gate.path), status=gate.status,
                answered_at=gate.answered_at, answered_by=gate.answered_by,
            ),
            evidence=records,
        )
    except Exception:  # noqa: BLE001
        return False


def _gate_file_sha256(path: pathlib.Path) -> str | None:
    try:
        return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def gate_evidence_state(
    project_root: pathlib.Path, gate: gates.Gate, st: ConductorState
) -> tuple[str, bool, str | None]:
    """(binding, drift, refusal) for one gate's sidecar, read inside the
    gates lock (T-06 item 2). Fail-closed, per T-06 item 1/4/5:

    * replay mis-binding: the sidecar's `created.gate_file.sha256` must equal
      the current gate file's sha; a mismatch means the id was reused after
      archival => refuse (never bind the old sidecar to the new gate);
    * corrupt sidecar stays unbound => refuse, never `bound`;
    * `partial` from an mtime-only touch is NOT tampering: drift is judged on
      the sha256 diff set (`sidecar_changed`), not on the digest."""
    gates_dir_path = gates_dir(project_root)
    sidecar_file = evidence.sidecar_path(gates_dir_path, gate.id)
    acquired = False
    try:
        acquire_conductor_lock(project_root, "gates", st.timeline)
        acquired = True
    except ConductorLockHeld:
        return evidence.BINDING_UNBOUND, False, "not-bound"
    try:
        document = evidence.read_sidecar(gates_dir_path, gate.id)
        if document is None:
            if sidecar_file.exists():
                return evidence.BINDING_UNBOUND, False, "corrupt-sidecar"
            return evidence.BINDING_UNBOUND, False, "not-bound"
        created = next(
            (
                snap for snap in document.get("snapshots", [])
                if isinstance(snap, dict) and snap.get("reason") == "created"
            ),
            None,
        )
        current_sha = _gate_file_sha256(gate.path)
        recorded_sha = (
            (created.get("gate_file") or {}).get("sha256")
            if isinstance(created, dict) else None
        )
        if not current_sha or not recorded_sha or current_sha != recorded_sha:
            return evidence.BINDING_UNBOUND, False, "replay-misbound"
        pointers = [str(path) for path in _gate_evidence_pointers(project_root, gate)]
        created_evidence = created.get("evidence") if isinstance(created, dict) else None
        binding, _reasons = evidence.binding_of(
            created_evidence, expected_paths=pointers
        )
        # Drift is judged on the sha256 diff set, not on a digest: a benign
        # touch moves mtime_ns (and therefore the digest) but leaves the bytes
        # equal, which is `partial`, not tampering (T-06 item 4).
        drift_paths = evidence.changed(
            created_evidence, evidence.snapshot(pointers)
        )
        if drift_paths:
            return binding, True, "evidence-drift"
        if binding != evidence.BINDING_BOUND:
            return binding, False, "not-bound"
        return binding, False, None
    except Exception:  # noqa: BLE001 — unreadable sidecar is not a pass
        return evidence.BINDING_UNBOUND, False, "corrupt-sidecar"
    finally:
        if acquired:
            mw_common.release_lock(lock_file(project_root, "gates"))


# ── Auto-decision ledger (append-only, conductor single-writer) ────────────

def auto_decision_rows(project_root: pathlib.Path) -> list[dict]:
    import json  # local

    path = auto_decisions_path(project_root)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    rows: list[dict] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def _append_auto_decision_row(project_root: pathlib.Path, row: dict) -> None:
    import json  # local

    path = auto_decisions_path(project_root)
    rows = auto_decision_rows(project_root)
    payload = dict(row)
    payload.setdefault("seq", len(rows) + 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")


def auto_consumption_set(project_root: pathlib.Path) -> set[str]:
    """`answered - revoked`, keyed by `decision_id` (D5 F4d): append-only,
    and a revoke only removes its own decision — nothing else moves."""
    rows = auto_decision_rows(project_root)
    answered = {
        str(row.get("decision_id"))
        for row in rows
        if row.get("phase") == "decide" and row.get("executed")
    }
    revoked = {
        str(row.get("decision_id"))
        for row in rows
        if row.get("phase") == "revoke"
    }
    return answered - revoked


_AUTO_AUTHORITY_KEYS: tuple[str, ...] = (
    "decision_id", "gate_id", "gate_kind", "mode", "executed", "decision",
    "rule_id", "rule_version", "reason_code", "decided_by", "decided_at",
    "evidence", "switch", "budget", "gate_file_sha256_before",
    "gate_file_sha256_after",
)


def auto_authority_fields(row: dict) -> dict:
    """The conductor-derived authority projection of one ledger row.

    Deliberately excludes `answered_by`/`answered_at` (display-only,
    answerer-writable, AC-030/VC-046): the audit path never reads them."""
    return {key: row.get(key) for key in _AUTO_AUTHORITY_KEYS}


def revoke_auto_decision(
    project_root: pathlib.Path,
    st: ConductorState,
    decision_id: str,
    *,
    by: str = "human",
) -> bool:
    """Revoke one automatic decision by `decision_id` (append-only negative
    record). Returns False when the id is not in the effective consumption
    set (already revoked or never executed)."""
    if decision_id not in auto_consumption_set(project_root):
        return False
    row = {
        "decision_id": decision_id,
        "phase": "revoke",
        "revoked_by": by,
        "revoked_at": _iso_now(),
    }
    _append_auto_decision_row(project_root, row)
    st.timeline.append(GATE_AUTO_REVOKE_EVENT, data=dict(row))
    return True


# ── Night window / budget / breaker ────────────────────────────────────────

def night_window_key(moment: datetime.datetime) -> str | None:
    """UTC+8 22:00–08:00 night window anchor, else None (RQ-11 F3 口径)."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    local = moment.astimezone(datetime.timezone(datetime.timedelta(hours=8)))
    if local.hour >= 22:
        anchor = local.date()
    elif local.hour < 8:
        anchor = local.date() - datetime.timedelta(days=1)
    else:
        return None
    return anchor.isoformat()


def _night_rows(rows: list[dict], night: str | None) -> list[dict]:
    """Quota counts ACTIONS only: a shadow decision is a judgement, never a
    state change, so it must not consume live budget (or trip the breaker)."""
    if night is None:
        return []
    return [
        row for row in rows
        if row.get("phase") == "decide"
        and row.get("night") == night
        and row.get("executed") is True
    ]


def _key_night_used(rows: list[dict], night: str | None, key: str | None) -> int:
    return sum(
        1 for row in _night_rows(rows, night)
        if str(row.get("gate_key") or "") == str(key or "")
    )


def _project_registration(project_root: pathlib.Path) -> bool | None:
    """Enrollment comes only from the fixed protected deployment config.

    ``None`` means the SCM itself proved no service is installed (the only
    legitimate unmanaged project). Every other failure — identity mismatch,
    host unavailable, denied ACL, untrusted path, API error — is an unknown
    deployment and therefore treated as registered (fail closed), never as a
    licence to use the local writer.
    """
    try:
        operator_authority.load_trust()
    except operator_authority.ServiceNotDeployed:
        return None
    except operator_authority.AuthorityError:
        return True
    except Exception:  # noqa: BLE001 - deployed but unprovable: fail closed
        return True
    try:
        return operator_authority.registered_project(
            decision_wire.project_id_for(project_root)) is True
    except Exception:  # noqa: BLE001 - deployed but unprovable: fail closed
        return True


def _managed_brake_facts(project_root: pathlib.Path) -> dict:
    """Read the fixed registered object through the narrow ordinary channel.

    This is the only fact source for a registered project, even when a local
    brake file looks clear. A deployed service that cannot be reached, or a
    project whose protected object is missing/replaced, is unknown and
    therefore active; a deleted file never fakes a clear brake.
    """
    try:
        project_id = decision_wire.project_id_for(project_root)
        reply = operator_authority.read_brake(project_id)
    except Exception:  # noqa: BLE001
        reply = {"ok": False, "reason": "host-unavailable"}
    if isinstance(reply, dict) and reply.get("ok") is True:
        facts = reply.get("facts") or {}
        state = str(facts.get("state") or "unknown")
        return {
            "active": bool(facts.get("active", state != "clear")),
            "reason": facts.get("reason"),
            "trip": facts.get("trip_id"),
            "state": state,
            "generation_verified": bool(facts.get("generation_verified")),
            "brake_sha256": facts.get("brake_sha256"),
        }
    return {"active": True, "reason": "brake-generation-unverified",
            "trip": None, "state": "unknown", "generation_verified": False}


def auto_breaker_state(project_root: pathlib.Path) -> dict:
    """Persisted breaker state (GC-1: re-derived from the brake file every
    call, so a conductor restart is still tripped — an in-memory breaker goes
    red here).

    T26: a registered project's facts always come from its fixed protected
    object, never from a local file that happens to exist. Only a project with
    no deployed service keeps the legacy single-object byte parser; an
    unreadable/corrupt managed file is unknown and therefore active (never
    "missing means clear")."""
    path = auto_brake_path(project_root)
    if _project_registration(project_root) is True:
        return _managed_brake_facts(project_root)
    if not path.is_file():
        return {"active": False, "reason": None, "trip": None}
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return {"active": True, "reason": "unreadable-brake", "trip": None, "state": "unknown"}
    if "mw-breaker-event: " in raw:
        try:
            from autopilot import decision_recovery

            managed = decision_recovery.managed_brake_state(project_root)
        except Exception:  # noqa: BLE001 — unreadable managed state never clears
            managed = {"state": "unknown", "active": True, "reason": "brake-generation-unverified", "trip": None}
        state = str(managed.get("state") or "unknown")
        return {
            "active": state != "clear",
            "reason": managed.get("reason") or (None if state == "clear" else state),
            "trip": managed.get("trip"),
            "state": state,
        }
    reason = None
    trip = None
    for line in raw.splitlines():
        if line.startswith("reason:"):
            reason = line.split(":", 1)[1].strip() or None
        elif line.startswith("triggered_at:"):
            trip = line.split(":", 1)[1].strip() or None
    return {"active": True, "reason": reason, "trip": trip}


def _auto_breaker_signal(
    rows: list[dict], moment: datetime.datetime
) -> tuple[str, str] | None:
    """First matching hard signal (design D5 F3b S1/S3). S2 is enforced as a
    per-gate quota refusal, not a project-wide breaker."""
    executed = [
        row for row in rows
        if row.get("phase") == "decide" and row.get("executed")
    ]
    def _age(row: dict) -> float | None:
        stamp = _iso_ts(row.get("decided_at"))
        if stamp is None:
            return None
        return (moment - stamp).total_seconds()
    in_60 = [row for row in executed if (_age(row) or 1e9) <= 60]
    if len(in_60) >= AUTO_BURST_60S:
        return "burst-60s", f"{len(in_60)} auto decisions in 60s >= {AUTO_BURST_60S}"
    in_1h = [row for row in executed if (_age(row) or 1e9) <= 3600]
    if len(in_1h) >= AUTO_BURST_1H:
        return "burst-1h", f"{len(in_1h)} auto decisions in 1h >= {AUTO_BURST_1H}"
    counts: dict[tuple, int] = {}
    for row in executed:
        signature = (row.get("gate_key"), row.get("rule_id"), row.get("reason_code"))
        counts[signature] = counts.get(signature, 0) + 1
    repeat = next((sig for sig, count in counts.items() if count >= 2), None)
    if repeat is not None:
        return "repeat-decisions", f"repeated auto decision signature {repeat}"
    return None


def _trip_auto_breaker(
    project_root: pathlib.Path,
    st: ConductorState,
    reason_code: str,
    detail: str,
    *,
    rows: list[dict] | None = None,
) -> bool:
    """Create-once persisted brake + one escalate record. Returns False when
    already tripped (idempotent, restart-safe).

    In a deployed project the ordinary conductor cannot replace the protected
    original object. It submits one narrow trigger over the existing local
    channel; the service re-reads the ledger, chooses the fixed object and
    mints the generation there. Only a project with no deployed service keeps
    the legacy local writer (unmanaged project compatibility)."""
    path = auto_brake_path(project_root)
    if auto_breaker_state(project_root).get("active"):
        return False
    if _project_registration(project_root):
        deployed = True
    else:
        deployed = False
    if deployed:
        evidence = [
            int(row["seq"]) for row in (rows or auto_decision_rows(project_root))
            if row.get("phase") == "decide" and row.get("executed") is True
            and type(row.get("seq")) is int
        ][-64:]
        payload = json.dumps({
            "schema": 1, "purpose": "brake-trigger",
            "project_id": decision_wire.project_id_for(project_root),
            "reason_code": reason_code, "detail": _one_line(detail, 300),
            "evidence": evidence, "request_id": uuid.uuid4().hex,
        }, ensure_ascii=False, sort_keys=True).encode("utf-8")
        try:
            result = operator_authority.trigger_brake(
                decision_wire.project_id_for(project_root), payload)
        except Exception as exc:  # noqa: BLE001
            result = {"ok": False, "reason": f"trigger-error:{type(exc).__name__}"}
        if result.get("ok") is True:
            trip = result.get("trip_id")
            row = next((item for item in auto_decision_rows(project_root)
                        if item.get("reason_code") == "breaker-tripped"
                        and item.get("trip_id") == trip), None)
            if row is not None:
                st.timeline.append(GATE_AUTO_DECISION_EVENT, data=dict(row))
            return bool(result.get("created"))
        st.timeline.append(
            "config", detail=f"auto breaker trigger refused: {result.get('reason')}")
        return False
    return _legacy_trip_auto_breaker(project_root, st, reason_code, detail)


def _legacy_trip_auto_breaker(
    project_root: pathlib.Path,
    st: ConductorState,
    reason_code: str,
    detail: str,
) -> bool:
    """Unmanaged project only: the historical direct local brake writer."""
    path = auto_brake_path(project_root)
    if path.is_file():
        return False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "---\n"
            f"reason: {reason_code}\n"
            f"detail: {_one_line(detail, 300)}\n"
            f"triggered_at: {_iso_now()}\n"
            "action: escalate-to-human (auto_gate_mode effectively off until a human clears this file)\n"
            "---\n",
            encoding="utf-8", newline="\n",
        )
    except OSError as exc:
        st.timeline.append("config", detail=f"auto breaker write failed: {exc!r}")
        return False
    payload = {
        "decision_id": f"breaker@{_iso_now()}",
        "phase": "decide",
        "mode": "live",
        "executed": False,
        "decision": "escalate",
        "reason_code": "breaker-tripped",
        "refusal_code": reason_code,
        "detail": detail,
        "decided_by": "conductor",
        "decided_at": _iso_now(),
        "gate_id": None,
        "gate_kind": None,
        "gate_key": None,
        "rule_id": "auto-breaker",
        "rule_version": "1",
        "night": night_window_key(datetime.datetime.now(datetime.timezone.utc)),
        "prop_ok": False,
    }
    _append_auto_decision_row(project_root, payload)
    st.timeline.append(GATE_AUTO_DECISION_EVENT, data=dict(payload))
    return True


# ── Shadow-to-live gate ────────────────────────────────────────────────────

def shadow_prerequisites(project_root: pathlib.Path) -> dict:
    """≥5 nights AND ≥20 shadow decisions AND ≥1 falsifying counterexample
    per rule, from the ledger (D-012 / AC-024)."""
    rows = auto_decision_rows(project_root)
    shadow = [row for row in rows if row.get("mode") == "shadow" and row.get("phase") == "decide"]
    nights = {row.get("night") for row in shadow if row.get("night")}
    per_rule: dict[str, bool] = {}
    for row in shadow:
        rule_id = str(row.get("rule_id") or "")
        if row.get("prop_ok") is False:
            per_rule[rule_id] = True
        per_rule.setdefault(rule_id, False)
    return {
        "nights": len(nights),
        "nights_ok": len(nights) >= SHADOW_MIN_NIGHTS,
        "decisions": len(shadow),
        "decisions_ok": len(shadow) >= SHADOW_MIN_DECISIONS,
        "rules_with_counterexample": sorted(
            rule_id for rule_id, seen in per_rule.items() if seen
        ),
    }


def shadow_gate_allows(project_root: pathlib.Path, rule_id: str) -> bool:
    """A rule may run `live` only after the shadow gate is met for it."""
    state_ = shadow_prerequisites(project_root)
    if not (state_["nights_ok"] and state_["decisions_ok"]):
        return False
    return rule_id in state_["rules_with_counterexample"]


# ── Gate answer write (display fields only; authority lives in the ledger) ──

def _rewrite_gate_fields(path: pathlib.Path, fields: dict[str, str]) -> None:
    """Rewrite named frontmatter fields in place, preserving every other byte
    (body, line endings) exactly like the consumption-record writer."""
    with open(path, "r", encoding="utf-8", newline="") as handle:
        text = handle.read()
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(newline)
    if not lines or lines[0].strip() != "---":
        raise gates.GateFormatError(f"{path}: frontmatter must open with a '---' line")
    close = next(
        (i for i in range(1, len(lines)) if lines[i].strip() == "---"), None
    )
    if close is None:
        raise gates.GateFormatError(f"{path}: frontmatter never closes with a '---' line")
    for name, value in fields.items():
        idx = next(
            (i for i in range(1, close) if lines[i].startswith(f"{name}:")), None
        )
        line = f"{name}: {value}"
        if idx is None:
            lines.insert(close, line)
            close += 1
        else:
            lines[idx] = line
    tmp = pathlib.Path(str(path) + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as handle:
        handle.write(newline.join(lines))
    tmp.replace(path)


# Source class written into the gate's existing `answer_source` field on an
# automatic answer. `auto_policy_id` carries the rule identity, so the two
# fields (both inside the frozen 40-name order) name WHO answered and WHICH
# policy released the gate - no new field is introduced (T-12 / AC-015).
AUTO_ANSWER_SOURCE = "conductor-auto"


def _legacy_auto_answer(gate: gates.Gate) -> bool:
    """A T-07 automatic answer is history, never a current business release.

    Legacy gates carry no T17 ``transport`` axis. Only an answer written by
    :func:`answer_gate_auto` (``answer_source``/``auto_policy_id``, or the
    ``conductor-auto:<rule>`` display identity) is refused here; a human
    answer on the same legacy shape keeps its original meaning.
    """
    if gate.transport is not None:
        return False
    return (
        gate.answer_source == AUTO_ANSWER_SOURCE
        or str(gate.answered_by or "").startswith(AUTO_ANSWER_SOURCE + ":")
        or bool(gate.auto_policy_id)
    )


def _record_legacy_auto_ignored(
    project_root: pathlib.Path, st: ConductorState, gate: gates.Gate, detail: str
) -> None:
    """Surface, once, that a legacy auto answer cannot release this object."""
    text = f"{gate.id} legacy {AUTO_ANSWER_SOURCE} answer ignored: {detail}"
    if _timeline_has_event(project_root, "config", gate.key, text):
        return
    st.timeline.append("config", key=gate.key, detail=text)


def _gate_approve_contract_missing(
    project_root: pathlib.Path, gate: gates.Gate
) -> list[str]:
    """Concrete conditions the legacy live pass cannot itself supply.

    The ordinary tick has no PM claim, no prepared material and no protected
    authority source, so it reports exactly what is missing and leaves the
    gate pending. It never invents a claim, a PM note or an authorization.
    """
    missing: list[str] = []
    key = gate.key
    if not key:
        missing.append("current-key")
    else:
        try:
            _pm_owner(project_root, key)
        except gate_effects.GateBlocked:
            missing.append("current-live-pm-claim")
    prepared = [
        other for other in gates.enumerate(gates_dir(project_root))
        if not other.historical and f"trigger:{gate.id}" in other.context_refs
    ]
    if not prepared:
        missing.append("prepared-dp-gate-approve")
    else:
        if not any(
            _read_json_file(_prepared_gate_sidecar(project_root, other.id))
            for other in prepared
        ):
            missing.append("prepared-material-and-basis")
        if not any(other.transport in ("pending", "answered") for other in prepared):
            missing.append("decision-transport")
    if key:
        records, writers = _pm_authority_source(project_root, key)
        if not records or not writers:
            missing.append("protected-authority-source")
    return missing


def answer_gate_auto(
    project_root: pathlib.Path,
    st: ConductorState,
    gate: gates.Gate,
    status: str,
    rule: AutoRule,
    decided_at: str,
) -> str | None:
    """Answer a gate as the conductor, under the gates lock. Returns the
    post-write gate file sha256. `answered_by`/`answered_at` are display-only;
    the authority record is the ledger row written by the caller."""
    try:
        acquire_conductor_lock(project_root, "gates", st.timeline)
    except ConductorLockHeld:
        return None
    try:
        _rewrite_gate_fields(gate.path, {
            "status": status,
            "answered_at": decided_at,
            "answered_by": f"conductor-auto:{rule.rule_id}",
            "answer_source": AUTO_ANSWER_SOURCE,
            "auto_policy_id": f"{rule.rule_id}@{rule.rule_version}",
        })
        after = _gate_file_sha256(gate.path)
        if after is None:
            return None
        return after
    except (OSError, gates.GateFormatError) as exc:
        st.timeline.append(
            "config", key=gate.key, detail=f"auto answer write failed for {gate.id}: {exc!r}"
        )
        return None
    finally:
        mw_common.release_lock(lock_file(project_root, "gates"))


# ── Human answer with a destructive second confirmation (AC-009 / T-15) ───
#
# Rejecting a gate is destructive (`stalled` reject is the only `closed-legacy`
# writer) and irreversible in-band, so a single keystroke must not commit it.
# The answer path below refuses an unconfirmed `reject` BEFORE any write and
# returns the accurate consequence (:data:`REJECT_CONSEQUENCE_STATEMENT`). The
# confirmation guards the ANSWER, never the audit: a confirmed answer writes the
# same four fields the TS `gate-writer` writes (`status`/`answered_at`/
# `answered_by`/`note`), so `answered_by`/`answered_at`/timeline stay intact.

HUMAN_ANSWER_STATUS_BY_DECISION: dict[str, str] = {
    "approve": "approved",
    "reject": "rejected",
}


@dataclasses.dataclass(frozen=True)
class GateAnswerResult:
    """Outcome of :func:`answer_gate_confirmed` (refusals never raise)."""

    ok: bool
    gate_id: str
    status: str | None = None
    error: str | None = None


def _render_answer_scalar(value: str) -> str:
    """Render one answer field with the gates.py quoting contract (empty stays
    the bare ``field:`` form the TS writer and parser both accept)."""
    return "" if value == "" else gates._render_scalar(value)


def answer_gate_confirmed(
    project_root: pathlib.Path,
    st: ConductorState,
    gate_id: str,
    decision: str,
    *,
    answered_by: str,
    note: str | None = None,
    confirm: bool = False,
    answered_at: str | None = None,
) -> GateAnswerResult:
    """Answer one PENDING gate as a human, with the AC-009 confirmation.

    ``decision`` is ``approve`` / ``reject``. A ``reject`` is refused (no write,
    nothing consumed, the accurate consequence in ``error``) unless
    ``confirm=True``. A confirmed answer rewrites only
    ``status``/``answered_at``/``answered_by``/``note``, byte-preserving every
    other line exactly like the TS ``gate-writer``, so the existing audit is not
    weakened. An already-answered gate is refused fail-closed: the judgement
    record is append-only, and re-judging goes through a re-attest gate
    (:func:`reattest_gate`)."""
    if decision not in HUMAN_ANSWER_STATUS_BY_DECISION:
        return GateAnswerResult(
            False, gate_id, None,
            f"unknown decision {decision!r} (expected approve or reject)",
        )
    if not isinstance(answered_by, str) or not answered_by.strip():
        return GateAnswerResult(
            False, gate_id, None, "answered_by must be a non-empty audit identity"
        )
    if decision == "reject" and not confirm:
        return GateAnswerResult(
            False, gate_id, None,
            "reject refused without an explicit second confirmation: "
            + REJECT_CONSEQUENCE_STATEMENT
            + " - pass confirm=True (CLI: --confirm-destructive) to write it",
        )
    if not isinstance(gate_id, str) or not gates.GATE_ID_RE.match(gate_id):
        return GateAnswerResult(
            False, gate_id, None, f"bad gate id {gate_id!r} (expected gate-NNNN)"
        )
    try:
        by_id = {gate.id: gate for gate in gates.enumerate(gates_dir(project_root))}
    except gates.GateQueueUnreadable as exc:
        return GateAnswerResult(False, gate_id, None, f"gate queue unreadable: {exc}")
    except gates.GateFormatError as exc:
        return GateAnswerResult(False, gate_id, None, f"gate queue corrupt: {exc}")
    gate = by_id.get(gate_id)
    if gate is None:
        return GateAnswerResult(False, gate_id, None, f"unknown gate {gate_id}")
    if gate.status != "pending":
        return GateAnswerResult(
            False, gate_id, None,
            f"{gate_id} is already answered (status={gate.status}); "
            "use reattest_gate to re-judge",
        )
    status = HUMAN_ANSWER_STATUS_BY_DECISION[decision]
    try:
        acquire_conductor_lock(project_root, "gates", st.timeline)
    except ConductorLockHeld:
        return GateAnswerResult(False, gate_id, None, "gates lock held; retry")
    try:
        _rewrite_gate_fields(gate.path, {
            "status": status,
            "answered_at": answered_at or _iso_now(),
            "answered_by": _render_answer_scalar(answered_by),
            "note": _render_answer_scalar(note or ""),
        })
    except (OSError, gates.GateFormatError) as exc:
        st.timeline.append(
            "config", key=gate.key, detail=f"human answer write failed for {gate_id}: {exc!r}"
        )
        return GateAnswerResult(False, gate_id, None, f"write failed: {exc}")
    finally:
        mw_common.release_lock(lock_file(project_root, "gates"))
    return GateAnswerResult(True, gate_id, status)


# ── The execution chain ────────────────────────────────────────────────────

def _effective_auto_decision(
    rows: list[dict], gate_id: str
) -> dict | None:
    """A live, non-revoked decision already covers this gate (one decision
    per gate until a human revokes it)."""
    revoked = {
        str(row.get("decision_id"))
        for row in rows if row.get("phase") == "revoke"
    }
    for row in rows:
        if row.get("phase") != "decide":
            continue
        if str(row.get("gate_id")) != str(gate_id):
            continue
        if not row.get("executed"):
            continue
        if str(row.get("decision_id")) in revoked:
            continue
        return row
    return None


def _escalate_recorded(rows: list[dict], gate_id: str, reason_code: str) -> bool:
    return any(
        row.get("phase") == "decide"
        and str(row.get("gate_id")) == str(gate_id)
        and row.get("decision") == "escalate"
        and row.get("reason_code") == reason_code
        for row in rows
    )


def _shadow_decision_recorded(rows: list[dict], gate_id: str) -> bool:
    """One shadow decision per gate: shadow changes nothing, so re-recording
    the same judgement every tick would only flood the ledger."""
    return any(
        row.get("phase") == "decide"
        and row.get("mode") == "shadow"
        and str(row.get("gate_id")) == str(gate_id)
        for row in rows
    )


def _defer_recorded(rows: list[dict], gate_id: str) -> bool:
    """One deferral row per gate (T-21). ``live`` execution rows are already
    deduplicated by :func:`_effective_auto_decision`; this additionally stops
    the idempotent re-entry (a key parked by another producer, so no execution
    row exists) from flooding the ledger every tick."""
    return any(
        row.get("phase") == "decide"
        and str(row.get("gate_id")) == str(gate_id)
        and row.get("decision") == "defer"
        for row in rows
    )


def _auto_budget(
    rows: list[dict], night: str | None, gate: gates.Gate, breaker: dict
) -> dict:
    return {
        "night_used": len(_night_rows(rows, night)),
        "night_cap": AUTO_NIGHT_CAP,
        "key_used": _key_night_used(rows, night, gate.key),
        "key_cap": AUTO_KEY_CAP,
        "cooldown_s_left": _auto_cooldown_left(gate),
        "breaker": bool(breaker.get("active")),
    }


def _record_defer_decision(
    project_root: pathlib.Path,
    st: ConductorState,
    cfg: dict,
    gate: gates.Gate,
    rule: AutoRule,
    mode: str,
    deferral: DeferralDisposition,
    reason_code: str,
    prop: PropositionResult,
    rows: list[dict],
    breaker: dict,
) -> None:
    """Append the `decision="defer"` ledger row (T-21 / AC-027).

    `reason_code` is the decline's own code (always a member of
    :data:`REASON_CODES`; never invented, T-18/T-20). A deferral does not touch
    THIS gate file, so `gate_file_sha256_before == after` is the ledger's
    machine check; `executed` is the state-change flag only."""
    night = night_window_key(datetime.datetime.now(datetime.timezone.utc))
    before = _gate_file_sha256(gate.path)
    row = _build_auto_row(
        project_root, gate, cfg, rule,
        mode=mode, executed=deferral.executed, decision="defer",
        reason_code=reason_code, prop_ok=prop.ok,
        evidence_records=evidence.snapshot(
            [str(path) for path in _gate_evidence_pointers(project_root, gate)]
        ),
        budget=_auto_budget(rows, night, gate, breaker),
        gate_file_sha256_before=before,
        gate_file_sha256_after=before,
        refusal_code=None,
    )
    _record_auto_decision(project_root, st, row)


def _switch_snapshot(project_root: pathlib.Path, cfg: dict) -> dict:
    import json  # local

    origins: dict = {}
    try:
        origins = dict(effective_config.load_effective(project_root).origins)
    except Exception:  # noqa: BLE001 — a switch snapshot must still be written
        origins = {}
    digest = hashlib.sha256(
        json.dumps(cfg, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return {
        "enabled": bool(cfg.get("enabled")),
        "paused": bool(cfg.get("paused")),
        "auto_gate_mode": str(cfg.get("auto_gate_mode", "off")),
        "config_sha256": digest,
        "effective_origins": origins,
    }


def _build_auto_row(
    project_root: pathlib.Path,
    gate: gates.Gate,
    cfg: dict,
    rule: AutoRule,
    *,
    mode: str,
    executed: bool,
    decision: str,
    reason_code: str,
    prop_ok: bool,
    evidence_records: list[dict],
    budget: dict,
    gate_file_sha256_before: str | None,
    gate_file_sha256_after: str | None,
    refusal_code: str | None = None,
) -> dict:
    decided_at = _iso_now()
    return {
        "decision_id": f"{gate.id}@{decided_at}",
        "phase": "decide",
        "gate_id": gate.id,
        "gate_kind": gate.kind,
        "gate_stage": gate.stage,
        "gate_key": gate.key,
        "mode": mode,
        "executed": executed,
        "decision": decision,
        "rule_id": rule.rule_id,
        "rule_version": rule.rule_version,
        "reason_code": reason_code,
        "refusal_code": refusal_code,
        "prop_ok": prop_ok,
        "decided_by": "conductor",
        "decided_at": decided_at,
        "evidence": [
            {
                "path": record.get("path"),
                "sha256": record.get("sha256"),
                "mtime_ns": record.get("mtime_ns"),
            }
            for record in evidence_records
        ],
        "switch": _switch_snapshot(project_root, cfg),
        "budget": budget,
        "gate_file_sha256_before": gate_file_sha256_before,
        "gate_file_sha256_after": gate_file_sha256_after,
        "counterfactual_human": None,
        "night": night_window_key(datetime.datetime.now(datetime.timezone.utc)),
    }


def _auto_decision_detail(
    gate: gates.Gate, decision: str, reason_code: str, detail: str
) -> str:
    """One timeline-detail line per automatic decision (T-12 / AC-015).

    The refusal reason AND the missing-item summary both ride the EXISTING
    `gate-auto-decision` event's `detail` field, so a fallback is visible on
    the state/audit face without a new event name or ledger field."""
    text = f"{gate.id} auto-{decision}: {reason_code}"
    if detail:
        text += f" ({_one_line(detail, 160)})"
    return text


def _record_auto_decision(
    project_root: pathlib.Path, st: ConductorState, row: dict, detail: str = ""
) -> None:
    _append_auto_decision_row(project_root, row)
    st.timeline.append(
        GATE_AUTO_DECISION_EVENT,
        key=(row.get("gate_key") or None),
        detail=detail,
        data={key: value for key, value in row.items() if key != "seq"},
    )


@dataclasses.dataclass(frozen=True)
class DeferralDisposition:
    """Case-2 outcome of a DECLINED/guard-passed deferrable gate (T-21).

    ``executed`` is whether the key-status state change happened in THIS pass:
    always False in `shadow` (the T-07 zero-state-change contract) and on the
    idempotent re-entry (the key was already parked by another producer). A
    disposition is not an answer — no `consumed_at`/`answered_by`, and
    `executed` means "the state changed", never "the gate was answered"."""

    executed: bool


def _defer_declined_gate(
    project_root: pathlib.Path,
    st: ConductorState,
    gate: gates.Gate,
    mode: str,
) -> DeferralDisposition | None:
    """Case-2 producer (T-19 / AC-027): park a DECLINED deferrable gate.

    Called from :func:`_auto_decide_one` for the decline path AND the guard-pass
    path. Returns a :class:`DeferralDisposition` when the decline is handled as
    a deferral — the caller records exactly one `decision="defer"` ledger row
    on BOTH modes and MUST NOT also write the escalate row. Returns ``None`` to
    leave the caller on today's case-3 path.

    `shadow` reports the disposition with ZERO state change (the gate file and
    the roadmap stay byte-identical; T-07's hard contract) so the shadow pilot
    shows what `live` would do; `live` performs the `defer_key_to_review` state
    change first and reports ``executed=True`` only after the key is parked.

    Fail-closed and side-effect-bounded: `off` is a no-op; only the frozen
    :data:`DEFERRABLE_GATE_KINDS` qualify; a key that already has an in-flight
    worker row is skipped (case 3 this tick); an already-`pending-review` key
    is an idempotent re-entry (no duplicate gate/event); a roadmap/workers read
    failure keeps case 3, and a failed write is one `config` event, never a dead
    tick (T-19 risk note)."""
    if mode not in ("shadow", "live") or not _auto_mode_active(project_root):
        return None
    if gate.kind not in DEFERRABLE_GATE_KINDS:
        return None  # irreversible/policy kinds stay case 3
    key = gate.key
    if not key:
        return None
    try:
        rm = roadmap.load_roadmap(roadmap.roadmap_path(project_root))
    except (roadmap.RoadmapError, OSError):
        return None
    stage_number = roadmap.stage_of_key(rm).get(key)
    if stage_number is None:
        return None
    stage = roadmap.stage_by_number(rm, stage_number)
    already_parked = (
        stage is not None and stage.key_status.get(key) == PENDING_REVIEW_STATUS
    )
    if not already_parked:
        try:
            rows = mw_common.parse_workers_file(mw_common.workers_path(project_root))
        except OSError:
            rows = []
        if any(_is_in_flight(row) and _row_belongs_to(row, key) for row in rows):
            return None  # a live worker still owns the key: case 3 this tick
    if mode == "shadow":
        # Zero state change (T-07's hard contract): report the disposition so
        # the caller still records the deferral row the live run would write.
        return DeferralDisposition(executed=False)
    if already_parked:
        return DeferralDisposition(executed=False)  # idempotent: no duplicate gate
    defer_key_to_review(project_root, st, key, stage_number, kind=gate.kind)
    try:
        rm = roadmap.load_roadmap(roadmap.roadmap_path(project_root))
    except (roadmap.RoadmapError, OSError):
        return None
    stage = roadmap.stage_by_number(rm, stage_number)
    if stage is not None and stage.key_status.get(key) == PENDING_REVIEW_STATUS:
        return DeferralDisposition(executed=True)
    st.timeline.append(
        "config", key=key,
        detail=f"defer to pending-review failed for {gate.id}; key stays case 3",
    )
    return None  # fail-closed: the caller keeps case 3 (one escalate row)


def _auto_decide_one(
    project_root: pathlib.Path,
    st: ConductorState,
    cfg: dict,
    gate: gates.Gate,
    rule: AutoRule,
    mode: str,
    rows: list[dict],
    breaker: dict,
) -> None:
    if breaker.get("active"):
        return  # the trip already recorded the escalation; no further action
    if _effective_auto_decision(rows, gate.id) is not None:
        return  # one effective decision per gate
    if mode == "shadow" and _shadow_decision_recorded(rows, gate.id):
        return  # zero-delta mode records one judgement per gate, not per tick
    facts = gate_facts(project_root, gate)
    decision, reason_code, prop = auto_decision_for_rule(rule, facts)
    if decision is None or decision == "escalate":
        # Guard passed (nothing to answer) and the decline path share the case-2
        # producer: a deferrable kind is parked, and the deferral IS the
        # disposition — exactly one `defer` row, never the escalate row (T-21).
        deferral = _defer_declined_gate(project_root, st, gate, mode)
        if deferral is not None:
            # A state change MUST be recorded (T-21 item 1): `_defer_recorded`
            # only dedups the no-state-change re-entry (a key parked by another
            # producer, so `executed=False`), so it must never suppress an
            # `executed=True` row. On a shadow->live flip the shadow preview row
            # already satisfies `_defer_recorded`; without this guard the live
            # pass would park the key and leave NO authority record — exactly
            # the audit gap T-21 exists to close.
            if deferral.executed or not _defer_recorded(rows, gate.id):
                _record_defer_decision(
                    project_root, st, cfg, gate, rule, mode, deferral,
                    reason_code, prop, rows, breaker,
                )
            return
        if decision is None:
            return  # guard passed and the kind is not deferrable: nothing to do
    if decision == "escalate":
        if _escalate_recorded(rows, gate.id, reason_code):
            return  # dedup: one escalate record per (gate, reason)

    night = night_window_key(datetime.datetime.now(datetime.timezone.utc))
    night_used = len(_night_rows(rows, night))
    key_used = _key_night_used(rows, night, gate.key)
    budget = _auto_budget(rows, night, gate, breaker)

    binding = evidence.BINDING_UNBOUND
    drift = False
    refusal: str | None = None
    if decision == "approve":
        binding, drift, refusal = gate_evidence_state(project_root, gate, st)

    if mode == "shadow":
        row = _build_auto_row(
            project_root, gate, cfg, rule,
            mode="shadow", executed=False, decision=decision,
            reason_code=reason_code, prop_ok=prop.ok,
            evidence_records=evidence.snapshot(
                [str(path) for path in _gate_evidence_pointers(project_root, gate)]
            ),
            budget=budget,
            gate_file_sha256_before=_gate_file_sha256(gate.path),
            gate_file_sha256_after=None,
            refusal_code=refusal,
        )
        _record_auto_decision(
            project_root, st, row,
            detail=_auto_decision_detail(gate, decision, reason_code, prop.detail),
        )
        return

    # live: the legacy T-07 rule is a read-only diagnostic from here on. A
    # business release only exists through the prepared dp-gate-approve
    # contract (T17/T19 migration); the historical proposition/shadow/quota
    # checks still run as hard checks, but none of them may answer the gate.
    detail_note = ""
    if decision == "approve":
        if refusal is not None:
            decision, reason_code = "escalate", refusal
        elif not shadow_gate_allows(project_root, rule.rule_id):
            decision, reason_code = "escalate", "shadow-gate-not-met"
        elif night_used >= AUTO_NIGHT_CAP:
            decision, reason_code = "escalate", "night-quota-exhausted"
        elif key_used >= AUTO_KEY_CAP:
            decision, reason_code = "escalate", "key-quota-exhausted"
        else:
            missing = _gate_approve_contract_missing(project_root, gate)
            decision = "escalate"
            reason_code = "gate-approve-contract-required"
            if missing:
                detail_note = "missing: " + ", ".join(missing)

    before = _gate_file_sha256(gate.path)
    row = _build_auto_row(
        project_root, gate, cfg, rule,
        mode="live", executed=False, decision=decision,
        reason_code=reason_code, prop_ok=prop.ok,
        evidence_records=evidence.snapshot(
            [str(path) for path in _gate_evidence_pointers(project_root, gate)]
        ),
        budget=budget,
        gate_file_sha256_before=before,
        gate_file_sha256_after=None,
        refusal_code=(refusal or reason_code if decision == "escalate" else None),
    )
    detail = "; ".join(text for text in (prop.detail, detail_note) if text)
    _record_auto_decision(
        project_root, st, row,
        detail=_auto_decision_detail(gate, decision, reason_code, detail),
    )


def _auto_cooldown_left(gate: gates.Gate) -> float:
    created = _iso_ts(gate.created_at)
    if created is None:
        return 0.0
    now = datetime.datetime.now(datetime.timezone.utc)
    return max(0.0, AUTO_COOLDOWN_SEC - (now - created).total_seconds())


def auto_decide_gates(
    project_root: pathlib.Path, st: ConductorState, cfg: dict
) -> None:
    """The per-tick automatic decision pass. `off` is a no-op (today's
    behaviour); `shadow` records only; `live` may answer one narrow, bounded
    subset. The whole pass is exception-isolated so a tick never dies."""
    mode = str(cfg.get("auto_gate_mode", "off") or "off")
    if mode not in ("shadow", "live"):
        return
    try:
        rows = auto_decision_rows(project_root)
        moment = datetime.datetime.now(datetime.timezone.utc)
        breaker = auto_breaker_state(project_root)
        if not breaker.get("active"):
            signal = _auto_breaker_signal(rows, moment)
            if signal is not None:
                _trip_auto_breaker(project_root, st, signal[0], signal[1])
                breaker = auto_breaker_state(project_root)
                rows = auto_decision_rows(project_root)
        if breaker.get("active"):
            return  # stopped + escalated; nothing else to do this tick
        all_gates = gates.enumerate(gates_dir(project_root))
        # T26: a prepared decision gate and the historical trigger it was
        # prepared from belong to the PM, not to the legacy automatic rules.
        # Otherwise a live auto rule could answer the still-pending trigger and
        # bypass the decision service for the very matter the PM prepared.
        superseded = {
            ref[len("trigger:"):]
            for gate in all_gates if not gate.historical
            for ref in gate.context_refs if ref.startswith("trigger:")
        }
        for gate in all_gates:
            if not gate.historical or gate.id in superseded:
                continue
            if gate.status != "pending":
                continue
            rule = AUTO_RULE_BY_KIND.get(gate.kind)
            if rule is None:
                continue
            try:
                _auto_decide_one(project_root, st, cfg, gate, rule, mode, rows, breaker)
            except Exception as exc:  # noqa: BLE001 — per-gate isolation
                st.timeline.append(
                    "config", key=gate.key,
                    detail=f"auto-decision error for {gate.id}: {exc!r}",
                )
        # T19 prepared tick: the normal live pass evaluates one already
        # prepared gate as the current claimed PM. The legacy loop above never
        # answers a prepared gate or its superseded trigger.
        evaluate_prepared_gates(project_root, st, cfg)
    except Exception as exc:  # noqa: BLE001 — a tick never dies (§9)
        st.timeline.append("config", detail=f"auto-decision pass error: {exc!r}")


# ── Evidence reconciliation barrier (D-008 / AC-029) ───────────────────────

def _key_evidence_resolution(
    project_root: pathlib.Path, key: str
) -> evidence.Resolution:
    """Layered value+binding resolution for one claimed-done key: the
    persisted `l3-verdict.txt`, the terminal-round recompute, an optional
    correction sidecar (one-way), and the key's own terminal pointers."""
    root = pathlib.Path(project_root)
    key_dir = root / ".agenticdoc" / key
    pointers = [
        key_dir / "l3-verdict.txt",
        key_dir / "l3-report.md",
        key_dir / "achieved.md",
        key_dir / "pm-state.md",
    ]
    records = evidence.snapshot([str(path) for path in pointers])
    try:
        persisted = (key_dir / "l3-verdict.txt").read_text(encoding="utf-8").strip().lower()
    except OSError:
        persisted = ""
    sources: list[dict] = []
    if persisted in evidence.VERDICT_VALUES:
        sources.append({"role": "l3-verdict", "value": persisted})
    prov = _last_provenance_record(key_dir)
    if prov is not None:
        raw = prov.get("raw_verdict") or prov.get("verdict")
        recompute = "below" if prov.get("suspect") and raw == "meets" else raw
        if recompute in evidence.VERDICT_VALUES:
            sources.append({"role": "recompute", "value": recompute})
    correction = _load_correction_sidecar(key_dir)
    return evidence.resolve(
        sources=sources,
        correction=correction,
        evidence=records,
        expected_paths=[str(path) for path in pointers],
        claimed="done",
    )


def _load_correction_sidecar(key_dir: pathlib.Path) -> dict | None:
    import json  # local

    candidates = sorted(pathlib.Path(key_dir).glob("*-correction-*.json"))
    for path in candidates:
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _evidence_reconciliation_lock_held(
    project_root: pathlib.Path,
    st: ConductorState,
    stage: roadmap.RoadmapStage,
    status_of: dict[str, str],
) -> bool:
    """Returns True when a NEW stage-close transition must be blocked.

    `claimed_done ∧ ¬bound_meets` is a dispute, never a silent success:
    each offending key gets one deduplicated `evidence-reconciliation` event
    and the barrier refuses the new close. History is warn-only — nothing is
    ever rolled back here."""
    blocked = False
    for entry in stage.keys:
        key = entry.key
        if status_of.get(key) != "done":
            continue
        try:
            resolution = _key_evidence_resolution(project_root, key)
        except Exception as exc:  # noqa: BLE001 — cannot prove => block
            detail = f"{key} claimed done but evidence resolution failed: {exc!r}"
            if not _timeline_has_event(
                project_root, EVIDENCE_RECONCILIATION_EVENT, key, detail
            ):
                st.timeline.append(
                    EVIDENCE_RECONCILIATION_EVENT, key=key,
                    data={"key": key, "claimed": "done", "value": None,
                          "binding": evidence.BINDING_UNBOUND, "changed": []},
                    detail=detail,
                )
            blocked = True
            continue
        if resolution.auto_release:
            continue
        detail = (
            f"{key} claimed done but evidence not bound "
            f"(value={resolution.value} binding={resolution.binding})"
        )
        if not _timeline_has_event(
            project_root, EVIDENCE_RECONCILIATION_EVENT, key, detail
        ):
            st.timeline.append(
                EVIDENCE_RECONCILIATION_EVENT, key=key,
                data={
                    "key": key, "claimed": "done", "value": resolution.value,
                    "binding": resolution.binding, "changed": list(resolution.reasons),
                },
                detail=detail,
            )
        blocked = True
    return blocked


def evidence_reconciliation_blocks(
    project_root: pathlib.Path,
    st: ConductorState,
    stage: roadmap.RoadmapStage,
    status_of: dict[str, str],
) -> bool:
    """Public barrier used by :func:`_stage_closure`. Gated on the auto
    subsystem so `off` keeps today's exact control flow (no barrier, no
    event)."""
    if not _auto_mode_active(project_root):
        return False
    return _evidence_reconciliation_lock_held(project_root, st, stage, status_of)


# ── Status (mw status / mw doctor) ──────────────────────────────────────


def conductor_status(project_root: pathlib.Path) -> dict:
    """Read-only conductor snapshot: {running, pid, last_seq, last_ts}.
    ``last_seq``/``last_ts`` are the newest timeline event (the tick
    watermark). Never raises; missing pieces report as None/False."""
    project_root = pathlib.Path(project_root)
    pid = mw_common.check_pid(conductor_pid_file(project_root))
    last_seq: int | None = None
    last_ts: str | None = None
    try:
        events = timeline.query_events(timeline.timeline_path(project_root)).events
        if events:
            last_seq = events[-1]["seq"]
            last_ts = events[-1]["ts"]
    except Exception:  # noqa: BLE001 — status must never raise
        pass
    return {
        "running": pid is not None,
        "pid": pid,
        "last_seq": last_seq,
        "last_ts": last_ts,
    }


# ── Main ──────────────────────────────────────────────────────────────────────


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="autopilot conductor loop")
    parser.add_argument("--project", required=True, help="Project directory")
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=None,
        help="Tick interval in seconds (default: config poll_interval_sec)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run exactly one tick and exit (test entry)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    project_root = pathlib.Path(args.project).resolve()

    # Startup gate: the advance framework must be locatable — every phase
    # transition depends on it.
    try:
        advance.locate_platform_dir(project_root)
    except advance.AdvanceError as exc:
        print(f"[conductor] refusing to start: {exc}", file=sys.stderr)
        return 1

    pid_path = conductor_pid_file(project_root)
    pid_path.parent.mkdir(parents=True, exist_ok=True)
    pid_path.write_text(str(os.getpid()), encoding="utf-8")

    stop = threading.Event()
    if sys.platform != "win32":

        def _on_sigterm(signum: int, frame: object) -> None:  # noqa: ARG001
            stop.set()

        signal.signal(signal.SIGTERM, _on_sigterm)

    tl = timeline.Timeline(timeline.timeline_path(project_root))
    st = ConductorState(tl, goal_mtime_ns(project_root))
    tl.append("goal-snapshot", detail=f"startup baseline mtime_ns={st.goal_baseline}")

    try:
        if args.once:
            # Single-tick test entry: act immediately, no sleep (D-114).
            status = tick(project_root, st)
            print(status)
            return 0
        while not stop.is_set():
            tick(project_root, st)  # act-then-sleep: first tick before any wait
            interval = args.poll_interval
            if interval is None:
                interval = _load_effective_config(project_root)["poll_interval_sec"]
            interval = max(0.1, float(interval))
            deadline = time.monotonic() + interval
            while not stop.is_set() and time.monotonic() < deadline:
                time.sleep(min(0.1, deadline - time.monotonic()))
        return 0
    except KeyboardInterrupt:
        return 0
    finally:
        try:
            pid_path.unlink()
        except FileNotFoundError:
            pass


if __name__ == "__main__":
    sys.exit(main())
