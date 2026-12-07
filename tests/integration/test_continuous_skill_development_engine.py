"""Tests for Continuous Skill Development & New Work Discovery Engine (Sections 1-11)."""

from __future__ import annotations

from pathlib import Path
import pytest

from freelancing_agency.agents.account_agent import AccountManagementAgent
from freelancing_agency.agents.base import AgentContext
from freelancing_agency.agents.skill_builder import SkillBuilderAgent
from freelancing_agency.agents.skill_discovery import CATEGORY_SKILL_CATALOG
from freelancing_agency.config import AgencyConfig
from freelancing_agency.database.repositories import DatabaseManager
from freelancing_agency.database.schemas import Project, SkillMaturityLevel
from freelancing_agency.integrations.gemini import GeminiClient
from freelancing_agency.orchestrator.manager import MainManagerAgent
from freelancing_agency.orchestrator.task_queue import PersistentTaskQueue
from freelancing_agency.security import SecretStore
from freelancing_agency.skills.loader import SkillLoader, SkillNotApprovedError


@pytest.fixture
def ctx(tmp_path: Path) -> AgentContext:
    cfg = AgencyConfig(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        db_path=tmp_path / "data" / "csd_engine.db",
        deliverables_dir=tmp_path / "data" / "deliverables",
        browser_profiles_dir=tmp_path / "data" / "browser_profiles",
        skills_library_dir=tmp_path / "skills_lib",
        retry_base_delay_seconds=0.01,
    )
    db = DatabaseManager(cfg.db_path)
    secrets = SecretStore(service_name="test_csd_engine")
    gemini = GeminiClient(secret_store=secrets)
    return AgentContext(config=cfg, db=db, gemini=gemini, secrets=secrets, run_id="csd_run_01")


def test_new_service_discovery_9_factors_and_no_repeat_learning(ctx: AgentContext) -> None:
    mgr = MainManagerAgent(ctx)
    # Catalog covers all 19+ requested categories plus custom discovery
    assert len(CATEGORY_SKILL_CATALOG) >= 20

    disc = mgr.execute_command(
        "DISCOVER NEW SERVICES",
        custom_opportunities=[
            {
                "category": "ai_prompt_cataloging",
                "skill_name": "Structured AI Prompt Library Packaging",
                "demand": 84.0,
                "competition": 42.0,
                "earning_potential": 86.0,
                "avg_budget_usd": 175.0,
            }
        ],
    )
    assert disc["service_opportunities_count"] >= 20
    opps = ctx.db.list_service_opportunities()
    assert any(o.category == "ai_prompt_cataloging" for o in opps)
    for o in opps:
        assert o.market_demand > 0
        assert o.potential_project_budget_usd > 0
        assert o.learning_time_hours > 0

    # Develop data_analysis -> reaches Level 4/5 -> should NOT be recommended again
    dev = mgr.execute_command("DEVELOP NEW SKILLS", categories=["data_analysis"], max_skills=1)
    assert dev["approved_count"] == 1
    disc2 = mgr.execute_command("DISCOVER NEW SERVICES", categories=["data_analysis"])
    assert len(disc2["recommended_skills"]) == 0


def test_12_step_workflow_5_practice_tasks_maturity_levels_and_rollback(ctx: AgentContext) -> None:
    mgr = MainManagerAgent(ctx)
    dev = mgr.execute_command("DEVELOP NEW SKILLS", categories=["product_listing_management"], max_skills=1)
    assert dev["approved_count"] == 1

    rec = ctx.db.get_skill("product_listing_normalizer")
    assert rec is not None
    assert rec.practice_tasks_completed == 5
    assert rec.maturity_level >= SkillMaturityLevel.PRODUCTION_READY.value
    assert "LEVEL 4" in rec.maturity_label or "LEVEL 5" in rec.maturity_label
    assert rec.service_launch_proposal["sample_work_disclosure"].startswith("SAMPLE WORK")

    # Portfolio demo & approval record created
    portfolios = ctx.db.list_portfolio_projects()
    assert len(portfolios) == 1
    assert portfolios[0]["label"] == "DEMO PROJECT"
    assert len(ctx.db.list_approvals(status="pending")) >= 1

    # Level 1-3 skill cannot be loaded by SkillLoader
    rec.maturity_level = SkillMaturityLevel.TESTED_CAPABILITY.value  # LEVEL 3
    ctx.db.upsert_skill(rec)
    with pytest.raises(SkillNotApprovedError):
        SkillLoader(ctx.db).load_module("product_listing_normalizer")

    # Build v1.0.1 and test rollback back to v1.0.0
    builder = SkillBuilderAgent(ctx)
    v2 = builder.build_skill(category="product_listing_management", improvement_feedback="TDD enhancement")
    assert v2.version == "1.0.1"
    versions = ctx.db.list_skill_versions("product_listing_normalizer")
    assert {v["version"] for v in versions} >= {"1.0.0", "1.0.1"}

    rolled = builder.rollback_skill("product_listing_normalizer", "1.0.0")
    assert rolled.version == "1.0.0"
    assert rolled.validation_status == "untested"  # Must re-validate after rollback


