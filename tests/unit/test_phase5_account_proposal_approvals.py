"""Phase 5 tests: Account Manager diff guard, 8-part Proposal Agent, sensitive reply gating & content-hash approvals."""

from __future__ import annotations

from pathlib import Path

import pytest

from freelancing_agency.agents.account_agent import AccountManagementAgent
from freelancing_agency.agents.job_hunter import JobHunterAgent
from freelancing_agency.agents.platform_verifier import PlatformVerifierAgent
from freelancing_agency.agents.proposal_agent import ProposalAgent
from freelancing_agency.config import AgencyConfig
from freelancing_agency.database.schemas import AgentTask, SkillRecord, UserProfile
from freelancing_agency.main import build_context
from freelancing_agency.security import (
    GATED_APPROVAL_ACTIONS,
    ApprovalHashMismatchError,
    ApprovalRequiredError,
    compute_content_hash,
)


def _cfg(tmp_path: Path) -> AgencyConfig:
    data_dir = tmp_path / "data"
    return AgencyConfig(
        project_root=Path(__file__).resolve().parents[2],
        data_dir=data_dir,
        db_path=data_dir / "phase5.db",
        deliverables_dir=data_dir / "deliverables",
        browser_profiles_dir=data_dir / "browser_profiles",
        skills_library_dir=data_dir / "skills",
    )


def test_14_gated_actions_and_content_hash_invalidation(tmp_path: Path) -> None:
    assert len(GATED_APPROVAL_ACTIONS) == 14
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)

    payload_v1 = {"platform_name": "Contra", "headline": "Excel & Python Specialist", "bio": "Verified skills."}
    aid = ctx.db.create_approval(
        entity_type="profile",
        entity_id="Contra",
        action="profile_publication",
        requested_by="AccountManagementAgent",
        content_payload=payload_v1,
    )
    with pytest.raises(ApprovalRequiredError):
        ctx.db.verify_approval_for_action(
            entity_type="profile", entity_id="Contra", action="profile_publication", content_payload=payload_v1, approval_id=aid
        )

    ctx.db.resolve_approval(aid, approved=True, decided_by="human_owner")
    verified = ctx.db.verify_approval_for_action(
        entity_type="profile", entity_id="Contra", action="profile_publication", content_payload=payload_v1, approval_id=aid
    )
    assert verified["content_hash"] == compute_content_hash(payload_v1)

    # Editing payload after approval MUST invalidate approval with ApprovalHashMismatchError
    tampered_payload = {**payload_v1, "headline": "10+ Years Senior Architect (Edited)"}
    with pytest.raises(ApprovalHashMismatchError):
        ctx.db.verify_approval_for_action(
            entity_type="profile",
            entity_id="Contra",
            action="profile_publication",
            content_payload=tampered_payload,
            approval_id=aid,
        )


