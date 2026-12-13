"""Phase 13 tests: Compliant 9-cell Google Colab notebook, ColabSessionRunner & usage restrictions."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from freelancing_agency.config import AgencyConfig
from freelancing_agency.database.schemas import UserProfile
from freelancing_agency.main import build_context
from freelancing_agency.security import SecurityViolationError
from freelancing_agency.workers.colab_session import (
    ALLOWED_COLAB_TASKS,
    FORBIDDEN_COLAB_MODES,
    ColabSessionRunner,
    assert_colab_task_allowed,
)


def _cfg(tmp_path: Path) -> AgencyConfig:
    data_dir = tmp_path / "data"
    deliverables = data_dir / "deliverables"
    profiles = data_dir / "browser_profiles"
    logs = tmp_path / "logs"
    for d in (data_dir, deliverables, profiles, logs):
        d.mkdir(parents=True, exist_ok=True)
    return AgencyConfig(
        project_root=Path(__file__).resolve().parents[2],
        data_dir=data_dir,
        db_path=data_dir / "agency.db",
        deliverables_dir=deliverables,
        browser_profiles_dir=profiles,
        logs_dir=logs,
        mock_mode=True,
        worker_environment="colab",
    )


def test_colab_notebook_has_9_cells_and_zero_keepalive_or_servers() -> None:
    root = Path(__file__).resolve().parents[2]
    nb_path = root / "notebooks" / "earn_for_me_colab.ipynb"
    assert nb_path.exists()
    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    assert nb["nbformat"] == 4

    code_cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
    assert len(code_cells) == 9

    all_source = "\n".join("".join(c["source"]) for c in code_cells)
    for step_idx in range(1, 10):
        assert f"CELL {step_idx}:" in all_source
    assert "ColabSessionRunner" in all_source
    assert "end_session()" in all_source

    # Enforce usage restrictions (no keep-alive, no web servers inside notebook)
    lowered = all_source.lower()
    assert "while true" not in lowered
    assert "uvicorn.run" not in lowered
    assert "keep_alive" not in lowered
    assert (root / "docs" / "COLAB_GUIDE.md").exists()


def test_colab_policy_blocks_forbidden_modes() -> None:
    for bad in FORBIDDEN_COLAB_MODES:
        with pytest.raises(SecurityViolationError):
            assert_colab_task_allowed(bad)
    for good in ALLOWED_COLAB_TASKS:
        assert assert_colab_task_allowed(good) == good


def test_colab_session_runner_9_step_lifecycle(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    ctx.db.save_user_profile(
        UserProfile(
            full_name="Colab Practice User",
            headline="Excel & Data Specialist",
            bio="Honest interactive Colab training user.",
            skills=["excel", "data_analysis"],
            hourly_rate_usd=20.0,
        )
    )

    runner = ColabSessionRunner(ctx, session_id="colab_test_1")
    workers = [w for w in ctx.db.list_workers() if w.worker_id == "colab_test_1"]
    assert len(workers) == 1
    assert workers[0].environment == "colab"
    assert workers[0].metadata["interactive_notebook_only"] is True
    assert workers[0].metadata["always_online_worker"] is False

    # 1. Practice project interactive flow (select -> run -> validate -> export -> checkpoint)
    runner.select_task("practice_project", category="excel_dashboards")
    run_res = runner.run_selected_task()
    assert run_res["result"]["label"] == "DEMO / PRACTICE WORK"
    assert len(run_res["artifacts"]) == 2

    val_res = runner.validate_result()
    assert val_res["passed"] is True

    exp_res = runner.export_results()
    assert Path(exp_res["manifest_path"]).exists()
    assert len(exp_res["uploaded_uris"]) == 2

    ckpt_res = runner.save_checkpoint(stage="practice_exported")
    assert ckpt_res["saved"] is True

    # 2. Portfolio sample inside interactive session
    runner.select_task("portfolio_sample", category="excel_dashboards")
    port_res = runner.run_selected_task()
    assert "DEMO PROJECT" in port_res["result"]["label"]
    assert runner.validate_result()["passed"] is True

    # 3. Clean session termination & post-end guard
    end_res = runner.end_session()
    assert end_res["status"] == "ended_cleanly"
    workers_after = [w for w in ctx.db.list_workers() if w.worker_id == "colab_test_1"]
    assert workers_after[0].status == "offline"

    with pytest.raises(RuntimeError):
        runner.run_selected_task()
