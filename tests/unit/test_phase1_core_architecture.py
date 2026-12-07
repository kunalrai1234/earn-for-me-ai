"""Phase 1 tests: 11-agent registry, task router, idempotency, checkpoints, shared state, logging & health."""

from __future__ import annotations

import logging
from pathlib import Path
import pytest
from starlette.testclient import TestClient

from freelancing_agency.agents.account_agent import AccountManagementAgent
from freelancing_agency.agents.base import AgentContext, BaseAgent, TransientAgentError
from freelancing_agency.api.app import create_app
from freelancing_agency.config import AgencyConfig
from freelancing_agency.database.firestore import FirestoreDocumentStore
from freelancing_agency.database.repositories import DatabaseManager
from freelancing_agency.database.schemas import AgentMessage, AgentTask, Project
from freelancing_agency.integrations.gemini import GeminiClient
from freelancing_agency.logging_config import SecretRedactingFilter, configure_logging
from freelancing_agency.orchestrator.manager import MainManagerAgent
from freelancing_agency.security import SecretStore


@pytest.fixture
def ctx(tmp_path: Path) -> AgentContext:
    cfg = AgencyConfig(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        db_path=tmp_path / "data" / "phase1.db",
        deliverables_dir=tmp_path / "data" / "deliverables",
        browser_profiles_dir=tmp_path / "data" / "browser_profiles",
        skills_library_dir=tmp_path / "skills_lib",
        retry_base_delay_seconds=0.01,
        max_retries=3,
    )
    db = DatabaseManager(cfg.db_path)
    secrets = SecretStore(service_name="test_phase1_cloud")
    gemini = GeminiClient(secret_store=secrets)
    return AgentContext(config=cfg, db=db, gemini=gemini, secrets=secrets, run_id="p1_run_01")


