"""Base agent interface and shared AgentContext."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..config import AgencyConfig
from ..database.repositories import DatabaseManager
from ..database.schemas import AgentMessage, AgentTask
from ..integrations.gemini import GeminiClient
from ..security import SecretStore


class TransientAgentError(RuntimeError):
    """Error eligible for automatic retry by TaskRouter."""


@dataclass
class AgentContext:
    config: AgencyConfig
    db: DatabaseManager
    gemini: GeminiClient
    secrets: SecretStore
    run_id: str = ""
    ai_gateway: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)


class BaseAgent(ABC):
    """Strict interface implemented by all specialized agents."""

    name: str = "BaseAgent"

    def __init__(self, ctx: AgentContext) -> None:
        self.ctx = ctx

    @abstractmethod
    def handle_task(self, task: AgentTask) -> AgentMessage:
        """Process a structured AgentTask and return a structured AgentMessage."""

    def reply(
        self,
        task: AgentTask,
        *,
        payload: dict[str, Any],
        message_type: str = "task_result",
        recipient: str = "MainManagerAgent",
    ) -> AgentMessage:
        return AgentMessage(
            run_id=task.run_id,
            task_id=task.task_id,
            sender_agent=self.name,
            recipient_agent=recipient,
            message_type=message_type,
            payload=payload,
        )
