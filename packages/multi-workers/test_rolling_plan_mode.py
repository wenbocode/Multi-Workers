import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MW_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = REPO_ROOT / ".agents" / "skills" / "agentic-task" / "scripts"

sys.path.insert(0, str(MW_DIR))
sys.path.insert(0, str(SCRIPTS_DIR))

import advance_phase  # noqa: E402
import audit_phase  # noqa: E402
import plan_closure  # noqa: E402
from autopilot import conductor  # noqa: E402

SPEC = """# Spec

## 验收标准

- AC-001: 实现第一个核心能力，并验证 CLI 输出符合预期结果与格式规范。
- AC-002: 实现第二个边界处理，并验证非法输入返回非零退出码与清晰诊断。

padding to ensure spec.md is well above five hundred bytes for phase gate validation.
padding to ensure spec.md is well above five hundred bytes for phase gate validation.
padding to ensure spec.md is well above five hundred bytes for phase gate validation.
padding to ensure spec.md is well above five hundred bytes for phase gate validation.
"""

DESIGN = """# Design

## Function Flow

### 必要功能路径

| 路径 | 入口 | 结果 | 验证 |
| --- | --- | --- | --- |
| FLOW-001 | CLI 正常请求 | 输出预期结果 | VC-001 |
| FLOW-002 | CLI 非法请求 | 返回错误码 | VC-002 |

## Verification Contract

- VC-001: CLI 正常请求退出码 0 且输出包含结果标记
- VC-002: CLI 非法请求退出码 2 且 stderr 包含诊断文本

padding to ensure design.md is well above five hundred bytes for phase gate validation.
padding to ensure design.md is well above five hundred bytes for phase gate validation.
"""

ROLLING_INITIAL_PLAN = """# Plan: sample

> plan_mode: rolling
> plan_next: {plan_next}
> rolling_max_tasks: {max_tasks}
{duration_line}

## 计划裁剪

- 首轮仅规划最紧急最重要的 T-01-core，后续按证据渐进规划。保留任务满足当前范围锚点与后续闭环要求。

## 保留任务

| 任务 | 产出 |
| --- | --- |
| T-01-core | 打通 CLI 正常路径核心实现与验证 |
"""

ROLLING_CLOSED_PLAN = """# Plan: sample

> plan_mode: rolling
> plan_next: {plan_next}
> rolling_max_tasks: {max_tasks}
{duration_line}

## 计划裁剪

- 按渐进式规划完成两轮迭代，全部 AC 与 FLOW 已闭环覆盖。

## 保留任务

| 任务 | 产出 |
| --- | --- |
| T-01-core | 打通 CLI 正常路径核心实现与验证 |
| T-02-errors | 补齐非法输入处理与错误码验证 |

## 闭环覆盖

| 条目 | 来源 | VC |
| --- | --- | --- |
| AC-001 | T-01-core | VC-001 |
| AC-002 | T-02-errors | VC-002 |
| FLOW-001 | T-01-core | VC-001 |
| FLOW-002 | T-02-errors | VC-002 |
"""

UPFRONT_PLAN_WITH_IGNORED_NEXT = """# Plan: sample

> plan_mode: upfront
> plan_next: manual
> rolling_max_tasks: not-a-number
> rolling_max_duration_min: -5

## 计划裁剪

- 全量规划保留两张任务卡，覆盖全部验收标准与必要功能路径。

## 保留任务

| 任务 | 产出 |
| --- | --- |
| T-01-core | 打通 CLI 正常路径核心实现与验证 |
| T-02-errors | 补齐非法输入处理与错误码验证 |

## 闭环覆盖

| 条目 | 来源 | VC |
| --- | --- | --- |
| AC-001 | T-01-core | VC-001 |
| AC-002 | T-02-errors | VC-002 |
| FLOW-001 | T-01-core | VC-001 |
| FLOW-002 | T-02-errors | VC-002 |
"""


def _make_key(tmp_path: Path, plan_text: str, phase: str = "PLAN") -> Path:
    root = tmp_path / ".agenticdoc"
    key_dir = root / "sample"
    key_dir.mkdir(parents=True)
    (key_dir / "spec.md").write_text(SPEC, encoding="utf-8")
    (key_dir / "design.md").write_text(DESIGN, encoding="utf-8")
    (key_dir / "plan.md").write_text(plan_text, encoding="utf-8")
    (key_dir / "pm-state.md").write_text(
        f"# PM State: sample\n\n## 1. Snapshot\n- Key: sample\n- Phase: {phase}\n- Next Action: —\n- Started: 2026-12-02 01:00\n- Updated: 2026-12-02 01:00\n",
        encoding="utf-8",
    )
    return key_dir


