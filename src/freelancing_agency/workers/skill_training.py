"""Background skill discovery, building, and validation training worker."""

from __future__ import annotations

import uuid
from typing import Any

from ..agents.base import AgentContext
from ..orchestrator.manager import MainManagerAgent


class SkillTrainingWorker:
    """Runs autonomous skill gap discovery, Python skill generation, and benchmark validation."""

    def __init__(self, ctx: AgentContext) -> None:
        self.ctx = ctx
        self.manager = MainManagerAgent(ctx)

    def run_cycle(self, *, categories: list[str] | None = None, max_skills: int = 2) -> dict[str, Any]:
        run_id = self.ctx.run_id or f"skill_train_{uuid.uuid4().hex[:8]}"
        return self.manager.learn_skills(run_id, categories=categories, max_skills=max_skills)
