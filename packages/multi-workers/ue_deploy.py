"""Frozen, fail-closed control-source -> dual-game deployment.

Only execute mutates the mirror. The VCS mode follows the project's
`.agenticdoc/target.yml` `vcs` setting (default 'p4'; switch via
`/mw target vcs p4|git|none`):
- p4: numbered pending CL ownership. Reuses `--cl <N>` when supplied, or
  creates a new numbered pending CL via `p4 change -i` when omitted; removals
  still require an already-open delete in an existing CL (never issues delete
  or submit).
- git: verifies the mirror is inside a git work tree (and optional branch),
  optionally stages changed files via `git add`, never commits or pushes.
- none (alias: local): local isolation with no external VCS commands while
  keeping the full frozen-plan, reconcile, backup, atomic readback, toolchain
  verification and history chain.

Plans expire after 24 hours and are single-attempt: re-plan after any attempt.
"""
from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import difflib
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid

import mw_common

IGNORED = {s.casefold() for s in ("Binaries", "Intermediate", "Saved", "DerivedDataCache", ".git")}
PLAN_MAX_AGE = timedelta(hours=24)
STATUSES = {"added", "removed", "modified", "identical"}
HASH_RE = re.compile(r"[a-f0-9]{64}")
ID_RE = re.compile(r"[a-f0-9]{32}")
Runner = Callable[..., subprocess.CompletedProcess]


class DeployError(ValueError):
    """An actionable refusal, never a partial success."""


def _identity(path: Path | str) -> str:
    return os.path.normcase(os.path.normpath(os.path.realpath(path)))


def _contains(parent: Path | str, child: Path | str) -> bool:
    parent, child = _identity(parent), _identity(child)
    try:
        return os.path.commonpath([parent, child]) == parent
    except ValueError:
        return False


