"""Exercise dual skill installation through the real mw target and partition CLI."""

import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

import dual_skills


@pytest.fixture
def roots(tmp_path):
    control, game, engine = (tmp_path / name for name in ("control", "game", "engine"))
    for root in (control, game, engine):
        root.mkdir()
    return control, game, engine


def _cli(control, command, action, *args, expected=0):
    env = os.environ.copy()
    for name in ("MW_TARGET_GAME", "MW_TARGET_ENGINE", "MW_PARTITION_PARENT", "MW_PARTITION_ROOT"):
        env.pop(name, None)
    result = subprocess.run(
        [sys.executable, "-B", str(Path(__file__).with_name("mw.py")), command, action,
         "--project", str(control), *map(str, args)],
        capture_output=True, text=True, encoding="utf-8", env={**env, "PYTHONIOENCODING": "utf-8"},
    )
    assert result.returncode == expected, result.stdout + result.stderr
    return result


def _assert_payload(project):
    for path in dual_skills.SOURCE.rglob("*"):
        if path.is_file():
            installed = project / dual_skills.SLOT / path.relative_to(dual_skills.SOURCE)
            assert installed.read_bytes() == path.read_bytes()


def test_target_lifecycle_installs_only_active_roots(roots):
    control, game, engine = roots
    (control / ".agenticdoc").mkdir()
    (control / ".agenticdoc" / "target.yml").write_text("active: single\n", encoding="utf-8")
    _cli(control, "target", "skills-sync")
    assert not (control / ".agents").exists()
    _cli(control, "target", "set", "--game", game, "--engine", engine)
    for project in (control, game):
        _assert_payload(project)
    assert not list(engine.iterdir())

    installed = game / dual_skills.SLOT / "SKILL.md"
    first_mtime = installed.stat().st_mtime_ns
    _cli(control, "target", "skills-sync")
    assert installed.stat().st_mtime_ns == first_mtime

    _cli(control, "target", "off")
    assert not any((project / dual_skills.SLOT).exists() for project in (control, game))
    _cli(control, "target", "on")
    for project in (control, game):
        _assert_payload(project)
    _cli(control, "target", "clear")
    assert not any((project / dual_skills.SLOT).exists() for project in (control, game))


def test_control_scope_removes_existing_game_copy_and_stays_control_only(roots):
    control, game, _ = roots
    _cli(control, "target", "set", "--game", game)
    _assert_payload(game)
    preferences = control / ".agenticdoc" / "dual-skills.json"
    preferences.write_text('{"ue-editor-ui": "control"}\n', encoding="utf-8")

    for _ in range(2):
        _cli(control, "target", "skills-sync")
        _assert_payload(control)
        assert not (game / dual_skills.SLOT).exists()

    preferences.write_text('{"ue-editor-ui": "both"}\n', encoding="utf-8")
    _cli(control, "target", "skills-sync")
    _assert_payload(game)

    custom = game / dual_skills.SLOT / "SKILL.md"
    custom.write_text("Project adaptation", encoding="utf-8")
    preferences.write_text('{"ue-editor-ui": "control"}\n', encoding="utf-8")
    _cli(control, "target", "skills-sync")
    assert custom.read_text(encoding="utf-8") == "Project adaptation"


def test_invalid_scope_preserves_both_copies(roots):
    control, game, _ = roots
    _cli(control, "target", "set", "--game", game)
    preferences = control / ".agenticdoc" / "dual-skills.json"
    preferences.write_text('{"ue-editor-ui": "game"}\n', encoding="utf-8")
    result = _cli(control, "target", "skills-sync", expected=1)
    assert "must be 'control' or 'both'" in result.stderr
    for project in (control, game):
        _assert_payload(project)


def test_control_scope_does_not_remove_copy_from_current_engine_root(roots):
    control, game, new_game = roots
    _cli(control, "target", "set", "--game", game)
    preferences = control / ".agenticdoc" / "dual-skills.json"
    preferences.write_text('{"ue-editor-ui": "control"}\n', encoding="utf-8")
    result = _cli(control, "target", "set", "--game", new_game, "--engine", game, expected=1)
    assert "skill slot overlaps the engine root" in result.stderr
    _assert_payload(game)
    assert not (new_game / dual_skills.SLOT).exists()


def test_retarget_and_switch_to_partition_preserve_project_changes(roots, tmp_path):
    control, game, engine = roots
    _cli(control, "target", "set", "--game", game)
    custom = control / dual_skills.SLOT / "SKILL.md"
    custom.write_text("Project adaptation", encoding="utf-8")
    new_game = tmp_path / "new-game"
    partition = tmp_path / "partition"
    new_game.mkdir()
    partition.mkdir()
    _cli(control, "target", "set", "--game", new_game)
    assert not (game / dual_skills.SLOT).exists()
    _assert_payload(new_game)
    _cli(control, "partition", "set", "--parent", engine, "--partition", partition)
    assert custom.read_text(encoding="utf-8") == "Project adaptation"
    assert not (new_game / dual_skills.SLOT).exists()
    assert not (partition / ".agents").exists()