def test_all_11_agents_registered_and_handle_structured_tasks(ctx: AgentContext, tmp_path: Path) -> None:
    mgr = MainManagerAgent(ctx)
    expected_11 = {
        "MainManagerAgent",
        "JobHunterAgent",
        "PlatformVerifierAgent",
        "AccountManagementAgent",
        "ProposalAgent",
        "WorkExecutionAgent",
        "QualityCheckerAgent",
        "DeliveryAndEarningsAgent",
        "SkillDiscoveryAgent",
        "SkillBuilderAgent",
        "SkillValidatorAgent",
    }
    assert set(mgr.registry.list_names()) == expected_11
    assert len(mgr.registry.list_names()) == 11

    # Seed profile and sample files so every single one of the 11 agents executes a real task
    AccountManagementAgent(ctx).ensure_profile(
        {
            "full_name": "Alex Rivera",
            "headline": "Excel & Data Specialist",
            "bio": "Excel, Pandas, PDF",
            "skills": ["Excel", "Pandas", "OpenPyXL", "Data Cleaning", "PDF Conversion"],
            "verified_real_identity": True,
        }
    )
    src_csv = tmp_path / "sample.csv"
    src_csv.write_text("Name,Amount\nAlice,100\n", encoding="utf-8")

    # 1. JobHunterAgent
    t1, m1 = mgr.router.dispatch(
        run_id=ctx.run_id, assigned_agent="JobHunterAgent", action="hunt", input_data={"include_sandbox_samples": True}
    )
    # 2. PlatformVerifierAgent
    t2, m2 = mgr.router.dispatch(run_id=ctx.run_id, assigned_agent="PlatformVerifierAgent", action="verify")
    # 3. AccountManagementAgent
    t3, m3 = mgr.router.dispatch(run_id=ctx.run_id, assigned_agent="AccountManagementAgent", action="check")
    # 4. ProposalAgent
    t4, m4 = mgr.router.dispatch(run_id=ctx.run_id, assigned_agent="ProposalAgent", action="draft", input_data={"max_proposals": 1})
    # Create an approved project for WorkExecution, QualityChecker, and DeliveryAndEarnings
    job = ctx.db.list_verified_jobs(shortlisted_only=True)[0]
    proj_id = ctx.db.create_project(
        Project(
            job_id=int(job["id"]),
            platform_id=int(job["platform_id"]),
            title="Phase 1 Task Check",
            project_type="excel_automation",
            budget_usd=100.0,
            status="awarded_approved",
            input_files=[str(src_csv)],
            contract_approved=True,
        )
    )
    # 5. WorkExecutionAgent
    t5, m5 = mgr.router.dispatch(run_id=ctx.run_id, assigned_agent="WorkExecutionAgent", action="exec", input_data={"project_id": proj_id})
    # 6. QualityCheckerAgent
    t6, m6 = mgr.router.dispatch(run_id=ctx.run_id, assigned_agent="QualityCheckerAgent", action="qa", input_data={"project_id": proj_id})
    # 7. DeliveryAndEarningsAgent
    t7, m7 = mgr.router.dispatch(run_id=ctx.run_id, assigned_agent="DeliveryAndEarningsAgent", action="summary")
    # 8. SkillDiscoveryAgent
    t8, m8 = mgr.router.dispatch(run_id=ctx.run_id, assigned_agent="SkillDiscoveryAgent", action="discover", input_data={"categories": ["data_analysis"]})
    # 9. SkillBuilderAgent
    t9, m9 = mgr.router.dispatch(run_id=ctx.run_id, assigned_agent="SkillBuilderAgent", action="build", input_data={"category": "data_analysis"})
    # 10. SkillValidatorAgent
    t10, m10 = mgr.router.dispatch(run_id=ctx.run_id, assigned_agent="SkillValidatorAgent", action="validate", input_data={"skill_id": m9.payload["skill_id"]})
    # 11. MainManagerAgent
    t11, m11 = mgr.router.dispatch(run_id=ctx.run_id, assigned_agent="MainManagerAgent", action="START EARNING", input_data={"command": "START EARNING"})

    for task_obj, msg_obj in ((t1, m1), (t2, m2), (t3, m3), (t4, m4), (t5, m5), (t6, m6), (t7, m7), (t8, m8), (t9, m9), (t10, m10), (t11, m11)):
        assert isinstance(task_obj, AgentTask)
        assert isinstance(msg_obj, AgentMessage)
        assert task_obj.task_id == msg_obj.task_id
        assert msg_obj.payload.get("success") is True


def test_task_idempotency_checkpoints_and_retry_limits(ctx: AgentContext) -> None:
    mgr = MainManagerAgent(ctx)
    call_counter = {"count": 0}

    class CountingAgent(BaseAgent):
        name = "CountingAgent"

        def handle_task(self, task: AgentTask) -> AgentMessage:
            call_counter["count"] += 1
            ctx.db.save_task_checkpoint(task.task_id, {"step": "executed"})
            return self.reply(task, payload={"success": True, "calls": call_counter["count"]})

    mgr.registry.register(CountingAgent(ctx))
    t_first, m_first = mgr.router.dispatch(
        run_id=ctx.run_id,
        assigned_agent="CountingAgent",
        action="count_once",
        idempotency_key="idem-key-001",
    )
    t_second, m_second = mgr.router.dispatch(
        run_id=ctx.run_id,
        assigned_agent="CountingAgent",
        action="count_once",
        idempotency_key="idem-key-001",
    )
    assert call_counter["count"] == 1
    assert t_first.task_id == t_second.task_id
    assert m_second.payload["idempotent_replay"] is True
    assert ctx.db.get_task_by_idempotency_key("idem-key-001").checkpoint == {"step": "executed"}

    class AlwaysTransientErrorAgent(BaseAgent):
        name = "AlwaysFailsAgent"

        def handle_task(self, task: AgentTask) -> AgentMessage:
            raise TransientAgentError("Upstream timeout")

    mgr.registry.register(AlwaysTransientErrorAgent(ctx))
    t_fail, m_fail = mgr.router.dispatch(
        run_id=ctx.run_id,
        assigned_agent="AlwaysFailsAgent",
        action="exhaust_retries",
    )
    assert t_fail.status == "failed"
    assert t_fail.attempt == 3
    assert "TransientAgentError" in t_fail.error_info
    assert m_fail.payload["success"] is False


