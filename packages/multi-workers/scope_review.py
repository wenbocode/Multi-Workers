"""Fail-closed admission for SDD keys with a spec_goal scope contract."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path

import mw_common
from pm_state import atomic_write

REVIEW_FILE = "scope-review.json"
SPEC_GOAL_CONFIG_FILE = "spec-goal.json"
KEY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
ANCHOR = re.compile(r"(?:AC|FLOW)-\d+")


def spec_goal_enabled(key_dir: Path) -> bool:
    """Per-key spec_goal toggle (.agenticdoc/<key>/spec-goal.json); default OFF."""
    cfg = key_dir / SPEC_GOAL_CONFIG_FILE
    try:
        if cfg.resolve() != cfg or not cfg.is_file():
            return False
        data = json.loads(cfg.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("enabled") is True


def read(path: Path) -> str:
    if path.resolve() != path:
        raise ValueError(f"{path.name}: expected a key-local file")
    try:
        return path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return ""


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def visible(markdown: str) -> str:
    lines = []
    fence = ""
    for line in re.sub(r"<!--[\s\S]*?(?:-->|$)", "", markdown).splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence:
            if marker and marker[1].startswith(fence) and line.strip() == marker[1]:
                fence = ""
        elif marker:
            fence = marker[1]
        else:
            lines.append(line)
    return "\n".join(lines)


def section(text: str, level: int, heading: str) -> str | None:
    match = re.search(rf"^ {{0,3}}#{{{level}}}[ \t]+{heading}[ \t]*#*[ \t]*$", text, re.M)
    if match is None:
        return None
    content = text[match.end():]
    return re.split(rf"^ {{0,3}}#{{1,{level}}}[ \t]+", content, maxsplit=1, flags=re.M)[0].strip()


def approved(review: object, label: str, anchors: set[str]) -> dict:
    if not isinstance(review, dict) or review.get("verdict") != "approve":
        raise ValueError(f"{label}: scope review approval required")
    ref = review.get("anchor")
    if not isinstance(ref, str) or ref not in anchors:
        raise ValueError(f"{label}: scope review must cite an existing AC or necessary FLOW")
    if any(not isinstance(review.get(field), str) or not review[field].strip()
           for field in ("entry", "failure", "minimum")):
        raise ValueError(f"{label}: scope review must state the real entry, failure if omitted and minimum work")
    return review


class Scope:
    def __init__(self, key_dir: Path):
        self.key_dir = key_dir
        self.reviews: dict | None = None
        self.task_anchors: dict[str, set[str]] = {}
        if KEY.fullmatch(key_dir.name) is None or key_dir.name.endswith("."):
            raise ValueError("invalid key for scope review")
        if not spec_goal_enabled(key_dir):
            return
        spec = visible(read(key_dir / "spec.md"))
        alignment = section(spec, 2, r"(?:§0(?:[ \t]+[^\n]*)?|(?i:Goal Alignment))")
        goal = section(alignment or "", 3, "spec_goal") or ""
        file = key_dir / REVIEW_FILE
        if alignment is None and not file.exists():
            return
        lines = goal.splitlines()
        if (len(lines) != 2 or lines[0] != f"Goal ID: {key_dir.name}/GOAL-01"
                or not lines[1].startswith("目标: ") or not lines[1][len("目标: "):].strip()
                or len(goal) > 400):
            raise ValueError("spec_goal requires concise Goal ID and 目标 (<=400 chars)")
        if "[NEEDS-CONFIRMATION]" in goal:
            raise ValueError("resolve spec_goal clarification before proceeding")
        self.plan = read(key_dir / "plan.md")
        goal_hash, plan_hash = sha(goal), sha(self.plan)
        reviews = json.loads(read(file) or "{}")
        if (not isinstance(reviews, dict) or reviews.get("goal_sha256") != goal_hash
                or reviews.get("plan_sha256") != plan_hash):
            raise ValueError(f"{REVIEW_FILE}: review current goal_sha256={goal_hash} and plan_sha256={plan_hash}")
        design = visible(read(key_dir / "design.md"))
        paths = section(design, 3, "必要功能路径") or ""
        self.anchors = set(re.findall(
            r"^[ \t]*(?:\|\s*|[-*+]\s+|#{1,6}\s+)?`?(AC-\d+)`?(?=[ \t]*[|:：]|[ \t]|$)", spec, re.M,
        ))
        self.anchors.update(re.findall(r"^\s*\|\s*`?(FLOW-\d+)\b", paths, re.M))
        self.reviews = reviews

    def review(self, group: str, name: str, value: str | None = None) -> dict:
        items = self.reviews.get(group) if self.reviews is not None else None
        item = items.get(name) if isinstance(items, dict) else None
        label = f"{group}/{name}" + (f" (sha256={value})" if value is not None else "")
        item = approved(item, label, self.anchors)
        if value is not None and item.get("sha256") != value:
            action = ""
            if group == "cards":
                # mw-card-freeze-repair-chain: an edited card has one concrete
                # repair step, not just a stale-hash diagnosis. The command only
                # refreshes this card's sha256; the anchor and the approval stay.
                project = self.key_dir.parent.parent
                action = (
                    f"; after re-checking the edited card against the same anchor run "
                    f"`mw scope-review --project {project} --key {self.key_dir.name} "
                    f"--approve-card {name}` (current sha256={value})"
                )
            raise ValueError(f"{label}: reviewed content changed{action}")
        return item

    def check_plan(self) -> None:
        if self.reviews is None:
            return
        plan = visible(self.plan)
        roster = section(plan, 2, "保留任务")
        coverage = section(plan, 2, "闭环覆盖") or ""
        if not roster:
            raise ValueError("missing 保留任务 for scope review")
        task_anchors = {}
        for line in roster.splitlines():
            row = re.match(r"^\s*\|\s*`?([\w.-]+)`?\s*\|", line)
            if not row or row[1] in {"任务", "ID", "Task"} or set(row[1]) == {"-"}:
                continue
            name = row[1]
            review = self.review("plan", name)
            matching = {
                match[1] for line in coverage.splitlines()
                if (match := re.match(r"^\s*\|\s*`?((?:AC|FLOW)-\d+)`?\s*\|([^|]+)\|", line))
                and name in {part.strip(" `") for part in match[2].split(",")}
            }
            if review["anchor"] not in matching:
                raise ValueError(f"plan/{name}: scope anchor must map to this task in 闭环覆盖")
            task_anchors[Path(name).stem.casefold().removeprefix("t-")] = matching
        if not task_anchors:
            raise ValueError("scope review requires at least one retained task")
        self.task_anchors = task_anchors

    def check_card(self, ref: str, pin: str | None) -> dict:
        if not re.fullmatch(r"tasks/(?:[\w.-]+/)*[\w.-]+\.md", ref) or any(
            part in {".", ".."} for part in ref.split("/")
        ):
            raise ValueError("scope review requires a task card under tasks/")
        card = self.key_dir / ref
        exact = mw_common.sha256_eol_normalized(card) if card.resolve() == card else ""
        if not exact or (pin and pin != exact):
            raise ValueError(f"{ref}: card is unavailable or changed")
        return self.review("cards", ref, exact)


def plan_refusal(key_dir: Path) -> str | None:
    try:
        Scope(key_dir).check_plan()
    except (OSError, ValueError) as exc:
        return f"scope-review: {exc}"
    return None


def refresh_card(key_dir: Path, ref: str) -> str:
    """Record the current hash of an ALREADY APPROVED card (mw-card-freeze-repair-chain).

    The review itself is never created or changed here: `approved()` must still
    accept the existing item, and a stale goal/plan hash stops the whole write.
    Only `cards[ref]["sha256"]` moves; every other field keeps its value.
    Returns the human-readable old -> new hash line.
    """
    if not re.fullmatch(r"tasks/(?:[\w.-]+/)*[\w.-]+\.md", ref) or any(
        part in {".", ".."} for part in ref.split("/")
    ):
        raise ValueError("scope review requires a task card under tasks/")
    file = key_dir / REVIEW_FILE
    if not file.is_file() or file.resolve() != file:
        raise ValueError(f"{REVIEW_FILE}: no current scope review for this key")
    lock = file.with_suffix(".lock")
    try:
        fd = mw_common.acquire_lock(lock, deadline_s=5, delete_on_close=os.name == "nt")
    except RuntimeError as exc:
        raise ValueError(f"{REVIEW_FILE}: card refresh is busy; retry after the current refresh") from exc
    try:
        return _refresh_card(key_dir, ref, file)
    finally:
        if fd is None:
            mw_common.release_lock(lock)
        else:
            os.close(fd)


def _refresh_card(key_dir: Path, ref: str, file: Path) -> str:
    before = file.read_bytes()
    scope = Scope(key_dir)  # goal/plan hashes are re-checked before any write
    if scope.reviews is None:
        raise ValueError(f"{REVIEW_FILE}: no current scope review for this key")
    cards = scope.reviews.get("cards")
    item = approved(
        cards.get(ref) if isinstance(cards, dict) else None, f"cards/{ref}", scope.anchors
    )
    card = key_dir / ref
    # Same fail-closed path rule as Scope.check_card(): never pin the hash of a
    # symlink/redirect whose resolved path is not this card.
    if card.resolve() != card:
        raise ValueError(f"{ref}: card is unavailable or changed")
    try:
        exact = mw_common.sha256_eol_normalized(card)
    except OSError as exc:
        raise ValueError(f"{ref}: card is unavailable ({exc})") from exc
    old = item.get("sha256")
    if old == exact:
        return f"{ref}: sha256 is already current ({exact})"
    updated = {**scope.reviews, "cards": {**cards, ref: {**item, "sha256": exact}}}
    raw = (json.dumps(updated, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    atomic_write(file, raw, expected=before)
    return f"{ref}: sha256 {old} -> {exact}"


if __name__ == "__main__":
    import sys

    parser = argparse.ArgumentParser()
    parser.add_argument("project", type=Path)
    parser.add_argument("key")
    parser.add_argument("--advance", action="store_true", help="run the checked PLAN → TASKS transition")
    parser.add_argument("--approve-card", metavar="REF",
                        help="refresh the frozen sha256 of one approved tasks/<card>.md")
    args = parser.parse_args()
    if KEY.fullmatch(args.key) is None or args.key.endswith("."):
        parser.error("invalid key")
    key_dir = args.project.resolve() / ".agenticdoc" / args.key
    if args.advance:
        from autopilot.advance import advance

        code, out, err = advance(args.key, "tasks", args.project.resolve())
        sys.stdout.write(out)
        sys.stderr.write(err)
        sys.exit(code)
    if args.approve_card:
        try:
            print(refresh_card(key_dir, args.approve_card))
            sys.exit(0)
        except (OSError, ValueError) as exc:
            parser.exit(1, f"scope-review: {exc}\n")
    if refusal := plan_refusal(key_dir):
        parser.exit(1, refusal + "\n")
