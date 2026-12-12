"""settings_web.py - Local loopback Web UI for editing MW dispatch.yml settings.

Serves a zero-dependency single-page editor bound strictly to 127.0.0.1 with
per-session CSRF token + Host/Origin verification. Supports editing both
user-global defaults (~/.mw/dispatch.yml) and an optional project override
(<project>/.mw/dispatch.yml) while reusing mw_common and worker_thinking
validators and atomic YAML writes.
"""
from __future__ import annotations

import hmac
import http.server
import json
import os
import pathlib
import secrets
import socketserver
import sys
import threading
import urllib.parse
import webbrowser
from typing import Any

import mw_common
import thinking_config
import worker_thinking

HOST = "127.0.0.1"
BODY_LIMIT_BYTES = 256 * 1024
TOKEN_HEADER = "X-MW-Settings-Token"
HTML_PATH = pathlib.Path(__file__).with_name("settings_web.html")


def _atomic_write_text(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _target_path(scope: str, project_dir: pathlib.Path | None) -> pathlib.Path:
    if scope == "global":
        return mw_common.global_dispatch_config_path()
    if scope == "project" and project_dir is not None:
        return mw_common.dispatch_config_path(project_dir)
    raise ValueError(f"Unsupported scope {scope!r} (project_dir={project_dir})")


def _read_raw_yaml_mapping(path: pathlib.Path) -> tuple[dict[str, Any], str | None]:
    if not path.exists():
        return {}, None
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return {}, f"dispatch.yml unreadable: {exc}"
    if data is None:
        return {}, None
    if not isinstance(data, dict):
        return {}, "dispatch.yml must be a YAML mapping at top level"
    return data, None


def _discover_available_models(
    effective_models: dict[str, str],
    effective_fallbacks: dict[str, list[str]],
) -> list[str]:
    """Best-effort model suggestions for browser autocomplete (never fails)."""
    found: set[str] = set()
    for val in effective_models.values():
        if val:
            found.add(val)
    for chain in effective_fallbacks.values():
        for val in chain:
            if val:
                found.add(val)

    builtin_cfg, _ = mw_common.load_dispatch_config_file(mw_common.builtin_dispatch_config_path())
    for val in builtin_cfg.get("models", {}).values():
        found.add(val)
    builtin_fb, _ = mw_common.load_fallback_models_file(mw_common.builtin_dispatch_config_path())
    for chain in builtin_fb.values():
        found.update(chain)

    # Best-effort read of ~/.pi/agent/models.json (custom/registered models).
    try:
        models_json = mw_common.agent_config_dir() / "models.json"
        if models_json.is_file():
            raw = json.loads(models_json.read_text(encoding="utf-8"))
            providers = raw.get("providers") if isinstance(raw, dict) else None
            if isinstance(providers, dict):
                for prov_id, prov_cfg in providers.items():
                    prefix = mw_common.PROVIDER_ID_TO_PREFIX.get(str(prov_id))
                    if not prefix or not isinstance(prov_cfg, dict):
                        continue
                    models_list = prov_cfg.get("models")
                    if not isinstance(models_list, list):
                        continue
                    for item in models_list:
                        if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"].strip():
                            found.add(f"{prefix}/{item['id'].strip()}")
    except Exception:  # noqa: BLE001 - best-effort autocomplete
        pass

    return sorted(found)


def build_config_snapshot(scope: str, project_dir: pathlib.Path | None) -> dict[str, Any]:
    """Build the full JSON payload for GET /api/config."""
    if scope not in ("global", "project"):
        raise ValueError(f"Invalid scope {scope!r} (valid: global, project)")
    if scope == "project" and project_dir is None:
        raise ValueError("Project scope is unavailable without --project")

    is_global = scope == "global"
    target = _target_path(scope, project_dir)
    global_path = mw_common.global_dispatch_config_path()
    project_path = mw_common.dispatch_config_path(project_dir) if project_dir is not None else None

    raw_cfg, raw_err = mw_common.load_dispatch_config_file(target)
    raw_fb, raw_fb_err = mw_common.load_fallback_models_file(target)
    raw_doc, raw_doc_err = _read_raw_yaml_mapping(target)
    raw_thinking_block = raw_doc.get("thinking") if isinstance(raw_doc.get("thinking"), dict) else {}
    raw_thinking_err = (
        worker_thinking.validate_thinking(raw_doc["thinking"], target)
        if "thinking" in raw_doc
        else None
    )

    eff_cfg, eff_errs = mw_common.load_effective_dispatch_config(
        project_dir, include_project=not is_global
    )
    eff_fb, eff_fb_sources, eff_fb_errs = mw_common.load_effective_fallback_models(
        project_dir, include_project=not is_global
    )

    default_thinking, default_thinking_src = thinking_config._effective_default_thinking(
        raw_doc if not raw_thinking_err else {}, is_global=is_global
    )
    eff_thinking_roles: dict[str, dict[str, str | None]] = {}
    for role in worker_thinking.THINKING_ROLES:
        level, src, _err = worker_thinking.resolve_effective_worker_thinking(
            project_dir, role, include_project=not is_global
        )
        eff_thinking_roles[role] = {"level": level, "source": src}

    errors: list[str] = []
    for err in (raw_err, raw_fb_err, raw_doc_err, raw_thinking_err):
        if err and err not in errors:
            errors.append(err)
    for err in eff_errs + eff_fb_errs:
        if err and err not in errors:
            errors.append(err)

    raw_strict = raw_cfg.get("strict") if "strict" in raw_cfg else None
    raw_thinking_default = (
        raw_thinking_block.get("default")
        if isinstance(raw_thinking_block.get("default"), str) and not raw_thinking_err
        else None
    )
    raw_thinking_roles = (
        dict(raw_thinking_block.get("roles"))
        if isinstance(raw_thinking_block.get("roles"), dict) and not raw_thinking_err
        else {}
    )

    return {
        "scope": scope,
        "target_path": str(target),
        "exists": target.exists(),
        "global_path": str(global_path),
        "global_exists": global_path.exists(),
        "project_path": str(project_path) if project_path is not None else None,
        "project_dir": str(project_dir) if project_dir is not None else None,
        "raw": {
            "models": dict(raw_cfg.get("models", {})),
            "strict": raw_strict,
            "fallback_models": {k: list(v) for k, v in raw_fb.items()},
            "thinking": {
                "default": raw_thinking_default,
                "roles": raw_thinking_roles,
            },
        },
        "effective": {
            "models": dict(eff_cfg.get("models", {})),
            "model_sources": dict(eff_cfg.get("model_sources", {})),
            "strict": bool(eff_cfg.get("strict", False)),
            "strict_source": eff_cfg.get("strict_source", "default"),
            "fallback_models": {k: list(v) for k, v in eff_fb.items()},
            "fallback_sources": dict(eff_fb_sources),
            "thinking": {
                "default": {"level": default_thinking, "source": default_thinking_src},
                "roles": eff_thinking_roles,
            },
        },
        "errors": errors,
        "schema": {
            "roles": list(mw_common.DISPATCH_ROLES),
            "fallback_task_types": sorted(mw_common.FALLBACK_TASK_TYPES),
            "fallback_max_models": mw_common.FALLBACK_MAX_MODELS,
            "thinking_roles": list(worker_thinking.THINKING_ROLES),
            "thinking_levels": list(worker_thinking.THINKING_LEVELS),
            "known_prefixes": sorted(mw_common.KNOWN_MODEL_PREFIXES),
        },
        "available_models": _discover_available_models(
            eff_cfg.get("models", {}), eff_fb
        ),
    }


def validate_and_save_config(
    scope: str,
    project_dir: pathlib.Path | None,
    payload: Any,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Validate incoming JSON settings and atomically update target dispatch.yml."""
    if not isinstance(payload, dict):
        return None, ["Request body must be a JSON object"]
    try:
        target = _target_path(scope, project_dir)
    except ValueError as exc:
        return None, [str(exc)]

    errors: list[str] = []

    # 1. Validate models
    raw_models = payload.get("models", {})
    cleaned_models: dict[str, str] = {}
    if not isinstance(raw_models, dict):
        errors.append("models must be an object")
    else:
        for role, val in raw_models.items():
            if role not in mw_common.DISPATCH_ROLES:
                errors.append(f"Unknown model role {role!r}")
                continue
            if val is None or (isinstance(val, str) and not val.strip()):
                continue
            if not isinstance(val, str):
                errors.append(f"models.{role} must be a string")
                continue
            text = val.strip()
            prefix, model_id = mw_common.parse_model_value(text)
            if not prefix or not model_id or "/" in model_id:
                errors.append(f"models.{role} must be 'prefix/model', got {text!r}")
                continue
            if prefix not in mw_common.KNOWN_MODEL_PREFIXES:
                errors.append(
                    f"models.{role} has unknown prefix {prefix!r} "
                    f"(valid: {', '.join(sorted(mw_common.KNOWN_MODEL_PREFIXES))})"
                )
                continue
            cleaned_models[role] = f"{prefix}/{model_id}"

    # 2. Validate strict
    raw_strict = payload.get("strict", None)
    if raw_strict is not None and not isinstance(raw_strict, bool):
        errors.append("strict must be true, false, or null (inherit)")

    # 3. Validate fallback_models
    raw_fb = payload.get("fallback_models", {})
    cleaned_fb: dict[str, list[str]] = {}
    if not isinstance(raw_fb, dict):
        errors.append("fallback_models must be an object")
    else:
        non_empty_fb: dict[str, Any] = {}
        for task_type, chain in raw_fb.items():
            if chain is None or chain == []:
                continue
            non_empty_fb[task_type] = chain
        if non_empty_fb:
            validated_fb, fb_err = mw_common.validate_fallback_models(non_empty_fb)
            if fb_err:
                errors.append(fb_err)
            else:
                cleaned_fb = validated_fb

    # 4. Validate thinking
    raw_thinking = payload.get("thinking", {})
    cleaned_thinking: dict[str, Any] = {}
    if raw_thinking is None:
        raw_thinking = {}
    if not isinstance(raw_thinking, dict):
        errors.append("thinking must be an object")
    else:
        t_default = raw_thinking.get("default")
        if t_default is not None and t_default != "":
            cleaned_thinking["default"] = t_default
        t_roles = raw_thinking.get("roles", {})
        if t_roles is not None:
            if not isinstance(t_roles, dict):
                errors.append("thinking.roles must be an object")
            else:
                kept_roles = {
                    role: lvl
                    for role, lvl in t_roles.items()
                    if lvl is not None and lvl != ""
                }
                if kept_roles:
                    cleaned_thinking["roles"] = kept_roles
        if cleaned_thinking:
            t_err = worker_thinking.validate_thinking(cleaned_thinking, target)
            if t_err:
                errors.append(t_err)

    if errors:
        return None, errors

    # Preserve unrelated top-level YAML keys in target file.
    existing, read_err = _read_raw_yaml_mapping(target)
    if read_err:
        return None, [f"Existing {target} is unreadable ({read_err}); fix or remove it first"]

    updated = dict(existing)
    if cleaned_models:
        updated["models"] = cleaned_models
    else:
        updated.pop("models", None)

    if raw_strict is None:
        updated.pop("strict", None)
    else:
        updated["strict"] = raw_strict

    if cleaned_fb:
        updated["fallback_models"] = cleaned_fb
    else:
        updated.pop("fallback_models", None)

    if cleaned_thinking:
        updated["thinking"] = cleaned_thinking
    else:
        updated.pop("thinking", None)

    import yaml

    serialized = yaml.safe_dump(
        updated, allow_unicode=True, default_flow_style=False, sort_keys=True
    )
    try:
        _atomic_write_text(target, serialized)
    except OSError as exc:
        return None, [f"Failed writing {target}: {exc}"]

    return build_config_snapshot(scope, project_dir), []


def copy_global_to_project(project_dir: pathlib.Path | None) -> tuple[dict[str, Any] | None, str | None]:
    if project_dir is None:
        return None, "No project directory configured"
    global_path = mw_common.global_dispatch_config_path()
    if not global_path.is_file():
        return None, f"Global config does not exist yet: {global_path}"
    try:
        content = global_path.read_text(encoding="utf-8")
        _atomic_write_text(mw_common.dispatch_config_path(project_dir), content)
    except OSError as exc:
        return None, f"Failed copying global config: {exc}"
    return build_config_snapshot("project", project_dir), None


class SettingsServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        *,
        project_dir: pathlib.Path | None,
        default_scope: str,
        token: str,
    ) -> None:
        self.project_dir = project_dir
        self.default_scope = default_scope
        self.token = token
        super().__init__(server_address, _SettingsHandler)


class _SettingsHandler(http.server.BaseHTTPRequestHandler):
    server: SettingsServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def _allowed_hosts(self) -> set[str]:
        port = self.server.server_port
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _check_host(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        return host in self._allowed_hosts()

    def _check_write_auth(self) -> bool:
        if not self._check_host():
            return False
        origin = (self.headers.get("Origin") or "").strip().lower()
        if origin:
            allowed_origins = {f"http://{h}" for h in self._allowed_hosts()}
            if origin not in allowed_origins:
                return False
        sent = (self.headers.get(TOKEN_HEADER) or "").strip()
        return bool(sent) and hmac.compare_digest(sent, self.server.token)

    def _send_json(self, status: int, body: dict[str, Any]) -> None:
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_html(self, html: str) -> None:
        raw = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> tuple[Any, str | None]:
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except ValueError:
            return None, "Invalid Content-Length"
        if length < 0 or length > BODY_LIMIT_BYTES:
            return None, "Request body exceeds size limit"
        if length == 0:
            return {}, None
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8")), None
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return None, f"Invalid JSON: {exc}"

    def do_GET(self) -> None:  # noqa: N802
        if not self._check_host():
            self._send_json(403, {"ok": False, "error": "Forbidden host"})
            return
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path in ("/", "/index.html"):
            try:
                template = HTML_PATH.read_text(encoding="utf-8")
            except OSError as exc:
                self._send_json(500, {"ok": False, "error": f"UI asset missing: {exc}"})
                return
            boot = json.dumps(
                {
                    "token": self.server.token,
                    "default_scope": self.server.default_scope,
                    "has_project": self.server.project_dir is not None,
                },
                ensure_ascii=False,
            )
            html = template.replace("__MW_SETTINGS_BOOT__", boot)
            self._send_html(html)
            return

        if parsed.path == "/api/config":
            qs = urllib.parse.parse_qs(parsed.query)
            scope = (qs.get("scope", [self.server.default_scope])[0] or self.server.default_scope).strip()
            try:
                snapshot = build_config_snapshot(scope, self.server.project_dir)
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            self._send_json(200, {"ok": True, "data": snapshot})
            return

        self._send_json(404, {"ok": False, "error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        if not self._check_write_auth():
            self._send_json(403, {"ok": False, "error": "Forbidden: invalid host, origin, or token"})
            return
        parsed = urllib.parse.urlsplit(self.path)
        body, err = self._read_json_body()
        if err:
            self._send_json(400, {"ok": False, "error": err})
            return

        if parsed.path == "/api/config":
            scope = (
                body.get("scope", self.server.default_scope)
                if isinstance(body, dict)
                else self.server.default_scope
            )
            data, errors = validate_and_save_config(scope, self.server.project_dir, body)
            if errors:
                self._send_json(400, {"ok": False, "errors": errors, "error": "; ".join(errors)})
                return
            self._send_json(200, {"ok": True, "data": data})
            return

        if parsed.path == "/api/copy-global-to-project":
            data, copy_err = copy_global_to_project(self.server.project_dir)
            if copy_err:
                self._send_json(400, {"ok": False, "error": copy_err})
                return
            self._send_json(200, {"ok": True, "data": data})
            return

        if parsed.path == "/api/shutdown":
            self._send_json(200, {"ok": True, "message": "Shutting down"})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return

        self._send_json(404, {"ok": False, "error": "Not found"})


def start_settings_server(
    *,
    project_dir: pathlib.Path | None = None,
    default_scope: str = "global",
    port: int = 0,
) -> tuple[SettingsServer, str]:
    """Create and bind a loopback SettingsServer; returns (server, url)."""
    if default_scope == "project" and project_dir is None:
        default_scope = "global"
    token = secrets.token_urlsafe(32)
    server = SettingsServer(
        (HOST, port),
        project_dir=project_dir,
        default_scope=default_scope,
        token=token,
    )
    url = f"http://{HOST}:{server.server_port}/"
    return server, url


def run_settings_cli(
    *,
    project_dir: pathlib.Path | None = None,
    default_scope: str = "global",
    port: int = 0,
    no_open: bool = False,
) -> int:
    try:
        server, url = start_settings_server(
            project_dir=project_dir,
            default_scope=default_scope,
            port=port,
        )
    except OSError as exc:
        print(f"[mw settings] Error starting local server: {exc}", file=sys.stderr)
        return 1

    print(f"[mw settings] URL: {url}", flush=True)
    print(f"[mw settings] Global config: {mw_common.global_dispatch_config_path()}", flush=True)
    if project_dir is not None:
        print(f"[mw settings] Project config: {mw_common.dispatch_config_path(project_dir)}", flush=True)
    if not no_open:
        try:
            webbrowser.open(url)
        except Exception as exc:  # noqa: BLE001
            print(f"[mw settings] Warning: could not open browser automatically: {exc}", file=sys.stderr)
    print("[mw settings] Press Ctrl+C or click 'Stop Server' in the page to exit.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
