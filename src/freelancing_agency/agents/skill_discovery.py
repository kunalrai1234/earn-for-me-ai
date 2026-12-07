"""Skill Discovery Agent: continuous 19+ category New Service Discovery Engine & gap prioritization."""

from __future__ import annotations

from typing import Any

from ..database.schemas import AgentMessage, AgentTask, ServiceOpportunity, SkillGap
from .base import BaseAgent


CATEGORY_SKILL_CATALOG: dict[str, dict[str, Any]] = {
    "excel_automation": {
        "skill_id": "excel_reconciliation",
        "skill_name": "Excel Multi-Sheet KPI & Reconciliation Automation",
        "demand": 92.0,
        "competition": 55.0,
        "earning_potential": 85.0,
        "dev_cost": 20.0,
        "learning_hours": 2.0,
        "skill_level": "intermediate",
        "avg_budget_usd": 140.0,
        "risk": "low_risk_permitted",
    },
    "advanced_spreadsheet_dashboards": {
        "skill_id": "spreadsheet_dashboard_builder",
        "skill_name": "Advanced Excel KPI Dashboards & Pivot Templates",
        "demand": 89.0,
        "competition": 44.0,
        "earning_potential": 90.0,
        "dev_cost": 28.0,
        "learning_hours": 3.0,
        "skill_level": "intermediate",
        "avg_budget_usd": 190.0,
        "risk": "low_risk_permitted",
    },
    "data_entry": {
        "skill_id": "structured_data_entry",
        "skill_name": "Structured Bulk Data Entry & Schema Validation",
        "demand": 88.0,
        "competition": 72.0,
        "earning_potential": 62.0,
        "dev_cost": 15.0,
        "learning_hours": 1.0,
        "skill_level": "beginner",
        "avg_budget_usd": 65.0,
        "risk": "low_risk_permitted",
    },
    "data_cleaning": {
        "skill_id": "dataset_dedup_normalizer",
        "skill_name": "Pandas Dataset Deduplication & Format Normalization",
        "demand": 90.0,
        "competition": 48.0,
        "earning_potential": 84.0,
        "dev_cost": 20.0,
        "learning_hours": 2.0,
        "skill_level": "intermediate",
        "avg_budget_usd": 130.0,
        "risk": "low_risk_permitted",
    },
    "pdf_to_excel": {
        "skill_id": "pdf_table_excel_extractor",
        "skill_name": "PyMuPDF Invoice & Table to Excel Conversion",
        "demand": 89.0,
        "competition": 45.0,
        "earning_potential": 86.0,
        "dev_cost": 25.0,
        "learning_hours": 2.5,
        "skill_level": "intermediate",
        "avg_budget_usd": 120.0,
        "risk": "low_risk_permitted",
    },
    "web_research": {
        "skill_id": "verified_web_researcher",
        "skill_name": "Source-Cited Business Web Research & Enrichment",
        "demand": 84.0,
        "competition": 58.0,
        "earning_potential": 76.0,
        "dev_cost": 25.0,
        "learning_hours": 2.0,
        "skill_level": "beginner",
        "avg_budget_usd": 95.0,
        "risk": "low_risk_permitted",
    },
    "web_scraping": {
        "skill_id": "permitted_html_table_extractor",
        "skill_name": "Permitted HTML Table & Public Directory Extractor",
        "demand": 86.0,
        "competition": 52.0,
        "earning_potential": 88.0,
        "dev_cost": 30.0,
        "learning_hours": 3.0,
        "skill_level": "intermediate",
        "avg_budget_usd": 160.0,
        "risk": "tos_robots_checked",
    },
    "document_formatting": {
        "skill_id": "document_formatter",
        "skill_name": "Automated Markdown & Report Document Formatting",
        "demand": 74.0,
        "competition": 50.0,
        "earning_potential": 70.0,
        "dev_cost": 20.0,
        "learning_hours": 1.5,
        "skill_level": "beginner",
        "avg_budget_usd": 80.0,
        "risk": "low_risk_permitted",
    },
    "document_processing": {
        "skill_id": "document_batch_processor",
        "skill_name": "Multi-Format Document Extraction & Structuring",
        "demand": 83.0,
        "competition": 47.0,
        "earning_potential": 80.0,
        "dev_cost": 24.0,
        "learning_hours": 2.0,
        "skill_level": "intermediate",
        "avg_budget_usd": 115.0,
        "risk": "low_risk_permitted",
    },
    "word_google_docs": {
        "skill_id": "word_docs_structurer",
        "skill_name": "Structured Word & Docs Template Formatting",
        "demand": 75.0,
        "competition": 54.0,
        "earning_potential": 72.0,
        "dev_cost": 25.0,
        "learning_hours": 2.0,
        "skill_level": "beginner",
        "avg_budget_usd": 85.0,
        "risk": "low_risk_permitted",
    },
    "powerpoint_presentations": {
        "skill_id": "presentation_outline_builder",
        "skill_name": "Data-Driven Slide Deck & Outline Generator",
        "demand": 78.0,
        "competition": 52.0,
        "earning_potential": 80.0,
        "dev_cost": 30.0,
        "learning_hours": 2.5,
        "skill_level": "intermediate",
        "avg_budget_usd": 135.0,
        "risk": "low_risk_permitted",
    },
    "data_analysis": {
        "skill_id": "data_analysis_kpi",
        "skill_name": "Pandas & OpenPyXL Statistical KPI Summary Analysis",
        "demand": 91.0,
        "competition": 42.0,
        "earning_potential": 92.0,
        "dev_cost": 25.0,
        "learning_hours": 2.5,
        "skill_level": "intermediate",
        "avg_budget_usd": 175.0,
        "risk": "low_risk_permitted",
    },
    "data_analytics": {
        "skill_id": "data_analytics_cohort",
        "skill_name": "Data Analytics Cohort & Trend Segmentation",
        "demand": 90.0,
        "competition": 43.0,
        "earning_potential": 93.0,
        "dev_cost": 28.0,
        "learning_hours": 3.0,
        "skill_level": "intermediate",
        "avg_budget_usd": 200.0,
        "risk": "low_risk_permitted",
    },
    "data_visualization": {
        "skill_id": "data_viz_chart_builder",
        "skill_name": "Automated Business Chart & Visual Report Builder",
        "demand": 85.0,
        "competition": 46.0,
        "earning_potential": 87.0,
        "dev_cost": 26.0,
        "learning_hours": 2.5,
        "skill_level": "intermediate",
        "avg_budget_usd": 155.0,
        "risk": "low_risk_permitted",
    },
    "product_listing_management": {
        "skill_id": "product_listing_normalizer",
        "skill_name": "E-Commerce Catalog & Product Listing CSV Normalizer",
        "demand": 82.0,
        "competition": 50.0,
        "earning_potential": 78.0,
        "dev_cost": 20.0,
        "learning_hours": 1.5,
        "skill_level": "beginner",
        "avg_budget_usd": 110.0,
        "risk": "low_risk_permitted",
    },
    "image_processing": {
        "skill_id": "image_batch_processor",
        "skill_name": "Pillow Batch Image Resize, Format & Metadata Tool",
        "demand": 79.0,
        "competition": 46.0,
        "earning_potential": 76.0,
        "dev_cost": 22.0,
        "learning_hours": 2.0,
        "skill_level": "intermediate",
        "avg_budget_usd": 100.0,
        "risk": "low_risk_permitted",
    },
    "python_automation": {
        "skill_id": "python_csv_automation",
        "skill_name": "Reusable Python Batch File & CSV Automation",
        "demand": 93.0,
        "competition": 40.0,
        "earning_potential": 94.0,
        "dev_cost": 28.0,
        "learning_hours": 3.0,
        "skill_level": "intermediate",
        "avg_budget_usd": 210.0,
        "risk": "low_risk_permitted",
    },
    "research_and_reporting": {
        "skill_id": "research_report_compiler",
        "skill_name": "Executive Research & KPI Markdown/Excel Compiler",
        "demand": 80.0,
        "competition": 49.0,
        "earning_potential": 82.0,
        "dev_cost": 25.0,
        "learning_hours": 2.0,
        "skill_level": "intermediate",
        "avg_budget_usd": 130.0,
        "risk": "low_risk_permitted",
    },
    "business_reporting": {
        "skill_id": "business_kpi_reporter",
        "skill_name": "Weekly & Monthly Business KPI Executive Reporting",
        "demand": 84.0,
        "competition": 47.0,
        "earning_potential": 86.0,
        "dev_cost": 24.0,
        "learning_hours": 2.0,
        "skill_level": "intermediate",
        "avg_budget_usd": 165.0,
        "risk": "low_risk_permitted",
    },
    "website_testing": {
        "skill_id": "website_qa_checker",
        "skill_name": "Permitted Functional Website & Link QA Auditing",
        "demand": 81.0,
        "competition": 51.0,
        "earning_potential": 82.0,
        "dev_cost": 26.0,
        "learning_hours": 2.5,
        "skill_level": "intermediate",
        "avg_budget_usd": 140.0,
        "risk": "tos_permitted_sites_only",
    },
    "quality_assurance": {
        "skill_id": "dataset_qa_auditor",
        "skill_name": "Automated Dataset & Deliverable Quality Assurance",
        "demand": 82.0,
        "competition": 44.0,
        "earning_potential": 84.0,
        "dev_cost": 22.0,
        "learning_hours": 2.0,
        "skill_level": "intermediate",
        "avg_budget_usd": 145.0,
        "risk": "low_risk_permitted",
    },
    "lead_research": {
        "skill_id": "b2b_lead_enricher",
        "skill_name": "Public B2B Company & Lead Verification Enrichment",
        "demand": 87.0,
        "competition": 57.0,
        "earning_potential": 81.0,
        "dev_cost": 23.0,
        "learning_hours": 2.0,
        "skill_level": "beginner",
        "avg_budget_usd": 125.0,
        "risk": "public_data_compliance",
    },
    "crm_data_management": {
        "skill_id": "crm_contact_deduplicator",
        "skill_name": "CRM Contact Deduplication & Hygiene Pipeline",
        "demand": 85.0,
        "competition": 45.0,
        "earning_potential": 85.0,
        "dev_cost": 22.0,
        "learning_hours": 2.0,
        "skill_level": "intermediate",
        "avg_budget_usd": 150.0,
        "risk": "low_risk_permitted",
    },
    "content_formatting": {
        "skill_id": "content_structure_formatter",
        "skill_name": "Multi-Channel Content & Table Cleanup Formatter",
        "demand": 76.0,
        "competition": 53.0,
        "earning_potential": 71.0,
        "dev_cost": 18.0,
        "learning_hours": 1.5,
        "skill_level": "beginner",
        "avg_budget_usd": 75.0,
        "risk": "low_risk_permitted",
    },
    "workflow_automation": {
        "skill_id": "workflow_pipeline_automator",
        "skill_name": "Python File & Spreadsheet Workflow Automation",
        "demand": 91.0,
        "competition": 41.0,
        "earning_potential": 93.0,
        "dev_cost": 27.0,
        "learning_hours": 3.0,
        "skill_level": "intermediate",
        "avg_budget_usd": 220.0,
        "risk": "low_risk_permitted",
    },
    "ai_admin_tasks": {
        "skill_id": "ai_admin_summarizer",
        "skill_name": "AI-Assisted Meeting Notes & Structured Task Triage",
        "demand": 86.0,
        "competition": 48.0,
        "earning_potential": 79.0,
        "dev_cost": 20.0,
        "learning_hours": 1.5,
        "skill_level": "beginner",
        "avg_budget_usd": 115.0,
        "risk": "low_risk_permitted",
    },
    "virtual_assistant": {
        "skill_id": "va_task_inbox_organizer",
        "skill_name": "Virtual Assistant Schedule & Inbox Triage Organizer",
        "demand": 77.0,
        "competition": 68.0,
        "earning_potential": 65.0,
        "dev_cost": 18.0,
        "learning_hours": 1.5,
        "skill_level": "beginner",
        "avg_budget_usd": 70.0,
        "risk": "low_risk_permitted",
    },
}


