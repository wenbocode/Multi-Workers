import json
from pathlib import Path

import dev_summary
import mw_common


def test_refresh_dev_summary_aggregates_workers_trace_and_replans(tmp_path: Path):
    project = tmp_path
    key = "alpha"
    key_dir = project / ".agenticdoc" / key
    t1_dir = key_dir / "workers" / "t-01"
    t2_dir = key_dir / "workers" / "t-02"
    t1_dir.mkdir(parents=True)
    t2_dir.mkdir(parents=True)

    (t1_dir / "task.md").write_text("type: coding\n\nImplement A.\n", encoding="utf-8")
    (t2_dir / "task.md").write_text("type: review\n\nReview A.\n", encoding="utf-8")
    (t1_dir / "run.json").write_text(
        json.dumps({"started_at": "2026-12-19T00:00:00Z", "ended_at": "2026-12-19T00:02:05Z", "status": "done"}),
        encoding="utf-8",
    )
    (t1_dir / "trace.log").write_text(
        "[START] 2026-12-19T00:00:00Z task=t-01 type=coding phases=-\n"
        f"[WRITE_FILE] path={project / 'src' / 'a.ts'}\n"
        "[CLAIMS] 2026-12-19T00:02:00Z claims=2 closed=2 partial=0 unverified=0 fetches=2\n"
        "[END] 2026-12-19T00:02:05Z exit=0 elapsed=125s tools=8 phases=-\n",
        encoding="utf-8",
    )
    (t2_dir / "trace.log").write_text(
        "[START] 2026-12-19T00:03:00Z task=t-02 type=review phases=-\n"
        "[WRITE_UNRESOLVED] pattern=redirect target=$OUT\n"
        "[CLAIMS] 2026-12-19T00:03:30Z claims=3 closed=1 partial=1 unverified=1 fetches=4\n"
        "[ERROR] 2026-12-19T00:03:40Z failed check\n"
        "[END] 2026-12-19T00:03:41Z exit=1 elapsed=41s tools=5 phases=-\n",
        encoding="utf-8",
    )
    replan_dir = key_dir / "evidence" / "replan"
    replan_dir.mkdir(parents=True)
    (replan_dir / "ticket-1.json").write_text(
        json.dumps(
            {
                "id": "ticket-1",
                "state": "open",
                "source": {"task": "t-02", "category": "wall-timeout"},
                "in_card_retry": {"attempt": 2, "max_attempts": 2},
            }
        ),
        encoding="utf-8",
    )

    workers_file = project / ".agenticdoc" / "_workers.parallel"
    workers_file.write_text(
        "\n".join(
            [
                mw_common.serialize_entry(
                    {
                        "task_key": "t-01",
                        "status": "done",
                        "cli": "pi",
                        "provider": "timi",
                        "task_path": str(t1_dir / "task.md"),
                        "dispatched_at": "2026-12-19T00:00:00Z",
                        "updated_at": "2026-12-19T00:02:05Z",
                        "model": "mock",
                    }
                ),
                mw_common.serialize_entry(
                    {
                        "task_key": "t-02",
                        "status": "failed",
                        "cli": "pi",
                        "provider": "timi",
                        "task_path": str(t2_dir / "task.md"),
                        "dispatched_at": "2026-12-19T00:03:00Z",
                        "updated_at": "2026-12-19T00:03:41Z",
                        "model": "mock",
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    out = dev_summary.refresh_dev_summary(project, key)
    assert out == key_dir / "dev-summary.md"
    text = out.read_text(encoding="utf-8")
    assert "# Dev Summary: alpha" in text
    assert "total=2 | done=1 | live=0 | abnormal=1 | retries=2" in text
    assert "| t-01 | coding | done | 2m05s | 8 |" in text
    assert "src/a.ts" in text
    assert "| t-02 | review | failed | 41s | 5 |" in text
    assert "wall-timeout" in text
    assert "write_unresolved=1" in text
    assert "claims_open=1+1" in text
    assert "`t-02` (failed, retries=2)" in text