def _relative(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise DeployError(f"{field} must be a nonempty relative path")
    windows = PureWindowsPath(value)
    parts = value.replace("\\", "/").split("/")
    if windows.drive or windows.root or Path(value).is_absolute() or any(p in ("", ".", "..") for p in parts):
        raise DeployError(f"{field}: absolute/root/traversal paths are forbidden: {value!r}")
    # Colons, wildcard/revision syntax and trailing dots/spaces are ambiguous on
    # Windows/P4, even if a POSIX host happens to accept them as filenames.
    if any(any(c in p for c in ':*?<>|#@%') or p.endswith((" ", ".")) for p in parts):
        raise DeployError(f"{field}: ambiguous path: {value!r}")
    return "/".join(parts)


def _under(root: Path | str, relative: str) -> Path:
    root = Path(root)
    path = root.joinpath(*_relative(relative, "path").split("/"))
    if not _contains(root, path) or _identity(root) == _identity(path):
        raise DeployError(f"path escapes root: {path}")
    return path


def _state(control: Path | str) -> Path:
    return _under(control, ".mw/ue-deploy")


VCS_MODES = {"p4": "p4", "p4cl": "p4", "git": "git", "none": "none", "local": "none"}
BRANCH_RE = re.compile(r"[A-Za-z0-9._/+-]+")


def _cl(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool) or not re.fullmatch(r"[1-9][0-9]*", str(value)):
        raise DeployError("cl must be an existing positive numbered P4 changelist")
    return str(value)


def _vcs(value: object) -> str:
    if value is None:
        return "p4"
    if isinstance(value, bool) or not isinstance(value, str):
        raise DeployError("vcs must be one of p4, git, none (or local)")
    normalized = VCS_MODES.get(value.strip().lower())
    if normalized is None:
        raise DeployError(f"vcs must be one of p4, git, none (or local), got {value!r}")
    return normalized


def _branch(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, str) or not value.strip():
        raise DeployError("branch must be a valid git branch name")
    if (BRANCH_RE.fullmatch(value) is None or value == "HEAD" or value.startswith(("-", "/"))
            or value.endswith(("/", ".lock")) or ".." in value or "//" in value):
        raise DeployError(f"branch must be a valid git branch name: {value!r}")
    return value


def _stage(value: object) -> bool:
    if value is None:
        return False
    if not isinstance(value, bool):
        raise DeployError("stage must be a boolean")
    return value


def _cl_desc(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise DeployError("cl-desc must be a nonempty string")
    return " ".join(value.replace("\r", " ").replace("\n", " ").split())


def load_deploy_config(project: Path | str, *, cl: str | None = None, toolchain: str | None = None,
                       branch: str | None = None, stage: bool | None = None,
                       cl_desc: str | None = None) -> dict:
    """Read the existing target resolver and local config without creating files."""
    target = mw_common.load_target_config(Path(project).resolve())
    if target["mode"] != "dual":
        raise DeployError("ue-deploy requires dual mode")
    control = Path(_identity(target["control_root"]))
    game = Path(_identity(mw_common.workspace_root(target)))
    engine = Path(_identity(target["engine_root"])) if target.get("engine_root") else None
    if _contains(control, game) or _contains(game, control):
        raise DeployError("control and game roots must be distinct, non-overlapping trees")
    raw = json.loads(_under(control, ".mw/ue-deploy.json").read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise DeployError("ue-deploy.json must be an object")
    if raw.get("vcs") is not None:
        raise DeployError("vcs is configured at project level in target.yml (use /mw target vcs p4|git|none), not in ue-deploy.json")
    source_rel = _relative(raw.get("source"), "source")
    mirror_rel = _relative(raw.get("mirror"), "mirror")
    source, mirror = _under(control, source_rel), _under(game, mirror_rel)
    if not source.is_dir() or not mirror.is_dir():
        raise DeployError("source and mirror must both be existing directories")
    if engine and (_contains(engine, mirror) or _contains(mirror, engine)):
        raise DeployError("mirror must not overlap the engine root")
    state = _state(control)
    if _contains(source, state) or _contains(state, source):
        raise DeployError("source must not overlap deployment state")
    name = toolchain if toolchain is not None else raw.get("toolchain")
    if not isinstance(raw.get("toolchain"), str) or not raw["toolchain"].strip():
        raise DeployError("toolchain is required in ue-deploy.json")
    commands = target.get("toolchain") or {}
    if not isinstance(name, str) or name not in commands:
        raise DeployError(f"no toolchain command named {name!r} (configured: {', '.join(commands) or 'none'})")
    if re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name) is None:
        raise DeployError("toolchain name must not contain path separators or command-line flags")
    # Catch unresolvable placeholders before any plan/deployment write.
    mw_common.render_toolchain_command(commands[name], target)
    include = raw.get("include")
    if include is not None:
        if not isinstance(include, list) or not include:
            raise DeployError("include must be a nonempty array of relative paths when supplied")
        include = sorted({_relative(item, "include") for item in include})
        for item in include:
            _under(source, item)
            _under(mirror, item)
    vcs_mode = _vcs(target.get("vcs"))
    if vcs_mode != "p4":
        if cl is not None:
            raise DeployError("--cl is only valid in p4 VCS mode")
        if cl_desc is not None:
            raise DeployError("--cl-desc is only valid in p4 VCS mode")
        resolved_cl = None
        resolved_cl_desc = None
    else:
        resolved_cl = _cl(cl if cl is not None else raw.get("cl"))
        resolved_cl_desc = _cl_desc(cl_desc)
    if vcs_mode != "git":
        if branch is not None:
            raise DeployError("--branch is only valid in git VCS mode")
        if stage is True:
            raise DeployError("--stage is only valid in git VCS mode")
        resolved_branch = None
        resolved_stage = False
    else:
        resolved_branch = _branch(branch if branch is not None else raw.get("branch"))
        resolved_stage = _stage(raw.get("stage") if stage is None else stage)
    return {
        "roots": {"control": str(control), "game": str(game), "engine": str(engine) if engine else None,
                  "source": _identity(source), "mirror": _identity(mirror)},
        "source_rel": source_rel,
        "toolchain": name, "vcs": vcs_mode, "cl": resolved_cl, "cl_desc": resolved_cl_desc,
        "branch": resolved_branch, "stage": resolved_stage, "include": include,
    }


def _selected(relative: str, include: list[str] | None) -> bool:
    return include is None or any(relative == p or relative.startswith(p + "/") for p in include)


def _inventory(root: Path, include: list[str] | None) -> dict[str, Path]:
    files: dict[str, Path] = {}
    def fail(error: OSError) -> None:
        raise error
    for directory, dirs, names in os.walk(root, followlinks=False, onerror=fail):
        dirs[:] = sorted(d for d in dirs if d.casefold() not in IGNORED)
        for name in dirs + names:
            path = Path(directory) / name
            rel = path.relative_to(root).as_posix()
            if any(p.casefold() in IGNORED for p in rel.split("/")):
                continue
            if path.is_symlink() or os.path.isjunction(path):
                raise DeployError(f"linked entries are forbidden in deployment trees: {path}")
            _under(root, rel)
            if name in names and _selected(rel, include):
                if not path.is_file():
                    raise DeployError(f"not a regular file: {path}")
                files[rel] = path
    return files


_P4_CONFIG_FILENAMES = ("p4config.txt", ".p4config", "P4CONFIG", ".p4config.txt")
_P4_ENV_KEY_RE = re.compile(r"^P4[A-Z0-9_]+$")


def _discover_p4_config(start_dir: Path) -> Path | None:
    """Walk upward from start_dir looking for a P4CONFIG file."""
    explicit = os.environ.get("P4CONFIG", "").strip()
    candidates = [explicit, *_P4_CONFIG_FILENAMES] if explicit else list(_P4_CONFIG_FILENAMES)
    try:
        current = start_dir.resolve()
    except OSError:
        current = start_dir
    if current.is_file():
        current = current.parent
    visited: set[Path] = set()
    while current not in visited:
        visited.add(current)
        for name in candidates:
            if not name or os.path.sep in name or "/" in name:
                continue
            probe = current / name
            if probe.is_file():
                return probe
        parent = current.parent
        if parent == current:
            break
        current = parent
    return None


def _resolve_p4_env(cwd: Path | str) -> dict[str, str] | None:
    """Build a child env populated from the nearest P4CONFIG file without overriding explicit env vars."""
    cfg = _discover_p4_config(Path(cwd))
    if cfg is None:
        return None
    env = dict(os.environ)
    changed = False
    if not env.get("P4CONFIG", "").strip():
        env["P4CONFIG"] = cfg.name
        changed = True
    try:
        text = cfg.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return env if changed else None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not _P4_ENV_KEY_RE.fullmatch(key) or not value:
            continue
        if not env.get(key, "").strip():
            env[key] = value
            changed = True
    return env if changed else None


def run_p4(args: list[str], *, cwd: Path | str, runner: Runner | None = None, stdin: str | None = None) -> str:
    """The closed command table is also enforced for injected runners."""
    verb = args[1] if args and args[0] == "-ztag" and len(args) > 1 else (args[0] if args else "")
    if verb == "change":
        if args != ["change", "-i"]:
            raise DeployError("P4 change is only allowed as `p4 change -i` to create a pending CL")
    elif verb not in {"opened", "edit", "add", "reopen"}:
        raise DeployError(f"P4 command is not allowed: {verb}")
    kwargs: dict = {"cwd": str(cwd), "capture_output": True, "text": True,
                    "encoding": "utf-8", "errors": "replace", "check": False}
    if stdin is not None:
        kwargs["input"] = stdin
    p4_env = _resolve_p4_env(cwd)
    if p4_env is not None:
        kwargs["env"] = p4_env
    result = (runner or subprocess.run)(["p4", *args], **kwargs)
    if result.returncode != 0:
        # `opened` reports an unopened file with exit 1; all other failures
        # (connection/auth/client errors) remain hard failures.
        if verb == "opened" and "not opened on this client" in (result.stderr or "").lower():
            return ""
        raise DeployError(f"P4 {verb} failed ({result.returncode}): {result.stderr or result.stdout}")
    return result.stdout or ""


def create_pending_cl(description: str, *, cwd: Path | str, runner: Runner | None = None) -> str:
    """Create a new numbered pending P4 changelist (never submits)."""
    clean_desc = _cl_desc(description)
    assert clean_desc is not None
    spec = f"Change: new\nDescription:\n\t{clean_desc}\n"
    out = run_p4(["change", "-i"], cwd=cwd, runner=runner, stdin=spec)
    match = re.search(r"\bChange\s+([1-9][0-9]*)\s+created\b", out)
    if not match:
        raise DeployError(f"P4 change -i did not report a created changelist number: {out.strip()!r}")
    return match.group(1)


def _opened(config: dict, path: Path, runner: Runner | None, *, cl: str | None = None) -> str | None:
    # Query by exact local file, not guessed suffixes of depot/client paths.
    # P4 resolves the client view; tagged change/action prove CL membership.
    target_cl = cl if cl is not None else config["cl"]
    text = run_p4(["-ztag", "opened", "-c", target_cl, str(path)],
                  cwd=config["roots"]["game"], runner=runner)
    changes = re.findall(r"^\.\.\. change (\S+)\s*$", text, re.MULTILINE)
    actions = re.findall(r"^\.\.\. action (\S+)\s*$", text, re.MULTILINE)
    if changes == [target_cl] and len(actions) == 1:
        return actions[0]
    return None


def run_git(args: list[str], *, cwd: Path | str, runner: Runner | None = None) -> str:
    """The closed git command table is also enforced for injected runners.

    Never allows commit, push, reset, checkout, clean, rebase, merge, or stash.
    """
    verb = args[0] if args else ""
    if verb not in {"rev-parse", "status", "ls-files", "add"}:
        raise DeployError(f"Git command is not allowed: {verb}")
    result = (runner or subprocess.run)(["git", *args], cwd=str(cwd), capture_output=True,
                                        text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        raise DeployError(f"Git {verb} failed ({result.returncode}): {result.stderr or result.stdout}")
    return result.stdout or ""


def _git_key(repo_rel: str) -> str:
    rel = repo_rel.replace("\\", "/")
    return rel.casefold() if os.name == "nt" else rel


def _git_validate_repo(config: dict, runner: Runner | None) -> tuple[Path, str]:
    mirror = Path(config["roots"]["mirror"])
    inside = run_git(["rev-parse", "--is-inside-work-tree"], cwd=mirror, runner=runner).strip().lower()
    if inside != "true":
        raise DeployError("mirror is not inside a git work tree")
    toplevel_raw = run_git(["rev-parse", "--show-toplevel"], cwd=mirror, runner=runner).strip()
    if not toplevel_raw:
        raise DeployError("git rev-parse --show-toplevel returned empty output")
    toplevel = Path(os.path.realpath(toplevel_raw))
    if not _contains(toplevel, mirror):
        raise DeployError(f"mirror is outside git toplevel: {toplevel}")
    current_branch = run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=mirror, runner=runner).strip()
    if not current_branch:
        raise DeployError("unable to determine current git branch")
    if config["branch"] is not None:
        if current_branch == "HEAD" or current_branch != config["branch"]:
            raise DeployError(f"git branch mismatch: expected {config['branch']!r}, got {current_branch!r}")
    return toplevel, current_branch


def _git_status_map(toplevel: Path, repo_rels: list[str], runner: Runner | None) -> dict[str, str]:
    if not repo_rels:
        return {}
    raw = run_git(["status", "--porcelain=v1", "-z", "--untracked-files=all", "--", *repo_rels],
                  cwd=toplevel, runner=runner)
    entries: dict[str, str] = {}
    tokens = raw.split("\x00")
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if not token or len(token) < 4 or token[2] != " ":
            continue
        xy = token[:2]
        rel = _git_key(token[3:])
        entries[rel] = xy
        if xy[0] in {"R", "C"} or xy[1] in {"R", "C"}:
            index += 1  # skip source path of rename/copy
    return entries


def _git_is_tracked(toplevel: Path, repo_rel: str, runner: Runner | None) -> bool:
    return bool(run_git(["ls-files", "--", repo_rel], cwd=toplevel, runner=runner).strip())


def build_diff(config: dict, *, check_cl: bool = False, runner: Runner | None = None) -> dict:
    source, mirror = Path(config["roots"]["source"]), Path(config["roots"]["mirror"])
    before, after = _inventory(mirror, config["include"]), _inventory(source, config["include"])
    files = []
    for relative in sorted(before.keys() | after.keys()):
        old = mw_common.sha256_eol_normalized(before[relative]) if relative in before else None
        new = mw_common.sha256_eol_normalized(after[relative]) if relative in after else None
        status = "added" if old is None else "removed" if new is None else "identical" if old == new else "modified"
        files.append({"path": relative, "status": status, "before": old, "after": new})
    missing = []
    if check_cl:
        if config["vcs"] != "p4":
            raise DeployError("CL ownership checks require p4 VCS mode")
        if config["cl"] is None:
            raise DeployError("a numbered CL is required for ownership checks")
        for entry in files:
            if entry["status"] != "identical":
                action = _opened(config, _under(mirror, entry["path"]), runner)
                expected = {"delete", "move/delete"} if entry["status"] == "removed" else {"add", "edit", "move/add", "integrate", "branch"}
                if action not in expected:
                    missing.append(entry["path"])
    return {"roots": config["roots"], "vcs": config["vcs"], "files": files, "cl_missing": missing}


def render_diff(diff: dict, *, stat_only: bool = False) -> str:
    lines = []
    counts = {s: 0 for s in sorted(STATUSES)}
    for entry in diff["files"]:
        counts[entry["status"]] += 1
        lines.append(f"{entry['status']:9} {entry['path']}")
        if entry["status"] == "identical" or stat_only:
            continue
        relative = entry["path"]
        old = _under(diff["roots"]["mirror"], relative).read_bytes() if entry["before"] is not None else b""
        new = _under(diff["roots"]["source"], relative).read_bytes() if entry["after"] is not None else b""
        try:
            if b"\0" in old or b"\0" in new:
                raise UnicodeError()
            old_text = old.decode("utf-8").replace("\r\n", "\n")
            new_text = new.decode("utf-8").replace("\r\n", "\n")
        except UnicodeError:
            lines.append(f"Binary files differ ({len(old)} -> {len(new)} bytes)")
            continue
        lines.extend(line.rstrip("\n") for line in difflib.unified_diff(
            old_text.splitlines(keepends=True), new_text.splitlines(keepends=True),
            fromfile=f"a/{relative}" if entry["before"] is not None else "/dev/null",
            tofile=f"b/{relative}" if entry["after"] is not None else "/dev/null"))
    lines.append("stat: " + " ".join(f"{s}={n}" for s, n in counts.items()))
    lines.extend("cl_missing: " + path for path in diff["cl_missing"])
    return "\n".join(lines) + "\n"


def _digest(plan: dict) -> str:
    frozen = {key: value for key, value in plan.items() if key != "diff_sha256"}
    return hashlib.sha256(json.dumps(frozen, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def make_plan(config: dict, diff: dict | None = None) -> dict:
    diff = build_diff(config) if diff is None else diff
    plan = {"id": uuid.uuid4().hex, "created_at": datetime.now(timezone.utc).isoformat(),
            "roots": diff["roots"], "files": diff["files"], "toolchain": config["toolchain"],
            "vcs": config["vcs"], "cl": config["cl"], "branch": config["branch"],
            "stage": config["stage"], "include": config["include"]}
    plan["diff_sha256"] = _digest(plan)
    directory = _under(_state(config["roots"]["control"]), plan["id"])
    directory.mkdir(parents=True, exist_ok=False)
    path = directory / "plan.json"
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(plan, indent=2, ensure_ascii=False) + "\n")
    return plan


def load_plan(config: dict, plan_id: str) -> dict:
    if not isinstance(plan_id, str) or ID_RE.fullmatch(plan_id) is None:
        raise DeployError("--plan must be a plan id, not a path")
    path = _under(_state(config["roots"]["control"]), plan_id + "/plan.json")
    plan = json.loads(path.read_text(encoding="utf-8"))
    expected = {"id", "created_at", "roots", "files", "toolchain", "vcs", "cl", "branch", "stage", "include", "diff_sha256"}
    if not isinstance(plan, dict) or set(plan) != expected or plan.get("diff_sha256") != _digest(plan):
        raise DeployError("plan diff_sha256 mismatch or invalid schema (plan edited)")
    if plan["id"] != plan_id:
        raise DeployError("plan id mismatch")
    for key in ("roots", "toolchain", "vcs", "cl", "branch", "stage", "include"):
        if key == "cl" and plan["cl"] is None and config["vcs"] == "p4":
            continue
        if plan[key] != config[key]:
            raise DeployError(f"plan {key} differs from current configuration; create a new plan")
    try:
        created = datetime.fromisoformat(plan["created_at"])
        now = datetime.now(timezone.utc)
        if created.tzinfo is None or created > now or now - created > PLAN_MAX_AGE:
            raise ValueError("expired/future/naive timestamp")
    except (TypeError, ValueError) as exc:
        raise DeployError(f"invalid plan timestamp: {exc}") from exc
    if not isinstance(plan["files"], list):
        raise DeployError("invalid plan file list")
    paths = []
    for entry in plan["files"]:
        if not isinstance(entry, dict) or set(entry) != {"path", "status", "before", "after"}:
            raise DeployError("invalid plan file entry")
        relative = _relative(entry["path"], "plan file")
        if not _selected(relative, config["include"]) or any(p.casefold() in IGNORED for p in relative.split("/")):
            raise DeployError("plan file is outside selected paths")
        for side in ("before", "after"):
            digest = entry[side]
            if digest is not None and (not isinstance(digest, str) or HASH_RE.fullmatch(digest) is None):
                raise DeployError("invalid file hash")
        old, new = entry["before"], entry["after"]
        status = "added" if old is None else "removed" if new is None else "identical" if old == new else "modified"
        if (old is None and new is None) or entry["status"] != status:
            raise DeployError("invalid plan file status")
        paths.append(relative)
    if paths != sorted(set(paths)):
        raise DeployError("plan file list must be sorted and unique")
    return plan


def _history(control: Path | str) -> list[dict]:
    path = _under(_state(control), "history.jsonl")
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if any(not isinstance(row, dict) for row in rows):
        raise DeployError("invalid history row")
    return rows


def append_history(control: Path | str, record: dict) -> None:
    path = _under(_state(control), "history.jsonl")
    data = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        if os.write(fd, data) != len(data):
            raise OSError("short history append")
        os.fsync(fd)
    finally:
        os.close(fd)


def _toolchain_cli(args: argparse.Namespace) -> int:
    argv = [sys.executable, "-X", "utf8", str(Path(__file__).with_name("mw.py")),
            "ue-toolchain", args.toolchain_action, "--project", args.project]
    if args.toolchain_action == "run":
        argv.extend([args.name, "--out", args.out])
        for path in args.watch:
            argv.extend(["--watch", path])
    result = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    # Keep the ue-deploy stdout a single JSON document, including on failures.
    if result.stdout:
        print(result.stdout, end="", file=sys.stderr)
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    return result.returncode


def verify_with_toolchain(config: dict, run_dir: Path, *, toolchain_runner: Callable | None = None) -> dict:
    command = toolchain_runner or _toolchain_cli
    project = config["roots"]["control"]
    if command(argparse.Namespace(toolchain_action="targets", project=project)) != 0:
        raise DeployError("ue-toolchain targets failed")
    watch = []
    for side in ("source", "mirror"):
        watch.extend(str(path) for path in _inventory(Path(config["roots"][side]), config["include"]).values())
    out = _under(run_dir, "toolchain")
    args = argparse.Namespace(toolchain_action="run", project=project, name=config["toolchain"],
                              out=str(out), watch=watch, json=False, args=None)
    if command(args) != 0:
        raise DeployError("ue-toolchain run failed (exit/error signature/watch drift/configuration)")
    metas = list(out.glob("*/meta.json"))
    if len(metas) != 1:
        raise DeployError("ue-toolchain did not produce exactly one verification record")
    meta = json.loads(metas[0].read_text(encoding="utf-8"))
    if (not isinstance(meta, dict) or meta.get("ok") is not True
            or meta.get("exit_code") != 0 or meta.get("error_line_count") != 0
            or meta.get("watched_drift_count") != 0):
        raise DeployError("ue-toolchain verification metadata reports failure")
    evidence = metas[0].parent
    for filename in ("cmd.txt", "run.log", "exit.txt", "errors.txt"):
        if not (evidence / filename).is_file():
            raise DeployError(f"ue-toolchain evidence missing: {filename}")
    log = (evidence / "run.log").read_text(encoding="utf-8")
    if ((evidence / "exit.txt").read_text(encoding="utf-8").strip() != "0"
            or (evidence / "errors.txt").read_text(encoding="utf-8").strip()
            or mw_common.scan_build_error_lines(log) or "configured: none" in log.lower()):
        raise DeployError("ue-toolchain evidence contains errors")
    return {"evidence_dir": str(evidence), "meta": meta}


def _reconcile(config: dict, plan: dict, current: dict, history_id: str | None) -> list[dict]:
    if current["files"] == plan["files"]:
        if history_id is None:
            return current["files"]
    if history_id is None:
        raise DeployError("diff drift: source or mirror changed; reconcile requires a successful history baseline")
    rows = [row for row in _history(config["roots"]["control"])
            if row.get("id") == history_id and row.get("verdict") == "success" and row.get("roots") == plan["roots"]]
    if len(rows) != 1:
        raise DeployError("reconcile baseline is not a successful deployment of these roots")
    baseline_files = rows[0].get("files")
    if (not isinstance(baseline_files, list)
            or any(not isinstance(entry, dict) or not isinstance(entry.get("path"), str)
                   or "after" not in entry for entry in baseline_files)):
        raise DeployError("reconcile baseline has an invalid file list")
    baseline = {entry["path"]: entry["after"] for entry in baseline_files}
    frozen = {entry["path"]: entry for entry in plan["files"]}
    if set(frozen) != {entry["path"] for entry in current["files"]}:
        raise DeployError("diff file-list drift cannot be reconciled; create a new plan")
    for entry in current["files"]:
        old = frozen[entry["path"]]
        if entry["after"] != old["after"]:
            raise DeployError("source drift cannot be reconciled")
        if entry["before"] != old["before"] and (entry["path"] not in baseline or baseline[entry["path"]] != entry["before"]):
            raise DeployError("mirror drift does not match the successful reconcile baseline")
    return current["files"]


def execute_plan(config: dict, plan_id: str, *, reconcile_from: str | None = None,
                 runner: Runner | None = None, toolchain_runner: Callable | None = None) -> dict:
    plan = load_plan(config, plan_id)
    vcs_mode = config["vcs"]
    control = config["roots"]["control"]
    directory = _under(_state(control), plan_id)
    run_dir = _under(directory, "run")
    run_dir.mkdir(exist_ok=False)  # single attempt: preserve previous evidence
    active_cl = config["cl"]
    record = {"id": uuid.uuid4().hex, "plan_id": plan_id, "created_at": datetime.now(timezone.utc).isoformat(),
              "verdict": "failed", "roots": config["roots"], "vcs": vcs_mode, "cl": active_cl,
              "run_dir": str(run_dir), "reconcile_from": reconcile_from, "cl_coverage": 0}
    if vcs_mode == "p4":
        record["cl_created"] = False
    if vcs_mode == "git":
        record.update(git_branch=config["branch"], git_staged=config["stage"], git_coverage=0)
    lock = _under(_state(control), "execute.lock")
    locked = False
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        locked = True
        os.close(fd)
        current = build_diff(config)
        files = _reconcile(config, plan, current, reconcile_from)
        record["files"] = files
        changes = [entry for entry in files if entry["status"] != "identical"]
        mirror = Path(config["roots"]["mirror"])
        source = Path(config["roots"]["source"])
        git_toplevel: Path | None = None
        if vcs_mode == "p4":
            # Deletion cannot be put in a CL by edit/add/reopen. Require explicit
            # human ownership first, rather than silently lose untracked files.
            for entry in changes:
                if entry["status"] == "removed":
                    if active_cl is None:
                        raise DeployError("removed files require an existing CL with those files already opened for delete")
                    if _opened(config, _under(mirror, entry["path"]), runner, cl=active_cl) not in {"delete", "move/delete"}:
                        raise DeployError("removed files must already be opened for delete in the selected CL")
            if active_cl is None and changes:
                desc = config.get("cl_desc") or f"mw ue-deploy: {config.get('source_rel') or source.name}"
                active_cl = create_pending_cl(desc, cwd=config["roots"]["game"], runner=runner)
                record["cl"] = active_cl
                record["cl_created"] = True
        elif vcs_mode == "git":
            git_toplevel, current_branch = _git_validate_repo(config, runner)
            record["git_branch"] = current_branch
        before_dir = _under(directory, "before")
        before_dir.mkdir(exist_ok=False)
        for entry in changes:
            path = _under(mirror, entry["path"])
            if entry["before"] is not None:
                backup = _under(before_dir, entry["path"])
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, backup)
                if mw_common.sha256_eol_normalized(backup) != entry["before"]:
                    raise DeployError(f"backup drift: {entry['path']}")
        for entry in changes:
            path = _under(mirror, entry["path"])
            actual = mw_common.sha256_eol_normalized(path) if path.is_file() else None
            if actual != entry["before"]:
                raise DeployError(f"mirror changed before write: {entry['path']}")
            if entry["after"] is None:
                path.unlink()
            else:
                src = _under(source, entry["path"])
                if mw_common.sha256_eol_normalized(src) != entry["after"]:
                    raise DeployError(f"source changed before write: {entry['path']}")
                path.parent.mkdir(parents=True, exist_ok=True)
                fd, temporary = tempfile.mkstemp(prefix=".ue-deploy-", dir=path.parent)
                try:
                    with os.fdopen(fd, "wb") as handle:
                        handle.write(src.read_bytes())
                        handle.flush()
                        os.fsync(handle.fileno())
                    if path.exists() and not path.stat().st_mode & stat.S_IWRITE:
                        path.chmod(path.stat().st_mode | stat.S_IWRITE)
                    os.replace(temporary, path)
                finally:
                    if os.path.exists(temporary):
                        os.unlink(temporary)
            actual = mw_common.sha256_eol_normalized(path) if path.is_file() else None
            if actual != entry["after"]:
                raise DeployError(f"readback mismatch: {entry['path']}")
        if vcs_mode == "p4" and changes:
            assert active_cl is not None
            for entry in changes:
                if entry["after"] is None:
                    continue
                path = str(_under(mirror, entry["path"]))
                verb = "add" if entry["before"] is None else "edit"
                run_p4([verb, "-c", active_cl, path], cwd=config["roots"]["game"], runner=runner)
                run_p4(["reopen", "-c", active_cl, path], cwd=config["roots"]["game"], runner=runner)
            for entry in changes:
                action = _opened(config, _under(mirror, entry["path"]), runner, cl=active_cl)
                expected = {"delete", "move/delete"} if entry["after"] is None else {"add", "edit", "move/add", "integrate", "branch"}
                if action not in expected:
                    raise DeployError(f"CL coverage missing: {entry['path']}")
                record["cl_coverage"] += 1
        elif vcs_mode == "git" and changes:
            assert git_toplevel is not None
            repo_rels = [Path(os.path.relpath(os.path.realpath(_under(mirror, entry["path"])), git_toplevel)).as_posix()
                         for entry in changes]
            if config["stage"]:
                run_git(["add", "--", *repo_rels], cwd=git_toplevel, runner=runner)
            status_map = _git_status_map(git_toplevel, repo_rels, runner)
            for entry, repo_rel in zip(changes, repo_rels):
                xy = status_map.get(_git_key(repo_rel))
                if config["stage"]:
                    staged = xy is not None and xy[0] in {"A", "M", "D", "R", "C"}
                    clean_at_head = (xy is None and (
                        (entry["after"] is not None and _git_is_tracked(git_toplevel, repo_rel, runner))
                        or (entry["after"] is None and not _git_is_tracked(git_toplevel, repo_rel, runner))
                    ))
                    if not (staged or clean_at_head):
                        raise DeployError(f"git staged coverage missing: {entry['path']}")
                else:
                    clean_at_head = (xy is None and (
                        (entry["after"] is not None and _git_is_tracked(git_toplevel, repo_rel, runner))
                        or (entry["after"] is None and not _git_is_tracked(git_toplevel, repo_rel, runner))
                    ))
                    if xy is None and not clean_at_head:
                        raise DeployError(f"git coverage missing (ignored or untracked): {entry['path']}")
                record["git_coverage"] += 1
        verification = verify_with_toolchain(config, run_dir, toolchain_runner=toolchain_runner)
        # Also detect additions/removals during validation, which --watch only
        # knows about for the files that existed at command start.
        final = build_diff(config)
        expected_after = {entry["path"]: entry["after"] for entry in files if entry["after"] is not None}
        if ({entry["path"]: entry["after"] for entry in final["files"]} != expected_after
                or any(entry["status"] != "identical" for entry in final["files"])):
            raise DeployError("source/mirror tree drift during verification")
        record.update(verdict="success", toolchain_evidence=verification["evidence_dir"])
        append_history(control, record)
        return record
    except (OSError, ValueError, mw_common.TargetConfigError, KeyboardInterrupt) as exc:
        message = "deployment interrupted" if isinstance(exc, KeyboardInterrupt) else str(exc)
        record.update(verdict="failed", error=message)
        append_history(control, record)
        raise DeployError(message) from exc
    finally:
        if locked:
            lock.unlink()


def cmd_ue_deploy(args: argparse.Namespace) -> int:
    try:
        action = args.deploy_action
        config = load_deploy_config(
            args.project,
            cl=args.cl,
            toolchain=args.toolchain,
            branch=getattr(args, "branch", None),
            stage=getattr(args, "stage", None),
            cl_desc=getattr(args, "cl_desc", None),
        )
        if action == "history":
            if args.limit < 0:
                raise DeployError("--limit must be nonnegative")
            rows = _history(config["roots"]["control"])
            rows = rows[-args.limit:] if args.limit else []
            print(json.dumps(rows, indent=2, ensure_ascii=False) if args.json else
                  ("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) or "[]"))
        elif action == "diff":
            diff = build_diff(config, check_cl=args.cl is not None)
            print(json.dumps(diff, indent=2, ensure_ascii=False) if args.json else render_diff(diff, stat_only=args.stat), end="\n" if args.json else "")
        elif action == "plan":
            plan = make_plan(config)
            path = _state(config["roots"]["control"]) / plan["id"] / "plan.json"
            print(json.dumps({"plan_id": plan["id"], "path": str(path), "plan": plan}, indent=2, ensure_ascii=False)
                  if args.json else f"plan_id={plan['id']}\n{path}")
        elif action == "execute":
            if not args.plan:
                raise DeployError("execute requires --plan <id>")
            record = execute_plan(config, args.plan, reconcile_from=args.reconcile_from)
            print(json.dumps(record, indent=2, ensure_ascii=False))
        else:
            raise DeployError(f"unknown action: {action}")
        return 0
    except (OSError, ValueError, mw_common.TargetConfigError) as exc:
        print(f"[mw ue-deploy] Error: {exc}", file=sys.stderr)
        return 1
