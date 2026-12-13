"""Orchestration package: manager, agent registry, task router, task queue, and state machine."""

from .agent_registry import AgentRegistry
from .control_plane import ControlPlane, ControlPlaneAuthorityError
from .dedup import (
    compute_action_idempotency_key,
    compute_discovery_schedule_key,
    compute_job_fingerprint,
    is_external_mutating_action,
)
from .manager import MainManagerAgent, OrchestratorManager
from .state_machine import InvalidStateTransitionError, StateMachine
from .task_queue import PersistentTaskQueue
from .task_router import TaskRouter

__all__ = [
    "AgentRegistry",
    "ControlPlane",
    "ControlPlaneAuthorityError",
    "MainManagerAgent",
    "OrchestratorManager",
    "InvalidStateTransitionError",
    "StateMachine",
    "PersistentTaskQueue",
    "TaskRouter",
    "compute_action_idempotency_key",
    "compute_discovery_schedule_key",
    "compute_job_fingerprint",
    "is_external_mutating_action",
]
