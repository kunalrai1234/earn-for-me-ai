"""Unit tests: orchestrator state machine, registry, task router retries, discovery, verification & proposals."""

from __future__ import annotations

from pathlib import Path
import pytest

from freelancing_agency.agents.account_agent import AccountManagementAgent
from freelancing_agency.agents.base import AgentContext, BaseAgent, TransientAgentError
from freelancing_agency.config import AgencyConfig
from freelancing_agency.database.repositories import DatabaseManager
from freelancing_agency.database.schemas import AgentMessage, AgentTask
from freelancing_agency.integrations.gemini import GeminiClient
from freelancing_agency.orchestrator.manager import MainManagerAgent
from freelancing_agency.orchestrator.state_machine import InvalidStateTransitionError, StateMachine
from freelancing_agency.security import SecretStore


@pytest.fixture
def ctx(tmp_path: Path) -> AgentContext:
    cfg = AgencyConfig(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        db_path=tmp_path / "data" / "unit.db",
        deliverables_dir=tmp_path / "data" / "deliverables",
        browser_profiles_dir=tmp_path / "data" / "browser_profiles",
        skills_library_dir=tmp_path / "skills_lib",
        retry_base_delay_seconds=0.01,
    )
    db = DatabaseManager(cfg.db_path)
    secrets = SecretStore(service_name="test_unit_agency")
    gemini = GeminiClient(secret_store=secrets)
    return AgentContext(config=cfg, db=db, gemini=gemini, secrets=secrets, run_id="unit_run_01")


def _sample_profile() -> dict:
    return {
        "full_name": "Alex Rivera",
        "headline": "Excel Automation & Data Processing Specialist",
        "bio": "Data cleaning, OpenPyXL, Pandas, PyMuPDF, and structured research.",
        "skills": ["Excel", "Pandas", "OpenPyXL", "Data Cleaning", "PDF Conversion", "PyMuPDF", "Web Research", "Data Entry"],
        "hourly_rate_usd": 25.0,
        "experience_years": 4.0,
        "portfolio_items": [
            {"title": "Retail Sales Excel Cleanup & Pivot Automation", "summary": "Cleaned 12k rows"},
        ],
        "verified_real_identity": True,
    }


def test_state_machine_enforces_valid_transitions() -> None:
    StateMachine.assert_proposal_transition("pending_approval", "approved")
    with pytest.raises(InvalidStateTransitionError):
        StateMachine.assert_proposal_transition("pending_approval", "submitted")
    with pytest.raises(InvalidStateTransitionError):
        StateMachine.assert_project_transition("awarded_pending_contract_approval", "completed")


def test_orchestrator_registers_all_agents_and_routes_structured_tasks(ctx: AgentContext) -> None:
    mgr = MainManagerAgent(ctx)
    expected = {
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
    assert set(mgr.registry.list_names()) == expected

    AccountManagementAgent(ctx).ensure_profile(_sample_profile())
    summary = mgr.start_earning(include_sandbox_samples=True)
    assert summary["daily_report"]["shortlisted_jobs"] >= 2
    assert len(ctx.db.list_tasks(run_id=ctx.run_id)) >= 5
    assert len(ctx.db.list_agent_messages(run_id=ctx.run_id)) >= 10


def test_job_hunter_dedup_and_upfront_fee_rejection(ctx: AgentContext) -> None:
    AccountManagementAgent(ctx).ensure_profile(_sample_profile())
    mgr = MainManagerAgent(ctx)
    bad_plat = [
        {
            "name": "PayToBidScam",
            "url": "http://paytobid.example",
            "registration_fee_usd": 49.0,
            "free_registration": False,
            "free_bidding": False,
            "payment_protection": "none",
            "supports_categories": ["excel", "data_entry"],
        }
    ]
    s1 = mgr.start_earning(custom_platforms=bad_plat, include_sandbox_samples=True)
    assert "PayToBidScam" in s1["platform_verifier"]["platforms_rejected_upfront_fee"]
    assert s1["platform_verifier"]["jobs_rejected_scam"] >= 1

    s2 = mgr.start_earning(include_sandbox_samples=True)
    assert s2["job_hunter"]["duplicates_avoided"] >= 4
    assert len(s2["job_hunter"]["new_job_ids"]) == 0


def test_task_router_retry_recovery(ctx: AgentContext) -> None:
    mgr = MainManagerAgent(ctx)

    class FlakySubAgent(BaseAgent):
        name = "FlakySubAgent"
        calls = 0

        def handle_task(self, task: AgentTask) -> AgentMessage:
            FlakySubAgent.calls += 1
            if FlakySubAgent.calls < 2:
                raise TransientAgentError("Temporary socket drop")
            return self.reply(task, payload={"success": True, "recovered": True})

    mgr.registry.register(FlakySubAgent(ctx))
    t, msg = mgr.router.dispatch(
        run_id=ctx.run_id,
        assigned_agent="FlakySubAgent",
        action="retry_test",
    )
    assert t.status == "completed"
    assert t.attempt == 2
    assert msg.payload["recovered"] is True
