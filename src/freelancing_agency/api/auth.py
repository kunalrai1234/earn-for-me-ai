"""Dashboard & Mobile session authentication with salted PBKDF2 passcodes, TTL, and device revocation."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from ..database.repositories import DatabaseManager
from ..database.schemas import new_id


class DashboardUnauthorizedError(PermissionError):
    """Raised when a dashboard/mobile API request lacks a valid, non-revoked session."""


def _hash_passcode(passcode: str, *, salt_hex: str | None = None) -> str:
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", passcode.encode("utf-8"), salt, 120_000)
    return f"{salt.hex()}:{dk.hex()}"


def _verify_passcode(passcode: str, stored_hash: str) -> bool:
    if ":" not in stored_hash:
        return False
    salt_hex, dk_hex = stored_hash.split(":", 1)
    candidate = _hash_passcode(passcode, salt_hex=salt_hex)
    return hmac.compare_digest(candidate, f"{salt_hex}:{dk_hex}")


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class DashboardAuthManager:
    """Manages user authentication, expiring bearer sessions, and mobile device revocation."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        env_pass = os.environ.get("AGENCY_DASHBOARD_PASSCODE", "").strip()
        if env_pass and self.db.get_user("owner") is None:
            self.setup_owner(passcode=env_pass)

    def has_owner_configured(self) -> bool:
        return self.db.get_user("owner") is not None

    def setup_owner(self, *, passcode: str, username: str = "owner", mfa_enabled: bool = False) -> dict[str, Any]:
        if len(passcode.strip()) < 6:
            raise ValueError("Dashboard passcode must be at least 6 characters.")
        self.db.upsert_user(
            user_id="user_owner",
            username=username,
            passcode_hash=_hash_passcode(passcode),
            mfa_enabled=mfa_enabled,
        )
        self.db.log_audit(username, "dashboard_auth_configured", "user", "user_owner")
        return {"username": username, "configured": True}

    def login(
        self,
        *,
        username: str = "owner",
        passcode: str,
        device_name: str = "web_browser",
        ttl_hours: int = 12,
    ) -> dict[str, Any]:
        user = self.db.get_user(username)
        if user is None or not _verify_passcode(passcode, str(user["passcode_hash"])):
            self.db.log_audit(username, "dashboard_login_failed", "user", username)
            raise DashboardUnauthorizedError("Invalid username or passcode.")

        raw_token = f"efm_{secrets.token_urlsafe(32)}"
        session_id = new_id("sess")
        expires_at = (datetime.now(timezone.utc) + timedelta(hours=ttl_hours)).isoformat()
        self.db.create_user_session(
            session_id=session_id,
            user_id=str(user["user_id"]),
            token_hash=_hash_token(raw_token),
            device_name=device_name[:80],
            expires_at=expires_at,
        )
        self.db.log_audit(username, "dashboard_login_succeeded", "session", session_id, {"device": device_name})
        return {
            "token": raw_token,
            "session_id": session_id,
            "username": username,
            "device_name": device_name,
            "expires_at": expires_at,
        }

    def authenticate_header(self, authorization: str | None) -> dict[str, Any]:
        if not authorization or not authorization.startswith("Bearer "):
            raise DashboardUnauthorizedError("Missing Bearer session token.")
        raw_token = authorization.removeprefix("Bearer ").strip()
        if not raw_token:
            raise DashboardUnauthorizedError("Empty Bearer session token.")
        sess = self.db.validate_user_session(_hash_token(raw_token))
        if sess is None:
            raise DashboardUnauthorizedError("Session expired, invalid, or device revoked.")
        return sess

    def revoke_device(self, session_id: str, *, actor: str = "owner") -> bool:
        revoked = self.db.revoke_user_session(session_id)
        self.db.log_audit(actor, "device_session_revoked", "session", session_id, {"revoked": revoked})
        return revoked

    def list_devices(self) -> list[dict[str, Any]]:
        return self.db.list_user_sessions("user_owner")
