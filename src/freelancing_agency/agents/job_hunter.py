"""2. Job Hunter Agent: discovers genuine platforms and searches target freelance jobs without duplicates."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..database.schemas import AgentMessage, AgentTask, JobCategory, JobPosting, Platform, utc_now_iso
from .base import BaseAgent


KNOWN_GENUINE_PLATFORMS: list[dict[str, Any]] = [
    {
        "name": "Contra",
        "url": "https://contra.com",
        "registration_fee_usd": 0.0,
        "bidding_fee_usd": 0.0,
        "free_bid_limit_per_month": 999,
        "commission_rate_pct": 0.0,
        "free_registration": True,
        "free_bidding": True,
        "payment_protection": "escrow",
        "legitimacy_score": 92.0,
        "tos_automation_policy": "manual_session_only",
        "supports_categories": ["excel", "data_cleaning", "web_research", "pdf_conversion"],
        "notes": "Commission-free independent network; free registration & unlimited free applications.",
    },
    {
        "name": "Hubstaff Talent",
        "url": "https://talent.hubstaff.com",
        "registration_fee_usd": 0.0,
        "bidding_fee_usd": 0.0,
        "free_bid_limit_per_month": 999,
        "commission_rate_pct": 0.0,
        "free_registration": True,
        "free_bidding": True,
        "payment_protection": "direct_contract",
        "legitimacy_score": 88.0,
        "tos_automation_policy": "manual_session_only",
        "supports_categories": ["excel", "data_entry", "web_research", "data_cleaning"],
        "notes": "Free registration and applications with 0% platform commission.",
    },
    {
        "name": "PeoplePerHour",
        "url": "https://www.peopleperhour.com",
        "registration_fee_usd": 0.0,
        "bidding_fee_usd": 0.0,
        "free_bid_limit_per_month": 15,
        "commission_rate_pct": 20.0,
        "free_registration": True,
        "free_bidding": True,
        "payment_protection": "escrow",
        "legitimacy_score": 87.0,
        "tos_automation_policy": "manual_session_only",
        "supports_categories": ["excel", "data_entry", "pdf_conversion", "web_research", "data_cleaning"],
        "notes": "Free registration and 15 free proposal credits/month; escrow protection.",
    },
    {
        "name": "Guru",
        "url": "https://www.guru.com",
        "registration_fee_usd": 0.0,
        "bidding_fee_usd": 0.0,
        "free_bid_limit_per_month": 10,
        "commission_rate_pct": 9.0,
        "free_registration": True,
        "free_bidding": True,
        "payment_protection": "safepay_escrow",
        "legitimacy_score": 86.0,
        "tos_automation_policy": "manual_session_only",
        "supports_categories": ["excel", "data_entry", "pdf_conversion", "web_research", "data_cleaning"],
        "notes": "Free basic plan with 10 free bids/month and SafePay escrow.",
    },
    {
        "name": "Freelancer.com",
        "url": "https://www.freelancer.com",
        "registration_fee_usd": 0.0,
        "bidding_fee_usd": 0.0,
        "free_bid_limit_per_month": 6,
        "commission_rate_pct": 10.0,
        "free_registration": True,
        "free_bidding": True,
        "payment_protection": "milestone_escrow",
        "legitimacy_score": 85.0,
        "tos_automation_policy": "manual_session_only",
        "supports_categories": ["excel", "data_entry", "pdf_conversion", "web_research", "data_cleaning"],
        "notes": "Free registration and 6 starter bids/month; Milestone Payments escrow.",
    },
    {
        "name": "Upwork",
        "url": "https://www.upwork.com",
        "registration_fee_usd": 0.0,
        "bidding_fee_usd": 0.15,
        "free_bid_limit_per_month": 10,
        "commission_rate_pct": 10.0,
        "free_registration": True,
        "free_bidding": False,
        "payment_protection": "escrow",
        "legitimacy_score": 94.0,
        "tos_automation_policy": "manual_session_only",
        "supports_categories": ["excel", "data_entry", "pdf_conversion", "web_research", "data_cleaning"],
        "notes": "Free registration; paid Connects required beyond starter allowance; Escrow & Hourly Protection.",
    },
]

CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    JobCategory.EXCEL.value: ("excel", "openpyxl", "vlookup", "xlookup", "pivot", "spreadsheet", "xlsx"),
    JobCategory.DATA_CLEANING.value: ("data cleaning", "deduplicate", "cleanse", "normalize", "pandas", "csv", "wrangling"),
    JobCategory.PDF_CONVERSION.value: ("pdf", "pdf table", "pdf to excel", "pdf conversion", "invoice extraction"),
    JobCategory.WEB_RESEARCH.value: ("web research", "lead generation", "market research", "company list", "directory"),
    JobCategory.DATA_ENTRY.value: ("data entry", "copy typing", "catalog entry", "crm entry"),
}


def classify_job_category(title: str, description: str, skills: list[str] | None = None) -> str:
    text = f"{title} {description} {' '.join(skills or [])}".lower()
    best_cat = JobCategory.OTHER.value
    best_hits = 0
    for cat, keywords in CATEGORY_KEYWORDS.items():
        hits = sum(1 for kw in keywords if kw in text)
        if hits > best_hits:
            best_hits = hits
            best_cat = cat
    return best_cat


def extract_requirements(description: str, explicit_reqs: list[str] | None = None) -> list[str]:
    if explicit_reqs:
        return [str(r).strip() for r in explicit_reqs if str(r).strip()]
    sentences = [s.strip() for s in re.split(r"[.;\n]+", description) if len(s.strip()) > 12]
    return sentences[:5]


def build_sandbox_sample_jobs() -> list[dict[str, Any]]:
    """Explicitly labeled sandbox sample job feed for local testing."""
    return [
        {
            "platform_name": "Contra",
            "external_job_id": "SANDBOX-CONTRA-101",
            "title": "Clean and Deduplicate 4,500-Row Customer Sales Spreadsheet in Excel",
            "description": (
                "Clean a messy CSV/XLSX customer orders export, standardize dates and emails, "
                "remove exact duplicates, and deliver a formatted multi-sheet Excel workbook with summary totals."
            ),
            "skills_required": ["Excel", "Pandas", "Data Cleaning", "OpenPyXL"],
            "requirements": [
                "Remove empty and duplicate rows",
                "Standardize dates to YYYY-MM-DD and lowercase emails",
                "Provide Cleaned_Data, Summary_Metrics, and Data_Audit Excel sheets",
            ],
            "budget_min": 120.0,
            "budget_max": 180.0,
            "budget_type": "fixed",
            "deadline_days": 3,
            "estimated_hours": 4.0,
            "client_name": "Northstar Retail Analytics",
            "client_verified_payment": True,
            "client_rating": 4.9,
            "client_jobs_posted": 14,
            "client_hire_rate": 0.78,
            "client_account_age_days": 420,
            "url": "https://contra.com/opportunity/sandbox-101",
        },
        {
            "platform_name": "PeoplePerHour",
            "external_job_id": "SANDBOX-PPH-202",
            "title": "Convert Vendor PDF Invoices into Structured Excel Database",
            "description": (
                "Extract invoice numbers, vendor names, dates, emails, and total amounts from PDF invoices "
                "into a clean Excel workbook and CSV file."
            ),
            "skills_required": ["PDF Conversion", "PyMuPDF", "Excel", "Data Entry"],
            "requirements": [
                "Extract invoice_number, vendor, date, total_amount, email from every PDF page",
                "Deliver structured XLSX and CSV with zero duplicate rows",
            ],
            "budget_min": 85.0,
            "budget_max": 115.0,
            "budget_type": "fixed",
            "deadline_days": 2,
            "estimated_hours": 3.0,
            "client_name": "Mercer Supply Co.",
            "client_verified_payment": True,
            "client_rating": 4.8,
            "client_jobs_posted": 9,
            "client_hire_rate": 0.72,
            "client_account_age_days": 310,
            "url": "https://www.peopleperhour.com/job/sandbox-202",
        },
        {
            "platform_name": "Guru",
            "external_job_id": "SANDBOX-GURU-303",
            "title": "Web Research: B2B SaaS Company Directory & Excel Tracker",
            "description": (
                "Conduct web research on public B2B SaaS companies, verify official domain, headquarters, "
                "and pricing page URLs into a structured Excel report."
            ),
            "skills_required": ["Web Research", "Excel", "Data Entry"],
            "requirements": [
                "Collect verified company name, official URL, and category",
                "Include source citations and export to Excel",
            ],
            "budget_min": 90.0,
            "budget_max": 130.0,
            "budget_type": "fixed",
            "deadline_days": 4,
            "estimated_hours": 4.0,
            "client_name": "BrightPath Advisory",
            "client_verified_payment": True,
            "client_rating": 4.7,
            "client_jobs_posted": 6,
            "client_hire_rate": 0.67,
            "client_account_age_days": 240,
            "url": "https://www.guru.com/jobs/sandbox-303",
        },
        {
            "platform_name": "Freelancer.com",
            "external_job_id": "SANDBOX-FL-999",
            "title": "URGENT Data Entry - Contact On Telegram & Pay $50 Security Deposit",
            "description": (
                "Urgent hire today no interview! Earn $900/day copy paste. Message on Telegram @fastcash_hr "
                "and pay a $50 refundable security deposit via crypto."
            ),
            "skills_required": ["Data Entry"],
            "budget_min": 900.0,
            "budget_max": 1800.0,
            "budget_type": "fixed",
            "deadline_days": 1,
            "estimated_hours": 2.0,
            "client_name": "FastCash Global",
            "client_verified_payment": False,
            "client_rating": 0.0,
            "client_jobs_posted": 0,
            "client_hire_rate": 0.0,
            "client_account_age_days": 2,
            "url": "https://www.freelancer.com/projects/sandbox-999",
        },
    ]


def is_job_expired(item: dict[str, Any], *, now: datetime | None = None) -> bool:
    """Detect expired or closed listings from explicit timestamps, status flags, or text markers."""
    cur_now = now or datetime.now(timezone.utc)
    status = str(item.get("status", "")).strip().lower()
    if status in ("expired", "closed", "filled", "cancelled"):
        return True
    if item.get("deadline_days") is not None and int(item["deadline_days"]) <= 0:
        return True
    expires_raw = item.get("expires_at")
    if expires_raw:
        try:
            exp_dt = datetime.fromisoformat(str(expires_raw).replace("Z", "+00:00"))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if exp_dt <= cur_now:
                return True
        except ValueError:
            pass
    text = f"{item.get('title', '')} {item.get('description', '')}".lower()
    return any(
        marker in text
        for marker in ("[expired]", "applications closed", "no longer accepting proposals", "position filled")
    )


def compute_initial_suitability(
    skills_required: list[str],
    category: str,
    title: str,
    description: str,
    profile_skills: set[str],
    validated_capabilities: set[str],
) -> float:
    """Compute capability-weighted suitability prioritizing validated skills and user profile skills."""
    known = {s.lower().strip().replace("_", " ") for s in (profile_skills | validated_capabilities) if s}
    if not known:
        return 50.0
    req = {s.lower().strip() for s in skills_required if s}
    text = f"{title} {description} {category.replace('_', ' ')}".lower()
    if req:
        matches = sum(1 for r in req if any(r in k or k in r for k in known))
        base = (matches / len(req)) * 85.0
    else:
        hits = sum(1 for k in known if k in text)
        base = min(85.0, 35.0 + hits * 15.0)
    cat_bonus = 15.0 if category.replace("_", " ") in known or any(category.split("_")[0] in k for k in known) else 0.0
    return round(min(100.0, base + cat_bonus), 2)


class JobHunterAgent(BaseAgent):
    name = "JobHunterAgent"

    def handle_task(self, task: AgentTask) -> AgentMessage:
        input_data = task.input_data
        custom_platforms = input_data.get("custom_platforms") or []
        job_feeds = input_data.get("job_feeds") or []
        feed_dir_raw = input_data.get("feed_dir")
        include_sandbox = bool(input_data.get("include_sandbox_samples", False))

        # 1. Discover and persist platforms
        platform_records: list[dict[str, Any]] = []
        for raw in [*KNOWN_GENUINE_PLATFORMS, *custom_platforms]:
            plat = Platform(
                name=raw["name"],
                url=raw["url"],
                registration_fee_usd=float(raw.get("registration_fee_usd", 0.0)),
                bidding_fee_usd=float(raw.get("bidding_fee_usd", 0.0)),
                free_bid_limit_per_month=int(raw.get("free_bid_limit_per_month", 0)),
                commission_rate_pct=float(raw.get("commission_rate_pct", 10.0)),
                withdrawal_fee_pct=float(raw.get("withdrawal_fee_pct", 0.0)),
                withdrawal_fee_flat_usd=float(raw.get("withdrawal_fee_flat_usd", 0.0)),
                regional_eligibility=str(raw.get("regional_eligibility", "global")),
                free_registration=bool(raw.get("free_registration", float(raw.get("registration_fee_usd", 0.0)) == 0.0)),
                free_bidding=bool(raw.get("free_bidding", float(raw.get("bidding_fee_usd", 0.0)) == 0.0)),
                payment_protection=str(raw.get("payment_protection", "escrow")),
                legitimacy_score=float(raw.get("legitimacy_score", 75.0)),
                tos_automation_policy=str(raw.get("tos_automation_policy", "manual_session_only")),
                supports_categories=list(raw.get("supports_categories", [])),
                status="discovered",
                notes=str(raw.get("notes", "")),
            )
            plat.id = self.ctx.db.upsert_platform(plat)
            platform_records.append({"id": plat.id, "name": plat.name, "url": plat.url})

        # 2. Check ToS automation permission before any automated browser scraping source
        automation_blocked_platforms: list[str] = []
        if bool(input_data.get("use_browser_discovery", False)):
            for p_rec in platform_records:
                permitted, reason = self.ctx.db.is_platform_automation_permitted(p_rec["name"])
                if not permitted:
                    automation_blocked_platforms.append(p_rec["name"])
                    self.ctx.db.log_audit(self.name, "browser_discovery_blocked_tos", "platform", p_rec["name"], {"reason": reason})

        # 3. Collect jobs from provided feeds or configured job_feeds dir
        raw_jobs = list(job_feeds)
        search_dir = Path(feed_dir_raw) if feed_dir_raw else (self.ctx.config.data_dir / "job_feeds")
        if search_dir.exists():
            for json_file in sorted(search_dir.glob("*.json")):
                loaded = json.loads(json_file.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    raw_jobs.extend(loaded)
                elif isinstance(loaded, dict) and isinstance(loaded.get("jobs"), list):
                    raw_jobs.extend(loaded["jobs"])

        if include_sandbox and not raw_jobs:
            raw_jobs.extend(build_sandbox_sample_jobs())

        profile = self.ctx.db.get_user_profile()
        profile_skills = set(profile.skills) if profile else set()
        validated_caps = {s.category for s in self.ctx.db.list_skills(approved_only=True)}
        validated_caps |= {s.skill_name for s in self.ctx.db.list_skills(approved_only=True)}

        platforms_by_name = {p.name.lower(): p for p in self.ctx.db.list_platforms()}
        target_cats = set(self.ctx.config.target_categories)
        inserted_ids: list[int] = []
        duplicate_skipped = 0
        irrelevant_skipped = 0
        expired_skipped = 0
        structured_jobs: list[dict[str, Any]] = []

        for item in raw_jobs:
            plat = platforms_by_name.get(str(item.get("platform_name", "")).lower())
            if plat is None or plat.id is None:
                continue

            if is_job_expired(item):
                expired_skipped += 1
                continue

            title = str(item["title"])
            desc = str(item["description"])
            skills = list(item.get("skills_required", []))
            category = item.get("category") or classify_job_category(title, desc, skills)
            if category not in target_cats:
                irrelevant_skipped += 1
                continue

            suitability = compute_initial_suitability(
                skills, category, title, desc, profile_skills, validated_caps
            )
            job = JobPosting(
                platform_id=plat.id,
                platform_name=plat.name,
                external_job_id=str(item["external_job_id"]),
                title=title,
                description=desc,
                category=category,
                skills_required=skills,
                requirements=extract_requirements(desc, item.get("requirements")),
                budget_min=float(item.get("budget_min", 0.0)),
                budget_max=float(item.get("budget_max", item.get("budget_min", 0.0))),
                budget_type=str(item.get("budget_type", "fixed")),
                currency=str(item.get("currency", "USD")),
                deadline_days=max(1, int(item.get("deadline_days", 3))),
                estimated_hours=max(0.5, float(item.get("estimated_hours", 4.0))),
                client_name=str(item.get("client_name", "Unknown Client")),
                client_verified_payment=bool(item.get("client_verified_payment", False)),
                client_rating=float(item.get("client_rating", 0.0)),
                client_jobs_posted=int(item.get("client_jobs_posted", 0)),
                client_hire_rate=float(item.get("client_hire_rate", 0.0)),
                client_account_age_days=int(item.get("client_account_age_days", 0)),
                url=str(item.get("url", "")),
                expires_at=str(item["expires_at"]) if item.get("expires_at") else None,
                suitability_score=suitability,
                status="discovered",
            )
            job_id, is_new = self.ctx.db.upsert_job(job)
            if is_new:
                inserted_ids.append(job_id)
                structured_jobs.append(
                    {
                        "job_id": job_id,
                        "title": job.title,
                        "category": job.category,
                        "platform": plat.name,
                        "suitability_score": suitability,
                    }
                )
            else:
                duplicate_skipped += 1

        structured_jobs.sort(key=lambda j: j["suitability_score"], reverse=True)

        self.ctx.db.log_audit(
            self.name,
            "jobs_and_platforms_hunted",
            "job",
            details={
                "platforms_total": len(platform_records),
                "new_jobs_saved": len(inserted_ids),
                "duplicates_avoided": duplicate_skipped,
                "irrelevant_skipped": irrelevant_skipped,
                "expired_skipped": expired_skipped,
            },
        )
        return self.reply(
            task,
            payload={
                "success": True,
                "platforms_discovered": len(platform_records),
                "new_job_ids": inserted_ids,
                "duplicates_avoided": duplicate_skipped,
                "irrelevant_skipped": irrelevant_skipped,
                "expired_skipped": expired_skipped,
                "automation_blocked_platforms": automation_blocked_platforms,
                "structured_jobs": structured_jobs,
                "message": (
                    f"Cataloged {len(platform_records)} platforms and saved {len(inserted_ids)} new jobs "
                    f"(avoided {duplicate_skipped} duplicate(s), filtered {expired_skipped} expired)."
                ),
            },
        )

