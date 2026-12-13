"""Secure remote browser task coordinator and local laptop browser worker (WAITING_FOR_LOCAL_WORKER)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from ..config import AgencyConfig
from ..database.repositories import DatabaseManager
from ..database.schemas import QueuedTask, WorkerRegistration, utc_now_iso
from ..orchestrator.task_queue import PersistentTaskQueue
from .controller import BrowserController
from .security_shield import assert_no_cookie_export


WAITING_FOR_LOCAL_WORKER = "WAITING_FOR_LOCAL_WORKER"


class RemoteBrowserTaskCoordinator:
    """Schedules browser tasks from Cloud Control Plane without exposing local Chrome to internet."""

    def __init__(self, config: AgencyConfig, db: DatabaseManager) -> None:
        self.config = config
        self.db = db
        self.queue = PersistentTaskQueue(db, lease_seconds=config.task_lease_seconds)

    def has_online_local_worker(self, *, max_stale_seconds: int = 180) -> bool:
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=max_stale_seconds)).isoformat()
        workers = self.db.list_workers(environment="windows_local")
        return any(
            w.status in ("idle", "busy") and w.last_heartbeat >= cutoff
            for w in workers
        )

    def dispatch_browser_task(
        self,
        *,
        action_name: str,
        platform_name: str,
        target_url: str,
        payload: dict[str, Any],
        approval_id: int | None = None,
        approval_entity_type: str | None = None,
        approval_entity_id: str | int | None = None,
        approval_action: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Queue a local browser operation; mark WAITING_FOR_LOCAL_WORKER if laptop is offline."""
        assert_no_cookie_export(payload)
        qtask = self.queue.enqueue(
            task_type=f"browser_{action_name}",
            assigned_agent="AccountManagementAgent",
            target_env="local",
            queue_lane="browser_actions",
            priority=2,
            idempotency_key=idempotency_key,
            payload={
                "action_name": action_name,
                "platform_name": platform_name,
                "target_url": target_url,
                "payload": payload,
                "approval_id": approval_id,
                "approval_entity_type": approval_entity_type,
                "approval_entity_id": approval_entity_id,
                "approval_action": approval_action,
            },
        )
        local_online = self.has_online_local_worker()
        if not local_online:
            with self.db.connect() as conn:
                conn.execute(
                    "UPDATE task_queue SET error_info = ?, updated_at = ? WHERE queue_id = ?",
                    (WAITING_FOR_LOCAL_WORKER, utc_now_iso(), qtask.queue_id),
                )
        return {
            "queue_id": qtask.queue_id,
            "target_env": "local",
            "local_worker_online": local_online,
            "dispatch_status": "queued_for_local_worker" if local_online else WAITING_FOR_LOCAL_WORKER,
        }


class LocalBrowserWorker:
    """Outbound-polling laptop worker executing queued browser actions locally with ToS & approval validation."""

    def __init__(
        self,
        config: AgencyConfig,
        db: DatabaseManager,
        *,
        worker_id: str = "win_local_browser_worker",
        controller: BrowserController | None = None,
    ) -> None:
        self.config = config
        self.db = db
        self.worker_id = worker_id
        self.queue = PersistentTaskQueue(db, lease_seconds=config.task_lease_seconds)
        self.controller = controller or BrowserController(config, db)

    def register_and_heartbeat(self, *, status: str = "idle") -> WorkerRegistration:
        return self.db.register_worker(
            WorkerRegistration(
                worker_id=self.worker_id,
                worker_name="Windows Local Browser Worker",
                environment="windows_local",
                capabilities=["chrome_mcp", "playwright_cdp", "manual_handoff"],
                status=status,
            )
        )

    def run_once(self) -> dict[str, Any]:
        """Claim one local browser task via outbound lease and execute through BrowserController."""
        self.register_and_heartbeat(status="idle")
        qtask: QueuedTask | None = self.queue.lease(
            worker_id=self.worker_id, target_env="local", queue_lane="browser_actions"
        )
        if qtask is None:
            return {"status": "idle"}

        p = qtask.payload
        try:
            result = self.controller.execute_permitted_action(
                action_name=str(p["action_name"]),
                platform_name=str(p["platform_name"]),
                target_url=str(p["target_url"]),
                payload=dict(p.get("payload") or {}),
                approval_id=p.get("approval_id"),
                approval_entity_type=p.get("approval_entity_type"),
                approval_entity_id=p.get("approval_entity_id"),
                approval_action=p.get("approval_action"),
                page_text=str(p.get("page_text", "")),
            )
            self.queue.complete(
                qtask.queue_id,
                result,
                fencing_token=qtask.fencing_token,
                worker_id=self.worker_id,
            )
            self.register_and_heartbeat(status="idle")
            return {"status": "completed", "queue_id": qtask.queue_id, "result": result}
        except Exception as exc:
            self.queue.fail(qtask, f"{type(exc).__name__}: {exc}", needs_reconciliation=True)
            self.register_and_heartbeat(status="idle")
            return {"status": "failed", "queue_id": qtask.queue_id, "error": str(exc)}


def main() -> int:  # pragma: no cover
    from ..database.repositories import DatabaseManager as _DB

    cfg = AgencyConfig.from_env()
    db = _DB(cfg.db_path, database_url=cfg.database_url)
    worker = LocalBrowserWorker(cfg, db)
    res = worker.run_once()
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
