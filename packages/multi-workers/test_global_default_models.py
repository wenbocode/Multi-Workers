"""Regression tests for 3-layer dispatch defaults (project > global > builtin),
CLI `--global` flags for `mw model` and `mw thinking`, `mw init` default copy,
launcher effective resolution, and TS/Python builtin parity.
"""
from __future__ import annotations

import pathlib
import re
import sys

import pytest
import yaml

sys.path.insert(0, str(pathlib.Path(__file__).parent))

import launcher
import mw
import mw_common
import worker_thinking


def _run_model(monkeypatch: pytest.MonkeyPatch, *argv: str) -> int:
    monkeypatch.setattr(sys, "argv", ["mw", "model", *argv])
    return mw.cmd_model(mw._parse_args())


def _run_thinking(monkeypatch: pytest.MonkeyPatch, *argv: str) -> int:
    monkeypatch.setattr(sys, "argv", ["mw", "thinking", *argv])
    return mw.cmd_thinking(mw._parse_args())


def test_effective_dispatch_config_precedence_and_partial_override(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    global_path = tmp_path / "home" / ".mw" / "dispatch.yml"
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    monkeypatch.setenv(mw_common.GLOBAL_DISPATCH_ENV, str(global_path))

    # Layer 1 only: builtin template applies when neither global nor project exists.
    eff, errs = mw_common.load_effective_dispatch_config(project_dir)
    assert errs == []
    assert eff["models"]["main"] == "toa/hy4-flash"
    assert eff["models"]["review"] == "zhient/codex-auto-review"
    assert eff["models"]["vision"] == "toa/hy4"
    assert eff["strict"] is False
    assert all(src == "builtin" for src in eff["model_sources"].values())
    assert eff["strict_source"] == "builtin"

    # Layer 2: global overrides selected roles + strict; unset roles stay builtin.
    global_path.parent.mkdir(parents=True)
    global_path.write_text(
        yaml.safe_dump(
            {
                "strict": True,
                "models": {"coding": "timi/glm-5.3", "review": "timi/gpt-5.6-sol"},
                "fallback_models": {"coding": ["zai/glm-5.3"]},
                "thinking": {"default": "medium", "roles": {"review": "xhigh"}},
            }
        ),
        encoding="utf-8",
    )
    eff, errs = mw_common.load_effective_dispatch_config(project_dir)
    assert errs == []
    assert eff["models"]["coding"] == "timi/glm-5.3"
    assert eff["model_sources"]["coding"] == "global"
    assert eff["models"]["review"] == "timi/gpt-5.6-sol"
    assert eff["model_sources"]["review"] == "global"
    assert eff["models"]["vision"] == "toa/hy4"
    assert eff["model_sources"]["vision"] == "builtin"
    assert eff["strict"] is True
    assert eff["strict_source"] == "global"

    # Layer 3: project overrides one role; global & builtin remain for others.
    proj_yml = mw_common.dispatch_config_path(project_dir)
    proj_yml.parent.mkdir(parents=True)
    proj_yml.write_text(
        yaml.safe_dump(
            {
                "strict": False,
                "models": {"coding": "openai/gpt-6.1-sol"},
                "fallback_models": {"review": ["timi/glm-5.3"]},
                "thinking": {"roles": {"coding": "low"}},
            }
        ),
        encoding="utf-8",
    )
    eff, errs = mw_common.load_effective_dispatch_config(project_dir)
    assert errs == []
    assert eff["models"]["coding"] == "openai/gpt-6.1-sol"
    assert eff["model_sources"]["coding"] == "project"
    assert eff["models"]["review"] == "timi/gpt-5.6-sol"
    assert eff["model_sources"]["review"] == "global"
    assert eff["models"]["vision"] == "toa/hy4"
    assert eff["model_sources"]["vision"] == "builtin"
    assert eff["strict"] is False
    assert eff["strict_source"] == "project"

    # Fallback models merge per task_type: project > global > builtin.
    fb, fb_src, fb_errs = mw_common.load_effective_fallback_models(project_dir)
    assert fb_errs == []
    assert fb["review"] == ["timi/glm-5.3"] and fb_src["review"] == "project"
    assert fb["coding"] == ["zai/glm-5.3"] and fb_src["coding"] == "global"
    assert fb_src["research"] == "builtin"

    # Thinking merges project > global > builtin.
    assert worker_thinking.resolve_effective_worker_thinking(project_dir, "coding") == (
        "low",
        "config:coding",
        None,
    )
    assert worker_thinking.resolve_effective_worker_thinking(project_dir, "review") == (
        "xhigh",
        "global:review",
        None,
    )
    assert worker_thinking.resolve_effective_worker_thinking(project_dir, "research") == (
        "medium",
        "global:default",
        None,
    )


def test_broken_global_fails_soft_to_builtin_and_project(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    global_path = tmp_path / "home" / ".mw" / "dispatch.yml"
    global_path.parent.mkdir(parents=True)
    global_path.write_text("models: [broken\n", encoding="utf-8")
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    monkeypatch.setenv(mw_common.GLOBAL_DISPATCH_ENV, str(global_path))

    eff, errs = mw_common.load_effective_dispatch_config(project_dir)
    assert len(errs) == 1 and "global" in errs[0]
    assert eff["models"]["coding"] == "toa/hy4-flash"
    assert eff["model_sources"]["coding"] == "builtin"

    assert worker_thinking.resolve_effective_worker_thinking(project_dir, "coding") == (
        "high",
        "builtin:default",
        None,
    )


def test_model_and_thinking_cli_global_scope(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    global_path = tmp_path / "home" / ".mw" / "dispatch.yml"
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    monkeypatch.setenv(mw_common.GLOBAL_DISPATCH_ENV, str(global_path))
    monkeypatch.setattr(mw_common, "model_images", lambda _value: "unknown")

    # Without --project or --global, model set fails cleanly.
    assert _run_model(monkeypatch, "set", "coding", "timi/glm-5.3") == 1
    assert "--project is required" in capsys.readouterr().err

    # Set global role, strict, fallback, and thinking without --project.
    assert _run_model(monkeypatch, "set", "coding", "timi/glm-5.3", "--global") == 0
    assert _run_model(monkeypatch, "strict", "on", "--global") == 0
    assert _run_model(monkeypatch, "set-fallback", "coding", "zai/glm-5.3", "--global") == 0
    assert _run_thinking(monkeypatch, "set", "default", "low", "--global") == 0
    capsys.readouterr()

    # Global file holds only what was explicitly written.
    saved = yaml.safe_load(global_path.read_text(encoding="utf-8"))
    assert saved["models"] == {"coding": "timi/glm-5.3"}
    assert saved["strict"] is True
    assert saved["fallback_models"] == {"coding": ["zai/glm-5.3"]}
    assert saved["thinking"] == {"default": "low"}

    # Project show reflects global + builtin sources.
    assert _run_model(monkeypatch, "show", f"--project={project_dir}") == 0
    out = capsys.readouterr().out
    assert "coding: timi/glm-5.3 [global]" in out
    assert "review: zhient/codex-auto-review [builtin]" in out
    assert "strict: on [global]" in out
    assert "fallback coding: zai/glm-5.3 [global]" in out

    # Project set only writes the one role to project file (never bakes global/builtin).
    assert _run_model(monkeypatch, "set", "review", "openai/gpt-6.1-sol", f"--project={project_dir}") == 0
    proj_saved = yaml.safe_load(mw_common.dispatch_config_path(project_dir).read_text(encoding="utf-8"))
    assert proj_saved == {"models": {"review": "openai/gpt-6.1-sol"}}

    # Thinking show reflects global default.
    capsys.readouterr()
    assert _run_thinking(monkeypatch, "show", f"--project={project_dir}") == 0
    t_out = capsys.readouterr().out
    assert "default: low [global:default]" in t_out
    assert "coding: low [global:default]" in t_out

    # Global show works without --project.
    capsys.readouterr()
    assert _run_model(monkeypatch, "show", "--global") == 0
    g_out = capsys.readouterr().out
    assert "global config:" in g_out
    assert "coding: timi/glm-5.3 [global]" in g_out

    capsys.readouterr()
    assert _run_thinking(monkeypatch, "show", "--global") == 0
    gt_out = capsys.readouterr().out
    assert "global config:" in gt_out
    assert "default: low [global:default]" in gt_out

    # Clear global restores builtin fallback.
    assert _run_model(monkeypatch, "clear", "coding", "--global") == 0
    assert _run_thinking(monkeypatch, "clear", "all", "--global") == 0
    eff, _errs = mw_common.load_effective_dispatch_config(project_dir)
    assert eff["models"]["coding"] == "toa/hy4-flash"
    assert eff["model_sources"]["coding"] == "builtin"
    assert worker_thinking.resolve_effective_worker_thinking(project_dir, "coding") == (
        "high",
        "builtin:default",
        None,
    )


def test_mw_init_copies_global_dispatch_when_missing_and_never_overwrites(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    global_path = tmp_path / "home" / ".mw" / "dispatch.yml"
    monkeypatch.setenv(mw_common.GLOBAL_DISPATCH_ENV, str(global_path))
    monkeypatch.setattr(mw, "_check_bundle", lambda: True)
    fake_bundle = tmp_path / "agent-team-loop.js"
    fake_bundle.write_text("// stub\n", encoding="utf-8")
    monkeypatch.setattr(mw, "_bundle_path", lambda: fake_bundle)
    monkeypatch.setattr(mw, "_global_ext_dir", lambda: tmp_path / "no-global-ext")

    def run_init(project_dir: pathlib.Path) -> int:
        monkeypatch.setattr(
            sys, "argv", ["mw", "init", f"--project={project_dir}", "--no-framework"]
        )
        return mw.cmd_init(mw._parse_args())

    # Case 1: global absent -> init does not fabricate project dispatch.yml.
    proj_no_global = tmp_path / "proj-no-global"
    proj_no_global.mkdir()
    assert run_init(proj_no_global) == 0
    assert not mw_common.dispatch_config_path(proj_no_global).exists()

    # Case 2: global present -> init copies it verbatim into new project.
    global_path.parent.mkdir(parents=True)
    global_text = "# user global defaults\nmodels:\n  coding: timi/glm-5.3\n"
    global_path.write_text(global_text, encoding="utf-8")
    proj_with_global = tmp_path / "proj-with-global"
    proj_with_global.mkdir()
    capsys.readouterr()
    assert run_init(proj_with_global) == 0
    assert mw_common.dispatch_config_path(proj_with_global).read_text(encoding="utf-8") == global_text
    assert "Default dispatch config copied" in capsys.readouterr().out

    # Case 3: project already has dispatch.yml -> init never overwrites.
    proj_existing = tmp_path / "proj-existing"
    existing_yml = mw_common.dispatch_config_path(proj_existing)
    existing_yml.parent.mkdir(parents=True)
    existing_text = "models:\n  coding: openai/gpt-6.1-sol\n"
    existing_yml.write_text(existing_text, encoding="utf-8")
    assert run_init(proj_existing) == 0
    assert existing_yml.read_text(encoding="utf-8") == existing_text


def test_launcher_uses_effective_global_and_builtin_defaults(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    global_path = tmp_path / "home" / ".mw" / "dispatch.yml"
    monkeypatch.setenv(mw_common.GLOBAL_DISPATCH_ENV, str(global_path))

    task_file = tmp_path / "task.md"
    task_file.write_text("type: coding\n\n# Task\n", encoding="utf-8")
    entry = {"cli": "pi", "task_key": "t1", "task_path": str(task_file)}

    # Builtin applies when neither project nor global exists.
    assert launcher._resolve_entry_model(entry, tmp_path) == ("toa/hy4-flash", "config:coding")
    assert launcher._fallback_values(tmp_path, "coding") == ["zhient/gpt-6.1-sol", "zai/glm-5.3"]
    assert launcher._resolve_spawn_thinking(tmp_path, entry) == ("high", "builtin:default")

    # Global overrides builtin.
    global_path.parent.mkdir(parents=True)
    global_path.write_text(
        yaml.safe_dump(
            {
                "models": {"coding": "timi/glm-5.3"},
                "fallback_models": {"coding": ["zai/glm-5.3"]},
                "thinking": {"default": "medium"},
            }
        ),
        encoding="utf-8",
    )
    assert launcher._resolve_entry_model(entry, tmp_path) == ("timi/glm-5.3", "config:coding")
    assert launcher._fallback_values(tmp_path, "coding") == ["zai/glm-5.3"]
    assert launcher._resolve_spawn_thinking(tmp_path, entry) == ("medium", "global:default")


def test_ts_builtin_dispatch_defaults_match_python_template() -> None:
    py_cfg, err = mw_common.load_dispatch_config_file(mw_common.builtin_dispatch_config_path())
    assert err is None
    ts_path = (
        pathlib.Path(__file__).resolve().parents[1]
        / "coding-agent"
        / "src"
        / "extensions"
        / "agent-team-loop"
        / "shared"
        / "dispatch-models.ts"
    )
    ts_text = ts_path.read_text(encoding="utf-8")
    block_m = re.search(
        r"export const BUILTIN_DISPATCH_MODELS:[^=]+=\s*\{([^}]+)\};", ts_text, re.DOTALL
    )
    assert block_m is not None
    ts_models = dict(re.findall(r"(\w+):\s*\"([^\"]+)\"", block_m.group(1)))
    assert ts_models == py_cfg["models"]
    strict_m = re.search(r"export const BUILTIN_DISPATCH_STRICT\s*=\s*(true|false);", ts_text)
    assert strict_m is not None
    assert (strict_m.group(1) == "true") is bool(py_cfg.get("strict", False))
