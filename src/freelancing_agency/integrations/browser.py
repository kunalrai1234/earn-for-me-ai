"""Authorized Playwright browser integration with session expiry detection & CAPTCHA handoff."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import AgencyConfig
from ..database.repositories import DatabaseManager
from ..database.schemas import ApprovalStatus, UserProfile
from ..security import (
    ApprovalRequiredError,
    CaptchaOrVerificationRequired,
    SessionExpiredError,
    detect_captcha_or_verification,
    detect_expired_session,
)

try:
    from playwright.sync_api import sync_playwright
except Exception:  # pragma: no cover
    sync_playwright = None  # type: ignore[assignment]


class BrowserAutomationAdapter:
    """Manages authorized persistent browser sessions without storing passwords or bypassing CAPTCHAs."""

    def __init__(self, config: AgencyConfig, db: DatabaseManager) -> None:
        from ..browser.controller import BrowserController

        self.config = config
        self.db = db
        self.controller = BrowserController(config, db)

    def is_available(self) -> bool:
        return self.config.browser_automation_enabled and sync_playwright is not None

    def check_session_health(self, account_id: int, target_url: str) -> dict[str, Any]:
        accounts = [a for a in self.db.list_approved_accounts() if a.id == account_id]
        if not accounts:
            raise ValueError(f"Approved account {account_id} not found.")
        account = accounts[0]
        profile_dir = Path(account.session_profile_dir)

        if not self.config.browser_automation_enabled:
            return {
                "checked_live": False,
                "auth_status": account.auth_status,
                "session_dir_exists": profile_dir.exists(),
                "requires_manual_auth": account.auth_status != "authenticated_session_verified",
            }
        if sync_playwright is None:
            return {
                "checked_live": False,
                "auth_status": account.auth_status,
                "requires_manual_auth": True,
                "reason": "Playwright unavailable.",
            }

        profile_dir.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as p:  # pragma: no cover
            context = p.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=self.config.browser_headless,
            )
            try:
                page = context.pages[0] if context.pages else context.new_page()
                page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
                text = page.inner_text("body") if page.locator("body").count() else ""
                if detect_captcha_or_verification(text):
                    self.db.update_account_status(account_id, auth_status="manual_verification_required")
                    raise CaptchaOrVerificationRequired(
                        f"CAPTCHA/OTP/identity verification detected at {target_url}. Human handoff required."
                    )
                if detect_expired_session(text, page.url):
                    self.db.update_account_status(account_id, auth_status="session_expired_reauth_required")
                    raise SessionExpiredError(
                        f"Session expired for account {account.account_handle} at {target_url}."
                    )
                self.db.update_account_status(account_id, auth_status="authenticated_session_verified")
                return {
                    "checked_live": True,
                    "auth_status": "authenticated_session_verified",
                    "requires_manual_auth": False,
                    "url": page.url,
                }
            finally:
                context.close()

    def launch_manual_auth_handoff(self, account_id: int, login_url: str) -> dict[str, Any]:
        accounts = [a for a in self.db.list_approved_accounts() if a.id == account_id]
        if not accounts:
            raise ValueError(f"Approved account {account_id} not found.")
        account = accounts[0]
        if not self.config.browser_automation_enabled:
            return {
                "launched": False,
                "reason": "browser_automation_enabled is False.",
                "session_profile_dir": account.session_profile_dir,
            }
        if sync_playwright is None:
            return {"launched": False, "reason": "Playwright is not installed."}

        profile_dir = Path(account.session_profile_dir)
        profile_dir.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as p:  # pragma: no cover
            context = p.chromium.launch_persistent_context(user_data_dir=str(profile_dir), headless=False)
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(login_url, wait_until="domcontentloaded", timeout=30000)
            self.db.update_account_status(account_id, auth_status="manual_login_window_opened")
            return {"launched": True, "account_id": account_id, "login_url": login_url}

    def prepare_truthful_profile_payload(self, profile: UserProfile) -> dict[str, Any]:
        return {
            "full_name": profile.full_name,
            "headline": profile.headline,
            "bio": profile.bio,
            "skills": list(profile.skills),
            "hourly_rate_usd": profile.hourly_rate_usd,
            "experience_years": profile.experience_years,
            "languages": list(profile.languages),
        }

    def submit_approved_proposal(self, proposal: dict[str, Any]) -> dict[str, Any]:
        if proposal.get("approval_status") != ApprovalStatus.APPROVED.value:
            raise ApprovalRequiredError(
                f"Proposal {proposal.get('id')} must be approved by the user before submission."
            )
        if not self.config.browser_automation_enabled:
            return {
                "confirmed": False,
                "message": (
                    f"Proposal {proposal.get('id')} is approved. Browser automation is disabled; "
                    "submit in your authorized browser and record the platform confirmation ID."
                ),
            }
        account_id = proposal.get("account_id")
        if not account_id:
            return {"confirmed": False, "message": f"Proposal {proposal.get('id')} has no linked approved account."}
        accounts = [a for a in self.db.list_approved_accounts() if a.id == account_id]
        if not accounts or accounts[0].auth_status != "authenticated_session_verified":
            return {"confirmed": False, "message": f"Account {account_id} requires manual auth handoff first."}
        job_url = proposal.get("job_url", "")
        if not job_url:
            return {"confirmed": False, "message": "Missing job URL for submission."}

        health = self.check_session_health(int(account_id), job_url)
        return {
            "confirmed": False,
            "page_verified": health.get("auth_status") == "authenticated_session_verified",
            "message": "Authorized session verified without CAPTCHA. Complete platform confirmation & record ID.",
        }
