"""3. Platform Verifier Agent: verifies platform authenticity, fees, policies, scams, and net payouts."""

from __future__ import annotations

import re
from typing import Any

from ..database.schemas import (
    AgentMessage,
    AgentTask,
    JobPosting,
    JobVerification,
    Platform,
    PlatformPolicy,
    UserProfile,
    utc_now_iso,
)
from .base import BaseAgent


SCAM_RULES: list[tuple[str, float, str]] = [
    (
        r"(telegram|whatsapp|signal|wickr|@[\w_]+.*contact)",
        35.0,
        "Requests off-platform messaging before contract",
    ),
    (
        r"(security deposit|registration fee|pay.*fee|refundable deposit|buy software|check deposit|advance fee)",
        55.0,
        "Requests upfront payment or security deposit (advance-fee scam)",
    ),
    (
        r"(wire transfer|western union|crypto|usdt|bitcoin|zelle|cashapp|gift card)",
        40.0,
        "Proposes non-escrow / off-platform payment method",
    ),
    (
        r"(bank login|credit card|ssn|social security|share.*password|send.*id photo)",
        60.0,
        "Attempts to harvest sensitive personal or banking credentials",
    ),
    (
        r"(urgent hire.*no interview|earn \$\d{3,}/day)",
        25.0,
        "High-pressure urgency or unrealistic guaranteed daily payout",
    ),
]


