"""Security, encrypted token storage, keyring management, and compliance guardrails."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from typing import TYPE_CHECKING, Any

from cryptography.fernet import Fernet

try:
    import keyring
    from keyring.errors import KeyringError
except Exception:  # pragma: no cover
    keyring = None  # type: ignore[assignment]
    KeyringError = Exception  # type: ignore[misc, assignment]

if TYPE_CHECKING:
    from .database.schemas import UserProfile


SERVICE_NAME = "autonomous_freelancing_agency"
FORBIDDEN_SECRET_KEYS = {
    "password",
    "passwd",
    "pwd",
    "plaintext_password",
    "secret_key",
    "private_key",
    "session_cookie",
    "auth_token",
}

CAPTCHA_PATTERNS = [
    r"captcha",
    r"recaptcha",
    r"hcaptcha",
    r"turnstile",
    r"verify you are human",
    r"are you a robot",
    r"two-factor authentication",
    r"2fa code",
    r"one-time passcode",
    r"identity verification required",
    r"complete security check",
]


class SecurityViolationError(RuntimeError):
    """Raised when an operation violates secret storage or compliance policy."""


class DuplicateAccountError(SecurityViolationError):
    """Raised when attempting to register a duplicate account on the same platform."""


class CaptchaOrVerificationRequired(RuntimeError):
    """Raised when a platform presents CAPTCHA or identity verification; requires human handoff."""


GATED_APPROVAL_ACTIONS: frozenset[str] = frozenset(
    {
        "account_registration",
        "identity_verification",
        "profile_publication",
        "portfolio_publication",
        "job_application",
        "client_commitment",
        "contract_acceptance",
        "scope_price_change",
        "final_delivery",
        "financial_transaction",
        "paid_subscription",
        "paid_cloud_resource",
        "sensitive_data_transfer",
        "production_skill_activation",
    }
)


def compute_content_hash(payload: dict[str, Any] | str | None) -> str:
    """Canonical SHA-256 content hash binding human approvals to exact payload versions."""
    if payload is None:
        return ""
    if isinstance(payload, str):
        serialized = payload
    else:
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class ApprovalRequiredError(RuntimeError):
    """Raised when an action requires explicit human approval before execution."""


class ApprovalHashMismatchError(ApprovalRequiredError):
    """Raised when approved content was modified after approval, invalidating prior approval."""


class FabricationDetectedError(SecurityViolationError):
    """Raised when a generated proposal or skill claim is unverified/fabricated."""


class UnconfirmedActionError(RuntimeError):
    """Raised when attempting to mark a bid submitted or earning recorded without platform confirmation."""


class SessionExpiredError(RuntimeError):
    """Raised when an authenticated platform browser session has expired and requires manual login."""


class BudgetLimitExceededError(RuntimeError):
    """Raised when daily or monthly cost caps are reached and nonessential tasks must halt."""


class CredentialCipher:
    """Fernet AEAD encryption for cloud session tokens and credentials at rest."""

    def __init__(self, master_secret: str | None = None) -> None:
        raw_secret = (
            master_secret
            or os.environ.get("AGENCY_MASTER_KEY")
            or SecretStore().get_secret("agency_master_key")
        )
        if not raw_secret:
            # Ephemeral process-local key fallback when no persistent key is configured;
            # production deployments set AGENCY_MASTER_KEY via Secret Manager / GitHub Secrets.
            self._fernet = Fernet(Fernet.generate_key())
        else:
            digest = hashlib.sha256(raw_secret.encode("utf-8")).digest()
            self._fernet = Fernet(base64.urlsafe_b64encode(digest))

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")


class SecretStore:
    """Secure credential lookup using OS keyring or environment variables. Never writes plaintext secrets to DB."""

    def __init__(self, service_name: str = SERVICE_NAME) -> None:
        self.service_name = service_name

    def set_secret(self, key_name: str, secret_value: str) -> None:
        if not secret_value or not key_name:
            raise ValueError("key_name and secret_value must be non-empty")
        if keyring is None:
            raise SecurityViolationError("OS keyring is unavailable; cannot store secret securely.")
        try:
            keyring.set_password(self.service_name, key_name, secret_value)
        except KeyringError as exc:
            raise SecurityViolationError(f"Failed to store secret in OS keyring: {exc}") from exc

    def get_secret(self, key_name: str, env_fallback: str | None = None) -> str | None:
        if env_fallback:
            env_val = os.environ.get(env_fallback)
            if env_val:
                return env_val
        if keyring is None:
            return None
        try:
            return keyring.get_password(self.service_name, key_name)
        except KeyringError:
            return None

    def get_gemini_api_key(self) -> str | None:
        return (
            os.environ.get("GEMINI_API_KEY")
            or os.environ.get("GOOGLE_API_KEY")
            or self.get_secret("gemini_api_key")
        )

    def get_telegram_bot_token(self) -> str | None:
        return os.environ.get("TELEGRAM_BOT_TOKEN") or self.get_secret("telegram_bot_token")

    def get_local_agent_secret(self) -> str | None:
        return os.environ.get("AGENCY_LOCAL_AGENT_SECRET") or self.get_secret("local_agent_secret")


def assert_no_plaintext_secrets(payload: dict[str, Any]) -> None:
    for key, value in payload.items():
        lowered = str(key).lower()
        if lowered in FORBIDDEN_SECRET_KEYS and value not in (None, "", "[REDACTED]"):
            raise SecurityViolationError(
                f"Plaintext secret field '{key}' is forbidden in persistent storage."
            )
        if isinstance(value, dict):
            assert_no_plaintext_secrets(value)


def detect_captcha_or_verification(page_text: str) -> bool:
    lowered = page_text.lower()
    return any(re.search(pattern, lowered) for pattern in CAPTCHA_PATTERNS)


def detect_expired_session(page_text: str, current_url: str = "") -> bool:
    lowered_text = page_text.lower()
    lowered_url = current_url.lower()
    if any(seg in lowered_url for seg in ("/login", "/signin", "/sign-in", "/auth")):
        return True
    return any(
        phrase in lowered_text
        for phrase in (
            "session expired",
            "sign in to continue",
            "log in to continue",
            "please log in",
            "your session has timed out",
        )
    )


def verify_proposal_grounding(
    cover_letter: str,
    profile: UserProfile,
    claimed_skills: list[str],
    claimed_portfolio: list[str],
    *,
    approved_skill_names: set[str] | None = None,
) -> tuple[bool, list[str]]:
    """Verify proposal claims are strictly grounded in UserProfile OR validated SkillLibrary."""
    issues: list[str] = []
    valid_skills = {s.strip().lower() for s in profile.skills}
    if approved_skill_names:
        valid_skills |= {s.strip().lower() for s in approved_skill_names}

    for skill in claimed_skills:
        if skill.strip().lower() not in valid_skills:
            issues.append(f"Unverified skill claimed: {skill}")

    valid_titles = {item.get("title", "").strip().lower() for item in profile.portfolio_items if item.get("title")}
    for item in claimed_portfolio:
        if item.strip().lower() not in valid_titles:
            issues.append(f"Unverified portfolio item claimed: {item}")

    years_matches = re.findall(r"(\d+)\+?\s+years?\s+of\s+experience", cover_letter.lower())
    for match in years_matches:
        if float(match) > profile.experience_years + 0.5:
            issues.append(
                f"Cover letter claims {match} years of experience, exceeding profile ({profile.experience_years} years)."
            )

    if not profile.verified_real_identity:
        issues.append("User profile real identity is not marked verified.")

    return (len(issues) == 0, issues)
