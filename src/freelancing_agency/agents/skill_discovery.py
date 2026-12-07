"""Skill Discovery Agent: analyzes 15 job categories, finds capability gaps, and prioritizes skills."""

from __future__ import annotations

from typing import Any

from ..database.schemas import AgentMessage, AgentTask, SkillGap
from .base import BaseAgent


# Complete 15-category freelance market capability catalog
CATEGORY_SKILL_CATALOG: dict[str, dict[str, Any]] = {
    "excel_automation": {
        "skill_id": "excel_reconciliation",
        "skill_name": "Excel Multi-Sheet KPI & Reconciliation Automation",
        "demand": 92.0,
        "competition": 55.0,
        "earning_potential": 85.0,
        "dev_cost": 20.0,
    },
    "data_entry": {
        "skill_id": "structured_data_entry",
        "skill_name": "Structured Bulk Data Entry & Schema Validation",
        "demand": 88.0,
        "competition": 72.0,
        "earning_potential": 62.0,
        "dev_cost": 15.0,
    },
    "data_cleaning": {
        "skill_id": "dataset_dedup_normalizer",
        "skill_name": "Pandas Dataset Deduplication & Format Normalization",
        "demand": 90.0,
        "competition": 48.0,
        "earning_potential": 84.0,
        "dev_cost": 20.0,
    },
    "pdf_to_excel": {
        "skill_id": "pdf_table_excel_extractor",
        "skill_name": "PyMuPDF Invoice & Table to Excel Conversion",
        "demand": 89.0,
        "competition": 45.0,
        "earning_potential": 86.0,
        "dev_cost": 25.0,
    },
    "web_research": {
        "skill_id": "verified_web_researcher",
        "skill_name": "Source-Cited Business Web Research & Enrichment",
        "demand": 84.0,
        "competition": 58.0,
        "earning_potential": 76.0,
        "dev_cost": 25.0,
    },
    "web_scraping": {
        "skill_id": "permitted_html_table_extractor",
        "skill_name": "Permitted HTML Table & Public Directory Extractor",
        "demand": 86.0,
        "competition": 52.0,
        "earning_potential": 88.0,
        "dev_cost": 30.0,
    },
    "document_formatting": {
        "skill_id": "document_formatter",
        "skill_name": "Automated Markdown & Report Document Formatting",
        "demand": 74.0,
        "competition": 50.0,
        "earning_potential": 70.0,
        "dev_cost": 20.0,
    },
    "word_google_docs": {
        "skill_id": "word_docs_structurer",
        "skill_name": "Structured Report & Docs Template Builder",
        "demand": 75.0,
        "competition": 54.0,
        "earning_potential": 72.0,
        "dev_cost": 25.0,
    },
    "powerpoint_presentations": {
        "skill_id": "presentation_outline_builder",
        "skill_name": "Data-Driven Slide Deck & Outline Generator",
        "demand": 78.0,
        "competition": 52.0,
        "earning_potential": 80.0,
        "dev_cost": 30.0,
    },
    "data_analysis": {
        "skill_id": "data_analysis_kpi",
        "skill_name": "Pandas & OpenPyXL Statistical KPI Summary Analysis",
        "demand": 91.0,
        "competition": 42.0,
        "earning_potential": 92.0,
        "dev_cost": 25.0,
    },
    "product_listing_management": {
        "skill_id": "product_listing_normalizer",
        "skill_name": "E-Commerce Catalog & Product Listing CSV Normalizer",
        "demand": 82.0,
        "competition": 50.0,
        "earning_potential": 78.0,
        "dev_cost": 20.0,
    },
    "image_processing": {
        "skill_id": "image_batch_processor",
        "skill_name": "Pillow Batch Image Resize, Format & Metadata Tool",
        "demand": 79.0,
        "competition": 46.0,
        "earning_potential": 76.0,
        "dev_cost": 22.0,
    },
    "python_automation": {
        "skill_id": "python_csv_automation",
        "skill_name": "Reusable Python Batch File & CSV Automation",
        "demand": 93.0,
        "competition": 40.0,
        "earning_potential": 94.0,
        "dev_cost": 28.0,
    },
    "research_and_reporting": {
        "skill_id": "research_report_compiler",
        "skill_name": "Executive Research & KPI Markdown/Excel Compiler",
        "demand": 80.0,
        "competition": 49.0,
        "earning_potential": 82.0,
        "dev_cost": 25.0,
    },
    "virtual_assistant": {
        "skill_id": "va_task_inbox_organizer",
        "skill_name": "Virtual Assistant Schedule & Inbox Triage Organizer",
        "demand": 77.0,
        "competition": 68.0,
        "earning_potential": 65.0,
        "dev_cost": 18.0,
    },
}


