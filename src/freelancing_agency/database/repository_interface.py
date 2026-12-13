"""Backend-independent repository interface for shared database and control plane operations."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from .schemas import (
    AgentTask,
    AIProviderRecord,
    AIUsageRecord,
    ControlPlaneLease,
    JobPosting,
    Platform,
    PlatformPolicy,
    Proposal,
    QueuedTask,
    UserProfile,
    WorkerRegistration,
)


@runtime_checkable
class AgencyRepository(Protocol):
    """Protocol decoupling business logic and Control Plane from SQLite vs PostgreSQL."""

    def list_tables(self) -> list[str]: ...
    def set_system_state(self, key: str, value: str) -> None: ...
    def get_system_state(self, key: str, default: str | None = None) -> str | None: ...
    def log_audit(
        self,
        actor: str,
        event_type: str,
        entity_type: str,
        entity_id: str | int = "",
        details: dict[str, Any] | None = None,
    ) -> int: ...

    # Authoritative Control Plane & Worker Registry
    def claim_control_plane_lease(
        self,
        leader_id: str,
        environment: str,
        *,
        lease_seconds: int = 60,
        lock_name: str = "primary_control_plane",
    ) -> ControlPlaneLease: ...
    def get_control_plane_lease(self, lock_name: str = "primary_control_plane") -> ControlPlaneLease | None: ...
    def release_control_plane_lease(
        self, leader_id: str, fencing_token: int, *, lock_name: str = "primary_control_plane"
    ) -> bool: ...
    def validate_fencing_token(
        self, leader_id: str, fencing_token: int, *, lock_name: str = "primary_control_plane"
    ) -> bool: ...

    def register_worker(self, worker: WorkerRegistration) -> WorkerRegistration: ...
    def heartbeat_worker(self, worker_id: str, *, status: str = "idle", active_task_id: str = "") -> bool: ...
    def set_worker_status(self, worker_id: str, status: str) -> None: ...
    def list_workers(self, environment: str | None = None) -> list[WorkerRegistration]: ...

    # Core Entities & Fenced Task Queue
    def create_task(self, task: AgentTask) -> None: ...
    def enqueue_task(self, qtask: QueuedTask) -> str: ...
    def lease_next_task(
        self, *, worker_id: str, target_env: str, lease_expires_at: str, queue_lane: str | None = None
    ) -> QueuedTask | None: ...
    def update_queued_task_checkpoint(
        self,
        queue_id: str,
        checkpoint: dict[str, Any],
        lease_expires_at: str,
        *,
        fencing_token: int | None = None,
        worker_id: str | None = None,
    ) -> None: ...
    def complete_queued_task(
        self,
        queue_id: str,
        result: dict[str, Any],
        *,
        fencing_token: int | None = None,
        worker_id: str | None = None,
    ) -> None: ...
    def fail_queued_task(
        self,
        queue_id: str,
        error_info: str,
        *,
        requeue: bool = False,
        fencing_token: int | None = None,
        worker_id: str | None = None,
        needs_reconciliation: bool = False,
    ) -> None: ...
    def reconcile_queued_task(
        self,
        queue_id: str,
        *,
        confirmed_completed: bool,
        confirmation_ref: str = "",
        actor: str = "human_owner",
    ) -> QueuedTask: ...
    def upsert_platform(self, platform: Platform) -> int: ...
    def upsert_platform_policy(self, policy: PlatformPolicy) -> PlatformPolicy: ...
    def get_platform_policy(self, platform_name: str) -> PlatformPolicy | None: ...
    def list_platform_policies(self) -> list[PlatformPolicy]: ...
    def is_platform_automation_permitted(self, platform_name: str) -> tuple[bool, str]: ...
    def save_user_profile(self, profile: UserProfile) -> None: ...
    def get_user_profile(self) -> UserProfile | None: ...
    def upsert_job(self, job: JobPosting) -> tuple[int, bool]: ...
    def create_proposal(self, proposal: Proposal) -> int: ...
    def create_approval(
        self,
        *,
        entity_type: str,
        entity_id: str | int,
        action: str,
        requested_by: str,
        notes: str = "",
        content_payload: dict[str, Any] | str | None = None,
        content_hash: str = "",
    ) -> int: ...
    def resolve_approval(
        self, approval_id: int, *, approved: bool, decided_by: str = "human_owner", notes: str = ""
    ) -> None: ...
    def verify_approval_for_action(
        self,
        *,
        entity_type: str,
        entity_id: str | int,
        action: str,
        content_payload: dict[str, Any] | str | None = None,
        approval_id: int | None = None,
    ) -> dict[str, Any]: ...
    def get_financial_summary(self) -> dict[str, Any]: ...
    def backup_database(self, destination_path: Path) -> Path: ...

    # Multi-Provider AI Gateway
    def upsert_ai_provider(self, provider: AIProviderRecord) -> AIProviderRecord: ...
    def list_ai_providers(self, enabled_only: bool = False) -> list[AIProviderRecord]: ...
    def record_ai_usage(self, usage: AIUsageRecord) -> int: ...
    def list_ai_usage(self, limit: int = 100) -> list[AIUsageRecord]: ...
    def get_provider_performance_stats(self) -> dict[str, dict[str, Any]]: ...
