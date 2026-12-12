"""worker_thinking.py - read-only Worker thinking-level policy (mw-worker-thinking W1).

Resolves the ``--thinking`` level for a newly spawned Worker from the control
project's ``.mw/dispatch.yml`` ``thinking:`` block. This helper is deliberately
standalone: it does not change the shared ``load_dispatch_config`` return shape,
writes no file, caches nothing, performs no network or model-capability checks
(pi clamps levels natively), and adds no dependency beyond the PyYAML already
used by the MW config readers.

Contract (design sec.2)::

    resolve_worker_thinking(project_dir, task_type) -> (level, source, error)

    * missing file / no ``thinking`` block / no effective level
        -> (None, "unset", None)
    * role override wins -> (level, "config:<role>", None)
    * otherwise default  -> (level, "config:default", None)
    * any invalid thinking block, or unreadable / non-mapping dispatch.yml
        -> (None, "invalid", "<path>: <thinking diagnostic>")

Priority is role > default > None. Level values must be exact strings from
``THINKING_LEVELS`` (no case-folding, no whitespace normalization, no
truthiness shortcut). YAML parses bare ``off``/``on``/``yes``/``no`` as
booleans and ``null``/``~`` as None; those are rejected with a quote hint
rather than silently treated as unset, so ``False`` is never mistaken for
"not configured".

Interpretation choices (documented for the reviewer):
  * ``thinking`` present -> MUST be a mapping (card: "thinking exists must be
    a mapping"). A scalar / list / bool / null block is invalid.
  * ``roles`` present -> MUST be a mapping; an empty mapping ``{}`` is
    accepted as "no overrides". A null / list / scalar / bool is invalid.
  * level VALUES (``default`` and each ``roles.<role>``) -> bool/None/other
    types/illegal levels reject the ENTIRE thinking block.
"""
from __future__ import annotations

import pathlib

import mw_common

try:
    import yaml  # PyYAML: implicit dep shared with mw_common / target.yml
except ImportError:  # pragma: no cover - PyYAML is an implicit MW dependency
    yaml = None  # type: ignore[assignment]

# Valid pi thinking levels, in documented order. Strict equality is required.
THINKING_LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh", "max")
# Configurable worker roles (``main`` is the PM window and is intentionally
# excluded). Single source of truth for both the resolver's validator and the
# ``mw thinking`` CLI argument/target checks.
THINKING_ROLES = tuple(role for role in mw_common.DISPATCH_ROLES if role != "main")

_THINKING_KEYS = ("default", "roles")


def _level_error(value: object, where: str, path: pathlib.Path) -> str | None:
    """Diagnostic for one ``default`` / ``roles.<role>`` value, else None."""
    if value is None or isinstance(value, bool):
        return (
            f"{path}: thinking.{where} must be a quoted thinking level string "
            "(YAML parses bare off/on/yes/no as booleans and null/~ as None; "
            "quote the value, e.g. \"off\", to use it as a level)"
        )
    if not isinstance(value, str) or value not in THINKING_LEVELS:
        return (
            f"{path}: thinking.{where} has invalid thinking level {value!r} "
            f"(valid: {', '.join(THINKING_LEVELS)})"
        )
    return None


def _validate_thinking(thinking: object, path: pathlib.Path) -> str | None:
    """Validate the whole ``thinking`` block; reject it ENTIRELY on any error.

    Only ``default`` and ``roles`` keys are allowed; ``roles`` maps a dispatch
    role (``mw_common.DISPATCH_ROLES`` minus ``main``) to a level. Any bad
    value, unknown key, or unknown role invalidates the whole block so that no
    illegal value is ever consumed.
    """
    if not isinstance(thinking, dict):
        return f"{path}: thinking must be a mapping (got {type(thinking).__name__})"
    unknown = [str(key) for key in thinking if key not in _THINKING_KEYS]
    if unknown:
        return (
            f"{path}: thinking has unknown key(s) {', '.join(unknown)} "
            f"(valid: {', '.join(_THINKING_KEYS)})"
        )
    if "default" in thinking:
        error = _level_error(thinking["default"], "default", path)
        if error:
            return error
    if "roles" in thinking:
        roles = thinking["roles"]
        if not isinstance(roles, dict):
            return (
                f"{path}: thinking.roles must be a mapping "
                f"(got {type(thinking['roles']).__name__})"
            )
        valid_roles = frozenset(THINKING_ROLES)
        for role, value in roles.items():
            if role not in valid_roles:
                return (
                    f"{path}: thinking.roles has unknown role {role!r} "
                    f"(valid: {', '.join(sorted(valid_roles))})"
                )
            error = _level_error(value, f"roles.{role}", path)
            if error:
                return error
    return None


