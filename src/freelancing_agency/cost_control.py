"""Cost monitoring, Cloud Run pre-deploy cost disclosure, and budget fallback module."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .config import AgencyConfig, ExecutionMode
from .database.repositories import DatabaseManager
from .database.schemas import CostEntry
from .security import BudgetLimitExceededError, compute_content_hash


def build_pre_deploy_cost_disclosure(
    *,
    region: str = "us-central1",
    min_instances: int = 0,
    max_instances: int = 1,
    memory_limit: str = "512Mi",
    cpu_limit: str = "1",
    discovery_cron: str = "*/30 * * * *",
) -> dict[str, Any]:
    """Return explicit Cloud Run pricing assumptions, billing notice, and warning before provisioning."""
    return {
        "region": region,
        "min_instances": min_instances,
        "max_instances": max_instances,
        "memory_limit": memory_limit,
        "cpu_limit": cpu_limit,
        "discovery_cron": discovery_cron,
        "timezone": "Asia/Kolkata",
        "billing_required": True,
        "zero_cost_guaranteed": False,
        "warning": (
            "Cloud billing alerts are not hard spending caps. "
            "Google Cloud requires an active billing account and exceeding Always Free "
            "or free-tier quotas (requests, vCPU-seconds, GiB-seconds, Artifact Registry, "
            "Cloud SQL/Firestore, GCS egress, or Secret Manager accesses) incurs charges."
        ),
        "assumptions": {
            "cloud_run_service": (
                f"minScale={min_instances}, maxScale={max_instances}, "
                f"{cpu_limit} vCPU, {memory_limit} RAM, request-based billing only."
            ),
            "cloud_run_job_discovery": (
                f"parallelism=1, maxRetries=1, timeout=300s, triggered on '{discovery_cron}' (Asia/Kolkata)."
            ),
            "cloud_scheduler": "Google Cloud allows up to 3 free jobs per billing account.",
            "database_and_storage": (
                "GCS Standard bucket with 90-day lifecycle expiry + Firestore/PostgreSQL external or Cloud SQL."
            ),
        },
        "free_tier_fallback": ExecutionMode.LOCAL_ONLY.value,
    }


def request_cloud_deploy_approval(
    db: DatabaseManager,
    *,
    region: str = "us-central1",
    requested_by: str = "CloudDeployGate",
) -> tuple[int, str, dict[str, Any]]:
    """Create a content-hash bound 'paid_cloud_resource' approval record before GCP provisioning."""
    disclosure = build_pre_deploy_cost_disclosure(region=region)
    aid = db.create_approval(
        entity_type="cloud_deployment",
        entity_id=f"cloud_run_{region}",
        action="paid_cloud_resource",
        requested_by=requested_by,
        notes="Requires explicit human approval after reviewing Cloud Run billing assumptions.",
        content_payload=disclosure,
    )
    chash = compute_content_hash(disclosure)
    return aid, chash, disclosure


def verify_cloud_deploy_approval(
    db: DatabaseManager,
    *,
    region: str = "us-central1",
    approval_id: int | None = None,
) -> bool:
    """Verify an approved, matching-hash 'paid_cloud_resource' approval exists for this Cloud Run deploy."""
    disclosure = build_pre_deploy_cost_disclosure(region=region)
    expected_hash = compute_content_hash(disclosure)
    rows = db.list_approvals(status="approved")
    for row in rows:
        if row.get("action") != "paid_cloud_resource":
            continue
        if approval_id is not None and int(row["id"]) != int(approval_id):
            continue
        if str(row.get("content_hash") or "") == expected_hash:
            return True
    return False


class CostController:
    """Tracks operational costs in SQLite/PostgreSQL, enforces budgets, and handles free-tier fallback."""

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
        daily_ok = (
            daily["total_usd"] <= 0.0
            if self.config.max_daily_spend_usd <= 0.0
            else daily["total_usd"] < self.config.max_daily_spend_usd
        )
        monthly_ok = (
            monthly["total_usd"] <= 0.0
            if self.config.max_monthly_spend_usd <= 0.0
            else monthly["total_usd"] < self.config.max_monthly_spend_usd
        )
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

    def enforce_free_tier_or_fallback(
        self,
        *,
        cloud_free_units_used: int = 0,
        cloud_free_units_limit: int = 180000,
    ) -> dict[str, Any]:
        """Switch to LOCAL_ONLY fallback if cloud free-tier quota or spend limits are reached."""
        status = self.get_spend_status()
        quota_exceeded = cloud_free_units_used >= cloud_free_units_limit
        budget_exceeded = (
            self.config.execution_mode == ExecutionMode.FREE_FIRST.value
            and (
                status["daily_spend_usd"] > self.config.max_daily_spend_usd
                or status["monthly_spend_usd"] > self.config.max_monthly_spend_usd
                or (
                    self.config.free_first_budget_target_inr == 0.0
                    and float(status["monthly_by_category"].get("cloud_compute", 0.0)) > 0.0
                )
            )
        )
        if quota_exceeded or budget_exceeded:
            self.db.set_system_state("execution_mode", ExecutionMode.LOCAL_ONLY.value)
            self.db.log_audit(
                "CostController",
                "cloud_free_tier_fallback_local_only",
                "execution_mode",
                details={
                    "cloud_free_units_used": cloud_free_units_used,
                    "cloud_free_units_limit": cloud_free_units_limit,
                    "monthly_spend_usd": status["monthly_spend_usd"],
                },
            )
            return {
                "fallback_triggered": True,
                "new_execution_mode": ExecutionMode.LOCAL_ONLY.value,
                "reason": "cloud_free_tier_or_budget_reached",
            }
        return {"fallback_triggered": False, "execution_mode": self.config.execution_mode}
