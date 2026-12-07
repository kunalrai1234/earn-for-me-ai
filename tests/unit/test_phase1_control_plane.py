"""Phase 1 unit & integration tests: Control Plane fencing, workers, repository protocol, execution modes, and 11 agents."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from freelancing_agency.config import AgencyConfig, ExecutionMode
from freelancing_agency.database import AgencyRepository, ControlPlaneConflictError, DatabaseManager
from freelancing_agency.database.schemas import WorkerRegistration
from freelancing_agency.main import build_context
from freelancing_agency.orchestrator import ControlPlane, ControlPlaneAuthorityError, MainManagerAgent


def _isolated_cfg(tmp_path: Path, **overrides: object) -> AgencyConfig:
    data_dir = tmp_path / "data"
    return AgencyConfig(
        project_root=Path(__file__).resolve().parents[2],
        data_dir=data_dir,
        db_path=data_dir / "phase1.db",
        deliverables_dir=data_dir / "deliverables",
        browser_profiles_dir=data_dir / "browser_profiles",
        skills_library_dir=data_dir / "skills",
        **overrides,
    )


def test_config_defaults_and_repository_protocol(tmp_path: Path) -> None:
    cfg = _isolated_cfg(tmp_path)
    assert cfg.execution_mode == ExecutionMode.FREE_FIRST.value
    assert cfg.scheduled_discovery_interval_seconds == 1800.0
    assert cfg.free_first_budget_target_inr == 0.0
    assert cfg.omniroute_base_url == "http://localhost:20128/v1"

    ctx = build_context(cfg)
    assert isinstance(ctx.db, AgencyRepository)
    tables = set(ctx.db.list_tables())
    for required_table in (
        "control_plane_lease",
        "workers",
        "task_leases",
        "platform_policies",
        "agent_status",
        "ai_providers",
        "ai_usage",
        "notifications",
    ):
        assert required_table in tables


def test_control_plane_single_leader_fencing_and_worker_role(tmp_path: Path) -> None:
    cfg_primary = _isolated_cfg(tmp_path, control_plane_id="cp_laptop", control_plane_role="primary")
    db = DatabaseManager(cfg_primary.db_path)
    cp1 = ControlPlane(cfg_primary, db)

    lease1 = cp1.claim_authority(lease_seconds=120)
    assert lease1.leader_id == "cp_laptop"
    assert lease1.fencing_token == 1
    assert cp1.assert_authority() == 1

    # Competing manager cannot hijack active non-expired lease
    cfg_competing = _isolated_cfg(tmp_path, control_plane_id="cp_cloud_rogue", control_plane_role="primary")
    cp2 = ControlPlane(cfg_competing, db)
    with pytest.raises(ControlPlaneConflictError):
        cp2.claim_authority(lease_seconds=120)

    # Worker-only node cannot claim primary authority
    cfg_worker_only = _isolated_cfg(tmp_path, control_plane_id="worker_oracle", control_plane_role="worker")
    cp_worker = ControlPlane(cfg_worker_only, db)
    with pytest.raises(ControlPlaneAuthorityError):
        cp_worker.claim_authority(lease_seconds=60)

    # Releasing allows a new leader to acquire with strictly higher fencing token
    assert cp1.release_authority() is True
    lease2 = cp2.claim_authority(lease_seconds=120)
    assert lease2.leader_id == "cp_cloud_rogue"
    assert lease2.fencing_token == 2
    assert db.validate_fencing_token("cp_laptop", 1) is False


def test_worker_registration_execution_modes_and_emergency_stop(tmp_path: Path) -> None:
    cfg = _isolated_cfg(tmp_path)
    ctx = build_context(cfg)
    mgr = MainManagerAgent(ctx)

    # Exactly 11 logical agents registered
    hc = mgr.health_check()
    assert hc["status"] == "ok"
    assert hc["agent_count"] == 11
    assert "control_plane" in hc

    # Register Windows local + Oracle ARM64 workers
    mgr.control_plane.claim_authority(lease_seconds=60)
    mgr.control_plane.register_worker(
        WorkerRegistration(
            worker_id="win_local_1",
            worker_name="Windows Laptop",
            environment="windows_local",
            arch="x86_64",
            capabilities=["browser", "excel", "pdf"],
        )
    )
    mgr.control_plane.register_worker(
        WorkerRegistration(
            worker_id="oracle_arm_1",
            worker_name="Oracle Always Free",
            environment="oracle_free",
            arch="aarch64",
            capabilities=["discovery", "api", "skill_build"],
        )
    )
    assert mgr.control_plane.record_worker_heartbeat("win_local_1", status="idle") is True

    # Mode routing checks
    assert mgr.control_plane.select_execution_environment(requires_local_browser=True) == "windows_local"
    assert mgr.control_plane.select_execution_environment() == "oracle_free"

    mgr.execute_command("SWITCH EXECUTION MODE", mode="LOCAL_ONLY")
    assert mgr.control_plane.get_execution_mode() == "LOCAL_ONLY"
    assert mgr.control_plane.select_execution_environment() == "windows_local"

    mgr.execute_command("SWITCH EXECUTION MODE", mode="MANUAL")
    with pytest.raises(ValueError):
        mgr.control_plane.select_execution_environment()
    assert mgr.control_plane.select_execution_environment(manual_target="cloud_run") == "cloud_run"

    # Emergency stop pauses agency and active workers cleanly
    stop_res = mgr.execute_command("EMERGENCY STOP", reason="Phase 1 verification test")
    assert stop_res["status"] == "emergency_stopped"
    assert mgr.is_paused() is True
    statuses = {w.worker_id: w.status for w in ctx.db.list_workers()}
    assert statuses["win_local_1"] == "paused"
    assert statuses["oracle_arm_1"] == "paused"


def test_database_backup_and_agent_status_persistence(tmp_path: Path) -> None:
    cfg = _isolated_cfg(tmp_path)
    ctx = build_context(cfg)
    ctx.db.upsert_agent_status("MainManagerAgent", "standby", metadata={"phase": 1})
    statuses = ctx.db.list_agent_statuses()
    assert len(statuses) == 1
    assert statuses[0]["agent_name"] == "MainManagerAgent"

    cp = ControlPlane(cfg, ctx.db)
    backup_file = cp.create_backup(tmp_path / "backups")
    assert backup_file.exists()
    conn = sqlite3.connect(str(backup_file))
    try:
        rows = conn.execute("SELECT agent_name, status FROM agent_status").fetchall()
        assert rows == [("MainManagerAgent", "standby")]
    finally:
        conn.close()
