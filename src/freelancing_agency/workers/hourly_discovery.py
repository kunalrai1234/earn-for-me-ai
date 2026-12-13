"""Scheduled job discovery and verification worker synchronized via shared interval slot keys."""

from __future__ import annotations

import uuid
from typing import Any

from ..agents.base import AgentContext
from ..orchestrator.manager import MainManagerAgent
from ..orchestrator.task_queue import PersistentTaskQueue


class HourlyDiscoveryWorker:
    """Runs scheduled job hunting, platform verification, and daily reporting without duplicate slots."""

    def __init__(self, ctx: AgentContext) -> None:
        self.ctx = ctx
        self.manager = MainManagerAgent(ctx)
        self.queue = PersistentTaskQueue(ctx.db, lease_seconds=ctx.config.task_lease_seconds)

    def run_cycle(
        self, *, include_sandbox_samples: bool = False, enforce_slot_dedup: bool = True
    ) -> dict[str, Any]:
        self.ctx.run_id = self.ctx.run_id or f"discovery_{uuid.uuid4().hex[:8]}"
        if enforce_slot_dedup:
            slot_qid, created = self.queue.enqueue_discovery_slot(
                target_env=self.ctx.config.worker_environment,
                interval_seconds=self.ctx.config.scheduled_discovery_interval_seconds,
            )
            if not created:
                return {"status": "skipped_duplicate_interval", "queue_id": slot_qid}
        return self.manager.start_earning(include_sandbox_samples=include_sandbox_samples)