def test_priority_management_5_queues_and_all_8_commands(ctx: AgentContext, tmp_path: Path) -> None:
    AccountManagementAgent(ctx).ensure_profile(
        {
            "full_name": "Alex Rivera",
            "headline": "Data Specialist",
            "bio": "Excel and Pandas",
            "skills": ["Excel", "Pandas"],
            "verified_real_identity": True,
        }
    )
    mgr = MainManagerAgent(ctx)
    mgr.execute_command("FIND JOBS", include_sandbox_samples=True)
    job = ctx.db.list_verified_jobs(shortlisted_only=True)[0]

    # Create urgent Priority 1 client project -> DEVELOP NEW SKILLS must defer!
    src_csv = tmp_path / "client_data.csv"
    src_csv.write_text("Name,Amount\nAlice,100\n", encoding="utf-8")
    p1 = ctx.db.create_project(
        Project(
            job_id=int(job["id"]),
            platform_id=int(job["platform_id"]),
            title="Urgent Client Excel Work",
            project_type="excel_automation",
            budget_usd=150.0,
            status="awarded_approved",
            input_files=[str(src_csv)],
            contract_approved=True,
        )
    )
    deferred = mgr.execute_command("DEVELOP NEW SKILLS", categories=["image_processing"])
    assert deferred["deferred"] is True

    # Priority cycle executes Priority 1 client work BEFORE skill development!
    cyc1 = mgr.run_priority_cycle(ctx.run_id)
    assert cyc1["executed_priority"] == 1
    assert cyc1["project_id"] == p1

    # Complete client project -> now agency is idle -> Priority 5 skill development executes!
    ctx.db.update_project(p1, status="completed")
    cyc_idle = mgr.run_priority_cycle(ctx.run_id)
    assert cyc_idle["executed_priority"] == 5

    # Verify separate queue lanes respect priority ordering
    queue = PersistentTaskQueue(ctx.db)
    queue.enqueue(task_type="learn", assigned_agent="SkillBuilderAgent", queue_lane="skill_development", priority=5)
    queue.enqueue(task_type="work", assigned_agent="WorkExecutionAgent", queue_lane="client_work", priority=1)
    first_leased = queue.lease(worker_id="w1")
    assert first_leased is not None
    assert first_leased.queue_lane == "client_work"

    # Verify all remaining Section 10 commands & Section 9 report
    assert mgr.execute_command("SHOW SKILL ROADMAP")["command"] == "SHOW SKILL ROADMAP"
    assert mgr.execute_command("SHOW SKILL PROGRESS")["production_ready_count"] >= 1
    assert mgr.execute_command("TEST NEW SKILLS")["command"] == "TEST NEW SKILLS"
    assert mgr.execute_command("BUILD NEW PORTFOLIO")["command"] == "BUILD NEW PORTFOLIO"
    assert mgr.execute_command("EXPAND SERVICE CATEGORIES", max_skills=1)["command"] == "EXPAND SERVICE CATEGORIES"
    report = mgr.execute_command("GENERATE SKILL DEVELOPMENT REPORT")
    assert report["practice_projects_completed"] >= 5
    assert "Skill Development & Service Expansion Report" in report["report_markdown"]
