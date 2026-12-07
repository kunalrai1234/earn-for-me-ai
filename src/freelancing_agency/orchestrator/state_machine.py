"""Strict lifecycle state machine for tasks, proposals, projects, and skills."""

from __future__ import annotations


class InvalidStateTransitionError(RuntimeError):
    """Raised when attempting an illegal workflow state transition."""


TASK_TRANSITIONS: dict[str, set[str]] = {
    "queued": {"running", "failed"},
    "running": {"retrying", "awaiting_approval", "completed", "failed"},
    "retrying": {"running", "failed"},
    "awaiting_approval": {"completed", "failed"},
    "completed": set(),
    "failed": {"queued"},
}

PROPOSAL_TRANSITIONS: dict[str, set[str]] = {
    "pending_approval": {"approved", "rejected"},
    "approved": {"submitted", "rejected"},
    "submitted": {"awarded", "declined"},
    "awarded": set(),
    "declined": set(),
    "rejected": set(),
}

PROJECT_TRANSITIONS: dict[str, set[str]] = {
    "awarded_pending_contract_approval": {"awarded_approved", "cancelled"},
    "awarded_approved": {"in_progress", "deliverable_ready_for_qa", "cancelled"},
    "in_progress": {"deliverable_ready_for_qa", "cancelled"},
    "deliverable_ready_for_qa": {"qa_passed_pending_submission_approval", "qa_failed_correction_requested"},
    "qa_failed_correction_requested": {"deliverable_ready_for_qa", "cancelled"},
    "qa_passed_pending_submission_approval": {"delivered_awaiting_acceptance", "completed"},
    "delivered_awaiting_acceptance": {"completed"},
    "completed": set(),
    "cancelled": set(),
}


class StateMachine:
    """Validates workflow transitions before committing state changes."""

    @staticmethod
    def assert_transition(transitions: dict[str, set[str]], current: str, target: str, entity: str) -> None:
        if current == target:
            return
        allowed = transitions.get(current, set())
        if target not in allowed:
            raise InvalidStateTransitionError(
                f"Illegal {entity} state transition: '{current}' -> '{target}' (allowed: {sorted(allowed)})."
            )

    @classmethod
    def assert_task_transition(cls, current: str, target: str) -> None:
        cls.assert_transition(TASK_TRANSITIONS, current, target, "task")

    @classmethod
    def assert_proposal_transition(cls, current: str, target: str) -> None:
        cls.assert_transition(PROPOSAL_TRANSITIONS, current, target, "proposal")

    @classmethod
    def assert_project_transition(cls, current: str, target: str) -> None:
        cls.assert_transition(PROJECT_TRANSITIONS, current, target, "project")
