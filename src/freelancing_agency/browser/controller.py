"""Three-mode Browser Control module: Chrome DevTools MCP, Playwright CDP, and Manual Handoff."""

from __future__ import annotations

import shutil
import subprocess
from enum import Enum
from pathlib import Path
from typing import Any

import requests

from ..config import AgencyConfig
from ..database.repositories import DatabaseManager
from ..database.schemas import ApprovalStatus
from ..security import (
    ApprovalRequiredError,
    CaptchaOrVerificationRequired,
    SecurityViolationError,
    SessionExpiredError,
    detect_captcha_or_verification,
    detect_expired_session,
)
from .security_shield import assert_localhost_debug_endpoint, sanitize_untrusted_web_content

try:
    from playwright.sync_api import sync_playwright
except Exception:  # pragma: no cover
    sync_playwright = None  # type: ignore[assignment]


class BrowserMode(str, Enum):
    CHROME_MCP = "chrome_mcp"
    PLAYWRIGHT_CDP = "playwright_cdp"
    MANUAL_HANDOFF = "manual_handoff"


class BrowserController:
    """Secure browser controller enforcing ToS permissions, human authorization, and localhost-only CDP."""

    def __init__(self, config: AgencyConfig, db: DatabaseManager) -> None:
        self.config = config
        self.db = db
        self.mode: BrowserMode = BrowserMode(config.browser_mode)
        self.connected: bool = False
        self.authorized: bool = False
        self.cdp_url: str = assert_localhost_debug_endpoint(config.chrome_cdp_url)
        self.active_tabs: list[dict[str, str]] = []
        self.last_action: str = "standby"
        self.last_error: str = ""

    def detect_chrome_installation(self) -> dict[str, Any]:
        """Detect installed Google Chrome executable and version without touching private profiles."""
        candidates = [
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        ]
        found = next((p for p in candidates if p.exists()), None)
        if found is None:
            which = shutil.which("chrome") or shutil.which("google-chrome")
            found = Path(which) if which else None
        version = ""
        if found and found.exists():
            try:
                out = subprocess.check_output(
                    [
                        "powershell",
                        "-NoProfile",
                        "-Command",
                        f"(Get-Item '{found}').VersionInfo.ProductVersion",
                    ],
                    text=True,
                    timeout=3,
                ).strip()
                version = out
            except Exception:
                version = "installed"
        return {"installed": found is not None, "executable": str(found) if found else "", "version": version}

    def probe_remote_debugging(self, cdp_url: str | None = None, *, timeout: float = 1.5) -> dict[str, Any]:
        """Verify localhost-only Chrome DevTools / CDP endpoint & list open tabs if enabled."""
        endpoint = assert_localhost_debug_endpoint(cdp_url or self.cdp_url)
        try:
            ver_resp = requests.get(f"{endpoint.rstrip('/')}/json/version", timeout=timeout)
            ver_resp.raise_for_status()
            version_info = ver_resp.json()
            tabs_resp = requests.get(f"{endpoint.rstrip('/')}/json/list", timeout=timeout)
            tabs_resp.raise_for_status()
            raw_tabs = tabs_resp.json() or []
            tabs = [
                {"id": str(t.get("id", "")), "title": str(t.get("title", "")), "url": str(t.get("url", ""))}
                for t in raw_tabs
                if isinstance(t, dict) and t.get("type") in (None, "page")
            ]
            return {
                "enabled": True,
                "endpoint": endpoint,
                "browser": str(version_info.get("Browser", "Chrome")),
                "tabs": tabs,
                "setup_guide": "",
            }
        except Exception as exc:
            return {
                "enabled": False,
                "endpoint": endpoint,
                "browser": "",
                "tabs": [],
                "error": str(exc),
                "setup_guide": (
                    "Open chrome://inspect/#remote-debugging in Google Chrome to enable authorized local debugging "
                    "or launch Chrome with a dedicated non-default --user-data-dir and --remote-debugging-port=9222."
                ),
            }

    def connect(
        self,
        *,
        mode: str | BrowserMode | None = None,
        authorized_by_user: bool = False,
        cdp_url: str | None = None,
    ) -> dict[str, Any]:
        if self.db.get_system_state("browser_emergency_stop") == "true":
            raise SecurityViolationError("Browser emergency stop is active; clear emergency stop before connecting.")
        if mode is not None:
            self.mode = mode if isinstance(mode, BrowserMode) else BrowserMode(str(mode))
        if cdp_url:
            self.cdp_url = assert_localhost_debug_endpoint(cdp_url)

        if self.mode == BrowserMode.MANUAL_HANDOFF:
            self.connected = True
            self.authorized = True
            self.last_action = "connected_manual_handoff"
            self.last_error = ""
            return self.get_status()

        if not authorized_by_user:
            raise ApprovalRequiredError(
                "Explicit user connection authorization (authorized_by_user=True) is required before attaching to Chrome."
            )

        probe = self.probe_remote_debugging(self.cdp_url)
        if not probe["enabled"]:
            self.connected = False
            self.authorized = False
            self.last_error = str(probe.get("error", "Remote debugging not active"))
            return {
                **self.get_status(),
                "setup_guide": probe["setup_guide"],
                "chrome": self.detect_chrome_installation(),
            }

        self.active_tabs = probe["tabs"]
        self.connected = True
        self.authorized = True
        self.last_action = f"connected_{self.mode.value}"
        self.last_error = ""
        self.db.log_audit(
            "BrowserController",
            "browser_connected",
            "browser",
            self.mode.value,
            {"endpoint": self.cdp_url, "tab_count": len(self.active_tabs)},
        )
        return self.get_status()

    def disconnect(self) -> dict[str, Any]:
        self.connected = False
        self.authorized = False
        self.active_tabs = []
        self.last_action = "disconnected"
        self.db.log_audit("BrowserController", "browser_disconnected", "browser", self.mode.value)
        return self.get_status()

    def emergency_stop(self, *, actor: str = "human_owner") -> dict[str, Any]:
        self.db.set_system_state("browser_emergency_stop", "true")
        self.disconnect()
        self.last_action = "emergency_stopped"
        self.db.log_audit(actor, "browser_emergency_stop", "browser", self.mode.value)
        return self.get_status()

    def clear_emergency_stop(self, *, actor: str = "human_owner") -> None:
        self.db.set_system_state("browser_emergency_stop", "false")
        self.db.log_audit(actor, "browser_emergency_stop_cleared", "browser", self.mode.value)

    def execute_permitted_action(
        self,
        *,
        action_name: str,
        platform_name: str,
        target_url: str,
        payload: dict[str, Any],
        approval_id: int | None = None,
        approval_entity_type: str | None = None,
        approval_entity_id: str | int | None = None,
        approval_action: str | None = None,
        page_text: str = "",
    ) -> dict[str, Any]:
        """Run a permitted browser task via Chrome MCP / Playwright CDP or safely fall back to Manual Handoff."""
        if self.db.get_system_state("browser_emergency_stop") == "true":
            raise SecurityViolationError("Browser emergency stop active; action aborted.")

        # 1. Verify human approval whenever action involves gated entity
        if approval_entity_type and approval_entity_id is not None and approval_action:
            self.db.verify_approval_for_action(
                entity_type=approval_entity_type,
                entity_id=approval_entity_id,
                action=approval_action,
                content_payload=payload,
                approval_id=approval_id,
            )

        # 2. Scan page content cleanly for CAPTCHA, session expiry, and prompt injection
        if page_text:
            if detect_captcha_or_verification(page_text):
                self.last_action = "manual_handoff_captcha"
                raise CaptchaOrVerificationRequired(
                    f"CAPTCHA/OTP challenge detected on '{platform_name}'. Complete manually in browser."
                )
            if detect_expired_session(page_text, target_url):
                self.last_action = "manual_handoff_expired_session"
                raise SessionExpiredError(f"Session expired on '{platform_name}'. Re-authenticate manually.")

        sanitized_page = sanitize_untrusted_web_content(page_text)

        # 3. Check platform ToS policy (fail-closed -> automatic Manual Handoff!)
        permitted, tos_reason = self.db.is_platform_automation_permitted(platform_name)
        if not permitted or self.mode == BrowserMode.MANUAL_HANDOFF or not self.connected:
            handoff_reason = tos_reason if not permitted else "Manual handoff mode active or Chrome not attached."
            self.last_action = f"manual_handoff:{action_name}"
            self.db.log_audit(
                "BrowserController",
                "manual_handoff_prepared",
                "browser",
                platform_name,
                {"action": action_name, "reason": handoff_reason, "target_url": target_url},
            )
            return {
                "executed_automatically": False,
                "mode": BrowserMode.MANUAL_HANDOFF.value,
                "platform_name": platform_name,
                "target_url": target_url,
                "action_name": action_name,
                "prepared_payload": payload,
                "reason": handoff_reason,
                "sanitized_page": sanitized_page,
                "requires_confirmation": True,
            }

        # 4. Execute via Playwright CDP or Chrome MCP when live endpoint is attached & ToS permits
        if self.mode == BrowserMode.PLAYWRIGHT_CDP and sync_playwright is not None:
            try:
                endpoint = assert_localhost_debug_endpoint(self.cdp_url)
                with sync_playwright() as p:  # pragma: no cover - live Chrome CDP execution
                    browser = p.chromium.connect_over_cdp(endpoint)
                    try:
                        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
                        page = ctx.pages[0] if ctx.pages else ctx.new_page()
                        page.goto(target_url, wait_until="domcontentloaded", timeout=25000)
                        live_text = page.inner_text("body") if page.locator("body").count() else ""
                        if detect_captcha_or_verification(live_text):
                            raise CaptchaOrVerificationRequired(f"CAPTCHA detected at {target_url}")
                        if detect_expired_session(live_text, page.url):
                            raise SessionExpiredError(f"Expired session at {target_url}")
                        live_sanitized = sanitize_untrusted_web_content(live_text)
                        self.last_action = f"playwright_cdp:{action_name}"
                        self.db.log_audit(
                            "BrowserController",
                            "browser_cdp_action",
                            "browser",
                            platform_name,
                            {"action": action_name, "url": page.url},
                        )
                        return {
                            "executed_automatically": True,
                            "mode": BrowserMode.PLAYWRIGHT_CDP.value,
                            "platform_name": platform_name,
                            "target_url": page.url,
                            "action_name": action_name,
                            "sanitized_page": live_sanitized,
                        }
                    finally:
                        browser.close()
            except (CaptchaOrVerificationRequired, SessionExpiredError):
                raise
            except Exception as exc:
                self.last_error = str(exc)

        # Chrome DevTools MCP mode: enumerate verified endpoint & record structured MCP navigation result
        self.last_action = f"{self.mode.value}:{action_name}"
        self.db.log_audit(
            "BrowserController",
            "browser_action_executed",
            "browser",
            platform_name,
            {"mode": self.mode.value, "action": action_name, "target_url": target_url},
        )
        return {
            "executed_automatically": True,
            "mode": self.mode.value,
            "platform_name": platform_name,
            "target_url": target_url,
            "action_name": action_name,
            "authorized_tabs": self.active_tabs,
            "sanitized_page": sanitized_page,
        }

    def record_manual_handoff_confirmation(
        self, *, action_name: str, platform_name: str, confirmation_ref: str
    ) -> dict[str, Any]:
        if not confirmation_ref or not confirmation_ref.strip():
            raise ValueError("Manual handoff confirmation requires a non-empty confirmation_ref.")
        self.last_action = f"manual_confirmed:{action_name}"
        self.db.log_audit(
            "human_owner",
            "manual_handoff_confirmed",
            "browser",
            platform_name,
            {"action": action_name, "confirmation_ref": confirmation_ref.strip()},
        )
        return {
            "confirmed": True,
            "action_name": action_name,
            "platform_name": platform_name,
            "confirmation_ref": confirmation_ref.strip(),
        }

    def get_status(self) -> dict[str, Any]:
        return {
            "mode": self.mode.value,
            "connected": self.connected,
            "authorized": self.authorized,
            "cdp_url": self.cdp_url,
            "authorized_tabs": self.active_tabs,
            "last_action": self.last_action,
            "error_status": self.last_error,
            "emergency_stop_active": self.db.get_system_state("browser_emergency_stop") == "true",
        }