def test_blocked_install_retries_and_preserves_custom_skill(roots):
    control, game, _ = roots
    blocked = game / dual_skills.SLOT
    blocked.parent.mkdir(parents=True)
    blocked.write_text("owned by the project", encoding="utf-8")
    result = _cli(control, "target", "set", "--game", game, expected=1)
    assert "skill slot is occupied" in result.stderr
    assert blocked.read_text(encoding="utf-8") == "owned by the project"
    blocked.unlink()
    blocked.mkdir()
    custom = blocked / "SKILL.md"
    custom.write_text("project skill", encoding="utf-8")
    _cli(control, "target", "skills-sync")
    _assert_payload(control)
    _cli(control, "target", "clear")
    assert custom.read_text(encoding="utf-8") == "project skill"


def test_sync_can_upgrade_unchanged_release_copy(roots, tmp_path, monkeypatch):
    control, game, _ = roots
    _cli(control, "target", "set", "--game", game)
    new_release = tmp_path / "new-release"
    shutil.copytree(dual_skills.SOURCE, new_release)
    new_skill = new_release / "SKILL.md"
    new_skill.write_bytes(new_skill.read_bytes() + b"\nNew release.\n")
    monkeypatch.setattr(dual_skills, "SOURCE", new_release)
    for name in ("MW_TARGET_GAME", "MW_TARGET_ENGINE", "MW_PARTITION_PARENT", "MW_PARTITION_ROOT"):
        monkeypatch.delenv(name, raising=False)
    assert dual_skills.sync(control) == 0
    for project in (control, game):
        _assert_payload(project)


def test_two_control_roots_skip_foreign_owned_slots_without_blocking_other_skills(roots, tmp_path):
    control, game, _ = roots
    other_control = tmp_path / "other-control"
    other_control.mkdir()
    verify_slot = Path(".agents", "skills", "ue-dual-verify")
    verify_src = dual_skills.SKILLS_ROOT / "ue-dual-verify" / "SKILL.md"

    # First control root owns only ue-editor-ui in game (ue-dual-verify is control-only).
    (control / ".agenticdoc").mkdir()
    (control / ".agenticdoc" / "dual-skills.json").write_text('{"ue-dual-verify": "control"}\n', encoding="utf-8")
    _cli(control, "target", "set", "--game", game)
    _assert_payload(game)
    assert not (game / verify_slot).exists()

    # Second control root skips the foreign-owned ue-editor-ui slot in game,
    # still installs its own control copies and the unoccupied ue-dual-verify slot in game.
    result = _cli(other_control, "target", "set", "--game", game)
    assert f"skipping {game / dual_skills.SLOT} (managed by {control})" in result.stdout
    _assert_payload(other_control)
    assert (other_control / verify_slot / "SKILL.md").read_bytes() == verify_src.read_bytes()
    assert (game / verify_slot / "SKILL.md").read_bytes() == verify_src.read_bytes()
    assert dual_skills._management_record(game / dual_skills.SLOT).get("owner") == str(control)
    assert dual_skills._management_record(game / verify_slot).get("owner") == str(other_control)

    # Clearing second control root removes only its own copies and preserves first control root's game copy.
    _cli(other_control, "target", "clear")
    assert not (other_control / dual_skills.SLOT).exists()
    assert not (other_control / verify_slot).exists()
    assert not (game / verify_slot).exists()
    _assert_payload(game)

    _cli(control, "target", "clear")
    assert not (game / dual_skills.SLOT).exists()


def test_same_owner_normalizes_path_format(tmp_path):
    owner = tmp_path / "Gaze"
    assert dual_skills._same_owner(str(owner), str(owner / "." ))
    if os.name == "nt":
        assert dual_skills._same_owner(str(owner).replace("\\", "/"), str(owner).lower())
    assert not dual_skills._same_owner(str(owner), str(tmp_path / "Other"))


def test_ue_dual_verify_skill_syncs_and_honors_per_skill_scope(roots):
    control, game, engine = roots
    verify_slot = Path(".agents", "skills", "ue-dual-verify")
    verify_src = dual_skills.SKILLS_ROOT / "ue-dual-verify" / "SKILL.md"
    assert verify_src.is_file()

    _cli(control, "target", "set", "--game", game, "--engine", engine)
    for project in (control, game):
        assert (project / verify_slot / "SKILL.md").read_bytes() == verify_src.read_bytes()

    preferences = control / ".agenticdoc" / "dual-skills.json"
    preferences.write_text('{"ue-dual-verify": "control"}\n', encoding="utf-8")
    _cli(control, "target", "skills-sync")
    assert (control / verify_slot / "SKILL.md").is_file()
    assert not (game / verify_slot).exists()
    # ue-editor-ui defaults to "both" and stays installed in game.
    _assert_payload(game)

    _cli(control, "target", "clear")
    assert not (control / verify_slot).exists()
    assert not (game / dual_skills.SLOT).exists()
