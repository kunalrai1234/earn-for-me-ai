"""Email alert dispatcher."""

from __future__ import annotations

from typing import Any

from ..config import AgencyConfig
from ..integrations.email import EmailIntegration
from ..security import SecretStore


class EmailAlertSender:
    def __init__(self, config: AgencyConfig, secrets: SecretStore | None = None) -> None:
        self.email = EmailIntegration(config, secrets)

    def send_alert(self, subject: str, body: str) -> dict[str, Any]:
        return self.email.send_email(subject=subject, body=body)
