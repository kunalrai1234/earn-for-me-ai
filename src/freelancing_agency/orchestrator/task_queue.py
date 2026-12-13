"""Persistent distributed task queue with fenced lease locking, idempotency, and crash recovery."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from ..database.repositories import DatabaseManager
from ..database.schemas import QueuedTask, utc_now_iso
from .dedup import compute_discovery_schedule_key


class PersistentTaskQueue:
    """SQL-backed queue preventing duplicate execution and supporting fenced lease recovery."""

    def __init__(self, db: DatabaseManager, lease_seconds: int = 120) -> None:
        self.db = db
        self.lease_seconds = lease_seconds

    def _expiry_iso(self) -> str:
        return (datetime.now(timezone.utc) + timedelta(seconds=self.lease_seconds)).isoformat()

    def enqueue(
        self,
        *,
        task_type: str,
        assigned_agent: str,
        payload: dict[str, Any] | None = None,
        target_env: str = "cloud",
        queue_lane: str = "client_work",
        priority: int = 1,
        max_attempts: int = 3,
        idempotency_key: str | None = None,
    ) -> QueuedTask:
        qtask = QueuedTask(
            task_type=task_type,
            queue_lane=queue_lane,
            priority=priority,
            target_env=target_env,
            assigned_agent=assigned_agent,
            payload=payload or {},
            idempotency_key=idempotency_key,
            max_attempts=max_attempts,
        )
        returned_id = self.db.enqueue_task(qtask)
        if returned_id != qtask.queue_id:
            existing = next((t for t in self.db.list_queued_tasks(limit=500) if t.queue_id == returned_id), None)
            if existing is not None:
                return existing
        return qtask

    def enqueue_discovery_slot(
        self,
        *,
        target_env: str = "cloud",
        interval_seconds: float = 1800.0,
        assigned_agent: str = "JobHunterAgent",
        when: datetime | None = None,
    ) -> tuple[str, bool]:
        """Enqueue a unique discovery interval slot shared across local, Cloud Run, and Oracle schedulers."""
        slot_key = compute_discovery_schedule_key(interval_seconds=interval_seconds, when=when)
        candidate = QueuedTask(
            task_type="job_discovery_scan",
            queue_lane="job_discovery",
            priority=5,
            target_env=target_env,
            assigned_agent=assigned_agent,
            payload={"schedule_key": slot_key, "interval_seconds": interval_seconds},
            idempotency_key=slot_key,
        )
        actual_id = self.db.enqueue_task(candidate)
        return actual_id, (actual_id == candidate.queue_id)

    def lease(self, *, worker_id: str, target_env: str = "cloud", queue_lane: str | None = None) -> QueuedTask | None:
        return self.db.lease_next_task(
            worker_id=worker_id,
            target_env=target_env,
            lease_expires_at=self._expiry_iso(),
            queue_lane=queue_lane,
        )

    def checkpoint(
        self,
        queue_id: str,
        state: dict[str, Any],
        *,
        fencing_token: int | None = None,
        worker_id: str | None = None,
    ) -> None:
        self.db.update_queued_task_checkpoint(
            queue_id,
            state,
            self._expiry_iso(),
            fencing_token=fencing_token,
            worker_id=worker_id,
        )

    def heartbeat(self, qtask: QueuedTask, state: dict[str, Any] | None = None) -> None:
        """Renew task lease & worker heartbeat using the task's active fencing token."""
        if qtask.lease_owner:
            self.db.heartbeat_worker(qtask.lease_owner, status="busy", active_task_id=qtask.queue_id)
        self.db.update_queued_task_checkpoint(
            qtask.queue_id,
            state if state is not None else qtask.checkpoint,
            self._expiry_iso(),
            fencing_token=qtask.fencing_token,
            worker_id=qtask.lease_owner,
        )

    def complete(
        self,
        queue_id: str,
        result: dict[str, Any],
        *,
        fencing_token: int | None = None,
        worker_id: str | None = None,
    ) -> None:
        self.db.complete_queued_task(
            queue_id,
            result,
            fencing_token=fencing_token,
            worker_id=worker_id,
        )

    def fail(
        self,
        qtask: QueuedTask,
        error_info: str,
        *,
        needs_reconciliation: bool = False,
    ) -> None:
        requeue = qtask.attempt < qtask.max_attempts
        self.db.fail_queued_task(
            qtask.queue_id,
            error_info,
            requeue=requeue,
            fencing_token=qtask.fencing_token if qtask.fencing_token else None,
            worker_id=qtask.lease_owner,
            needs_reconciliation=needs_reconciliation,
        )

    def sweep_expired_leases(self) -> dict[str, list[str]]:
        return self.db.sweep_expired_leases()

    def list_needs_reconciliation(self) -> list[QueuedTask]:
        return self.db.list_queued_tasks(status="needs_reconciliation")

    def reconcile_external_action(
        self,
        queue_id: str,
        *,
        confirmed_completed: bool,
        confirmation_ref: str = "",
        actor: str = "human_owner",
    ) -> QueuedTask:
        return self.db.reconcile_queued_task(
            queue_id,
            confirmed_completed=confirmed_completed,
            confirmation_ref=confirmation_ref,
            actor=actor,
        )
