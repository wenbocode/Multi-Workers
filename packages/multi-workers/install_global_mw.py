"""Build and activate a full user-level global Multi-Workers release from git.

This is the single canonical entrypoint for user-level global Multi-Workers
installation. It always exports a complete git snapshot (never a partial file
overlay on an older parent release), copies built workspace dist artifacts,
hydrates self-contained node_modules with refreshed @earendil-works packages,
atomically switches all six global entry points, and verifies zero drift on
all tracked Multi-Workers Python files and the extension bundle.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

DIST_SUBDIRS = (
    "agent/dist",
    "ai/dist",
    "client/dist",
    "coding-agent/dist",
    "multi-workers/dist",
    "protocol/dist",
    "server/dist",
    "session-backends/sqlite-node/dist",
    "tui/dist",
)

WORKSPACE_PACKAGES = {
    "pi-agent-core": "agent",
    "pi-ai": "ai",
    "pi-client": "client",
    "pi-coding-agent": "coding-agent",
    "pi-evals": "evals",
    "pi-protocol": "protocol",
    "pi-server": "server",
    "pi-session-backend-sqlite-node": "session-backends/sqlite-node",
    "pi-tui": "tui",
}

EXTENSION_BUNDLE_REL = Path("packages") / "multi-workers" / "dist" / "extensions" / "agent-team-loop.js"
EXTENSION_SRC_REL = Path("packages") / "coding-agent" / "src" / "extensions" / "agent-team-loop" / "index.ts"
GENERATED_SRC_DATA_SUBDIRS = (
    "ai/src/providers/data",
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def copy_tree(src: Path, dst: Path, *, exclude_dirs: list[str] | None = None, skip_junctions: bool = False) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    if os.name == "nt" and shutil.which("robocopy"):
        cmd = ["robocopy", str(src), str(dst), "/E", "/MT:16", "/NFL", "/NDL", "/NJH", "/NJS", "/NC", "/NS"]
        if skip_junctions:
            cmd.append("/XJ")
        if exclude_dirs:
            cmd.append("/XD")
            cmd.extend(exclude_dirs)
        res = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
        if res.returncode >= 8:
            raise RuntimeError(f"robocopy failed ({res.returncode}): {res.stdout}\n{res.stderr}")
        return

    excluded = set(exclude_dirs or [])

    def _ignore(directory: str, names: list[str]) -> set[str]:
        ignored: set[str] = set()
        base = Path(directory)
        for name in names:
            if name in excluded:
                ignored.add(name)
                continue
            if skip_junctions:
                candidate = base / name
                if candidate.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(candidate)):
                    ignored.add(name)
        return ignored

    shutil.copytree(src, dst, dirs_exist_ok=True, ignore=_ignore)


def resolve_repo_root(explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit.resolve()
    return Path(__file__).resolve().parents[2]


def resolve_commit(repo: Path, ref: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", f"{ref}^{{commit}}"],
        capture_output=True,
        text=True,
        errors="replace",
    )
    if res.returncode != 0:
        raise RuntimeError(f"Failed to resolve git ref {ref!r} in {repo}: {res.stderr.strip()}")
    return res.stdout.strip()


def find_node_modules_source(repo: Path, global_root: Path, explicit: Path | None) -> Path:
    if explicit is not None:
        resolved = explicit.resolve()
        if not resolved.is_dir():
            raise RuntimeError(f"node_modules source does not exist: {resolved}")
        return resolved

    # Prefer the currently active release's node_modules if present (fast local copy, already detached).
    launcher = global_root / "bin" / ("mw.cmd" if os.name == "nt" else "mw")
    if launcher.is_file():
        text = launcher.read_text(encoding="utf-8-sig", errors="replace")
        match = re.search(r"releases[\\/]([^\\/\"'\s]+)[\\/]packages[\\/]multi-workers[\\/]mw\.py", text, re.I)
        if match:
            candidate = global_root / "releases" / match.group(1) / "node_modules"
            if candidate.is_dir():
                return candidate

    repo_nm = repo / "node_modules"
    if repo_nm.is_dir():
        return repo_nm

    raise RuntimeError(
        f"No node_modules source found (checked active release under {global_root / 'releases'} and {repo_nm})"
    )


def _parse_iso_utc(raw: str, label: str) -> datetime.datetime:
    try:
        parsed = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise RuntimeError(f"Invalid generatedAt timestamp in {label}: {raw!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.astimezone(datetime.timezone.utc)


def validate_ai_model_data_freshness(repo: Path, commit: str) -> None:
    """Refuse to install a working-tree ai/dist/providers/data snapshot older than the target git commit."""
    rel_manifest = "packages/ai/dist/providers/data/.manifest.json"
    worktree_manifest_path = repo / rel_manifest
    if not worktree_manifest_path.is_file():
        return
    git_res = subprocess.run(
        ["git", "-C", str(repo), "show", f"{commit}:{rel_manifest}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if git_res.returncode != 0:
        return
    worktree_manifest = json.loads(worktree_manifest_path.read_text(encoding="utf-8"))
    commit_manifest = json.loads(git_res.stdout)
    wt_raw = worktree_manifest.get("generatedAt")
    commit_raw = commit_manifest.get("generatedAt")
    if not isinstance(wt_raw, str) or not isinstance(commit_raw, str):
        return
    wt_time = _parse_iso_utc(wt_raw, str(worktree_manifest_path))
    commit_time = _parse_iso_utc(commit_raw, f"{commit}:{rel_manifest}")
    if wt_time < commit_time:
        raise RuntimeError(
            f"Refusing to install downgraded packages/ai/dist/providers/data ({wt_raw}) "
            f"older than {commit[:10]} ({commit_raw}). "
            "Run `node packages/ai/scripts/restore-model-data-snapshot.mjs --runtime --include-dist` "
            "or rebuild with fresh runtime model data first."
        )


def validate_preflight(repo: Path, required_dists: tuple[str, ...]) -> None:
    missing_dists = [rel for rel in required_dists if not (repo / "packages" / rel).is_dir()]
    if missing_dists:
        raise RuntimeError(f"Missing built dist directories in {repo}: {', '.join(missing_dists)}")
    bundle = repo / EXTENSION_BUNDLE_REL
    if not bundle.is_file():
        raise RuntimeError(f"Missing built extension bundle: {bundle}")


def verify_tracked_python_parity(repo: Path, ref: str, release_dir: Path) -> tuple[int, list[str], list[str]]:
    tracked = subprocess.check_output(
        ["git", "-C", str(repo), "ls-tree", "-r", "--name-only", ref, "packages/multi-workers"],
        text=True,
    ).splitlines()
    py_files = [rel for rel in tracked if rel.endswith(".py")]
    missing: list[str] = []
    diffs: list[str] = []
    for rel in py_files:
        head_bytes = subprocess.check_output(["git", "-C", str(repo), "show", f"{ref}:{rel}"])
        installed = release_dir / rel
        if not installed.is_file():
            missing.append(rel)
        elif hashlib.sha256(head_bytes).hexdigest() != sha256_file(installed):
            diffs.append(rel)
    return len(py_files), missing, diffs


def global_entry_targets(home: Path) -> dict[str, Path]:
    global_bin = home / ".local" / "share" / "multi-workers" / "bin"
    pi_ext = home / ".pi" / "agent" / "extensions"
    if os.name == "nt":
        mw_entry = global_bin / "mw.cmd"
        pi_entry = global_bin / "pi.cmd"
    else:
        mw_entry = global_bin / "mw"
        pi_entry = global_bin / "pi"
    return {
        "mw": mw_entry,
        "pi": pi_entry,
        "mw_version.py": global_bin / "mw_version.py",
        "agent-team-loop.js": pi_ext / "agent-team-loop.js",
        ".mw-py-path": pi_ext / ".mw-py-path",
        ".mw-pm-state-path": pi_ext / ".mw-pm-state-path",
    }


def render_launchers(release_id: str) -> tuple[bytes, bytes]:
    if os.name == "nt":
        node_exe = shutil.which("node") or r"C:\Program Files\nodejs\node.exe"
        mw_cmd = (
            "@echo off\r\n"
            "setlocal DisableDelayedExpansion\r\n"
            'if /I "%~1"=="version" goto mw_version\r\n'
            f'python -B "%~dp0..\\releases\\{release_id}\\packages\\multi-workers\\mw.py" %*\r\n'
            "exit /b %errorlevel%\r\n"
            "\r\n"
            ":mw_version\r\n"
            'python -B "%~dp0mw_version.py" %*\r\n'
            "exit /b %errorlevel%\r\n"
        ).encode("utf-8")
        pi_cmd = (
            "@echo off\r\n"
            f'"{node_exe}" "%~dp0..\\releases\\{release_id}\\packages\\coding-agent\\dist\\cli.js" %*\r\n'
            "exit /b %errorlevel%\r\n"
        ).encode("utf-8")
        return mw_cmd, pi_cmd

    mw_sh = (
        "#!/usr/bin/env bash\n"
        "set -e\n"
        'DIR="$(cd "$(dirname "$0")" && pwd)"\n'
        'if [ "${1:-}" = "version" ]; then\n'
        '  exec python3 -B "$DIR/mw_version.py" "$@"\n'
        "fi\n"
        f'exec python3 -B "$DIR/../releases/{release_id}/packages/multi-workers/mw.py" "$@"\n'
    ).encode("utf-8")
    pi_sh = (
        "#!/usr/bin/env bash\n"
        "set -e\n"
        'DIR="$(cd "$(dirname "$0")" && pwd)"\n'
        f'exec node "$DIR/../releases/{release_id}/packages/coding-agent/dist/cli.js" "$@"\n'
    ).encode("utf-8")
    return mw_sh, pi_sh


def rebuild_staging_bundle(staging_dir: Path) -> None:
    """Rebuild agent-team-loop.js inside the clean staging snapshot via its own mw.py build."""
    mw_py = staging_dir / "packages" / "multi-workers" / "mw.py"
    if not mw_py.is_file():
        raise RuntimeError(f"Staging mw.py not found for bundle rebuild: {mw_py}")
    proc = subprocess.run(
        [sys.executable, str(mw_py), "build"],
        cwd=str(staging_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        raise RuntimeError(f"Staging extension bundle build failed: {detail}")


def install_global_release(
    *,
    repo: Path,
    home: Path,
    ref: str = "HEAD",
    release_id: str | None = None,
    node_modules_source: Path | None = None,
    dry_run: bool = False,
    skip_build: bool = False,
) -> dict:
    commit = resolve_commit(repo, ref)
    short = commit[:9]
    resolved_release_id = release_id or f"mw-full-{short}"
    if not re.fullmatch(r"[A-Za-z0-9._-]+", resolved_release_id) or resolved_release_id in (".", ".."):
        raise ValueError(f"Invalid release id: {resolved_release_id!r}")

    global_root = home / ".local" / "share" / "multi-workers"
    releases_dir = global_root / "releases"
    release_dir = releases_dir / resolved_release_id
    targets = global_entry_targets(home)

    validate_preflight(repo, DIST_SUBDIRS)
    validate_ai_model_data_freshness(repo, commit)
    nm_src = find_node_modules_source(repo, global_root, node_modules_source)

    plan = {
        "mode": "full-head-snapshot",
        "dry_run": dry_run,
        "repo": str(repo),
        "ref": ref,
        "commit": commit,
        "release_id": resolved_release_id,
        "release_dir": str(release_dir),
        "node_modules_source": str(nm_src),
        "targets": {k: str(v) for k, v in targets.items()},
    }
    if dry_run:
        return plan

    releases_dir.mkdir(parents=True, exist_ok=True)
    for leftover in releases_dir.glob(f".{resolved_release_id}.staging.*"):
        shutil.rmtree(leftover, ignore_errors=True)

    staging_dir = releases_dir / f".{resolved_release_id}.staging.{os.getpid()}"
    try:
        staging_dir.mkdir(parents=True, exist_ok=True)
        tar_bytes = subprocess.check_output(
            ["git", "-c", "core.autocrlf=false", "-C", str(repo), "archive", "--format=tar", commit]
        )
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:") as tf:
            members = [
                m
                for m in tf.getmembers()
                if m.name != ".agenticdoc"
                and not m.name.startswith(".agenticdoc/")
                and not m.issym()
                and not m.islnk()
            ]
            tf.extractall(staging_dir, members=members, filter="data")

        for rel in DIST_SUBDIRS:
            src = repo / "packages" / rel
            dst = staging_dir / "packages" / rel
            if dst.exists():
                shutil.rmtree(dst)
            copy_tree(src, dst)

        for rel in GENERATED_SRC_DATA_SUBDIRS:
            dst = staging_dir / "packages" / rel
            dist_data = staging_dir / "packages" / "ai" / "dist" / "providers" / "data"
            if rel == "ai/src/providers/data" and dist_data.is_dir():
                src = dist_data
            else:
                src = repo / "packages" / rel
            if src.is_dir():
                if dst.exists():
                    shutil.rmtree(dst)
                copy_tree(src, dst)

        copy_tree(nm_src, staging_dir / "node_modules", skip_junctions=True)
        scope_dir = staging_dir / "node_modules" / "@earendil-works"
        scope_dir.mkdir(parents=True, exist_ok=True)
        for pkg_name, pkg_rel in WORKSPACE_PACKAGES.items():
            pkg_src = staging_dir / "packages" / pkg_rel
            if not pkg_src.is_dir():
                continue
            pkg_dst = scope_dir / pkg_name
            if pkg_dst.exists():
                shutil.rmtree(pkg_dst)
            copy_tree(pkg_src, pkg_dst, exclude_dirs=["node_modules", ".tmp", "__pycache__"])

        py_count, missing, diffs = verify_tracked_python_parity(repo, commit, staging_dir)
        if missing or diffs:
            raise RuntimeError(
                f"Staging Python parity check failed (missing={missing}, diffs={diffs})"
            )

        staging_bundle = staging_dir / EXTENSION_BUNDLE_REL
        bundle_rebuilt = False
        if not skip_build and (staging_dir / EXTENSION_SRC_REL).is_file():
            rebuild_staging_bundle(staging_dir)
            bundle_rebuilt = True
            if not staging_bundle.is_file():
                raise RuntimeError(f"Rebuilt staging extension bundle missing: {staging_bundle}")
            expected_bundle_sha = sha256_file(staging_bundle)
        else:
            repo_bundle_sha = sha256_file(repo / EXTENSION_BUNDLE_REL)
            if not staging_bundle.is_file() or sha256_file(staging_bundle) != repo_bundle_sha:
                raise RuntimeError("Staging extension bundle SHA-256 does not match repo build")
            expected_bundle_sha = repo_bundle_sha

        if release_dir.exists():
            shutil.rmtree(release_dir)
        os.replace(staging_dir, release_dir)
    except Exception:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    backup_dir = release_dir / "deployment-backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    for target in targets.values():
        if target.is_file():
            shutil.copy2(target, backup_dir / target.name)

    mw_launcher, pi_launcher = render_launchers(resolved_release_id)
    mw_py_path = release_dir / "packages" / "multi-workers" / "mw.py"
    pm_state_path = release_dir / "packages" / "multi-workers" / "pm_state.py"
    mw_version_src = release_dir / "packages" / "multi-workers" / "mw_version.py"
    ext_bundle_src = release_dir / EXTENSION_BUNDLE_REL

    atomic_write_bytes(targets["mw"], mw_launcher)
    atomic_write_bytes(targets["pi"], pi_launcher)
    if os.name != "nt":
        os.chmod(targets["mw"], 0o755)
        os.chmod(targets["pi"], 0o755)
    atomic_write_bytes(targets["mw_version.py"], mw_version_src.read_bytes())
    atomic_write_bytes(targets["agent-team-loop.js"], ext_bundle_src.read_bytes())
    atomic_write_bytes(targets[".mw-py-path"], (str(mw_py_path) + "\n").encode("utf-8"))
    atomic_write_bytes(targets[".mw-pm-state-path"], (str(pm_state_path) + "\n").encode("utf-8"))

    # Post-switch verification
    global_bundle_sha = sha256_file(targets["agent-team-loop.js"])
    if global_bundle_sha != expected_bundle_sha:
        raise RuntimeError("Global extension bundle hash mismatch after switch")
    if Path(targets[".mw-py-path"].read_text(encoding="utf-8").strip()).resolve() != mw_py_path.resolve():
        raise RuntimeError(".mw-py-path verification failed after switch")
    if Path(targets[".mw-pm-state-path"].read_text(encoding="utf-8").strip()).resolve() != pm_state_path.resolve():
        raise RuntimeError(".mw-pm-state-path verification failed after switch")

    pkg_json_path = release_dir / "packages" / "coding-agent" / "package.json"
    pi_version = None
    if pkg_json_path.is_file():
        pi_version = json.loads(pkg_json_path.read_text(encoding="utf-8")).get("version")

    manifest = {
        "phase": "user-global-installed-and-verified",
        "mode": "full-head-snapshot",
        "release_id": resolved_release_id,
        "commit": commit,
        "base_commit": commit,
        "pi_version": pi_version,
        "active": str(release_dir),
        "installed_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "verified_python_files": py_count,
        "bundle_rebuilt": bundle_rebuilt,
        "global_install_sha256": {str(t): sha256_file(t) for t in targets.values()},
        "backup": str(backup_dir),
    }
    atomic_write_bytes(
        release_dir / "release-manifest.json",
        (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
    )
    return manifest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build and activate a full user-level global Multi-Workers release from git."
    )
    parser.add_argument("--repo", type=Path, default=None, help="Multi-Workers git checkout root (default: auto)")
    parser.add_argument("--home", type=Path, default=None, help="Target user home directory (default: Path.home())")
    parser.add_argument("--ref", default="HEAD", help="Git ref/commit to export (default: HEAD)")
    parser.add_argument("--release-id", default=None, help="Release directory name (default: mw-full-<short-sha>)")
    parser.add_argument(
        "--node-modules-source",
        type=Path,
        default=None,
        help="Optional existing node_modules directory to hydrate from",
    )
    parser.add_argument("--dry-run", action="store_true", help="Validate preflight and print plan without writing")
    parser.add_argument("--skip-build", action="store_true", help="Skip rebuilding agent-team-loop.js inside staging")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON output")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo = resolve_repo_root(args.repo)
    home = args.home.resolve() if args.home is not None else Path.home()
    try:
        result = install_global_release(
            repo=repo,
            home=home,
            ref=args.ref,
            release_id=args.release_id,
            node_modules_source=args.node_modules_source,
            dry_run=args.dry_run,
            skip_build=args.skip_build,
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    elif args.dry_run:
        print(f"[dry-run] release_id={result['release_id']} commit={result['commit'][:10]}")
        print(f"  release_dir: {result['release_dir']}")
        print(f"  node_modules_source: {result['node_modules_source']}")
    else:
        print(
            f"Installed global release {result['release_id']} ({result['commit'][:10]}): "
            f"verified {result['verified_python_files']} tracked .py files, 6 global entry points updated."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
