"""Task Router: dispatches structured AgentTasks to registered agents with retries & SQLite state."""

from __future__ import annotations

import time
from typing import Any

from ..agents.base import AgentContext, TransientAgentError
from ..database.schemas import AgentMessage, AgentTask, ApprovalStatus, TaskStatus
from .agent_registry import AgentRegistry
from .state_machine import StateMachine


class TaskRouter:
    """Routes tasks between the Manager and subordinate agents with persistent audit & retries."""

    def __init__(self, ctx: AgentContext, registry: AgentRegistry) -> None:
        self.ctx = ctx
        self.registry = registry

    def dispatch(
        self,
        *,
        run_id: str,
        assigned_agent: str,
        action: str,
        input_data: dict[str, Any] | None = None,
        expected_output: str = "",
        sender_agent: str = "MainManagerAgent",
        message_type: str = "task_assignment",
        approval_status: str = ApprovalStatus.NOT_REQUIRED.value,
        idempotency_key: str | None = None,
    ) -> tuple[AgentTask, AgentMessage]:
        if idempotency_key:
            existing = self.ctx.db.get_task_by_idempotency_key(idempotency_key)
            if existing is not None and existing.status in (
                TaskStatus.COMPLETED.value,
                TaskStatus.AWAITING_APPROVAL.value,
            ):
                cached_msg = AgentMessage(
                    run_id=existing.run_id,
                    task_id=existing.task_id,
                    sender_agent=existing.assigned_agent,
                    recipient_agent=sender_agent,
                    message_type="task_result",
                    payload={**existing.output_data, "idempotent_replay": True},
                )
                return existing, cached_msg

        agent = self.registry.get(assigned_agent)
        task = AgentTask(
            run_id=run_id,
            assigned_agent=assigned_agent,
            action=action,
            input_data=input_data or {},
            expected_output=expected_output,
            status=TaskStatus.QUEUED.value,
            approval_status=approval_status,
            idempotency_key=idempotency_key,
        )
        self.ctx.db.create_task(task)
        self.ctx.db.record_agent_message(
            AgentMessage(
                run_id=run_id,
                task_id=task.task_id,
                sender_agent=sender_agent,
                recipient_agent=assigned_agent,
                message_type=message_type,
                payload={"action": action, "input_data": task.input_data, "expected_output": expected_output},
            )
        )

        max_attempts = max(1, self.ctx.config.max_retries)
        for attempt in range(1, max_attempts + 1):
            StateMachine.assert_task_transition(task.status, TaskStatus.RUNNING.value)
            task.attempt = attempt
            task.status = TaskStatus.RUNNING.value
            self.ctx.db.update_task(task.task_id, status=task.status, attempt=attempt)
            try:
                reply_msg = agent.handle_task(task)
                if reply_msg.message_type == "approval_request":
                    next_status = TaskStatus.AWAITING_APPROVAL.value
                    task.approval_status = ApprovalStatus.PENDING.value
                elif not reply_msg.payload.get("success", True):
                    next_status = TaskStatus.FAILED.value
                    task.error_info = str(reply_msg.payload.get("error", ""))
                else:
                    next_status = TaskStatus.COMPLETED.value

                StateMachine.assert_task_transition(task.status, next_status)
                task.status = next_status
                task.output_data = reply_msg.payload
                self.ctx.db.update_task(
                    task.task_id,
                    status=task.status,
                    error_info=task.error_info,
                    approval_status=task.approval_status,
                    output_data=task.output_data,
                    attempt=attempt,
                )
                self.ctx.db.record_agent_message(reply_msg)
                self.ctx.db.record_task_history(
                    task_id=task.task_id,
                    run_id=run_id,
                    agent_name=assigned_agent,
                    action=action,
                    status=task.status,
                    summary=str(reply_msg.payload.get("message", "")),
                    error_info=task.error_info,
                )
                return task, reply_msg

            except Exception as exc:
                err_str = f"{type(exc).__name__}: {exc}"
                should_retry = isinstance(exc, (TransientAgentError, TimeoutError, ConnectionError))
                if should_retry and attempt < max_attempts:
                    StateMachine.assert_task_transition(task.status, TaskStatus.RETRYING.value)
                    task.status = TaskStatus.RETRYING.value
                    task.error_info = err_str
                    self.ctx.db.update_task(
                        task.task_id, status=task.status, error_info=err_str, attempt=attempt
                    )
                    time.sleep(self.ctx.config.retry_base_delay_seconds * (2 ** (attempt - 1)))
                    continue

                StateMachine.assert_task_transition(task.status, TaskStatus.FAILED.value)
                task.status = TaskStatus.FAILED.value
                task.error_info = err_str
                task.output_data = {"success": False, "error": err_str}
                self.ctx.db.update_task(
                    task.task_id,
                    status=task.status,
                    error_info=err_str,
                    output_data=task.output_data,
                    attempt=attempt,
                )
                fail_msg = AgentMessage(
                    run_id=run_id,
                    task_id=task.task_id,
                    sender_agent=assigned_agent,
                    recipient_agent=sender_agent,
                    message_type="task_result",
                    payload={"success": False, "error": err_str},
                )
                self.ctx.db.record_agent_message(fail_msg)
                self.ctx.db.record_task_history(
                    task_id=task.task_id,
                    run_id=run_id,
                    agent_name=assigned_agent,
                    action=action,
                    status=task.status,
                    summary="Task failed",
                    error_info=err_str,
                )
                return task, fail_msg

        raise RuntimeError("Unexpected retry loop termination")