def test_account_manager_completeness_meaningful_diff_guard_and_approvals(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    acc = AccountManagementAgent(ctx)

    incomplete = UserProfile(
        full_name="Test Dev",
        headline="Data Dev",
        bio="Short bio",
        skills=["Excel"],
    )
    audit = acc.analyze_profile_completeness(incomplete)
    assert audit["completeness_score"] < 100.0
    assert "portfolio_items" in audit["missing_fields"]
    assert "skills" in audit["missing_fields"]

    # Configure complete truthful profile + 1 approved skill
    full_profile = acc.ensure_profile(
        {
            "full_name": "Alex Rivera",
            "headline": "Excel & Python Data Automation Specialist",
            "bio": "Delivering verified OpenPyXL, Pandas, and PDF extraction workflows.",
            "skills": ["Excel", "Pandas", "PDF Conversion"],
            "hourly_rate_usd": 25.0,
            "portfolio_items": [{"title": "Sales CSV Cleanup", "summary": "Normalized 4k rows"}],
            "verified_real_identity": True,
        }
    )
    ctx.db.upsert_skill(
        SkillRecord(
            skill_id="csv_audit",
            skill_name="CSV Audit",
            category="data_cleaning",
            module_path="m.py",
            maturity_level=4,
            validation_status="passed",
            production_approval_status="approved",
        )
    )

    # First diff: meaningful update exists -> creates content-hash approval
    draft_res = acc.draft_platform_profile_update(
        platform_name="Contra",
        profile=full_profile,
        current_platform_bio={"headline": "Old Bio Headline", "bio": "Old bio", "skills": ["Excel"]},
    )
    assert draft_res["update_needed"] is True
    assert draft_res["status"] == "awaiting_approval"
    assert "CSV Audit" in draft_res["draft"]["skills"]

    # Second run with matching current_platform_bio -> skips redundant update cleanly
    same_res = acc.draft_platform_profile_update(
        platform_name="Contra",
        profile=full_profile,
        current_platform_bio=draft_res["draft"],
    )
    assert same_res["update_needed"] is False
    assert same_res["status"] == "skipped_no_meaningful_improvement"

    # Registration and portfolio publication approvals
    reg_app = acc.request_account_registration_approval(platform_name="Contra", account_handle="alex_r")
    port_app = acc.request_portfolio_publication_approval(1, platform_name="Contra", variant_summary="DEMO PROJECT")
    assert reg_app["content_hash"] != ""
    assert port_app["content_hash"] != ""


def test_proposal_8_parts_tamper_protection_and_sensitive_reply_approvals(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    AccountManagementAgent(ctx).ensure_profile(
        {
            "full_name": "Alex Rivera",
            "headline": "Excel & Python Data Specialist",
            "bio": "Data cleaning and PDF conversion specialist.",
            "skills": ["Excel", "Pandas", "OpenPyXL", "Data Cleaning"],
            "hourly_rate_usd": 25.0,
            "experience_years": 3.0,
            "portfolio_items": [{"title": "Customer Workbook Cleanup (DEMO PROJECT)", "summary": "Cleaned Excel sales data"}],
            "verified_real_identity": True,
        }
    )
    JobHunterAgent(ctx).handle_task(
        AgentTask(run_id="r5", assigned_agent="JobHunterAgent", action="hunt", input_data={"include_sandbox_samples": True})
    )
    PlatformVerifierAgent(ctx).handle_task(
        AgentTask(run_id="r5", assigned_agent="PlatformVerifierAgent", action="verify")
    )

    prop_agent = ProposalAgent(ctx)
    p_msg = prop_agent.handle_task(
        AgentTask(run_id="r5", assigned_agent="ProposalAgent", action="draft", input_data={"max_proposals": 1})
    )
    pid = p_msg.payload["proposal_ids"][0]
    proposals = ctx.db.list_proposals()
    prop_row = next(p for p in proposals if int(p["id"]) == pid)
    letter = prop_row["cover_letter"]

    # Verify structured 8-part proposal coverage
    for marker in (
        "Hello ",
        "Key Requirements Understood:",
        "Demonstrated Capabilities:",
        "Execution Plan:",
        "Quote & Timeline:",
        "Clarification question:",
    ):
        assert marker in letter

    # Verify job_application content-hash approval row created
    app_rows = [a for a in ctx.db.list_approvals() if a["entity_type"] == "proposal" and a["entity_id"] == str(pid)]
    assert len(app_rows) == 1
    assert app_rows[0]["action"] == "job_application"
    assert app_rows[0]["content_hash"] != ""

    # Approve proposal, then simulate post-approval bid tampering -> MUST reject submission!
    ctx.db.set_proposal_approval(pid, True)
    with ctx.db.connect() as conn:
        conn.execute("UPDATE proposals SET bid_amount_usd = 999.0 WHERE id = ?", (pid,))
    with pytest.raises(ApprovalHashMismatchError):
        ctx.db.mark_proposal_submitted(pid, "CONTRA-TAMPER-CHECK")

    # Sensitive client replies trigger exact gated approval actions
    job_id = int(ctx.db.list_verified_jobs(shortlisted_only=True)[0]["id"])
    reply_msg = prop_agent.handle_task(
        AgentTask(
            run_id="r5",
            assigned_agent="ProposalAgent",
            action="draft_client_replies",
            input_data={
                "inbound_messages": [
                    {"job_id": job_id, "body": "Can you add extra scope and give us a discount?"},
                    {"job_id": job_id, "body": "Great, please send contract so we can award the offer."},
                ]
            },
        )
    )
    assert reply_msg.payload["pending_reply_approvals"] == 2
    reply_approvals = [a for a in ctx.db.list_approvals() if a["entity_type"] == "client_message"]
    actions = {a["action"] for a in reply_approvals}
    assert "scope_price_change" in actions
    assert "contract_acceptance" in actions
    assert all(a["content_hash"] != "" for a in reply_approvals)
