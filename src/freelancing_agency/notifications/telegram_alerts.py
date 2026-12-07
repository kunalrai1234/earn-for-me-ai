"""Telegram alert dispatcher."""

from __future__ import annotations

from typing import Any

import requests

from ..config import AgencyConfig
from ..security import SecretStore


class TelegramAlertSender:
    """Sends outbound alerts to authorized Telegram users when configured."""

    def __init__(self, config: AgencyConfig, secrets: SecretStore | None = None) -> None:
        self.config = config
        self.secrets = secrets or SecretStore()

    def send_alert(self, message: str) -> dict[str, Any]:
        token = self.secrets.get_telegram_bot_token()
        if not token or not self.config.telegram_allowed_user_ids:
            return {"sent": False, "reason": "Telegram bot token or allowed user IDs not configured."}
        sent_to: list[str] = []
        for uid in self.config.telegram_allowed_user_ids:  # pragma: no cover
            resp = requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": uid, "text": message},
                timeout=10,
            )
            if resp.ok:
                sent_to.append(uid)
        return {"sent": len(sent_to) > 0, "recipients": sent_to}
