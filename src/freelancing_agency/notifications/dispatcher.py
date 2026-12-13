"""Unified redacted Telegram + Email notification dispatcher across all Section 15 event types."""

from __future__ import annotations

import re
from typing import Any

from ..config import AgencyConfig
from ..database.repositories import DatabaseManager
from ..security import SecretStore
from .email_alerts import EmailAlertSender
from .telegram_alerts import TelegramAlertSender


SUPPORTED_NOTIFICATION_EVENTS = {
    "suitable_new_jobs",
    "pending_proposal_approvals",
    "client_replies",
    "awarded_projects",
    "completed_work",
    "new_validated_skills",
    "portfolio_completion",
    "errors_and_account_issues",
    "confirmed_payments",
    "daily_summary",
}

NOTIFICATION_EVENT_ALIASES: dict[str, str] = {
    "suitable_jobs": "suitable_new_jobs",
    "pending_approvals": "pending_proposal_approvals",
    "client_messages": "client_replies",
    "upcoming_deadlines": "daily_summary",
    "worker_failures": "errors_and_account_issues",
    "budget_warnings": "errors_and_account_issues",
}


def redact_notification_text(raw_text: str) -> str:
    """Strip credentials, API keys, and mask client PII emails/phones before external alerting."""
    text = raw_text or ""
    text = re.sub(r"\b(AIza[0-9A-Za-z_-]{16,}|sk-[0-9A-Za-z]{16,}|gh[po]_[0-9A-Za-z]{16,}|efm_[0-9A-Za-z_-]{16,})\b", "[REDACTED_SECRET]", text)
    text = re.sub(r"(?i)(password|passcode|token|secret|bearer)\s*[:= ]\s*\S+", r"\1=[REDACTED]", text)
    # Mask raw email addresses while keeping domain hint
    text = re.sub(
        r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b",
        r"\1***@\2",
        text,
    )
    # Mask phone-like digit sequences (>= 8 digits)
    text = re.sub(r"\+?\b\d[\d\-\s]{7,}\d\b", "[REDACTED_PHONE]", text)
    return text


class NotificationDispatcher:
    """Sends configured, redacted Telegram and Email alerts and persists history to notifications & audit_logs."""

    def __init__(
        self,
        config: AgencyConfig,
        db: DatabaseManager,
        secrets: SecretStore | None = None,
    ) -> None:
        self.config = config
        self.db = db
        self.secrets = secrets or SecretStore()
        self.telegram = TelegramAlertSender(config, self.secrets)
        self.email = EmailAlertSender(config, self.secrets)

    def notify(self, event_type: str, title: str, body: str) -> dict[str, Any]:
        canonical = NOTIFICATION_EVENT_ALIASES.get(event_type, event_type)
        if canonical not in SUPPORTED_NOTIFICATION_EVENTS:
            raise ValueError(f"Unsupported notification event_type: {event_type}")

        safe_title = redact_notification_text(title)
        safe_body = redact_notification_text(body)
        message = f"[{event_type.upper()}] {safe_title}\n{safe_body}"
        tg_res = self.telegram.send_alert(message)
        email_res = self.email.send_alert(subject=f"Earn for Me AI: {safe_title}", body=safe_body)

        self.db.record_notification(
            event_type=event_type,
            channel="telegram+email",
            title=safe_title,
            body=safe_body,
            delivery_status="sent" if (tg_res.get("sent") or email_res.get("sent")) else "queued_or_unconfigured",
        )
        self.db.log_audit(
            "NotificationDispatcher",
            f"notify_{canonical}",
            "notification",
            details={
                "event_type": event_type,
                "title": safe_title,
                "telegram_sent": bool(tg_res.get("sent")),
                "email_sent": bool(email_res.get("sent")),
            },
        )
        return {
            "event_type": event_type,
            "canonical_event_type": canonical,
            "redacted_title": safe_title,
            "redacted_body": safe_body,
            "telegram": tg_res,
            "email": email_res,
        }