def validate_thinking(thinking: object, path: pathlib.Path) -> str | None:
    """Public strict validator for config writers (single rule set).

    ``mw thinking`` calls this before ANY write, so a CLI-produced config is
    validated by exactly the same rules the launcher resolver consumes. The
    returned diagnostic may embed raw config values; CLI callers must never
    print it verbatim — only fixed, sanitized messages belong on stderr.
    """
    return _validate_thinking(thinking, path)


def resolve_worker_thinking_file(
    path: pathlib.Path, task_type: str
) -> tuple[str | None, str, str | None]:
    """Resolve the thinking level from one dispatch.yml -> ``(level, source, error)``."""
    if not path.exists():
        return (None, "unset", None)
    if yaml is None:  # pragma: no cover - dependency guard
        return (None, "invalid", f"{path}: thinking config unreadable (PyYAML not installed)")
    try:
        text = path.read_text(encoding="utf-8-sig")  # strip a UTF-8 BOM if present
        data = yaml.safe_load(text)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return (
            None,
            "invalid",
            f"{path}: dispatch.yml unreadable while reading thinking config: {exc}",
        )
    if data is None:  # empty / comment-only file -> nothing configured
        return (None, "unset", None)
    if not isinstance(data, dict):
        return (
            None,
            "invalid",
            f"{path}: dispatch.yml must be a mapping at top level (thinking config)",
        )
    if "thinking" not in data:
        return (None, "unset", None)  # valid config, other top-level keys unaffected

    thinking = data["thinking"]
    error = _validate_thinking(thinking, path)
    if error:
        return (None, "invalid", error)

    roles = thinking.get("roles") or {}
    key = task_type if isinstance(task_type, str) else ""
    role = mw_common.TASK_TYPE_TO_ROLE.get(key, "coding")
    if role in roles:
        return (roles[role], f"config:{role}", None)
    if "default" in thinking:
        return (thinking["default"], "config:default", None)
    return (None, "unset", None)  # empty / roles-only block with no effective level


def resolve_worker_thinking(
    project_dir: pathlib.Path, task_type: str
) -> tuple[str | None, str, str | None]:
    """Resolve the thinking level from <project_dir>/.mw/dispatch.yml only."""
    return resolve_worker_thinking_file(
        mw_common.dispatch_config_path(pathlib.Path(project_dir)),
        task_type,
    )


def resolve_effective_worker_thinking(
    project_dir: pathlib.Path | None,
    task_type: str,
    *,
    include_project: bool = True,
) -> tuple[str | None, str, str | None]:
    """Resolve effective thinking across project > global (~/.mw/dispatch.yml) > builtin.

    Source tags:
      - project layer: ``config:<role>`` / ``config:default``
      - global layer:  ``global:<role>`` / ``global:default``
      - builtin layer: ``builtin:<role>`` / ``builtin:default``
      - none:          ``unset``

    A broken project layer returns ``(None, "invalid", error)`` immediately so
    broken project config is never silently masked. A broken global layer is
    fail-soft when resolving for a project (falls through to builtin), and
    returns ``(None, "invalid", error)`` when ``include_project=False``.
    """
    layers: list[tuple[str, pathlib.Path]] = []
    if include_project and project_dir is not None:
        layers.append(("config", mw_common.dispatch_config_path(pathlib.Path(project_dir))))
    layers.append(("global", mw_common.global_dispatch_config_path()))
    layers.append(("builtin", mw_common.builtin_dispatch_config_path()))

    for prefix, path in layers:
        level, source, error = resolve_worker_thinking_file(path, task_type)
        if error:
            if prefix == "config" or (prefix == "global" and not include_project):
                return (None, "invalid", error)
            continue
        if level is not None:
            if prefix != "config" and source.startswith("config:"):
                source = f"{prefix}:{source.split(':', 1)[1]}"
            return (level, source, None)
    return (None, "unset", None)
