"""Unified Telegram + Email notification dispatcher for all 9 agency event types & daily summary."""

from __future__ import annotations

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


class NotificationDispatcher:
    """Sends configured Telegram and Email notifications and records delivery attempts in audit_logs."""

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
        if event_type not in SUPPORTED_NOTIFICATION_EVENTS:
            raise ValueError(f"Unsupported notification event_type: {event_type}")

        message = f"[{event_type.upper()}] {title}\n{body}"
        tg_res = self.telegram.send_alert(message)
        email_res = self.email.send_alert(subject=f"AI Freelancing Agency: {title}", body=body)

        self.db.log_audit(
            "NotificationDispatcher",
            f"notify_{event_type}",
            "notification",
            details={
                "title": title,
                "telegram_sent": bool(tg_res.get("sent")),
                "email_sent": bool(email_res.get("sent")),
            },
        )
        return {"event_type": event_type, "telegram": tg_res, "email": email_res}
