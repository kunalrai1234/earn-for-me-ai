"""Scheduled hourly job discovery and verification worker."""

from __future__ import annotations

import uuid
from typing import Any

from ..agents.base import AgentContext
from ..orchestrator.manager import MainManagerAgent


class HourlyDiscoveryWorker:
    """Runs scheduled job hunting, platform verification, and daily reporting."""

    def __init__(self, ctx: AgentContext) -> None:
        self.ctx = ctx
        self.manager = MainManagerAgent(ctx)

    def run_cycle(self, *, include_sandbox_samples: bool = False) -> dict[str, Any]:
        self.ctx.run_id = self.ctx.run_id or f"hourly_{uuid.uuid4().hex[:8]}"
        return self.manager.start_earning(include_sandbox_samples=include_sandbox_samples)
