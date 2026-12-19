"""0-token deterministic key development digest (`.agenticdoc/<key>/dev-summary.md`).

Aggregates worker queue rows, run metadata, `trace.log` keyword facts, replan
retry/failure tickets, and best-effort `usage.py` token stats into a compact
Markdown summary for PM and high-intelligence inspection.
"""
from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any

import mw_common

try:
    import usage as mw_usage
except Exception:  # pragma: no cover - optional import fail-soft
    mw_usage = None  # type: ignore[assignment]

SUMMARY_FILENAME = "dev-summary.md"

_WRITE_FILE_RE = re.compile(r"^\[WRITE_FILE\][ \t]+path=(.+?)[ \t]*$")
_WRITE_UNRESOLVED_RE = re.compile(r"^\[WRITE_UNRESOLVED\][ \t]+(.+)$")
_CLAIMS_RE = re.compile(
    r"^\[CLAIMS\]\s+(?:\S+\s+)?claims=(\d+)\s+closed=(\d+)\s+partial=(\d+)\s+unverified=(\d+)\s+fetches=(\d+)"
)
_END_RE = re.compile(r"^\[END\]\s+\S+\s+exit=(\d+)(?:\s+elapsed=(\S+))?(?:\s+tools=(\d+))?")


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


def _format_tokens(value: int | None) -> str:
    if value is None:
        return "-"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if value >= 1_000:
        return f"{value / 1_000:.1f}k"
    return str(value)


def _format_wall(seconds: float | None, fallback: str | None = None) -> str:
    if seconds is None:
        return fallback or "-"
    total = max(0, int(round(seconds)))
    if total >= 3600:
        return f"{total // 3600}h{(total % 3600) // 60:02d}m"
    if total >= 60:
        return f"{total // 60}m{total % 60:02d}s"
    return f"{total}s"


def _scan_trace(trace_path: Path, project_dir: Path) -> dict[str, Any]:
    changed: list[str] = []
    seen_changed: set[str] = set()
    unresolved = 0
    tool_errs = 0
    errors = 0
    timeouts = 0
    claims: dict[str, int] | None = None
    end_exit: int | None = None
    end_elapsed: str | None = None
    end_tools: int | None = None
    if not trace_path.is_file():
        return {
            "changed_files": changed,
            "unresolved": unresolved,
            "tool_errs": tool_errs,
            "errors": errors,
            "timeouts": timeouts,
            "claims": claims,
            "exit": end_exit,
            "elapsed": end_elapsed,
            "tools": end_tools,
        }
    root_resolved = project_dir.resolve()
    try:
        with trace_path.open("r", encoding="utf-8", errors="replace") as handle:
            for raw in handle:
                line = raw.strip()
                if not line:
                    continue
                m_write = _WRITE_FILE_RE.match(line)
                if m_write:
                    raw_path = m_write.group(1).strip()
                    norm = raw_path.replace("\\", "/")
                    try:
                        resolved = Path(raw_path).resolve() if Path(raw_path).is_absolute() else (root_resolved / raw_path).resolve()
                        if resolved.is_relative_to(root_resolved):
                            norm = resolved.relative_to(root_resolved).as_posix()
                    except OSError:
                        pass
                    if ".agenticdoc" not in norm.split("/") and norm not in seen_changed:
                        seen_changed.add(norm)
                        changed.append(norm)
                    continue
                if _WRITE_UNRESOLVED_RE.match(line):
                    unresolved += 1
                    continue
                m_claims = _CLAIMS_RE.match(line)
                if m_claims:
                    claims = {
                        "claims": int(m_claims.group(1)),
                        "closed": int(m_claims.group(2)),
                        "partial": int(m_claims.group(3)),
                        "unverified": int(m_claims.group(4)),
                        "fetches": int(m_claims.group(5)),
                    }
                    continue
                m_end = _END_RE.match(line)
                if m_end:
                    end_exit = int(m_end.group(1))
                    end_elapsed = m_end.group(2)
                    end_tools = int(m_end.group(3)) if m_end.group(3) is not None else None
                    continue
                if line.startswith("[TOOL_ERR]"):
                    tool_errs += 1
                elif line.startswith("[ERROR]"):
                    errors += 1
                elif line.startswith("[TIMEOUT]"):
                    timeouts += 1
    except OSError:
        pass
    return {
        "changed_files": changed,
        "unresolved": unresolved,
        "tool_errs": tool_errs,
        "errors": errors,
        "timeouts": timeouts,
        "claims": claims,
        "exit": end_exit,
        "elapsed": end_elapsed,
        "tools": end_tools,
    }


