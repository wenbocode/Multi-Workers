"""End-to-end tests for packages/multi-workers/install_global_mw.py."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

import install_global_mw

SCRIPT = Path(__file__).resolve().with_name("install_global_mw.py")


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _make_fake_repo(root: Path, *, py_version: str = "v1", bundle_text: str = "export default () => 'v1';\n") -> Path:
    repo = root / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")

    # Tracked multi-workers Python files
    _write(repo / "packages" / "multi-workers" / "mw.py", f'VERSION = "{py_version}"\n')
    _write(repo / "packages" / "multi-workers" / "pm_state.py", f'STATE = "{py_version}"\n')
    _write(repo / "packages" / "multi-workers" / "scope_review.py", f'SPEC_LINES = 2  # {py_version}\n')
    _write(repo / "packages" / "multi-workers" / "mw_version.py", f'MW_VER = "{py_version}"\n')
    _write(repo / "packages" / "multi-workers" / "autopilot" / "conductor.py", f'COND = "{py_version}"\n')

    # Workspace packages + package.json
    for pkg_name, pkg_rel in install_global_mw.WORKSPACE_PACKAGES.items():
        _write(
            repo / "packages" / pkg_rel / "package.json",
            json.dumps({"name": f"@earendil-works/{pkg_name}", "version": "0.83.0"}),
        )

    # .agenticdoc should be excluded from release snapshot
    _write(repo / ".agenticdoc" / "goal.md", "# secret repo process state\n")

    # Built dist directories (gitignored or tracked)
    for rel in install_global_mw.DIST_SUBDIRS:
        _write(repo / "packages" / rel / "index.js", f"// dist {rel} {py_version}\n")
    _write(repo / "packages" / "coding-agent" / "dist" / "cli.js", f"// cli {py_version}\n")
    _write(repo / install_global_mw.EXTENSION_BUNDLE_REL, bundle_text)

    # Fake third-party node_modules
    _write(repo / "node_modules" / "some-dep" / "index.js", "module.exports = 1;\n")
    _write(repo / "node_modules" / "@earendil-works" / "pi-tui" / "stale.txt", "stale\n")

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", f"commit {py_version}")
    return repo


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        errors="replace",
    )


def test_full_global_install_and_second_release_backup(tmp_path: Path) -> None:
    repo = _make_fake_repo(tmp_path, py_version="v1", bundle_text="export default () => 'v1';\n")
    home = tmp_path / "home"
    home.mkdir()

    # Dry-run writes nothing to home
    dry = _run_cli("--repo", str(repo), "--home", str(home), "--dry-run", "--json")
    assert dry.returncode == 0, dry.stderr
    dry_info = json.loads(dry.stdout)
    assert dry_info["dry_run"] is True
    assert dry_info["mode"] == "full-head-snapshot"
    assert not (home / ".local").exists()
    assert not (home / ".pi").exists()

    # First full install
    res1 = _run_cli("--repo", str(repo), "--home", str(home), "--json")
    assert res1.returncode == 0, res1.stderr
    manifest1 = json.loads(res1.stdout)
    assert manifest1["mode"] == "full-head-snapshot"
    assert manifest1["verified_python_files"] == 5
    assert manifest1["pi_version"] == "0.83.0"

    release1 = Path(manifest1["active"])
    assert release1.is_dir()
    assert not (release1 / ".agenticdoc").exists()
    assert (release1 / "packages" / "multi-workers" / "scope_review.py").read_text(encoding="utf-8") == (
        "SPEC_LINES = 2  # v1\n"
    )
    # @earendil-works/pi-tui refreshed cleanly from release packages (no stale.txt)
    assert not (release1 / "node_modules" / "@earendil-works" / "pi-tui" / "stale.txt").exists()
    assert (release1 / "node_modules" / "@earendil-works" / "pi-tui" / "dist" / "index.js").is_file()
    assert (release1 / "node_modules" / "some-dep" / "index.js").is_file()

    # All 6 global entry points updated and consistent
    ext_dir = home / ".pi" / "agent" / "extensions"
    assert Path((ext_dir / ".mw-py-path").read_text(encoding="utf-8").strip()) == (
        release1 / "packages" / "multi-workers" / "mw.py"
    )
    assert Path((ext_dir / ".mw-pm-state-path").read_text(encoding="utf-8").strip()) == (
        release1 / "packages" / "multi-workers" / "pm_state.py"
    )
    expected_bundle_sha = hashlib.sha256(
        (repo / install_global_mw.EXTENSION_BUNDLE_REL).read_bytes()
    ).hexdigest()
    assert hashlib.sha256((ext_dir / "agent-team-loop.js").read_bytes()).hexdigest() == expected_bundle_sha

    bin_dir = home / ".local" / "share" / "multi-workers" / "bin"
    mw_launcher = bin_dir / ("mw.cmd" if os.name == "nt" else "mw")
    pi_launcher = bin_dir / ("pi.cmd" if os.name == "nt" else "pi")
    assert manifest1["release_id"] in mw_launcher.read_text(encoding="utf-8")
    assert manifest1["release_id"] in pi_launcher.read_text(encoding="utf-8")
    assert (bin_dir / "mw_version.py").read_text(encoding="utf-8") == 'MW_VER = "v1"\n'

    # Second commit + full install creates backup of previous entry points and updates all files
    _write(repo / "packages" / "multi-workers" / "scope_review.py", "SPEC_LINES = 2  # v2\n")
    _write(repo / "packages" / "multi-workers" / "mw_version.py", 'MW_VER = "v2"\n')
    _write(repo / install_global_mw.EXTENSION_BUNDLE_REL, "export default () => 'v2';\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit v2")

    res2 = _run_cli("--repo", str(repo), "--home", str(home), "--json")
    assert res2.returncode == 0, res2.stderr
    manifest2 = json.loads(res2.stdout)
    assert manifest2["release_id"] != manifest1["release_id"]
    release2 = Path(manifest2["active"])
    backup_dir = Path(manifest2["backup"])
    assert (backup_dir / mw_launcher.name).is_file()
    assert manifest1["release_id"] in (backup_dir / mw_launcher.name).read_text(encoding="utf-8")
    assert (release2 / "packages" / "multi-workers" / "scope_review.py").read_text(encoding="utf-8") == (
        "SPEC_LINES = 2  # v2\n"
    )
    assert (bin_dir / "mw_version.py").read_text(encoding="utf-8") == 'MW_VER = "v2"\n'


def test_missing_dist_fails_closed_without_touching_existing_entries(tmp_path: Path) -> None:
    repo = _make_fake_repo(tmp_path, py_version="v1")
    home = tmp_path / "home"
    home.mkdir()

    # Seed an existing global install
    ok = _run_cli("--repo", str(repo), "--home", str(home), "--json")
    assert ok.returncode == 0, ok.stderr
    manifest1 = json.loads(ok.stdout)
    mw_py_file = home / ".pi" / "agent" / "extensions" / ".mw-py-path"
    before = mw_py_file.read_text(encoding="utf-8")

    # Remove a required dist dir and attempt install
    shutil.rmtree(repo / "packages" / "coding-agent" / "dist")
    fail = _run_cli("--repo", str(repo), "--home", str(home), "--release-id", "mw-broken-test")
    assert fail.returncode != 0
    assert "Missing built dist directories" in fail.stderr
    assert mw_py_file.read_text(encoding="utf-8") == before
    assert not (home / ".local" / "share" / "multi-workers" / "releases" / "mw-broken-test").exists()
    assert Path(manifest1["active"]).is_dir()


def test_staging_rebuilds_extension_bundle_from_snapshot_without_touching_repo(tmp_path: Path) -> None:
    repo = _make_fake_repo(tmp_path, py_version="v1", bundle_text="export default () => 'stale-repo-bundle';\n")
    # Add committed extension TS source and a minimal mw.py `build` handler that
    # compiles from the staging snapshot's own index.ts into its own dist bundle.
    _write(repo / install_global_mw.EXTENSION_SRC_REL, "export const SRC_VERSION = 'committed-v1';\n")
    _write(
        repo / "packages" / "multi-workers" / "mw.py",
        "import pathlib, sys\n"
        "if len(sys.argv) > 1 and sys.argv[1] == 'build':\n"
        "    root = pathlib.Path(__file__).resolve().parents[2]\n"
        "    src = (root / 'packages/coding-agent/src/extensions/agent-team-loop/index.ts').read_text(encoding='utf-8')\n"
        "    out = root / 'packages/multi-workers/dist/extensions/agent-team-loop.js'\n"
        "    out.parent.mkdir(parents=True, exist_ok=True)\n"
        "    out.write_text('// rebuilt\\n' + src, encoding='utf-8')\n"
        "    sys.exit(0)\n",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add extension src and build handler")

    # Dirty the working tree TS source (uncommitted): staging rebuild must ignore it.
    _write(repo / install_global_mw.EXTENSION_SRC_REL, "export const SRC_VERSION = 'dirty-uncommitted';\n")
    repo_bundle_before = (repo / install_global_mw.EXTENSION_BUNDLE_REL).read_text(encoding="utf-8")

    home = tmp_path / "home"
    home.mkdir()
    res = _run_cli("--repo", str(repo), "--home", str(home), "--json")
    assert res.returncode == 0, res.stderr
    manifest = json.loads(res.stdout)
    assert manifest["bundle_rebuilt"] is True

    installed_bundle = (home / ".pi" / "agent" / "extensions" / "agent-team-loop.js").read_text(encoding="utf-8")
    assert "committed-v1" in installed_bundle
    assert "dirty-uncommitted" not in installed_bundle
    assert "stale-repo-bundle" not in installed_bundle
    # Working tree bundle stayed untouched.
    assert (repo / install_global_mw.EXTENSION_BUNDLE_REL).read_text(encoding="utf-8") == repo_bundle_before

    # --skip-build preserves the repo bundle verbatim without invoking staging build.
    res_skip = _run_cli("--repo", str(repo), "--home", str(home), "--release-id", "mw-skip-test", "--skip-build", "--json")
    assert res_skip.returncode == 0, res_skip.stderr
    manifest_skip = json.loads(res_skip.stdout)
    assert manifest_skip["bundle_rebuilt"] is False
    assert (home / ".pi" / "agent" / "extensions" / "agent-team-loop.js").read_text(encoding="utf-8") == repo_bundle_before


def test_refuses_downgraded_ai_model_data_and_syncs_staging_src_from_dist(tmp_path: Path) -> None:
    repo = _make_fake_repo(tmp_path, py_version="v1")
    dist_data = repo / "packages" / "ai" / "dist" / "providers" / "data"
    src_data = repo / "packages" / "ai" / "src" / "providers" / "data"
    _write(
        dist_data / ".manifest.json",
        json.dumps({"schemaVersion": 3, "generatedAt": "2026-11-24T03:09:36.062Z", "structureHash": "new", "files": {}}),
    )
    _write(dist_data / "zai-coding-cn.json", json.dumps({"openai-completions": {"glm-5.4": {"id": "glm-5.4"}}}))
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add runtime model data with glm-5.4")

    home = tmp_path / "home"
    home.mkdir()

    # Working tree src/providers/data has older check snapshot, while dist/providers/data is current:
    # staging ai/src/providers/data must mirror dist/providers/data (preserving glm-5.4).
    _write(
        src_data / ".manifest.json",
        json.dumps({"schemaVersion": 3, "generatedAt": "2026-11-18T11:33:22.509Z", "structureHash": "old", "files": {}}),
    )
    _write(src_data / "zai-coding-cn.json", json.dumps({"openai-completions": {"glm-5.3": {"id": "glm-5.3"}}}))

    ok = _run_cli("--repo", str(repo), "--home", str(home), "--json")
    assert ok.returncode == 0, ok.stderr
    release_dir = Path(json.loads(ok.stdout)["active"])
    staged_src_zai = (release_dir / "packages" / "ai" / "src" / "providers" / "data" / "zai-coding-cn.json").read_text(
        encoding="utf-8"
    )
    assert "glm-5.4" in staged_src_zai

    # Working tree dist/providers/data downgraded older than HEAD must fail closed.
    _write(
        dist_data / ".manifest.json",
        json.dumps({"schemaVersion": 3, "generatedAt": "2026-11-18T11:33:22.509Z", "structureHash": "old", "files": {}}),
    )
    fail = _run_cli("--repo", str(repo), "--home", str(home), "--release-id", "mw-downgraded-test")
    assert fail.returncode != 0
    assert "Refusing to install downgraded packages/ai/dist/providers/data" in fail.stderr
    assert not (home / ".local" / "share" / "multi-workers" / "releases" / "mw-downgraded-test").exists()
