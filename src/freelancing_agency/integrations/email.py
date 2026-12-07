"""Email SMTP notification integration with safe offline fallback."""

from __future__ import annotations

import smtplib
from email.message import EmailMessage
from typing import Any

from ..config import AgencyConfig
from ..security import SecretStore


class EmailIntegration:
    """Sends approval and daily report emails over STARTTLS SMTP when configured."""

    def __init__(self, config: AgencyConfig, secrets: SecretStore | None = None) -> None:
        self.config = config
        self.secrets = secrets or SecretStore()

    def is_configured(self) -> bool:
        return bool(self.config.smtp_host and self.config.alert_email_to)

    def send_email(self, *, subject: str, body: str, to_addr: str | None = None) -> dict[str, Any]:
        recipient = to_addr or self.config.alert_email_to
        if not self.config.smtp_host or not recipient:
            return {"sent": False, "reason": "SMTP_HOST or ALERT_EMAIL_TO not configured."}

        username = self.secrets.get_secret("smtp_username", "SMTP_USERNAME") or ""
        password = self.secrets.get_secret("smtp_password", "SMTP_PASSWORD") or ""
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = username or f"agency@{self.config.smtp_host}"
        msg["To"] = recipient
        msg.set_content(body)

        with smtplib.SMTP(self.config.smtp_host, self.config.smtp_port, timeout=15) as server:  # pragma: no cover
            server.starttls()
            if username and password:
                server.login(username, password)
            server.send_message(msg)
        return {"sent": True, "recipient": recipient}
