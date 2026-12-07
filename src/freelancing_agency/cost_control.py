"""Cost monitoring and budget enforcement module (AI API, cloud compute, DB, storage, automation)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .config import AgencyConfig
from .database.repositories import DatabaseManager
from .database.schemas import CostEntry
from .security import BudgetLimitExceededError


class CostController:
    """Tracks operational costs in SQLite/PostgreSQL and enforces configurable spending limits."""

    def __init__(self, config: AgencyConfig, db: DatabaseManager) -> None:
        self.config = config
        self.db = db

    def record_usage(
        self,
        *,
        category: str,
        provider: str,
        units: float,
        unit_type: str,
        unit_cost_usd: float,
        details: dict[str, Any] | None = None,
    ) -> int:
        est_cost = round(units * unit_cost_usd, 6)
        return self.db.record_cost(
            CostEntry(
                category=category,
                provider=provider,
                units=units,
                unit_type=unit_type,
                estimated_cost_usd=est_cost,
                details=details or {},
            )
        )

    def get_spend_status(self) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        today_prefix = now.strftime("%Y-%m-%d")
        month_prefix = now.strftime("%Y-%m")
        daily = self.db.get_cost_summary(since_prefix=today_prefix)
        monthly = self.db.get_cost_summary(since_prefix=month_prefix)
        daily_ok = daily["total_usd"] < self.config.max_daily_spend_usd
        monthly_ok = monthly["total_usd"] < self.config.max_monthly_spend_usd
        return {
            "low_cost_mode": self.config.low_cost_mode,
            "daily_spend_usd": daily["total_usd"],
            "max_daily_spend_usd": self.config.max_daily_spend_usd,
            "monthly_spend_usd": monthly["total_usd"],
            "max_monthly_spend_usd": self.config.max_monthly_spend_usd,
            "within_budget": daily_ok and monthly_ok,
            "daily_by_category": daily["by_category"],
            "monthly_by_category": monthly["by_category"],
        }

    def assert_within_budget(self, *, essential: bool = False) -> None:
        """Stop nonessential tasks when daily or monthly spending limits are reached."""
        if essential:
            return
        status = self.get_spend_status()
        if not status["within_budget"]:
            raise BudgetLimitExceededError(
                f"Spending limit reached (daily=${status['daily_spend_usd']:.4f}/${status['max_daily_spend_usd']:.2f}, "
                f"monthly=${status['monthly_spend_usd']:.4f}/${status['max_monthly_spend_usd']:.2f}). "
                "Nonessential tasks halted."
            )
