"""24/7 Cloud Project Execution Worker with queue leasing, checkpoints, and crash recovery."""

from __future__ import annotations

import signal
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..agents.base import AgentContext
from ..cost_control import CostController
from ..database.schemas import QueuedTask, WorkerCheckpoint
from ..integrations.storage import build_storage_backend
from ..orchestrator.manager import MainManagerAgent
from ..orchestrator.task_queue import PersistentTaskQueue
from ..security import BudgetLimitExceededError


class ProjectExecutionWorker:
    """Autonomous 24/7 cloud worker coordinating MainManagerAgent and queue recovery."""

    def __init__(self, ctx: AgentContext, *, worker_id: str | None = None) -> None:
        self.ctx = ctx
        self.worker_id = worker_id or f"cloud_worker_{uuid.uuid4().hex[:8]}"
        self.manager = MainManagerAgent(ctx)
        self.queue = PersistentTaskQueue(ctx.db, lease_seconds=ctx.config.task_lease_seconds)
        self.cost = CostController(ctx.config, ctx.db)
        self.storage = build_storage_backend(ctx.config)
        self._stop_requested = False
        self._last_discovery_ts = 0.0

    def request_shutdown(self) -> None:
        self._stop_requested = True

    def _save_heartbeat(self, status: str, last_task_id: str = "", state: dict[str, Any] | None = None) -> None:
        self.ctx.db.save_worker_checkpoint(
            WorkerCheckpoint(
                worker_id=self.worker_id,
                run_id=self.ctx.run_id or self.worker_id,
                last_task_id=last_task_id,
                state=state or {},
                status=status,
            )
        )

    def _execute_queued_task(self, qtask: QueuedTask) -> dict[str, Any]:
        self.queue.checkpoint(qtask.queue_id, {"stage": "starting", "agent": qtask.assigned_agent})

        if qtask.task_type == "start_earning":
            res = self.manager.start_earning(**qtask.payload)
        elif qtask.task_type == "learn_skills":
            res = self.manager.learn_skills(self.ctx.run_id or qtask.queue_id, **qtask.payload)
        elif qtask.task_type == "execute_project":
            proj_id = int(qtask.payload["project_id"])
            res = self.manager.execute_project_with_qa_loop(
                self.ctx.run_id or qtask.queue_id,
                proj_id,
                skill_ids=qtask.payload.get("skill_ids"),
            )
            proj = self.ctx.db.get_project(proj_id)
            if proj and proj.deliverable_path:
                deliv = Path(proj.deliverable_path)
                if deliv.exists():
                    uri = self.storage.upload_file(deliv, f"projects/{proj_id}/{deliv.name}")
                    res["cloud_storage_uri"] = uri
        else:
            _, msg = self.manager.router.dispatch(
                run_id=self.ctx.run_id or qtask.queue_id,
                assigned_agent=qtask.assigned_agent,
                action=qtask.task_type,
                input_data=qtask.payload,
                expected_output=f"Completed {qtask.task_type}",
            )
            res = msg.payload

        self.queue.checkpoint(qtask.queue_id, {"stage": "completed"})
        return res

    def run_once(self, *, run_scheduled_discovery: bool = True) -> dict[str, Any]:
        if self._stop_requested:
            self._save_heartbeat("stopped_gracefully")
            return {"status": "stopped"}

        if self.manager.is_paused():
            self._save_heartbeat("paused")
            return {"status": "paused"}

        qtask = self.queue.lease(worker_id=self.worker_id, target_env="cloud")
        if qtask is not None:
            self._save_heartbeat("processing", last_task_id=qtask.queue_id)
            try:
                result = self._execute_queued_task(qtask)
                self.queue.complete(qtask.queue_id, result)
                self.cost.record_usage(
                    category="cloud_compute",
                    provider="cloud_run_worker",
                    units=1.0,
                    unit_type="task_cycle",
                    unit_cost_usd=0.0005,
                    details={"queue_id": qtask.queue_id, "task_type": qtask.task_type},
                )
                self._save_heartbeat("idle", last_task_id=qtask.queue_id, state={"last_result": "success"})
                return {"status": "task_completed", "queue_id": qtask.queue_id, "result": result}
            except BudgetLimitExceededError as exc:
                self.queue.fail(qtask, str(exc))
                self._save_heartbeat("budget_halted", last_task_id=qtask.queue_id)
                return {"status": "budget_halted", "error": str(exc)}
            except Exception as exc:
                self.queue.fail(qtask, f"{type(exc).__name__}: {exc}")
                self._save_heartbeat("error_recovered", last_task_id=qtask.queue_id)
                return {"status": "task_failed", "queue_id": qtask.queue_id, "error": str(exc)}

        now_ts = time.time()
        if run_scheduled_discovery and (now_ts - self._last_discovery_ts) >= self.ctx.config.scheduled_discovery_interval_seconds:
            try:
                self.cost.assert_within_budget(essential=False)
                self._last_discovery_ts = now_ts
                summary = self.manager.start_earning()
                self._save_heartbeat("idle", state={"last_scheduled_scan": datetime.now(timezone.utc).isoformat()})
                return {"status": "scheduled_scan_completed", "run_id": summary["run_id"]}
            except BudgetLimitExceededError as exc:
                self._save_heartbeat("budget_halted")
                return {"status": "budget_halted", "error": str(exc)}

        self._save_heartbeat("idle")
        return {"status": "idle"}

    def run_forever(self) -> None:  # pragma: no cover
        def _handle_sig(_signum: int, _frame: Any) -> None:
            self.request_shutdown()

        for sig_name in ("SIGINT", "SIGTERM"):
            sig = getattr(signal, sig_name, None)
            if sig is not None:
                try:
                    signal.signal(sig, _handle_sig)
                except Exception:
                    pass

        self._save_heartbeat("started")
        while not self._stop_requested:
            self.run_once(run_scheduled_discovery=True)
            time.sleep(self.ctx.config.cloud_poll_interval_seconds)
        self._save_heartbeat("stopped_gracefully")


CloudWorker = ProjectExecutionWorker
