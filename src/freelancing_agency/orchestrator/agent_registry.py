"""Agent Registry managing all registered specialized agents."""

from __future__ import annotations

from typing import Iterable

from ..agents.base import BaseAgent


class AgentRegistry:
    """Central registry of specialized agents by unique agent name."""

    def __init__(self) -> None:
        self._agents: dict[str, BaseAgent] = {}

    def register(self, agent: BaseAgent) -> None:
        self._agents[agent.name] = agent

    def get(self, agent_name: str) -> BaseAgent:
        if agent_name not in self._agents:
            raise KeyError(f"Agent '{agent_name}' is not registered in AgentRegistry.")
        return self._agents[agent_name]

    def list_names(self) -> list[str]:
        return list(self._agents.keys())

    def all(self) -> Iterable[BaseAgent]:
        return self._agents.values()
