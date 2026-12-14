"""Regression tests for MW Lite (mw_lite.py) and one-click codex-lite retirement."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

MW_DIR = Path(__file__).resolve().parent
MW_LITE = MW_DIR / "mw_lite.py"
CODEX_PM = MW_DIR / "codex_pm.py"


def _run(script: Path, *args: str, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("MW_DISABLE_CODEX_LITE", None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=30,
    )


def _setup_project(tmp_path: Path) -> Path:
    proj = tmp_path / "proj"
    (proj / ".agenticdoc").mkdir(parents=True)
    (proj / ".mw").mkdir(parents=True)
    (proj / ".mw" / "target.yml").write_text(f"workspace: {proj.as_posix()}\n", encoding="utf-8")
    (proj / "app.py").write_text("print('ok')\n", encoding="utf-8")
    return proj


def _fill_lite_doc(doc_path: Path) -> None:
    text = doc_path.read_text(encoding="utf-8")
    text = text.replace(
        "<!-- 写明预期交付，以及它如何对应 .agenticdoc/goal.md。 -->",
        "交付最小验证功能，与项目目标一致。",
    )
    text = text.replace(
        "<!-- 写明工作区、可改文件和本次交付边界。 -->",
        "仅修改 app.py，不涉及其他模块。",
    )
    text = text.replace(
        "<!-- 每条标准使用 - AC-001: ... 格式，并写明可观察的结果。 -->",
        "- AC-001: 运行 app.py 返回退出码 0 并打印 ok",
    )
    text = text.replace(
        "<!-- 写明下一位接手者需要知道的现状、已跑命令、已知坑点与下一步。 -->",
        "已完成初始化，下一步执行验收命令。",
    )
    doc_path.write_text(text, encoding="utf-8")


def test_mw_lite_full_lifecycle_with_custom_agent_claim(tmp_path: Path) -> None:
    proj = _setup_project(tmp_path)
    r = _run(MW_LITE, "init", "--project", str(proj), "--key", "wb-task", "--claim-id", "workbuddy")
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    assert data["workflow"] == "mw-lite"
    assert data["claim_id"] == "workbuddy"
    assert data["phase"] == "SPEC"

    doc = proj / ".agenticdoc" / "wb-task" / "mw_lite.md"
    assert doc.is_file()
    assert not (proj / ".agenticdoc" / "wb-task" / "codex_doc.md").exists()
    _fill_lite_doc(doc)

    r = _run(MW_LITE, "advance", "--project", str(proj), "--key", "wb-task", "--phase", "EXECUTE")
    assert r.returncode == 0, r.stderr

    r = _run(
        MW_LITE, "check", "--project", str(proj), "--key", "wb-task",
        "--ac", "AC-001", "--", sys.executable, "app.py",
    )
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["verdict"] == "passed"

    r = _run(MW_LITE, "advance", "--project", str(proj), "--key", "wb-task", "--phase", "VERIFY")
    assert r.returncode == 0, r.stderr

    (proj / ".agenticdoc" / "wb-task" / "achieved.md").write_text(
        "# Achieved: wb-task\n\n## 系统行为变化\n- 验证 app.py 正常输出\n\n## 修改面\n- `app.py`\n\n## 遗留\n- 无\n",
        encoding="utf-8",
    )
    r = _run(MW_LITE, "done", "--project", str(proj), "--key", "wb-task", "--summary", "workbuddy mw-lite smoke")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["phase"] == "DONE"


def test_legacy_codex_lite_works_by_default_and_retires_with_one_switch(tmp_path: Path) -> None:
    proj = _setup_project(tmp_path)

    # 1. Default enabled: legacy codex_pm.py works
    r = _run(CODEX_PM, "init", "--project", str(proj), "--key", "legacy-key")
    assert r.returncode == 0, r.stderr
    assert (proj / ".agenticdoc" / "legacy-key" / "codex_doc.md").is_file()

    # Also create an mw-lite key in the same project
    r_mw = _run(MW_LITE, "init", "--project", str(proj), "--key", "modern-key")
    assert r_mw.returncode == 0, r_mw.stderr

    # 2. Flip one-click retirement switch: MW_DISABLE_CODEX_LITE=1
    retired_env = {"MW_DISABLE_CODEX_LITE": "1"}

    # codex_pm.py is immediately blocked
    r_retired_cli = _run(CODEX_PM, "init", "--project", str(proj), "--key", "blocked-key", env_extra=retired_env)
    assert r_retired_cli.returncode == 2
    assert "retired" in r_retired_cli.stderr.lower()

    # mw_lite.py also refuses legacy codex_doc.md keys when retired
    r_retired_legacy = _run(MW_LITE, "status", "--project", str(proj), "--key", "legacy-key", env_extra=retired_env)
    assert r_retired_legacy.returncode == 2
    assert "retired" in r_retired_legacy.stderr.lower()

    # Modern mw-lite key continues working 100% unaffected!
    r_modern_ok = _run(MW_LITE, "status", "--project", str(proj), "--key", "modern-key", env_extra=retired_env)
    assert r_modern_ok.returncode == 0, r_modern_ok.stderr
    assert json.loads(r_modern_ok.stdout)["workflow"] == "mw-lite"


def test_dual_doc_in_same_key_is_refused(tmp_path: Path) -> None:
    proj = _setup_project(tmp_path)
    r = _run(MW_LITE, "init", "--project", str(proj), "--key", "ambig-key")
    assert r.returncode == 0, r.stderr
    (proj / ".agenticdoc" / "ambig-key" / "codex_doc.md").write_text("- Workflow: codex-lite\n", encoding="utf-8")

    r_status = _run(MW_LITE, "status", "--project", str(proj), "--key", "ambig-key")
    assert r_status.returncode == 2
    assert "both mw_lite.md and codex_doc.md" in r_status.stderr


def _write_vision_card(key_dir: Path, name: str = "T-VISION.md") -> Path:
    card = key_dir / "tasks" / name
    card.parent.mkdir(parents=True, exist_ok=True)
    card.write_text(
        "\n".join(
            [
                "type: vision",
                "## 上下文",
                "检查截图与控件树一致性。",
                "## 要求",
                "逐图检查并记录结论到 report.md。",
                "## 交付格式",
                "在 report.md 中记录逐图结论与局限。",
                "## 验收命令",
                "```json",
                '["python", "app.py"]',
                "```",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return card


def test_mw_lite_vision_dispatch_allowed_in_execute_and_verify(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sys.path.insert(0, str(MW_DIR))
    import mw_lite

    proj = _setup_project(tmp_path)
    (proj / ".agenticdoc" / "target.yml").write_text("active: single\n", encoding="utf-8")
    r = _run(MW_LITE, "init", "--project", str(proj), "--key", "vis-key")
    assert r.returncode == 0, r.stderr
    key_dir = proj / ".agenticdoc" / "vis-key"
    _fill_lite_doc(key_dir / "mw_lite.md")
    _write_vision_card(key_dir, "T-VIS-SPEC.md")

    # Refused in SPEC phase
    with pytest.raises(ValueError, match="EXECUTE.*VERIFY"):
        mw_lite.dispatch(proj, "vis-key", "T-VIS-SPEC", "vis-spec-task", "mw-lite")

    assert _run(MW_LITE, "advance", "--project", str(proj), "--key", "vis-key", "--phase", "EXECUTE").returncode == 0

    captured: list[dict] = []
    real_run = subprocess.run

    def fake_run(cmd, **kwargs):
        if cmd and cmd[0] != "node":
            return real_run(cmd, **kwargs)
        payload = json.loads(kwargs["input"])
        captured.append(payload)
        task_dir = key_dir / "workers" / payload["task_key"]
        task_dir.mkdir(parents=True, exist_ok=True)
        (task_dir / "task.md").write_text(
            f"---\ncard_path: tasks/{Path(payload['card_path']).name}\n---\n",
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(cmd, 0, stdout="Dispatched vision worker\n", stderr="")

    monkeypatch.setattr(mw_lite.subprocess, "run", fake_run)
    monkeypatch.setattr(
        mw_lite,
        "queue",
        lambda _proj: [
            {
                "task_key": item["task_key"],
                "task_path": str(key_dir / "workers" / item["task_key"] / "task.md"),
                "status": "queued",
            }
            for item in captured
        ],
    )

    _write_vision_card(key_dir, "T-VIS-EXEC.md")
    res_exec = mw_lite.dispatch(proj, "vis-key", "T-VIS-EXEC", "vis-exec-task", "mw-lite")
    assert res_exec["reused"] is False
    assert captured[-1]["type"] == "vision"
    assert captured[-1]["workflow"] == "mw-lite"
    assert "report.md" in captured[-1]["description"]

    assert _run(MW_LITE, "advance", "--project", str(proj), "--key", "vis-key", "--phase", "VERIFY").returncode == 0
    _write_vision_card(key_dir, "T-VIS-VERIFY.md")
    res_verify = mw_lite.dispatch(proj, "vis-key", "T-VIS-VERIFY", "vis-verify-task", "mw-lite")
    assert res_verify["reused"] is False
    assert captured[-1]["type"] == "vision"
    assert captured[-1]["task_key"] == "vis-verify-task"


def test_mw_lite_vision_dispatch_refused_for_non_lite_key(tmp_path: Path) -> None:
    sys.path.insert(0, str(MW_DIR))
    import mw_lite

    proj = _setup_project(tmp_path)
    key_dir = proj / ".agenticdoc" / "sdd-key"
    key_dir.mkdir(parents=True)
    (key_dir / "pm-state.md").write_text("- Key: sdd-key\n- Phase: EXECUTE\n- PM mode: mw\n", encoding="utf-8")
    _write_vision_card(key_dir, "T-VIS.md")

    with pytest.raises(ValueError, match="review/vision card for a lightweight key"):
        mw_lite.dispatch(proj, "sdd-key", "T-VIS", "vis-task", "mw-lite")