def _replan_map(key_dir: Path) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    replan_dir = key_dir / "evidence" / "replan"
    if not replan_dir.is_dir():
        return result
    for path in sorted(replan_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        source = data.get("source") if isinstance(data, dict) else None
        task = source.get("task") if isinstance(source, dict) else None
        if not isinstance(task, str) or not task:
            continue
        entry = result.setdefault(task, {"retries": 0, "categories": [], "open": False})
        in_card = data.get("in_card_retry")
        if isinstance(in_card, dict) and isinstance(in_card.get("attempt"), int):
            entry["retries"] = max(entry["retries"], in_card["attempt"])
        cat = source.get("category")
        if isinstance(cat, str) and cat and cat not in entry["categories"]:
            entry["categories"].append(cat)
        state = data.get("state")
        action = (data.get("plan") or {}).get("action") if isinstance(data.get("plan"), dict) else None
        if state != "applied" or action == "escalate":
            entry["open"] = True
    return result


def _usage_by_task(project_dir: Path, key: str) -> dict[str, dict[str, Any]]:
    if mw_usage is None:
        return {}
    try:
        report = mw_usage.query_stats(
            since=mw_usage.parse_since("all"),
            filters={"key": key, "project": str(project_dir)},
        )
    except Exception:  # noqa: BLE001 — usage join is strictly best-effort
        return {}
    by_task: dict[str, dict[str, Any]] = {}
    for run in report.get("runs") or []:
        task_key = run.get("task_key")
        if not isinstance(task_key, str) or not task_key:
            continue
        prev = by_task.get(task_key)
        tokens = run.get("tokens") if isinstance(run.get("tokens"), dict) else {}
        if prev is None:
            by_task[task_key] = {
                "calls": run.get("calls"),
                "wall_s": run.get("wall_s"),
                "input": tokens.get("input"),
                "cache_read": tokens.get("cache_read"),
                "output": tokens.get("output"),
            }
        else:
            if isinstance(run.get("calls"), int):
                prev["calls"] = (prev["calls"] or 0) + run["calls"]
            if isinstance(run.get("wall_s"), (int, float)):
                prev["wall_s"] = (prev["wall_s"] or 0.0) + float(run["wall_s"])
            for field in ("input", "cache_read", "output"):
                val = tokens.get(field)
                if isinstance(val, int):
                    prev[field] = (prev[field] or 0) + val
    return by_task


def _read_run_json(task_dir: Path) -> dict[str, Any]:
    run_file = task_dir / "run.json"
    if not run_file.is_file():
        return {}
    try:
        data = json.loads(run_file.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _elapsed_from_run(run: dict[str, Any]) -> float | None:
    start_raw, end_raw = run.get("started_at"), run.get("ended_at")
    if not isinstance(start_raw, str) or not isinstance(end_raw, str):
        return None
    try:
        start = datetime.datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
        end = datetime.datetime.fromisoformat(end_raw.replace("Z", "+00:00"))
        return max(0.0, (end - start).total_seconds())
    except ValueError:
        return None


def refresh_dev_summary(project_dir: Path, key: str) -> Path | None:
    """Deterministically rebuild `.agenticdoc/<key>/dev-summary.md` (0 LLM tokens)."""
    project_dir = Path(project_dir).resolve()
    key = (key or "").strip()
    if not key or key.startswith("_") or key.startswith("."):
        return None
    key_dir = project_dir / ".agenticdoc" / key
    if not key_dir.is_dir():
        return None

    rows = [
        row
        for row in mw_common.parse_workers_file(mw_common.workers_path(project_dir))
        if (mw_common.worker_owner_key(row) or "").casefold() == key.casefold()
    ]
    replans = _replan_map(key_dir)
    usage_map = _usage_by_task(project_dir, key)

    done_count = sum(1 for r in rows if r.get("status") == "done")
    failed_count = sum(1 for r in rows if r.get("status") in {"failed", "lost", "needs-clarification"})
    live_count = sum(1 for r in rows if r.get("status") in {"pending", "running"})
    total_retries = sum(int(item.get("retries", 0)) for item in replans.values())

    anomalies: list[str] = []
    table_lines = [
        "| Task | Type | Status | Wall | Calls | Tokens (in/cacheR/out) | Retries | Changed Files | Notes |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]

    for row in rows:
        task_key = row["task_key"]
        task_dir = key_dir / "workers" / task_key
        run = _read_run_json(task_dir)
        trace = _scan_trace(task_dir / "trace.log", project_dir)
        task_md = (task_dir / "task.md").read_text(encoding="utf-8-sig") if (task_dir / "task.md").is_file() else ""
        task_type = mw_common.read_task_header_scalar(task_md, "type") or "-"
        status = row.get("status") or "-"
        u = usage_map.get(task_key, {})
        wall_s = u.get("wall_s") if u.get("wall_s") is not None else _elapsed_from_run(run)
        wall_str = _format_wall(wall_s, trace["elapsed"])
        calls_str = str(u["calls"]) if isinstance(u.get("calls"), int) else (str(trace["tools"]) if trace["tools"] is not None else "-")
        tok_str = f"{_format_tokens(u.get('input'))}/{_format_tokens(u.get('cache_read'))}/{_format_tokens(u.get('output'))}"
        rep = replans.get(task_key, {})
        retries = int(rep.get("retries", 0))
        changed = trace["changed_files"]
        changed_str = ", ".join(changed[:3]) + (f" (+{len(changed) - 3})" if len(changed) > 3 else "") if changed else "-"

        notes: list[str] = []
        if rep.get("categories"):
            notes.extend(rep["categories"])
        if trace["unresolved"]:
            notes.append(f"write_unresolved={trace['unresolved']}")
        if trace["claims"] and (trace["claims"]["unverified"] or trace["claims"]["partial"]):
            notes.append(f"claims_open={trace['claims']['unverified']}+{trace['claims']['partial']}")
        if trace["errors"] or trace["timeouts"]:
            notes.append(f"err={trace['errors']}/to={trace['timeouts']}")
        elif trace["tool_errs"]:
            notes.append(f"tool_err={trace['tool_errs']}")
        notes_str = "; ".join(notes) if notes else "-"

        table_lines.append(
            f"| {task_key} | {task_type} | {status} | {wall_str} | {calls_str} | {tok_str} | {retries} | {changed_str} | {notes_str} |"
        )

        if status in {"failed", "lost", "needs-clarification"} or retries > 0 or trace["unresolved"] or trace["errors"] or trace["timeouts"] or (
            trace["claims"] and (trace["claims"]["unverified"] or trace["claims"]["partial"])
        ):
            anomalies.append(
                f"- `{task_key}` ({status}, retries={retries}): {notes_str} — `.agenticdoc/{key}/workers/{task_key}/output.md`"
            )

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    parts = [
        f"# Dev Summary: {key}",
        "",
        f"- Updated: {now_iso}",
        f"- Tasks: total={len(rows)} | done={done_count} | live={live_count} | abnormal={failed_count} | retries={total_retries}",
        "",
        "## Anomalies",
        "",
        *(anomalies if anomalies else ["- 无"]),
        "",
        "## Tasks",
        "",
        *table_lines,
        "",
    ]
    target = key_dir / SUMMARY_FILENAME
    _atomic_write_text(target, "\n".join(parts))
    return target


def collect_terminal_best_effort(project_dir: Path, row: dict[str, Any]) -> None:
    """Fail-soft launcher hook: refresh key dev-summary.md on any terminal worker."""
    try:
        owner = mw_common.worker_owner_key(row)
        if owner:
            refresh_dev_summary(project_dir, owner)
    except Exception as exc:  # noqa: BLE001 — never disrupt launcher poll loop
        print(f"[dev-summary] refresh deferred for {row.get('task_key')}: {exc}", file=sys.stderr, flush=True)