def compute_skill_priority(
    demand: float, competition: float, earning_potential: float, dev_cost: float
) -> float:
    return round(
        (0.35 * demand)
        + (0.25 * earning_potential)
        + (0.20 * max(0.0, 100.0 - competition))
        + (0.20 * max(0.0, 100.0 - dev_cost)),
        2,
    )


class SkillDiscoveryAgent(BaseAgent):
    name = "SkillDiscoveryAgent"

    def handle_task(self, task: AgentTask) -> AgentMessage:
        requested_categories = task.input_data.get("categories") or list(CATEGORY_SKILL_CATALOG.keys())
        missing_skill_hint = str(task.input_data.get("missing_category", "")).strip()

        jobs = self.ctx.db.list_jobs()
        job_counts_by_cat: dict[str, int] = {}
        for j in jobs:
            job_counts_by_cat[j.category] = job_counts_by_cat.get(j.category, 0) + 1

        approved_skills = self.ctx.db.list_skills(approved_only=True)
        approved_ids = {s.skill_id for s in approved_skills}
        approved_cats = {s.category for s in approved_skills}

        profile = self.ctx.db.get_user_profile()
        profile_skills_lower = {s.lower() for s in profile.skills} if profile else set()

        recommendations: list[dict[str, Any]] = []
        for cat in requested_categories:
            spec = CATEGORY_SKILL_CATALOG.get(cat)
            if not spec:
                continue
            skill_id = spec["skill_id"]
            skill_name = spec["skill_name"]

            # Skip if already validated & approved in production SkillLibrary
            if skill_id in approved_ids or cat in approved_cats:
                continue

            # Boost demand dynamically based on observed jobs in SQLite or explicit project gap
            observed_boost = min(8.0, job_counts_by_cat.get(cat, 0) * 2.5)
            if missing_skill_hint and missing_skill_hint == cat:
                observed_boost += 10.0

            demand = min(100.0, spec["demand"] + observed_boost)
            competition = spec["competition"]
            earning = spec["earning_potential"]
            dev_cost = spec["dev_cost"]

            # Slight dev-cost discount if user profile already has adjacent capability
            if any(tok in ps for tok in cat.split("_") for ps in profile_skills_lower if len(tok) > 3):
                dev_cost = max(10.0, dev_cost - 5.0)

            priority = compute_skill_priority(demand, competition, earning, dev_cost)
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
                }
            )

        recommendations.sort(key=lambda x: x["priority_score"], reverse=True)
        self.ctx.db.log_audit(
            self.name,
            "skill_gaps_discovered",
            "skill_gap",
            details={"categories_scanned": len(requested_categories), "missing_count": len(recommendations)},
        )
        return self.reply(
            task,
            payload={
                "success": True,
                "categories_supported": len(CATEGORY_SKILL_CATALOG),
                "approved_skills_count": len(approved_skills),
                "recommended_skills": recommendations,
                "top_recommendation": recommendations[0] if recommendations else None,
                "message": (
                    f"Analyzed {len(requested_categories)} freelance categories; "
                    f"identified {len(recommendations)} skill gap(s) ranked by demand, margin, and dev cost."
                ),
            },
        )