def test_upfront_completely_ignores_plan_next_and_rolling_budget(tmp_path):
    key_dir = _make_key(tmp_path, UPFRONT_PLAN_WITH_IGNORED_NEXT)
    cfg, errs = plan_closure.plan_config_of(key_dir)
    assert errs == []
    assert cfg["plan_mode"] == "upfront"
    assert cfg["plan_next"] is None
    assert cfg["rolling_max_tasks"] is None
    assert cfg["rolling_max_duration_min"] is None

    ok_tasks, fails_tasks = advance_phase.check_gate(key_dir, "tasks")
    assert ok_tasks, fails_tasks

    (key_dir / "tasks").mkdir()
    (key_dir / "tasks" / "T-01-core.md").write_text("# T-01\n", encoding="utf-8")
    advance_phase.update_pm_state(key_dir, "sample", "execute")
    assert "- Rolling-Started:" not in (key_dir / "pm-state.md").read_text(encoding="utf-8")

    ok_verify, fails_verify = advance_phase.check_gate(key_dir, "verify")
    assert ok_verify, fails_verify


def test_rolling_defers_closure_to_verify_and_tracks_started_only_for_auto(tmp_path):
    plan_auto = ROLLING_INITIAL_PLAN.format(
        plan_next="auto",
        max_tasks=3,
        duration_line="> rolling_max_duration_min: 120",
    )
    key_dir = _make_key(tmp_path, plan_auto)

    # plan -> tasks passes with only 1 task and no full closure yet
    ok_tasks, fails_tasks = advance_phase.check_gate(key_dir, "tasks")
    assert ok_tasks, fails_tasks

    # tasks -> execute writes Rolling-Started for rolling+auto (idempotent)
    (key_dir / "tasks").mkdir()
    (key_dir / "tasks" / "T-01-core.md").write_text("# T-01\n", encoding="utf-8")
    advance_phase.update_pm_state(key_dir, "sample", "execute")
    pm_text_first = (key_dir / "pm-state.md").read_text(encoding="utf-8")
    assert "- Rolling-Started:" in pm_text_first

    # audit_phase passes while in EXECUTE before full closure
    passed, report = audit_phase.audit_key(tmp_path / ".agenticdoc", "sample")
    assert passed, "\n".join(report)

    # execute -> verify MUST block before full AC/FLOW closure
    ok_verify, fails_verify = advance_phase.check_gate(key_dir, "verify")
    assert not ok_verify
    assert any("闭环覆盖缺少" in msg for msg in fails_verify)

    # Complete closure within max_tasks -> verify passes
    (key_dir / "tasks" / "T-02-errors.md").write_text("# T-02\n", encoding="utf-8")
    (key_dir / "plan.md").write_text(
        ROLLING_CLOSED_PLAN.format(
            plan_next="auto",
            max_tasks=3,
            duration_line="> rolling_max_duration_min: 120",
        ),
        encoding="utf-8",
    )
    ok_verify2, fails_verify2 = advance_phase.check_gate(key_dir, "verify")
    assert ok_verify2, fails_verify2

    # Exceeding rolling_max_tasks blocks verify
    (key_dir / "tasks" / "T-03-extra.md").write_text("# T-03\n", encoding="utf-8")
    (key_dir / "tasks" / "T-04-over.md").write_text("# T-04\n", encoding="utf-8")
    ok_verify3, fails_verify3 = advance_phase.check_gate(key_dir, "verify")
    assert not ok_verify3
    assert any("超过 rolling_max_tasks 上限 3" in msg for msg in fails_verify3)


def test_rolling_manual_ignores_duration_and_does_not_write_rolling_started(tmp_path):
    plan_manual = ROLLING_INITIAL_PLAN.format(
        plan_next="manual",
        max_tasks=4,
        duration_line="> rolling_max_duration_min: invalid",
    )
    key_dir = _make_key(tmp_path, plan_manual)
    cfg, errs = plan_closure.plan_config_of(key_dir)
    assert errs == []
    assert cfg["plan_mode"] == "rolling"
    assert cfg["plan_next"] == "manual"
    assert cfg["rolling_max_duration_min"] is None

    (key_dir / "tasks").mkdir()
    (key_dir / "tasks" / "T-01-core.md").write_text("# T-01\n", encoding="utf-8")
    advance_phase.update_pm_state(key_dir, "sample", "execute")
    assert "- Rolling-Started:" not in (key_dir / "pm-state.md").read_text(encoding="utf-8")


