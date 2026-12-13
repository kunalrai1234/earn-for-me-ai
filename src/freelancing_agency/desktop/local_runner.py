"""Local Windows Runner: standby startup, 30-min APScheduler, crash recovery & reconciliation."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from ..agents.base import AgentContext
from ..database.schemas import WorkerCheckpoint, utc_now_iso
from ..orchestrator.dedup import compute_discovery_schedule_key, is_external_mutating_action
from ..orchestrator.manager import MainManagerAgent
from ..orchestrator.task_queue import PersistentTaskQueue


class LocalAgencyRunner:
    """Manages local standby startup, 30-minute discovery schedule, and safe crash recovery."""

    def __init__(self, ctx: AgentContext, *, worker_id: str = "local_desktop_runner") -> None:
        self.ctx = ctx
        self.worker_id = worker_id
        self.manager = MainManagerAgent(ctx)
        self.queue = PersistentTaskQueue(ctx.db, lease_seconds=ctx.config.task_lease_seconds)
        self.scheduler = BackgroundScheduler(timezone="Asia/Kolkata")
        self._scheduler_started = False

    def reconcile_interrupted_tasks(self) -> dict[str, Any]:
        """Recover safely after shutdown/crash/disconnect without duplicating external submissions."""
        reconciled_ids: list[str] = []
        requeued_ids: list[str] = []
        now = utc_now_iso()

        with self.ctx.db.connect() as conn:
            interrupted_tasks = conn.execute(
                "SELECT task_id, action, status FROM tasks WHERE status IN ('running', 'retrying')"
            ).fetchall()
            for row in interrupted_tasks:
                tid = row["task_id"]
                if is_external_mutating_action(str(row["action"])):
                    # Uncertain external action: mark failed/needs reconciliation rather than retrying blindly
                    conn.execute(
                        """
                        UPDATE tasks SET status = 'failed',
                            error_info = 'Interrupted during external action; manual reconciliation required before retry.'
                        WHERE task_id = ?
                        """,
                        (tid,),
                    )
                    reconciled_ids.append(tid)
                else:
                    conn.execute(
                        "UPDATE tasks SET status = 'queued', error_info = 'Recovered after restart' WHERE task_id = ?",
                        (tid,),
                    )
                    requeued_ids.append(tid)

            # Reclaim any orphaned leased queue tasks cleanly via same reconciliation rules
            orphans = conn.execute(
                "SELECT queue_id, task_type FROM task_queue WHERE status = 'leased'"
            ).fetchall()
            for qrow in orphans:
                qid = qrow["queue_id"]
                if is_external_mutating_action(str(qrow["task_type"])):
                    conn.execute(
                        """
                        UPDATE task_queue
                        SET status = 'needs_reconciliation', lease_owner = NULL, lease_expires_at = NULL,
                            error_info = 'Interrupted during external action; reconcile before retry.',
                            updated_at = ?
                        WHERE queue_id = ?
                        """,
                        (now, qid),
                    )
                    reconciled_ids.append(qid)
                else:
                    conn.execute(
                        """
                        UPDATE task_queue
                        SET status = 'queued', lease_owner = NULL, lease_expires_at = NULL, updated_at = ?
                        WHERE queue_id = ?
                        """,
                        (now, qid),
                    )
                    requeued_ids.append(qid)
                conn.execute(
                    "UPDATE task_leases SET released_at = ? WHERE queue_id = ? AND released_at IS NULL",
                    (now, qid),
                )

        self.ctx.db.log_audit(
            "LocalAgencyRunner",
            "startup_recovery_reconciled",
            "system",
            details={"reconciled_external": reconciled_ids, "requeued_safe": requeued_ids},
        )
        return {"reconciled_external": reconciled_ids, "requeued_safe": requeued_ids}

    def start_standby(self) -> dict[str, Any]:
        """Initialize Main Manager in standby mode on startup unless auto-start-earning is explicitly enabled."""
        recovery = self.reconcile_interrupted_tasks()
        settings_raw = self.ctx.db.get_system_state("agency_settings_json", "{}") or "{}"
        settings = json.loads(settings_raw)
        auto_earn = bool(settings.get("auto_start_earning_on_boot", False))

        if auto_earn:
            self.ctx.db.set_system_state("paused", "false")
            self.ctx.db.set_system_state("agency_status", "running")
            self.save_checkpoint("running")
            return self.start_earning_schedule(run_immediately=True)

        self.ctx.db.set_system_state("paused", "true")
        self.ctx.db.set_system_state("agency_status", "standby")
        self.save_checkpoint("standby")
        return {
            "status": "standby",
            "recovery": recovery,
            "message": "Main Manager initialized in standby mode. Issue START EARNING to begin discovery.",
        }

    def run_30min_cycle(self, *, enforce_slot_dedup: bool = True) -> dict[str, Any]:
        """Execute scheduled 30-min job discovery, verification, proposals, work, and idle skill learning."""
        if self.manager.is_paused():
            self.save_checkpoint("paused")
            return {"status": "paused"}
        if enforce_slot_dedup:
            slot_qid, created = self.queue.enqueue_discovery_slot(
                target_env=self.ctx.config.worker_environment,
                interval_seconds=self.ctx.config.scheduled_discovery_interval_seconds,
            )
            if not created:
                return {"status": "skipped_duplicate_interval", "queue_id": slot_qid}
        summary = self.manager.start_earning(auto_learn_skills=not self.manager.has_urgent_client_work())
        self.save_checkpoint("running", last_task_id=summary["run_id"])
        return summary

    def start_earning_schedule(self, *, run_immediately: bool = True) -> dict[str, Any]:
        """Activate START EARNING: immediate first scan + repeat every 30 minutes."""
        self.ctx.db.set_system_state("paused", "false")
        self.ctx.db.set_system_state("agency_status", "running")

        if not self._scheduler_started:
            self.scheduler.add_job(
                self.run_30min_cycle,
                trigger=IntervalTrigger(minutes=30),
                id="discovery_30min_cycle",
                replace_existing=True,
                max_instances=1,
            )
            self.scheduler.start()
            self._scheduler_started = True

        first_result: dict[str, Any] = {}
        if run_immediately:
            first_result = self.run_30min_cycle()

        return {
            "status": "running",
            "schedule_interval_minutes": 30,
            "scheduler_jobs": [j.id for j in self.scheduler.get_jobs()],
            "first_scan": first_result,
        }

    def pause(self) -> dict[str, Any]:
        res = self.manager.execute_command("PAUSE")
        self.save_checkpoint("paused")
        return res

    def resume(self) -> dict[str, Any]:
        res = self.manager.execute_command("RESUME")
        self.save_checkpoint("running")
        return res

    def stop(self) -> dict[str, Any]:
        if self._scheduler_started and self.scheduler.running:
            self.scheduler.shutdown(wait=False)
            self._scheduler_started = False
        res = self.manager.execute_command("STOP EARNING")
        self.save_checkpoint("stopped")
        return res

    def save_checkpoint(self, status: str, last_task_id: str = "") -> None:
        self.ctx.db.save_worker_checkpoint(
            WorkerCheckpoint(
                worker_id=self.worker_id,
                run_id=self.ctx.run_id or self.worker_id,
                last_task_id=last_task_id,
                state={"agency_status": status, "saved_at": datetime.now(timezone.utc).isoformat()},
                status=status,
            )
        )
