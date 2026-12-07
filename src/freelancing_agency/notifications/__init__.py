"""Notifications package."""

from .dispatcher import NotificationDispatcher, SUPPORTED_NOTIFICATION_EVENTS
from .email_alerts import EmailAlertSender
from .telegram_alerts import TelegramAlertSender
from .templates import (
    render_daily_summary_alert,
    render_proposal_approval_alert,
    render_skill_validation_alert,
)

__all__ = [
    "NotificationDispatcher",
    "SUPPORTED_NOTIFICATION_EVENTS",
    "EmailAlertSender",
    "TelegramAlertSender",
    "render_daily_summary_alert",
    "render_proposal_approval_alert",
    "render_skill_validation_alert",
]