def test_rolling_invalid_header_values_fail_closed(tmp_path):
    bad_mode = ROLLING_INITIAL_PLAN.replace("plan_mode: rolling", "plan_mode: hybrid").format(
        plan_next="auto", max_tasks=3, duration_line=""
    )
    key_dir = _make_key(tmp_path, bad_mode)
    ok, fails = advance_phase.check_gate(key_dir, "tasks")
    assert not ok
    assert any("无效的 plan_mode" in m for m in fails)

    bad_dur = ROLLING_INITIAL_PLAN.format(
        plan_next="auto", max_tasks=3, duration_line="> rolling_max_duration_min: 0"
    )
    (key_dir / "plan.md").write_text(bad_dur, encoding="utf-8")
    ok2, fails2 = advance_phase.check_gate(key_dir, "tasks")
    assert not ok2
    assert any("无效的 rolling_max_duration_min" in m for m in fails2)


def test_autopilot_conductor_stalls_rolling_key_mutually_exclusive(tmp_path, monkeypatch):
    plan_auto = ROLLING_INITIAL_PLAN.format(
        plan_next="auto", max_tasks=5, duration_line="> rolling_max_duration_min: 60"
    )
    _make_key(tmp_path, plan_auto, phase="EXECUTE")

    stalled_calls: list[dict] = []

    def fake_mark_stalled(project_root, st, key, reason, **kwargs):
        stalled_calls.append({"key": key, "reason": reason, **kwargs})

    monkeypatch.setattr(conductor, "mark_stalled", fake_mark_stalled)
    monkeypatch.setattr(
        conductor.state,
        "read_key_states",
        lambda _root: {"sample": SimpleNamespace(phase="execute")},
    )

    dispatched = conductor._advance_key(
        tmp_path,
        st=SimpleNamespace(),
        key="sample",
        rows=[],
        rounds={},
        cfg={},
        rm_path=tmp_path / ".agenticdoc" / "_autopilot" / "_roadmap.md",
    )
    assert dispatched is False
    assert len(stalled_calls) == 1
    assert stalled_calls[0]["key"] == "sample"
    assert stalled_calls[0]["reason_code"] == "rolling-plan-unsupported"


def test_plan_mode_json_overrides_plain_plan_md_for_gates_and_conductor(tmp_path, monkeypatch):
    # plan.md has NO rolling header (e.g. rewritten by PM), only plan-mode.json declares rolling
    plain_partial_plan = """# Plan: sample

## 计划裁剪

- 首轮仅规划最紧急最重要的 T-01-core，后续按实际执行结果与验收证据渐进补充下一张任务卡。本文件不包含 plan_mode 头部，用来验证 plan-mode.json 独立持久化优先于 plan.md 头部且不会被 PM 整文件重写覆盖。

## 保留任务

| 任务 | 产出 |
| --- | --- |
| T-01-core | 打通核心能力与最小验证，输出可观察结果并留存完整验收证据 |
"""
    key_dir = _make_key(tmp_path, plain_partial_plan)
    (key_dir / "plan-mode.json").write_text(
        '{"plan_mode": "rolling", "plan_next": "auto", "rolling_max_tasks": 4, "rolling_max_duration_min": 60}\n',
        encoding="utf-8",
    )

    cfg, errs = plan_closure.plan_config_of(key_dir)
    assert errs == []
    assert cfg["plan_mode"] == "rolling"
    assert cfg["plan_next"] == "auto"
    assert cfg["rolling_max_tasks"] == 4
    assert cfg["rolling_max_duration_min"] == 60

    ok_tasks, fails_tasks = advance_phase.check_gate(key_dir, "tasks")
    assert ok_tasks, fails_tasks
    ok_verify, fails_verify = advance_phase.check_gate(key_dir, "verify")
    assert not ok_verify
    assert any("闭环覆盖缺少" in m for m in fails_verify)
    assert conductor._is_rolling_plan_key(key_dir) is True
