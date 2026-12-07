"""Tests for host user PATH pollution defense (mw-user-path-guard)."""

from __future__ import annotations

import pathlib
import sys

import pytest

_PKG_DIR = pathlib.Path(__file__).resolve().parent
if str(_PKG_DIR) not in sys.path:
    sys.path.insert(0, str(_PKG_DIR))

import console_run
import launcher
import mw_common


def _minimal_doctor_report(user_path: dict) -> dict:
    return {
        "service": {"running": True, "pid": 1234},
        "proxy": [],
        "proxy_log": {"exists": False, "last_error": None, "traceback_count": 0},
        "orphan_proxy": {"detected": False, "ports": []},
        "launcher_log": {"exists": False, "fatal": False, "error_count": 0, "tail": []},
        "queue": {
            "stale_count": 0,
            "non_terminal_count": 0,
            "archived_total": 0,
            "rows_total": 0,
            "unparsable_count": 0,
            "run_ledger_conflict": [],
        },
        "worker_liveness": [],
        "credentials": {"routes": []},
        "bundle": {"ok": True},
        "user_path": user_path,
        "summary": {"healthy": True, "issues": [], "suggestions": []},
    }


class TestDotnetPathEnvInjection:
    def test_launcher_build_env_forces_dotnet_opt_out(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("DOTNET_ADD_GLOBAL_TOOLS_TO_PATH", raising=False)
        env = launcher._build_env({"cli": "codex", "provider": ""}, {"providers": {}, "credentials": {}})
        assert env["DOTNET_ADD_GLOBAL_TOOLS_TO_PATH"] == "false"

    def test_launcher_build_env_overrides_parent_true(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DOTNET_ADD_GLOBAL_TOOLS_TO_PATH", "true")
        env = launcher._build_env({"cli": "codex", "provider": ""}, {"providers": {}, "credentials": {}})
        assert env["DOTNET_ADD_GLOBAL_TOOLS_TO_PATH"] == "false"

    def test_console_run_child_env_forces_dotnet_opt_out(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DOTNET_ADD_GLOBAL_TOOLS_TO_PATH", "true")
        monkeypatch.setenv("MW_CONSOLE_GUARD", "0")
        env = console_run._child_env()
        assert env["DOTNET_ADD_GLOBAL_TOOLS_TO_PATH"] == "false"


class TestDoctorUserPath:
    def test_non_windows_is_not_applicable_and_healthy(self) -> None:
        section = mw_common._doctor_user_path(is_win32=False)
        assert section["applicable"] is False
        assert section["oversized"] is False
        assert section["polluted_entries"] == []
        issues, _ = mw_common._doctor_issues(_minimal_doctor_report(section))
        assert issues == []

    def test_clean_short_windows_user_path_is_healthy_and_silent(self) -> None:
        raw = ";".join([
            r"C:\Users\alice\.local\share\multi-workers\bin",
            r"C:\Users\alice\AppData\Roaming\npm",
            r"C:\Users\alice\.dotnet\tools",
        ])
        section = mw_common._doctor_user_path(raw, is_win32=True)
        assert section["applicable"] is True
        assert section["oversized"] is False
        assert section["polluted_entries"] == []
        report = _minimal_doctor_report(section)
        issues, _ = mw_common._doctor_issues(report)
        assert issues == []
        assert "user_path:" not in mw_common.format_doctor_text(report)

    def test_ephemeral_dotnet_tools_pollution_triggers_issue_and_text(self) -> None:
        raw = ";".join([
            r"C:\Users\alice\.local\share\multi-workers\bin",
            r"E:\MWWS\UEPerformanceFlow\.agenticdoc\ueperf-platform\evidence\runs\g1\dotnet-home\.dotnet\tools",
            r"E:\MWWS\UEPerformanceFlow\.mw\native\g95\Dotnet\.dotnet\tools",
            r"D:\Dark\DarkGame\Intermediate\PerfPlatform\UbtTraceHost\t093\cli\.dotnet\tools",
        ])
        section = mw_common._doctor_user_path(raw, is_win32=True)
        assert section["applicable"] is True
        assert len(section["polluted_entries"]) == 3
        report = _minimal_doctor_report(section)
        issues, _ = mw_common._doctor_issues(report)
        assert any("user-path-polluted:" in item for item in issues)
        assert "user_path: ALERT" in mw_common.format_doctor_text(report)

    def test_oversized_user_path_triggers_issue(self) -> None:
        raw = ";".join(f"C:\\Tools\\dir_{i:04d}\\subpath\\bin" for i in range(120))
        assert len(raw) > mw_common.USER_PATH_ISSUE_LENGTH
        section = mw_common._doctor_user_path(raw, is_win32=True)
        assert section["oversized"] is True
        assert section["polluted_entries"] == []
        report = _minimal_doctor_report(section)
        issues, _ = mw_common._doctor_issues(report)
        assert any("user-path-oversized:" in item for item in issues)
        assert "user_path: ALERT" in mw_common.format_doctor_text(report)
