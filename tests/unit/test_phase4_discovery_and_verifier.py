"""Phase 4 tests: platform_policies ToS gating, withdrawal/region checks, expired job filtering, and capability suitability."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from freelancing_agency.agents.job_hunter import JobHunterAgent
from freelancing_agency.agents.platform_verifier import PlatformVerifierAgent
from freelancing_agency.config import AgencyConfig
from freelancing_agency.database.schemas import AgentTask, Platform, SkillRecord, UserProfile
from freelancing_agency.main import build_context


def _cfg(tmp_path: Path, **overrides: object) -> AgencyConfig:
    data_dir = tmp_path / "data"
    return AgencyConfig(
        project_root=Path(__file__).resolve().parents[2],
        data_dir=data_dir,
        db_path=data_dir / "phase4.db",
        deliverables_dir=data_dir / "deliverables",
        browser_profiles_dir=data_dir / "browser_profiles",
        skills_library_dir=data_dir / "skills",
        **overrides,
    )


def test_platform_policy_registry_region_withdrawal_and_tos_gating(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, user_region="IN")
    ctx = build_context(cfg)

    hunter = JobHunterAgent(ctx)
    verifier = PlatformVerifierAgent(ctx)

    # Seed custom platforms covering permitted, unclear, US_ONLY, and withdrawal charges
    custom = [
        {
            "name": "OpenAPIBoard",
            "url": "https://openapiboard.example",
            "free_registration": True,
            "free_bidding": True,
            "free_bid_limit_per_month": 50,
            "commission_rate_pct": 5.0,
            "withdrawal_fee_pct": 2.0,
            "withdrawal_fee_flat_usd": 1.0,
            "regional_eligibility": "global",
            "tos_automation_policy": "permitted",
            "supports_categories": ["excel", "python_automation"],
        },
        {
            "name": "UnclearSite",
            "url": "https://unclearsite.example",
            "free_registration": True,
            "free_bidding": True,
            "free_bid_limit_per_month": 10,
            "tos_automation_policy": "unclear",
            "supports_categories": ["excel"],
        },
        {
            "name": "USOnlyWork",
            "url": "https://usonly.example",
            "free_registration": True,
            "free_bidding": True,
            "regional_eligibility": "US_ONLY",
            "tos_automation_policy": "prohibited",
            "supports_categories": ["excel"],
        },
    ]

    hunter.handle_task(
        AgentTask(
            run_id="r4",
            assigned_agent="JobHunterAgent",
            action="hunt",
            input_data={
                "custom_platforms": custom,
                "job_feeds": [
                    {
                        "platform_name": "OpenAPIBoard",
                        "external_job_id": "OPEN-1",
                        "title": "Automate Excel Ledger",
                        "description": "Clean and automate Excel ledger workbook.",
                        "skills_required": ["Excel"],
                        "budget_min": 100.0,
                        "budget_max": 100.0,
                        "client_verified_payment": True,
                        "client_jobs_posted": 5,
                        "client_hire_rate": 0.8,
                        "client_account_age_days": 200,
                    },
                    {
                        "platform_name": "USOnlyWork",
                        "external_job_id": "US-1",
                        "title": "US Tax Spreadsheet",
                        "description": "Excel formatting task.",
                        "skills_required": ["Excel"],
                        "budget_min": 100.0,
                        "budget_max": 100.0,
                    },
                ],
            },
        )
    )

    v_msg = verifier.handle_task(AgentTask(run_id="r4", assigned_agent="PlatformVerifierAgent", action="verify"))
    assert "USOnlyWork" in v_msg.payload["platforms_rejected_upfront_fee"]

    # Policy registry populated with source URLs and last verification timestamps
    policies = {p.platform_name: p for p in ctx.db.list_platform_policies()}
    assert "OpenAPIBoard" in policies
    assert policies["OpenAPIBoard"].source_url == "https://openapiboard.example/terms"
    assert policies["OpenAPIBoard"].last_verified_at != ""

    # Fail-closed automation permissions
    assert verifier.check_automation_permission("OpenAPIBoard")[0] is True
    assert verifier.check_automation_permission("UnclearSite")[0] is False
    assert verifier.check_automation_permission("Contra")[0] is False
    assert verifier.check_automation_permission("UnverifiedBrandNew")[0] is False

    # Withdrawal deductions reflected cleanly (5% comm + 2% withdrawal + $1 flat = $8 fee on $100)
    verified_jobs = ctx.db.list_verified_jobs(shortlisted_only=False)
    open_job = next(j for j in verified_jobs if j["platform_name"] == "OpenAPIBoard")
    assert open_job["estimated_platform_fee_usd"] == 8.0
    assert open_job["estimated_net_payout_usd"] == 92.0

    # Browser discovery checks ToS policy before scraping
    hunt_browser = hunter.handle_task(
        AgentTask(
            run_id="r4b",
            assigned_agent="JobHunterAgent",
            action="hunt",
            input_data={"use_browser_discovery": True},
        )
    )
    assert "Contra" in hunt_browser.payload["automation_blocked_platforms"]
    assert "OpenAPIBoard" not in hunt_browser.payload["automation_blocked_platforms"]


def test_expired_job_filtering_and_validated_capability_ranking(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)

    # Profile has basic Excel; validated approved skill adds product_listing_management
    ctx.db.save_user_profile(
        UserProfile(
            full_name="Test Freelancer",
            headline="Automation Specialist",
            bio="Truthful profile.",
            skills=["Excel"],
            hourly_rate_usd=20.0,
        )
    )
    ctx.db.upsert_skill(
        SkillRecord(
            skill_id="product_listing_normalizer",
            skill_name="Product Listing Normalizer",
            category="product_listing_management",
            module_path="dummy/skill.py",
            accuracy_score=95.0,
            maturity_level=4,
            maturity_label="LEVEL 4: Production-ready",
            validation_status="passed",
            production_approval_status="approved",
        )
    )

    past_iso = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    future_iso = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()

    feed = [
        {
            "platform_name": "Contra",
            "external_job_id": "EXP-1",
            "title": "Old Timestamp Job",
            "description": "Excel cleanup.",
            "skills_required": ["Excel"],
            "expires_at": past_iso,
        },
        {
            "platform_name": "Contra",
            "external_job_id": "EXP-2",
            "title": "Closed Status Job",
            "description": "Excel cleanup.",
            "skills_required": ["Excel"],
            "status": "closed",
        },
        {
            "platform_name": "Contra",
            "external_job_id": "EXP-3",
            "title": "Zero Deadline Job",
            "description": "Excel cleanup.",
            "skills_required": ["Excel"],
            "deadline_days": 0,
        },
        {
            "platform_name": "Contra",
            "external_job_id": "EXP-4",
            "title": "[EXPIRED] Copy Typing Task",
            "description": "Applications closed for this role.",
            "skills_required": ["Data Entry"],
        },
        {
            "platform_name": "Contra",
            "external_job_id": "LIVE-UNMATCHED",
            "title": "Web Research Directory",
            "description": "Collect directory entries.",
            "skills_required": ["Web Research", "Lead Generation"],
            "category": "web_research",
            "expires_at": future_iso,
        },
        {
            "platform_name": "Contra",
            "external_job_id": "LIVE-CAP-MATCH",
            "title": "Product Catalog SKU Normalization",
            "description": "Clean product listings with our Product Listing Normalizer.",
            "skills_required": ["Product Listing Normalizer"],
            "category": "product_listing_management",
            "expires_at": future_iso,
        },
    ]

    msg = JobHunterAgent(ctx).handle_task(
        AgentTask(
            run_id="r4_exp",
            assigned_agent="JobHunterAgent",
            action="hunt",
            input_data={"job_feeds": feed},
        )
    )
    assert msg.payload["expired_skipped"] == 4
    assert len(msg.payload["new_job_ids"]) == 2
    ranked = msg.payload["structured_jobs"]
    assert ranked[0]["title"] == "Product Catalog SKU Normalization"
    assert ranked[0]["suitability_score"] > ranked[1]["suitability_score"]
