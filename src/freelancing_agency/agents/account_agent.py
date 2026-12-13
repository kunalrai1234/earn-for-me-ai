"""4. Account Management Agent: real identity, authorized accounts, session expiry, and manual auth handoff."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..integrations.browser import BrowserAutomationAdapter
from ..database.schemas import AgentMessage, AgentTask, ApprovedAccount, UserProfile
from ..security import CaptchaOrVerificationRequired, SessionExpiredError, compute_content_hash
from .base import BaseAgent


class AccountManagementAgent(BaseAgent):
    name = "AccountManagementAgent"

    def __init__(self, ctx, browser_adapter: BrowserAutomationAdapter | None = None) -> None:
        super().__init__(ctx)
        self.browser = browser_adapter or BrowserAutomationAdapter(ctx.config, ctx.db)

    def ensure_profile(self, profile_data: dict[str, Any] | None = None) -> UserProfile:
        existing = self.ctx.db.get_user_profile()
        if profile_data:
            profile = UserProfile(**profile_data)
            self.ctx.db.save_user_profile(profile)
            self.ctx.db.log_audit(
                self.name,
                "user_profile_saved",
                "user_profile",
                details={"full_name": profile.full_name, "skills_count": len(profile.skills)},
            )
            return profile
        if existing:
            return existing
        raise ValueError("No UserProfile configured. Provide truthful user profile data first.")

    def analyze_profile_completeness(self, profile: UserProfile) -> dict[str, Any]:
        """Audit master profile quality strictly against truthful user-supplied data."""
        checks = {
            "full_name": bool(profile.full_name.strip()),
            "headline": len(profile.headline.strip()) >= 10,
            "bio": len(profile.bio.strip()) >= 25,
            "skills": len(profile.skills) >= 3,
            "portfolio_items": len(profile.portfolio_items) >= 1,
            "verified_real_identity": bool(profile.verified_real_identity),
        }
        score = round((sum(1 for ok in checks.values() if ok) / len(checks)) * 100.0, 2)
        missing = [k for k, ok in checks.items() if not ok]
        recommendations: list[str] = []
        if "skills" in missing:
            recommendations.append("Add at least 3 genuine verified skills.")
        if "portfolio_items" in missing:
            recommendations.append("Generate or link a labeled DEMO PROJECT portfolio sample.")
        if "bio" in missing:
            recommendations.append("Expand bio with real tools and delivery workflow.")
        suggested_titles = [
            f"{profile.headline}" if profile.headline else "Excel, PDF & Python Automation Specialist",
            f"Data Cleaning & {profile.skills[0]} Specialist" if profile.skills else "Data Processing Specialist",
        ]
        return {
            "completeness_score": score,
            "missing_fields": missing,
            "recommendations": recommendations,
            "suggested_titles": suggested_titles,
        }

    def draft_platform_profile_update(
        self,
        *,
        platform_name: str,
        profile: UserProfile,
        current_platform_bio: dict[str, Any] | None = None,
        service_listings: list[str] | None = None,
    ) -> dict[str, Any]:
        """Prepare a truthful platform-specific profile update only when meaningful improvements exist."""
        approved_skills = [s.skill_name for s in self.ctx.db.list_skills(approved_only=True)]
        combined_skills = list(dict.fromkeys([*profile.skills, *approved_skills]))
        draft = {
            "platform_name": platform_name,
            "full_name": profile.full_name,
            "headline": profile.headline,
            "bio": profile.bio,
            "skills": combined_skills,
            "hourly_rate_usd": profile.hourly_rate_usd,
            "service_listings": list(service_listings or []),
            "verified_real_identity": profile.verified_real_identity,
        }
        cur = current_platform_bio or {}
        meaningful_diff = (
            str(cur.get("headline", "")).strip() != str(draft["headline"]).strip()
            or str(cur.get("bio", "")).strip() != str(draft["bio"]).strip()
            or sorted(s.lower() for s in cur.get("skills", [])) != sorted(s.lower() for s in combined_skills)
            or list(cur.get("service_listings", [])) != draft["service_listings"]
        )
        if not meaningful_diff:
            return {
                "update_needed": False,
                "status": "skipped_no_meaningful_improvement",
                "reason": "Current platform profile already matches verified master profile; skipped redundant edit.",
                "draft": draft,
            }
        content_hash = compute_content_hash(draft)
        approval_id = self.ctx.db.create_approval(
            entity_type="profile",
            entity_id=platform_name,
            action="profile_publication",
            requested_by=self.name,
            notes=f"Publish updated truthful profile for {platform_name}.",
            content_payload=draft,
            content_hash=content_hash,
        )
        return {
            "update_needed": True,
            "status": "awaiting_approval",
            "approval_id": approval_id,
            "content_hash": content_hash,
            "draft": draft,
        }

    def request_account_registration_approval(
        self, *, platform_name: str, account_handle: str, profile_url: str = ""
    ) -> dict[str, Any]:
        payload = {"platform_name": platform_name, "account_handle": account_handle, "profile_url": profile_url}
        content_hash = compute_content_hash(payload)
        approval_id = self.ctx.db.create_approval(
            entity_type="account",
            entity_id=f"{platform_name}:{account_handle}",
            action="account_registration",
            requested_by=self.name,
            notes=f"Submit authorized account registration for {platform_name} ({account_handle}).",
            content_payload=payload,
            content_hash=content_hash,
        )
        return {"approval_id": approval_id, "content_hash": content_hash, "status": "awaiting_approval"}

    def request_portfolio_publication_approval(
        self, portfolio_id: int, *, platform_name: str, variant_summary: str = ""
    ) -> dict[str, Any]:
        payload = {
            "portfolio_id": portfolio_id,
            "platform_name": platform_name,
            "variant_summary": variant_summary,
        }
        content_hash = compute_content_hash(payload)
        approval_id = self.ctx.db.create_approval(
            entity_type="portfolio",
            entity_id=portfolio_id,
            action="portfolio_publication",
            requested_by=self.name,
            notes=f"Publish DEMO PROJECT portfolio {portfolio_id} to {platform_name}.",
            content_payload=payload,
            content_hash=content_hash,
        )
        return {"approval_id": approval_id, "content_hash": content_hash, "status": "awaiting_approval"}

    def register_account(
        self,
        *,
        platform_name: str,
        account_handle: str,
        profile_url: str = "",
        auth_status: str = "manual_handoff_required",
    ) -> ApprovedAccount:
        platform = self.ctx.db.get_platform_by_name(platform_name)
        if platform is None or platform.id is None:
            raise ValueError(f"Unknown platform '{platform_name}'. Run JobHunterAgent first.")
        if platform.status == "rejected_upfront_fee":
            raise ValueError(f"Platform '{platform_name}' was rejected due to upfront fee policy.")

        profiles_root = self.ctx.config.browser_profiles_dir or Path("data/browser_profiles")
        session_dir = str((profiles_root / f"{platform.name.lower().replace('.', '_')}_{account_handle}").resolve())

        account = ApprovedAccount(
            platform_id=platform.id,
            platform_name=platform.name,
            account_handle=account_handle,
            profile_url=profile_url,
            auth_mode="manual_browser_session",
            session_profile_dir=session_dir,
            auth_status=auth_status,
            profile_completed=False,
            is_active=True,
        )
        account.id = self.ctx.db.register_approved_account(account)
        self.ctx.db.log_audit(
            self.name,
            "approved_account_registered",
            "approved_account",
            account.id,
            details={"platform": platform.name, "handle": account_handle, "auth_status": auth_status},
        )
        return account

    def handle_task(self, task: AgentTask) -> AgentMessage:
        input_data = task.input_data
        profile_data = input_data.get("profile_data")
        accounts_to_register = input_data.get("accounts_to_register") or []
        check_sessions = bool(input_data.get("check_sessions", True))

        profile = self.ctx.db.get_user_profile()
        if profile_data:
            profile = self.ensure_profile(profile_data)

        registered_ids: list[int] = []
        for item in accounts_to_register:
            acc = self.register_account(
                platform_name=item["platform_name"],
                account_handle=item["account_handle"],
                profile_url=item.get("profile_url", ""),
                auth_status=item.get("auth_status", "manual_handoff_required"),
            )
            if acc.id is not None:
                registered_ids.append(acc.id)

        accounts = self.ctx.db.list_approved_accounts()
        platforms_by_id = {p.id: p for p in self.ctx.db.list_platforms() if p.id is not None}

        manual_auth_needed: list[dict[str, Any]] = []
        verified_accounts: list[int] = []
        profile_payload = self.browser.prepare_truthful_profile_payload(profile) if profile else None

        for acc in accounts:
            if acc.id is None or not acc.is_active:
                continue
            plat = platforms_by_id.get(acc.platform_id)
            target_url = acc.profile_url or (plat.url if plat else "")

            # Detect stale/expired session or check live browser session when enabled
            if check_sessions and target_url:
                try:
                    health = self.browser.check_session_health(acc.id, target_url)
                    if health.get("requires_manual_auth"):
                        manual_auth_needed.append(
                            {
                                "account_id": acc.id,
                                "platform": acc.platform_name,
                                "handle": acc.account_handle,
                                "auth_status": acc.auth_status,
                                "login_url": plat.url if plat else target_url,
                            }
                        )
                    else:
                        verified_accounts.append(acc.id)
                        if profile_payload and not acc.profile_completed:
                            self.ctx.db.update_account_status(acc.id, profile_completed=True)
                except (SessionExpiredError, CaptchaOrVerificationRequired) as exc:
                    manual_auth_needed.append(
                        {
                            "account_id": acc.id,
                            "platform": acc.platform_name,
                            "handle": acc.account_handle,
                            "auth_status": "manual_reauth_required",
                            "reason": str(exc),
                        }
                    )

        return self.reply(
            task,
            payload={
                "success": True,
                "profile_configured": profile is not None,
                "profile_completeness": self.analyze_profile_completeness(profile) if profile else None,
                "truthful_profile_ready": profile_payload is not None,
                "approved_accounts_count": len(accounts),
                "newly_registered_ids": registered_ids,
                "verified_session_account_ids": verified_accounts,
                "manual_auth_requests": manual_auth_needed,
                "message": (
                    f"Profile configured={profile is not None}; {len(accounts)} approved account(s), "
                    f"{len(verified_accounts)} verified session(s), "
                    f"{len(manual_auth_needed)} awaiting manual auth handoff."
                ),
            },
        )

