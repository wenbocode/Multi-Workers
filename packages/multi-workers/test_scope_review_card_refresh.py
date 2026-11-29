"""mw-card-freeze-repair-chain: one-command repair for an edited frozen card.

The `t43` fixture is the same real spec_goal / scope-review.json / dispatch
fixture `test_scope_review.py` uses, so the refusal and the repair are exercised
through the real admission path, not a mock of the hash check.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import pathlib
import subprocess
import sys
from threading import Event

import pytest

import mw_common
import scope_review
from autopilot import dispatch
from test_scope_review import EXTRA, FIX, card, t43, write  # noqa: F401 (pytest fixture)

PACKAGE_DIR = pathlib.Path(__file__).resolve().parent
MW = PACKAGE_DIR / "mw.py"
REF = "tasks/T-fix.md"


def send(key: pathlib.Path, stem: str = "T-fix"):
    project = key.parents[1]
    return dispatch.dispatch(
        project, key.name, stem, "phase-writer", "deliver",
        loop=f"exec:{key.name}:{stem}", attempt=1,
    )


def ledger(key: pathlib.Path) -> dict:
    return json.loads(scope_review.read(key / scope_review.REVIEW_FILE))


def cli(project: pathlib.Path, key: pathlib.Path, ref: str = REF) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(MW), "scope-review", "--project", str(project),
         "--key", key.name, "--approve-card", ref],
        cwd=str(PACKAGE_DIR), capture_output=True, text=True, check=False,
    )


def edited(key: pathlib.Path) -> tuple[str, str]:
    old = ledger(key)["cards"][REF]["sha256"]
    write(key / "tasks/T-fix.md", card(FIX + "，并" + EXTRA))
    return old, mw_common.sha256_eol_normalized(key / "tasks/T-fix.md")


def test_hash_mismatch_names_the_refresh_command(t43):
    key, _ = t43
    _, new = edited(key)
    refused = send(key)
    assert not refused.ok
    assert "reviewed content changed" in refused.reason
    assert "mw scope-review --project" in refused.reason
    assert f"--key {key.name} --approve-card {REF}" in refused.reason
    assert f"current sha256={new}" in refused.reason
    assert not (key / "workers").exists()


def test_refresh_updates_only_the_card_hash_and_lets_dispatch_through(t43):
    key, original = t43
    old, new = edited(key)
    assert scope_review.refresh_card(key, REF) == f"{REF}: sha256 {old} -> {new}"
    now = ledger(key)
    assert now["cards"][REF]["sha256"] == new
    assert {k: v for k, v in now.items() if k != "cards"} == {
        k: v for k, v in original.items() if k != "cards"
    }
    assert set(now["cards"]) == set(original["cards"])
    for name, row in now["cards"].items():
        assert {k: v for k, v in row.items() if k != "sha256"} == {
            k: v for k, v in original["cards"][name].items() if k != "sha256"
        }
    assert send(key).ok


def test_refresh_refuses_without_an_existing_approval(t43):
    key, _ = t43
    _, _ = edited(key)
    rows = ledger(key)
    del rows["cards"][REF]
    write(key / scope_review.REVIEW_FILE, json.dumps(rows))
    before = (key / scope_review.REVIEW_FILE).read_bytes()
    with pytest.raises(ValueError, match="scope review approval required"):
        scope_review.refresh_card(key, REF)
    assert (key / scope_review.REVIEW_FILE).read_bytes() == before


@pytest.mark.parametrize("ref", ["specs/T-fix.md", "../tasks/T-fix.md", "tasks/../../T-fix.md", "tasks/missing.md"])
def test_refresh_refuses_bad_refs_without_writing(t43, ref: str):
    key, _ = t43
    _, _ = edited(key)
    before = (key / scope_review.REVIEW_FILE).read_bytes()
    with pytest.raises(ValueError):
        scope_review.refresh_card(key, ref)
    assert (key / scope_review.REVIEW_FILE).read_bytes() == before


@pytest.mark.parametrize("stale", ["goal", "plan"])
def test_refresh_refuses_a_stale_goal_or_plan_without_writing(t43, stale: str):
    key, _ = t43
    _, _ = edited(key)
    if stale == "goal":
        write(key / "spec.md", scope_review.read(key / "spec.md").replace("正控复验通过", "无需复验"))
    else:
        write(key / "plan.md", scope_review.read(key / "plan.md").replace(FIX, EXTRA))
    before = (key / scope_review.REVIEW_FILE).read_bytes()
    with pytest.raises(ValueError, match="review current goal_sha256|plan_sha256"):
        scope_review.refresh_card(key, REF)
    assert (key / scope_review.REVIEW_FILE).read_bytes() == before


def test_refresh_refuses_a_symlinked_card_without_writing(t43):
    key, _ = t43
    edited(key)
    card_path = key / "tasks/T-fix.md"
    outside = key.parent / "outside-card.md"
    write(outside, card(FIX + "，并" + EXTRA + " (outside)"))
    card_path.unlink()
    try:
        card_path.symlink_to(outside)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlink unavailable on this host: {exc}")
    before = (key / scope_review.REVIEW_FILE).read_bytes()
    with pytest.raises(ValueError, match="card is unavailable or changed"):
        scope_review.refresh_card(key, REF)
    assert (key / scope_review.REVIEW_FILE).read_bytes() == before


def test_refresh_is_idempotent(t43):
    key, _ = t43
    _, new = edited(key)
    assert scope_review.refresh_card(key, REF).endswith(new)
    before = (key / scope_review.REVIEW_FILE).read_bytes()
    assert "sha256 is already current" in scope_review.refresh_card(key, REF)
    assert (key / scope_review.REVIEW_FILE).read_bytes() == before


def test_parallel_refresh_keeps_both_cards_and_publishes_complete_json(t43, monkeypatch):
    key, original = t43
    second = "tasks/T-other.md"
    original["cards"][second] = dict(original["cards"][REF])
    write(key / scope_review.REVIEW_FILE, json.dumps(original))
    edited(key)
    write(key / second, card(FIX + " other"))
    entered, resume = Event(), Event()
    save = scope_review.atomic_write

    def pause_first(file, raw, *, expected):
        if json.loads(raw)["cards"][second]["sha256"] == original["cards"][second]["sha256"]:
            entered.set()
            assert resume.wait(5)
        save(file, raw, expected=expected)

    monkeypatch.setattr(scope_review, "atomic_write", pause_first)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(scope_review.refresh_card, key, REF)
        try:
            assert entered.wait(5)
            other = pool.submit(scope_review.refresh_card, key, second)
            assert ledger(key) == original
        finally:
            resume.set()
        assert first.result(timeout=10).startswith(REF)
        assert other.result(timeout=10).startswith(second)
    for ref in (REF, second):
        assert ledger(key)["cards"][ref]["sha256"] == mw_common.sha256_eol_normalized(key / ref)


def test_cli_refreshes_one_card_and_refuses_a_bad_ref(t43):
    key, _ = t43
    project = key.parents[1]
    old, new = edited(key)
    ok = cli(project, key)
    assert ok.returncode == 0, ok.stderr
    assert f"sha256 {old} -> {new}" in ok.stdout
    assert send(key).ok

    before = (key / scope_review.REVIEW_FILE).read_bytes()
    refused = cli(project, key, "tasks/missing.md")
    assert refused.returncode == 1
    assert "scope-review:" in refused.stderr
    assert (key / scope_review.REVIEW_FILE).read_bytes() == before
