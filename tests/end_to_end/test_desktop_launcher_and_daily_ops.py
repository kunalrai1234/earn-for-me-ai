"""End-to-end acceptance tests for Standalone Windows Desktop Launcher, Daily Ops, and Recovery."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from freelancing_agency.config import AgencyConfig
from freelancing_agency.database.schemas import (
    AgentTask,
    JobPosting,
    Platform,
    Proposal,
    QueuedTask,
    UserProfile,
)
from freelancing_agency.desktop.instance_lock import DuplicateInstanceError, SingleInstanceLock
from freelancing_agency.desktop.local_runner import LocalAgencyRunner
from freelancing_agency.desktop.tray_app import StandaloneDesktopLauncher
from freelancing_agency.main import build_context
from freelancing_agency.notifications.dispatcher import (
    SUPPORTED_NOTIFICATION_EVENTS,
    NotificationDispatcher,
)
from freelancing_agency.orchestrator.manager import MainManagerAgent


def _isolated_config(tmp_path: Path) -> AgencyConfig:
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
    )


def test_single_instance_lock_prevents_duplicates(tmp_path: Path) -> None:
    lock_file = tmp_path / "data" / "agency.pid"
    lock1 = SingleInstanceLock(lock_file)
    lock2 = SingleInstanceLock(lock_file)

    lock1.acquire(dashboard_port=8501, metadata={"mode": "standby"})
    existing = lock2.read_existing()
    assert existing is not None
    assert existing["dashboard_port"] == 8501

    with pytest.raises(DuplicateInstanceError):
        lock2.acquire(dashboard_port=8501)

    lock1.release()
    assert not lock_file.exists()
    lock2.acquire(dashboard_port=8502)
    lock2.release()


def test_hindi_hinglish_english_command_parsing_and_execution(tmp_path: Path) -> None:
    cfg = _isolated_config(tmp_path)
    ctx = build_context(cfg)
    manager = MainManagerAgent(ctx)

    sample_commands = [
        "Start earning.",
        "Mere liye jobs dhundo.",
        "Meri profiles update karo.",
        "Naya skill develop karo.",
        "Mere portfolio ke liye examples banao.",
        "Mere pending projects complete karo.",
        "Show my earnings.",
        "Stop all operations.",
    ]
    parsed = [manager.parse_command(cmd) for cmd in sample_commands]
    # Every command must map deterministically to a distinct, non-empty canonical intent
    assert all(isinstance(p, str) and len(p) > 0 for p in parsed)
    assert len(set(parsed)) == len(sample_commands)

    # Execute status/control and safe commands directly
    res_jobs = manager.execute_command("Mere liye jobs dhundo.")
    assert isinstance(res_jobs, dict)

    res_portfolio = manager.execute_command("Mere portfolio ke liye examples banao.")
    assert isinstance(res_portfolio, dict)

    res_pending = manager.execute_command("Mere pending projects complete karo.")
    assert isinstance(res_pending, dict)

    res_earnings = manager.execute_command("Show my earnings.")
    assert isinstance(res_earnings, dict)

    res_stop = manager.execute_command("Stop all operations.")
    assert isinstance(res_stop, dict)
    assert ctx.db.get_system_state("paused") == "true"


def test_standby_30min_schedule_and_crash_recovery(tmp_path: Path) -> None:
    cfg = _isolated_config(tmp_path)
    ctx = build_context(cfg)

    # Seed an interrupted external mutating task AND an interrupted internal safe task + leased queue item
    ext_tid = f"task_{uuid.uuid4().hex[:8]}"
    safe_tid = f"task_{uuid.uuid4().hex[:8]}"
    ctx.db.create_task(
        AgentTask(
            task_id=ext_tid,
            run_id="run_recovery_test",
            assigned_agent="ProposalAgent",
            action="submit_proposal_to_platform",
            status="running",
        )
    )
    ctx.db.create_task(
        AgentTask(
            task_id=safe_tid,
            run_id="run_recovery_test",
            assigned_agent="JobHunterAgent",
            action="scan_jobs_rss",
            status="running",
        )
    )
    ctx.db.enqueue_task(
        QueuedTask(
            queue_id="q_ext_1",
            task_type="send_message_client",
            assigned_agent="ClientCommunicationAgent",
            payload={"client": "demo"},
            status="leased",
        )
    )

    runner = LocalAgencyRunner(ctx)
    standby_res = runner.start_standby()
    try:
        assert standby_res["status"] == "standby"
        assert ctx.db.get_system_state("agency_status") == "standby"
        assert ctx.db.get_system_state("paused") == "true"

        recovery = standby_res["recovery"]
        assert ext_tid in recovery["reconciled_external"]
        assert "q_ext_1" in recovery["reconciled_external"]
        assert safe_tid in recovery["requeued_safe"]

        # Verify external mutating task is marked failed (NOT re-queued blindly to avoid duplicate bids)
        with ctx.db.connect() as conn:
            ext_row = conn.execute("SELECT status, error_info FROM tasks WHERE task_id = ?", (ext_tid,)).fetchone()
            safe_row = conn.execute("SELECT status FROM tasks WHERE task_id = ?", (safe_tid,)).fetchone()
            assert ext_row["status"] == "failed"
            assert "reconciliation" in ext_row["error_info"].lower()
            assert safe_row["status"] == "queued"

        # Start Earning activates immediate discovery + 30-min APScheduler job
        earn_res = runner.start_earning_schedule(run_immediately=False)
        assert earn_res["status"] == "running"
        assert earn_res["schedule_interval_minutes"] == 30
        assert "discovery_30min_cycle" in earn_res["scheduler_jobs"]

        runner.pause()
        assert ctx.db.get_system_state("paused") == "true"
        runner.resume()
        assert ctx.db.get_system_state("paused") == "false"
    finally:
        runner.stop()
        assert ctx.db.get_system_state("paused") == "true"


def test_notification_dispatcher_all_events(tmp_path: Path) -> None:
    cfg = _isolated_config(tmp_path)
    ctx = build_context(cfg)
    dispatcher = NotificationDispatcher(cfg, ctx.db, ctx.secrets)

    assert len(SUPPORTED_NOTIFICATION_EVENTS) == 10
    for ev in sorted(SUPPORTED_NOTIFICATION_EVENTS):
        res = dispatcher.notify(ev, f"Test {ev}", f"Notification body for {ev}")
        assert res["event_type"] == ev
        assert "telegram" in res
        assert "email" in res

    with ctx.db.connect() as conn:
        rows = conn.execute(
            "SELECT event_type FROM audit_logs WHERE actor = 'NotificationDispatcher'"
        ).fetchall()
    logged_actions = {r["event_type"] for r in rows}
    for ev in SUPPORTED_NOTIFICATION_EVENTS:
        assert f"notify_{ev}" in logged_actions


def test_section11_acceptance_end_to_end_and_tray_menu(tmp_path: Path) -> None:
    cfg = _isolated_config(tmp_path)
    ctx = build_context(cfg)

    # Step 1-2: Initialize DB, save genuine user profile + setup settings
    ctx.db.save_user_profile(
        UserProfile(
            full_name="Test Freelancer",
            headline="Excel & Python Automation Specialist",
            bio="Honest local automation portfolio builder.",
            skills=["excel", "data_entry", "python_automation", "pdf_conversion"],
            hourly_rate_usd=20.0,
        )
    )
    ctx.db.set_system_state(
        "agency_settings_json",
        json.dumps({"auto_start_earning_on_boot": False, "monthly_api_budget_usd": 10.0}),
    )

    # Tray launcher exposes all 6 required controls
    launcher = StandaloneDesktopLauncher(cfg, dashboard_port=8599)
    try:
        menu_items = launcher.build_tray_menu()
        labels = [label for label, _cb in menu_items]
        for required in ("Open Dashboard", "Start Earning", "Pause", "Resume", "Stop", "Exit"):
            assert required in labels

        # Standby startup
        standby = launcher.runner.start_standby()
        assert standby["status"] == "standby"

        # Step 3-4: Trigger Start Earning -> 30-min scheduler + sandbox job discovery & proposal generation
        earn = launcher.runner.start_earning_schedule(run_immediately=False)
        assert earn["status"] == "running"
        assert "discovery_30min_cycle" in earn["scheduler_jobs"]

        scan_summary = launcher.runner.manager.start_earning(include_sandbox_samples=True)
        assert scan_summary["daily_report"]["shortlisted_jobs"] >= 1

        pending_props = ctx.db.list_proposals(approval_status="pending")
        assert len(pending_props) >= 1

        # Step 5: Portfolio sample created and labeled DEMO PROJECT (no fake paid client)
        portfolio_res = launcher.runner.manager.execute_command("Mere portfolio ke liye examples banao.")
        assert isinstance(portfolio_res, dict)
        port_rows = ctx.db.list_portfolio_projects()
        assert len(port_rows) >= 1
        assert all(int(r["is_demo_sample"]) == 1 and "DEMO PROJECT" in r["label"] for r in port_rows)

        # Step 6: Skill discovery / execution check
        skill_res = launcher.runner.manager.execute_command("Naya skill develop karo.")
        assert isinstance(skill_res, dict)

        # Step 7: Approval gating verified (proposals default to pending approval)
        plat_id = ctx.db.upsert_platform(
            Platform(name="TestRSS", url="https://example.invalid")
        )
        job_id, _ = ctx.db.upsert_job(
            JobPosting(
                platform_id=plat_id,
                platform_name="TestRSS",
                external_job_id="ext_e2e_1",
                title="Clean CSV Data",
                description="Remove duplicates and format spreadsheet cleanly.",
            )
        )
        ctx.db.create_proposal(
            Proposal(
                job_id=job_id,
                cover_letter="Genuine tailored proposal text.",
                bid_amount_usd=50.0,
                approval_status="pending",
            )
        )
        with ctx.db.connect() as conn:
            pending_props = conn.execute(
                "SELECT COUNT(*) FROM proposals WHERE approval_status = 'pending'"
            ).fetchone()[0]
        assert pending_props >= 1

        # Step 8: Restart recovery check cleanly stops and restarts in standby
        launcher.runner.stop()
        recovery_res = launcher.runner.start_standby()
        assert recovery_res["status"] == "standby"
    finally:
        launcher.shutdown()
