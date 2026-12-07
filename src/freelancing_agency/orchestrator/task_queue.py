"""Persistent distributed task queue with lease locking and crash recovery."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from ..database.repositories import DatabaseManager
from ..database.schemas import QueuedTask


class PersistentTaskQueue:
    """SQL-backed queue preventing duplicate execution and supporting lease recovery."""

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
    ) -> QueuedTask:
        qtask = QueuedTask(
            task_type=task_type,
            queue_lane=queue_lane,
            priority=priority,
            target_env=target_env,
            assigned_agent=assigned_agent,
            payload=payload or {},
            max_attempts=max_attempts,
        )
        self.db.enqueue_task(qtask)
        return qtask

    def lease(self, *, worker_id: str, target_env: str = "cloud", queue_lane: str | None = None) -> QueuedTask | None:
        return self.db.lease_next_task(
            worker_id=worker_id,
            target_env=target_env,
            lease_expires_at=self._expiry_iso(),
            queue_lane=queue_lane,
        )

    def checkpoint(self, queue_id: str, state: dict[str, Any]) -> None:
        self.db.update_queued_task_checkpoint(queue_id, state, self._expiry_iso())

    def complete(self, queue_id: str, result: dict[str, Any]) -> None:
        self.db.complete_queued_task(queue_id, result)

    def fail(self, qtask: QueuedTask, error_info: str) -> None:
        requeue = qtask.attempt < qtask.max_attempts
        self.db.fail_queued_task(qtask.queue_id, error_info, requeue=requeue)