def compute_skill_priority(
    demand: float,
    competition: float,
    earning_potential: float,
    dev_cost: float,
    compatibility: float = 50.0,
) -> float:
    return round(
        (0.30 * demand)
        + (0.25 * earning_potential)
        + (0.15 * max(0.0, 100.0 - competition))
        + (0.15 * max(0.0, 100.0 - dev_cost))
        + (0.15 * compatibility),
        2,
    )


class SkillDiscoveryAgent(BaseAgent):
    name = "SkillDiscoveryAgent"

    def handle_task(self, task: AgentTask) -> AgentMessage:
        requested_categories = task.input_data.get("categories") or list(CATEGORY_SKILL_CATALOG.keys())
        custom_opportunities = task.input_data.get("custom_opportunities") or []
        missing_skill_hint = str(task.input_data.get("missing_category", "")).strip()

        jobs = self.ctx.db.list_jobs()
        job_counts_by_cat: dict[str, int] = {}
        for j in jobs:
            job_counts_by_cat[j.category] = job_counts_by_cat.get(j.category, 0) + 1

        # Never repeatedly learn skills already validated & approved (Level >= 4)
        approved_skills = self.ctx.db.list_skills(approved_only=True)
        approved_ids = {s.skill_id for s in approved_skills}
        approved_cats = {s.category for s in approved_skills}

        profile = self.ctx.db.get_user_profile()
        profile_skills_lower = {s.lower() for s in profile.skills} if profile else set()

        catalog = dict(CATEGORY_SKILL_CATALOG)
        for custom in custom_opportunities:
            cat_key = str(custom["category"]).strip().lower().replace(" ", "_")
            catalog[cat_key] = {
                "skill_id": custom.get("skill_id", f"skill_{cat_key}"),
                "skill_name": custom.get("skill_name", cat_key.replace("_", " ").title()),
                "demand": float(custom.get("demand", 80.0)),
                "competition": float(custom.get("competition", 50.0)),
                "earning_potential": float(custom.get("earning_potential", 80.0)),
                "dev_cost": float(custom.get("dev_cost", 25.0)),
                "learning_hours": float(custom.get("learning_hours", 2.0)),
                "skill_level": custom.get("skill_level", "intermediate"),
                "avg_budget_usd": float(custom.get("avg_budget_usd", 120.0)),
                "risk": custom.get("risk", "low_risk_permitted"),
            }
            if cat_key not in requested_categories:
                requested_categories.append(cat_key)

        recommendations: list[dict[str, Any]] = []
        opportunities_saved: list[dict[str, Any]] = []

        for cat in requested_categories:
            spec = catalog.get(cat)
            if not spec:
                continue
            skill_id = spec["skill_id"]
            skill_name = spec["skill_name"]

            avail_jobs = job_counts_by_cat.get(cat, 0)
            observed_boost = min(8.0, avail_jobs * 2.5)
            if missing_skill_hint and missing_skill_hint == cat:
                observed_boost += 10.0

            demand = min(100.0, spec["demand"] + observed_boost)
            competition = spec["competition"]
            earning = spec["earning_potential"]
            dev_cost = spec["dev_cost"]

            # Measure compatibility with existing profile & approved skills
            compat_hits = sum(
                1
                for tok in cat.split("_")
                if len(tok) > 3 and any(tok in ps for ps in profile_skills_lower)
            )
            compatibility = min(100.0, 40.0 + compat_hits * 25.0 + (15.0 if approved_skills else 0.0))
            if compat_hits > 0:
                dev_cost = max(10.0, dev_cost - 5.0)

            priority = compute_skill_priority(demand, competition, earning, dev_cost, compatibility)
            already_approved = skill_id in approved_ids or cat in approved_cats

            opp = ServiceOpportunity(
                category=cat,
                service_name=skill_name,
                skill_id=skill_id,
                market_demand=demand,
                available_jobs_count=avail_jobs,
                competition=competition,
                required_skill_level=spec["skill_level"],
                learning_time_hours=spec["learning_hours"],
                development_cost=dev_cost,
                potential_project_budget_usd=spec["avg_budget_usd"],
                existing_skill_compatibility=compatibility,
                risk_and_platform_restrictions=spec["risk"],
                priority_score=priority,
                status="validated" if already_approved else "discovered",
            )
            self.ctx.db.upsert_service_opportunity(opp)
            opportunities_saved.append(opp.model_dump())

            if already_approved:
                continue

            gap = SkillGap(
                category=cat,
                skill_name=skill_name,
                demand_score=demand,
                competition_score=competition,
                earning_potential_score=earning,
                development_cost_score=dev_cost,
                priority_score=priority,
                status="recommended",
            )
            self.ctx.db.upsert_skill_gap(gap)
            recommendations.append(
                {
                    "category": cat,
                    "skill_id": skill_id,
                    "skill_name": skill_name,
                    "priority_score": priority,
                    "demand_score": demand,
                    "earning_potential_score": earning,
                    "learning_time_hours": spec["learning_hours"],
                    "potential_project_budget_usd": spec["avg_budget_usd"],
                    "compatibility_score": compatibility,
                }
            )

        recommendations.sort(key=lambda x: x["priority_score"], reverse=True)
        self.ctx.db.log_audit(
            self.name,
            "service_and_skill_discovery",
            "skill_gap",
            details={"categories_scanned": len(requested_categories), "missing_count": len(recommendations)},
        )
        return self.reply(
            task,
            payload={
                "success": True,
                "categories_supported": len(catalog),
                "approved_skills_count": len(approved_skills),
                "service_opportunities_count": len(opportunities_saved),
                "recommended_skills": recommendations,
                "top_recommendation": recommendations[0] if recommendations else None,
                "message": (
                    f"Evaluated {len(opportunities_saved)} service categories across 9 factors; "
                    f"identified {len(recommendations)} unbuilt skill gap(s)."
                ),
            },
        )