class PlatformVerifierAgent(BaseAgent):
    name = "PlatformVerifierAgent"

    def _is_region_eligible(self, eligibility: str, user_region: str) -> bool:
        elig = (eligibility or "global").strip().upper()
        reg = (user_region or "IN").strip().upper()
        if elig in ("GLOBAL", "WORLDWIDE", "ALL"):
            return True
        if elig.startswith("EXCLUDE:"):
            excluded = {r.strip() for r in elig.removeprefix("EXCLUDE:").split(",")}
            return reg not in excluded
        allowed = {r.strip() for r in elig.replace("ONLY:", "").split(",") if r.strip()}
        return reg in allowed

    def build_policy_record(self, platform: Platform) -> PlatformPolicy:
        permitted = platform.tos_automation_policy == "permitted"
        source_url = f"{platform.url.rstrip('/')}/terms" if platform.url else ""
        return PlatformPolicy(
            platform_name=platform.name,
            source_url=source_url,
            automation_permitted=permitted,
            tos_automation_policy=platform.tos_automation_policy or "unclear",
            regional_eligibility=platform.regional_eligibility,
            withdrawal_fee_pct=platform.withdrawal_fee_pct,
            withdrawal_fee_flat_usd=platform.withdrawal_fee_flat_usd,
            tos_summary=platform.verification_report,
            last_verified_at=utc_now_iso(),
        )

    def check_automation_permission(self, platform_name: str) -> tuple[bool, str]:
        return self.ctx.db.is_platform_automation_permitted(platform_name)

    def verify_platform(self, platform: Platform) -> Platform:
        """Audit platform authenticity, upfront fees, withdrawal charges, region, payment protection, and automation policy."""
        issues: list[str] = []
        trust = platform.legitimacy_score if platform.legitimacy_score > 0 else 70.0

        # Mandatory policy: reject platforms requiring upfront registration payments
        if platform.registration_fee_usd > 0 or not platform.free_registration:
            platform.status = "rejected_upfront_fee"
            platform.trust_score = 0.0
            platform.priority_rank = 999
            platform.verification_report = (
                f"REJECTED: Platform '{platform.name}' requires upfront registration fee "
                f"(${platform.registration_fee_usd:.2f})."
            )
            return platform

        if not self._is_region_eligible(platform.regional_eligibility, self.ctx.config.user_region):
            platform.status = "rejected_region_ineligible"
            platform.trust_score = 0.0
            platform.priority_rank = 998
            platform.verification_report = (
                f"REJECTED: Platform '{platform.name}' regional eligibility "
                f"('{platform.regional_eligibility}') excludes '{self.ctx.config.user_region}'."
            )
            return platform

        if not platform.url.startswith("https://"):
            trust -= 25.0
            issues.append("Non-HTTPS platform URL")

        if platform.payment_protection in ("escrow", "safepay_escrow", "milestone_escrow"):
            trust += 5.0
        elif platform.payment_protection == "direct_contract":
            trust -= 3.0
            issues.append("No platform-held escrow (direct client invoicing)")
        else:
            trust -= 20.0
            issues.append("No documented payment protection mechanism")

        if platform.free_bidding and platform.free_bid_limit_per_month > 0:
            trust += 3.0
        elif not platform.free_bidding:
            issues.append(f"Paid bidding (~${platform.bidding_fee_usd:.2f}/bid after free allowance)")

        if platform.commission_rate_pct > 20.0:
            trust -= 8.0
            issues.append(f"High commission deduction ({platform.commission_rate_pct:.1f}%)")

        if platform.withdrawal_fee_pct > 5.0 or platform.withdrawal_fee_flat_usd > 10.0:
            trust -= 5.0
            issues.append(
                f"High withdrawal charge ({platform.withdrawal_fee_pct:.1f}% + ${platform.withdrawal_fee_flat_usd:.2f})"
            )

        if platform.tos_automation_policy != "permitted":
            issues.append(f"Automated actions disabled (ToS='{platform.tos_automation_policy}')")

        platform.trust_score = round(max(0.0, min(100.0, trust)), 2)

        # Priority rank: lower is higher priority (free reg + free bid + low commission + high trust)
        priority_points = (
            (40.0 if platform.free_registration else 0.0)
            + (35.0 if platform.free_bidding else 0.0)
            + min(15.0, platform.free_bid_limit_per_month * 0.5)
            + max(0.0, 20.0 - platform.commission_rate_pct)
            + (platform.trust_score * 0.25)
        )
        platform.priority_rank = max(1, int(round(200.0 - priority_points)))

        is_trusted = platform.trust_score >= self.ctx.config.min_platform_trust_score
        platform.status = "verified" if is_trusted else "rejected_low_trust"
        platform.verification_report = (
            f"Trust={platform.trust_score}/100 | FreeReg={platform.free_registration} | "
            f"FreeBid={platform.free_bidding} (limit={platform.free_bid_limit_per_month}/mo, "
            f"bid_fee=${platform.bidding_fee_usd:.2f}) | Commission={platform.commission_rate_pct:.1f}% | "
            f"Withdrawal={platform.withdrawal_fee_pct:.1f}%+${platform.withdrawal_fee_flat_usd:.2f} | "
            f"Region={platform.regional_eligibility} | Protection={platform.payment_protection} | "
            f"Policy={platform.tos_automation_policy}"
            + (f" | Notes: {'; '.join(issues)}" if issues else "")
        )
        return platform

    def verify_job(
        self,
        job: JobPosting,
        platform: Platform | None,
        profile: UserProfile | None,
        *,
        validated_capabilities: set[str] | None = None,
    ) -> JobVerification:
        if platform and platform.status in ("rejected_upfront_fee", "rejected_region_ineligible"):
            return JobVerification(
                job_id=int(job.id or 0),
                platform_trust_score=0.0,
                legitimacy_score=0.0,
                scam_risk_score=100.0,
                is_legitimate=False,
                red_flags=[f"Job belongs to rejected platform ({platform.status})."],
                shortlisted=False,
                rationale=f"Rejected because parent platform status is '{platform.status}'.",
            )

        text = f"{job.title}\n{job.description}".lower()
        red_flags: list[str] = []
        risk = 0.0

        for pattern, penalty, reason in SCAM_RULES:
            if re.search(pattern, text):
                red_flags.append(reason)
                risk += penalty

        if not job.client_verified_payment:
            risk += 15.0
            red_flags.append("Client payment method unverified")
        if job.client_jobs_posted == 0 and job.client_account_age_days < 14:
            risk += 15.0
            red_flags.append("Brand-new client account (<14 days) with 0 prior jobs")
        elif job.client_jobs_posted >= 5 and 0 < job.client_hire_rate < 0.20:
            risk += 10.0
            red_flags.append(f"Low client hire rate ({job.client_hire_rate:.0%})")

        gross_budget = job.budget_max if job.budget_max > 0 else job.budget_min
        if job.budget_type == "hourly":
            gross_budget *= job.estimated_hours

        effective_hourly = gross_budget / max(0.5, job.estimated_hours)
        if gross_budget > 0 and effective_hourly < 4.0:
            risk += 15.0
            red_flags.append(f"Unsustainably low effective rate (${effective_hourly:.2f}/hr)")
        elif effective_hourly > 250.0 and job.category in ("data_entry", "pdf_conversion"):
            risk += 20.0
            red_flags.append(f"Suspiciously inflated rate (${effective_hourly:.2f}/hr) for {job.category}")

        risk = round(min(100.0, risk), 2)
        legitimacy = round(max(0.0, 100.0 - risk), 2)
        is_legitimate = risk <= self.ctx.config.max_scam_risk_score and not any(
            "advance-fee" in f or "credentials" in f for f in red_flags
        )

        fee_pct = platform.commission_rate_pct if platform else 10.0
        bidding_fee = platform.bidding_fee_usd if platform else 0.0
        w_pct = platform.withdrawal_fee_pct if platform else 0.0
        w_flat = platform.withdrawal_fee_flat_usd if platform else 0.0
        withdrawal_est = round((gross_budget * (w_pct / 100.0)) + (w_flat if gross_budget > 0 else 0.0), 2)
        est_fee = round((gross_budget * (fee_pct / 100.0)) + bidding_fee + withdrawal_est, 2)
        est_net = round(max(0.0, gross_budget - est_fee), 2)

        # Skill match against verified user profile + validated production skills
        skill_match = 50.0
        user_skills = {s.lower().strip() for s in profile.skills} if profile and profile.skills else set()
        if validated_capabilities:
            user_skills |= {c.lower().strip().replace("_", " ") for c in validated_capabilities}
        if user_skills:
            req_skills = {s.lower().strip() for s in job.skills_required}
            if req_skills:
                overlap = sum(
                    1 for req in req_skills if any(req in us or us in req for us in user_skills)
                )
                skill_match = round((overlap / len(req_skills)) * 100.0, 2)
            else:
                hits = sum(1 for us in user_skills if us in text)
                skill_match = round(min(100.0, 40.0 + hits * 15.0), 2)

        target_rate = profile.hourly_rate_usd if profile else 20.0
        net_hourly = est_net / max(0.5, job.estimated_hours)
        profitability = round(min(100.0, max(0.0, (net_hourly / max(1.0, target_rate)) * 80.0)), 2)

        if job.estimated_hours <= 4.0:
            time_efficiency = 95.0
        elif job.estimated_hours <= 12.0:
            time_efficiency = 80.0
        elif job.estimated_hours <= 30.0:
            time_efficiency = 60.0
        else:
            time_efficiency = 40.0

        plat_trust = platform.trust_score if platform else 70.0
        overall = round(
            (0.35 * skill_match)
            + (0.30 * profitability)
            + (0.15 * time_efficiency)
            + (0.10 * legitimacy)
            + (0.10 * plat_trust),
            2,
        )
        if not is_legitimate:
            overall = min(overall, 20.0)

        shortlisted = (
            is_legitimate
            and overall >= self.ctx.config.min_job_score
            and est_net >= self.ctx.config.min_budget_usd
        )

        rationale = (
            f"PlatformTrust={plat_trust}/100, Legitimacy={legitimacy}/100 (risk={risk}), "
            f"SkillMatch={skill_match}/100, Net=${est_net:.2f} after {fee_pct:.1f}% fee (${est_fee:.2f})."
        )
        if red_flags:
            rationale += " Flags: " + "; ".join(red_flags) + "."

        return JobVerification(
            job_id=int(job.id or 0),
            platform_trust_score=plat_trust,
            legitimacy_score=legitimacy,
            scam_risk_score=risk,
            is_legitimate=is_legitimate,
            red_flags=red_flags,
            platform_fee_pct=fee_pct,
            estimated_platform_fee_usd=est_fee,
            estimated_net_payout_usd=est_net,
            skill_match_score=skill_match,
            profitability_score=profitability,
            time_efficiency_score=time_efficiency,
            overall_score=overall,
            shortlisted=shortlisted,
            rationale=rationale,
        )

    def handle_task(self, task: AgentTask) -> AgentMessage:
        # 1. Verify all platforms and reject upfront-fee platforms
        platforms = self.ctx.db.list_platforms()
        verified_platforms: list[dict[str, Any]] = []
        rejected_platforms: list[str] = []
        platforms_by_id: dict[int, Platform] = {}

        for plat in platforms:
            audited = self.verify_platform(plat)
            audited.id = self.ctx.db.upsert_platform(audited)
            self.ctx.db.upsert_platform_policy(self.build_policy_record(audited))
            if audited.id is not None:
                platforms_by_id[audited.id] = audited
            if audited.status in ("rejected_upfront_fee", "rejected_region_ineligible"):
                rejected_platforms.append(audited.name)
            else:
                verified_platforms.append(
                    {
                        "name": audited.name,
                        "trust_score": audited.trust_score,
                        "free_bidding": audited.free_bidding,
                        "free_bid_limit_per_month": audited.free_bid_limit_per_month,
                        "commission_rate_pct": audited.commission_rate_pct,
                        "withdrawal_fee_pct": audited.withdrawal_fee_pct,
                        "regional_eligibility": audited.regional_eligibility,
                        "automation_permitted": audited.tos_automation_policy == "permitted",
                        "report": audited.verification_report,
                    }
                )

        # 2. Verify all jobs and calculate net payouts after platform deductions
        profile = self.ctx.db.get_user_profile()
        approved_caps = {s.category for s in self.ctx.db.list_skills(approved_only=True)}
        approved_caps |= {s.skill_name for s in self.ctx.db.list_skills(approved_only=True)}
        jobs = self.ctx.db.list_jobs()
        legitimate_count = 0
        shortlisted_count = 0
        scam_rejected_count = 0

        for job in jobs:
            if job.id is None:
                continue
            ver = self.verify_job(
                job, platforms_by_id.get(job.platform_id), profile, validated_capabilities=approved_caps
            )
            self.ctx.db.save_job_verification(ver)
            if ver.is_legitimate:
                legitimate_count += 1
            else:
                scam_rejected_count += 1
            if ver.shortlisted:
                shortlisted_count += 1

        self.ctx.db.log_audit(
            self.name,
            "platforms_and_jobs_verified",
            "verification",
            details={
                "platforms_verified": len(verified_platforms),
                "platforms_rejected_upfront_fee": rejected_platforms,
                "jobs_legitimate": legitimate_count,
                "jobs_shortlisted": shortlisted_count,
                "jobs_rejected_scam": scam_rejected_count,
            },
        )
        return self.reply(
            task,
            payload={
                "success": True,
                "platforms_verified": verified_platforms,
                "platforms_rejected_upfront_fee": rejected_platforms,
                "jobs_evaluated": len(jobs),
                "jobs_legitimate": legitimate_count,
                "jobs_shortlisted": shortlisted_count,
                "jobs_rejected_scam": scam_rejected_count,
                "message": (
                    f"Verified {len(verified_platforms)} platform(s) (rejected {len(rejected_platforms)} upfront-fee); "
                    f"evaluated {len(jobs)} job(s): {legitimate_count} legitimate, {shortlisted_count} shortlisted, "
                    f"{scam_rejected_count} flagged for scam/risk."
                ),
            },
        )