def test_shared_state_firestore_logging_redaction_and_health_checks(ctx: AgentContext, tmp_path: Path) -> None:
    # Firestore mirror state
    fs = FirestoreDocumentStore(local_mirror_dir=tmp_path / "fs")
    fs.set_document("agency_state", "health", {"ok": True})
    assert fs.get_document("agency_state", "health") == {"ok": True}

    # Logging secret redaction
    configure_logging("INFO")
    flt = SecretRedactingFilter()
    rec = logging.LogRecord("test", logging.INFO, "", 0, "Connecting with api_key=SECRET123456789", None, None)
    flt.filter(rec)
    assert "SECRET123456789" not in rec.msg
    assert "[REDACTED]" in rec.msg

    # Manager & HTTP /health endpoint
    mgr = MainManagerAgent(ctx)
    hc = mgr.health_check()
    assert hc["status"] == "ok"
    assert hc["agent_count"] == 11
    assert hc["database_ok"] is True

    client = TestClient(create_app(ctx, start_background_worker=False))
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["agent_count"] == 11


def test_part6_sqlite_tables_and_all_13_manager_commands(ctx: AgentContext) -> None:
    required_17_tables = {
        "user_profile",
        "platform_accounts",
        "platforms",
        "jobs",
        "proposals",
        "client_messages",
        "portfolio_projects",
        "skills",
        "skill_versions",
        "skill_tests",
        "projects",
        "deliverables",
        "earnings",
        "expenses",
        "approvals",
        "task_history",
        "audit_logs",
    }
    present_tables = set(ctx.db.list_tables())
    assert required_17_tables.issubset(present_tables)

    mgr = MainManagerAgent(ctx)
    # Natural-language command routing
    assert mgr.parse_command("please find me excel jobs") == "FIND JOBS"
    assert mgr.parse_command("show my earnings so far") == "SHOW MY EARNINGS"
    assert mgr.parse_command("hold on and pause") == "PAUSE"

    AccountManagementAgent(ctx).ensure_profile(
        {
            "full_name": "Alex Rivera",
            "headline": "Excel Specialist",
            "bio": "Excel and Pandas",
            "skills": ["Excel", "Pandas", "OpenPyXL"],
            "verified_real_identity": True,
        }
    )

    assert mgr.execute_command("START EARNING", include_sandbox_samples=True)["command"] == "START EARNING"
    assert mgr.get_agency_status() == "running"
    assert mgr.execute_command("PAUSE")["status"] == "paused"
    assert mgr.execute_command("RESUME")["status"] == "running"
    assert mgr.execute_command("FIND JOBS", include_sandbox_samples=True)["command"] == "FIND JOBS"
    assert mgr.execute_command("UPDATE MY PROFILE")["profile_configured"] is True
    portfolio_res = mgr.execute_command("BUILD MY PORTFOLIO")
    assert portfolio_res["status"] == "awaiting_approval"
    mgr.resolve_approval(int(portfolio_res["approval_id"]), approved=True, notes="Approved demo build")
    assert len(ctx.db.list_approvals(status="approved")) == 1

    assert mgr.execute_command("LEARN NEW SKILLS", categories=["data_analysis"], max_skills=1)["approved_count"] == 1
    assert len(mgr.execute_command("SHOW MY JOBS")["shortlisted"]) >= 2
    assert len(mgr.execute_command("SHOW MY PROPOSALS")["pending_approval"]) >= 2
    assert mgr.execute_command("SHOW MY PROJECTS")["command"] == "SHOW MY PROJECTS"
    assert mgr.execute_command("SHOW MY EARNINGS")["summary"]["net_earnings_usd"] == 0.0
    assert "Daily Freelancing Agency Report" in mgr.execute_command("GENERATE DAILY REPORT")["report_markdown"]
    assert mgr.execute_command("STOP EARNING")["status"] == "stopped"
    assert len(ctx.db.list_task_history()) >= 5
