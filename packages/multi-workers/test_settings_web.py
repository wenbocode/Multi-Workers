"""Hermetic tests for settings_web.py (local Web UI for global/project dispatch.yml)."""
from __future__ import annotations

import http.client
import json
import pathlib
import sys
import threading

import pytest
import yaml

sys.path.insert(0, str(pathlib.Path(__file__).parent))

import mw
import mw_common
import settings_web


def _request(
    port: int,
    method: str,
    path: str,
    *,
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        req_headers = dict(headers or {})
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=payload, headers=req_headers)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def _start_bg_server(
    project_dir: pathlib.Path | None,
    default_scope: str = "global",
) -> tuple[settings_web.SettingsServer, threading.Thread]:
    server, _url = settings_web.start_settings_server(
        project_dir=project_dir, default_scope=default_scope, port=0
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def test_get_html_and_config_roundtrip_global_and_project(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    global_path = tmp_path / "home" / ".mw" / "dispatch.yml"
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    monkeypatch.setenv(mw_common.GLOBAL_DISPATCH_ENV, str(global_path))

    # Pre-seed an unrelated top-level key in global dispatch.yml to prove preservation.
    global_path.parent.mkdir(parents=True)
    global_path.write_text("custom_keep: true\n", encoding="utf-8")

    server, thread = _start_bg_server(project_dir, default_scope="global")
    try:
        port = server.server_port
        status, html = _request(port, "GET", "/")
        assert status == 200
        assert b"MW Settings" in html
        assert server.token.encode("utf-8") in html

        # Initial GET /api/config?scope=global returns builtin effective defaults.
        status, raw = _request(port, "GET", "/api/config?scope=global")
        assert status == 200
        data = json.loads(raw)["data"]
        assert data["scope"] == "global"
        assert data["effective"]["models"]["coding"] == "toa/hy4-flash"
        assert data["effective"]["model_sources"]["coding"] == "builtin"

        # Save global models, strict, thinking, fallback_models via POST /api/config.
        status, raw = _request(
            port,
            "POST",
            "/api/config",
            headers={settings_web.TOKEN_HEADER: server.token},
            body={
                "scope": "global",
                "models": {"coding": "timi/glm-5.3", "review": "openai/gpt-6.1-sol"},
                "strict": True,
                "fallback_models": {"coding": ["zai/glm-5.3", "toa/hy4-flash"]},
                "thinking": {"default": "medium", "roles": {"review": "xhigh"}},
            },
        )
        assert status == 200
        saved_resp = json.loads(raw)["data"]
        assert saved_resp["effective"]["models"]["coding"] == "timi/glm-5.3"
        assert saved_resp["effective"]["model_sources"]["coding"] == "global"
        assert saved_resp["effective"]["strict"] is True
        assert saved_resp["effective"]["thinking"]["default"]["level"] == "medium"
        assert saved_resp["effective"]["thinking"]["roles"]["review"]["level"] == "xhigh"

        # Unrelated top-level YAML key was preserved on disk.
        disk = yaml.safe_load(global_path.read_text(encoding="utf-8"))
        assert disk["custom_keep"] is True
        assert disk["models"] == {"coding": "timi/glm-5.3", "review": "openai/gpt-6.1-sol"}
        assert disk["strict"] is True
        assert disk["fallback_models"] == {"coding": ["zai/glm-5.3", "toa/hy4-flash"]}
        assert disk["thinking"] == {"default": "medium", "roles": {"review": "xhigh"}}

        # Copy global to project via POST /api/copy-global-to-project.
        status, raw = _request(
            port,
            "POST",
            "/api/copy-global-to-project",
            headers={settings_web.TOKEN_HEADER: server.token},
            body={},
        )
        assert status == 200
        proj_yml = mw_common.dispatch_config_path(project_dir)
        assert proj_yml.is_file()
        assert yaml.safe_load(proj_yml.read_text(encoding="utf-8"))["models"]["coding"] == "timi/glm-5.3"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_validation_refuses_invalid_payload_without_touching_disk(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    global_path = tmp_path / "home" / ".mw" / "dispatch.yml"
    monkeypatch.setenv(mw_common.GLOBAL_DISPATCH_ENV, str(global_path))

    server, thread = _start_bg_server(None, default_scope="global")
    try:
        port = server.server_port
        status, raw = _request(
            port,
            "POST",
            "/api/config",
            headers={settings_web.TOKEN_HEADER: server.token},
            body={
                "scope": "global",
                "models": {"coding": "unknown_prefix/foo"},
                "thinking": {"default": "not-a-level"},
            },
        )
        assert status == 400
        body = json.loads(raw)
        assert body["ok"] is False
        assert len(body["errors"]) >= 2
        assert not global_path.exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_security_blocks_bad_token_origin_and_host(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    global_path = tmp_path / "home" / ".mw" / "dispatch.yml"
    monkeypatch.setenv(mw_common.GLOBAL_DISPATCH_ENV, str(global_path))

    server, thread = _start_bg_server(None, default_scope="global")
    try:
        port = server.server_port
        # Missing token -> 403
        status, _ = _request(port, "POST", "/api/config", body={"scope": "global", "models": {}})
        assert status == 403

        # Wrong token -> 403
        status, _ = _request(
            port,
            "POST",
            "/api/config",
            headers={settings_web.TOKEN_HEADER: "wrong-token"},
            body={"scope": "global", "models": {}},
        )
        assert status == 403

        # Cross-site Origin even with valid token -> 403
        status, _ = _request(
            port,
            "POST",
            "/api/config",
            headers={
                settings_web.TOKEN_HEADER: server.token,
                "Origin": "https://evil.example",
            },
            body={"scope": "global", "models": {}},
        )
        assert status == 403

        # Evil Host header -> 403
        status, _ = _request(
            port,
            "GET",
            "/api/config",
            headers={"Host": "evil.example:9999"},
        )
        assert status == 403

        assert not global_path.exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_shutdown_endpoint_and_mw_cli_parser(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    global_path = tmp_path / "home" / ".mw" / "dispatch.yml"
    monkeypatch.setenv(mw_common.GLOBAL_DISPATCH_ENV, str(global_path))

    args = mw._parse_args(["settings", "--project", str(tmp_path), "--scope", "project", "--no-open", "--port", "0"])
    assert args.subcommand == "settings"
    assert args.scope == "project"
    assert args.no_open is True

    server, thread = _start_bg_server(tmp_path, default_scope="global")
    try:
        status, _ = _request(
            server.server_port,
            "POST",
            "/api/shutdown",
            headers={settings_web.TOKEN_HEADER: server.token},
            body={},
        )
        assert status == 200
        thread.join(timeout=3)
        assert not thread.is_alive()
    finally:
        server.server_close()
