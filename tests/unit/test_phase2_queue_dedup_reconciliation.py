"""Phase 2 tests: deterministic job fingerprints, simultaneous worker claims, fencing tokens, 30-min slot keys, and crash reconciliation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from freelancing_agency.config import AgencyConfig
from freelancing_agency.database import DatabaseManager, StaleFencingTokenError
from freelancing_agency.database.schemas import (
    JobPosting,
    Platform,
    QueuedTask,
    Transaction,
    WorkerRegistration,
)
from freelancing_agency.main import build_context
from freelancing_agency.orchestrator import (
    PersistentTaskQueue,
    compute_action_idempotency_key,
    compute_discovery_schedule_key,
    compute_job_fingerprint,
)
from freelancing_agency.workers.hourly_discovery import HourlyDiscoveryWorker


def _cfg(tmp_path: Path) -> AgencyConfig:
    data_dir = tmp_path / "data"
    return AgencyConfig(
        project_root=Path(__file__).resolve().parents[2],
        data_dir=data_dir,
        db_path=data_dir / "phase2.db",
        deliverables_dir=data_dir / "deliverables",
        browser_profiles_dir=data_dir / "browser_profiles",
        skills_library_dir=data_dir / "skills",
    )


def test_deterministic_job_fingerprint_and_payment_dedup(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    db = DatabaseManager(cfg.db_path)
    plat_id = db.upsert_platform(Platform(name="Contra", url="https://contra.com"))

    job_a = JobPosting(
        platform_id=plat_id,
        platform_name="Contra",
        external_job_id="ext_101",
        title="Excel Sales Dashboard Cleanup",
        description="Clean workbook and build monthly pivot.",
        client_name="Acme Corp",
        url="https://contra.com/jobs/excel-cleanup?utm_source=feed",
    )
    job_b_retracked = JobPosting(
        platform_id=plat_id,
        platform_name="contra",
        external_job_id="ext_101_alias",
        title="  Excel   Sales Dashboard Cleanup ",
        description="Clean workbook and build monthly pivot.",
        client_name="acme corp",
        url="https://contra.com/jobs/excel-cleanup/?ref=email",
    )
    fp_a = compute_job_fingerprint(
        platform_name=job_a.platform_name,
        title=job_a.title,
        client_name=job_a.client_name,
        url=job_a.url,
    )
    fp_b = compute_job_fingerprint(
        platform_name=job_b_retracked.platform_name,
        title=job_b_retracked.title,
        client_name=job_b_retracked.client_name,
        url=job_b_retracked.url,
    )
    assert fp_a == fp_b

    jid1, created1 = db.upsert_job(job_a)
    jid2, created2 = db.upsert_job(job_b_retracked)
    assert created1 is True
    assert created2 is False
    assert jid1 == jid2
    assert len(db.list_jobs()) == 1

    # Payment confirmation idempotency
    tx = Transaction(
        tx_type="earning",
        amount_usd=120.0,
        description="Escrow payout",
        platform_confirmation_id="PAY-CONTRA-889",
        approval_status="approved",
        confirmed=True,
    )
    t1 = db.record_transaction(tx)
    t2 = db.record_transaction(tx)
    assert t1 == t2
    assert len(db.list_transactions()) == 1


def test_discovery_interval_slot_deduplication(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    queue = PersistentTaskQueue(ctx.db, lease_seconds=60)

    t1 = datetime(2025, 1, 15, 13, 5, tzinfo=timezone.utc)
    t2 = datetime(2025, 1, 15, 13, 25, tzinfo=timezone.utc)  # Same 30-min bucket
    t3 = datetime(2025, 1, 15, 13, 31, tzinfo=timezone.utc)  # Next 30-min bucket

    assert compute_discovery_schedule_key(1800.0, t1) == compute_discovery_schedule_key(1800.0, t2)
    assert compute_discovery_schedule_key(1800.0, t1) != compute_discovery_schedule_key(1800.0, t3)

    q1, c1 = queue.enqueue_discovery_slot(target_env="cloud", interval_seconds=1800.0, when=t1)
    q2, c2 = queue.enqueue_discovery_slot(target_env="cloud", interval_seconds=1800.0, when=t2)
    assert c1 is True
    assert c2 is False
    assert q1 == q2

    # Concurrent calls on HourlyDiscoveryWorker in live slot share dedup protection
    worker = HourlyDiscoveryWorker(ctx)
    first_run = worker.run_cycle(include_sandbox_samples=False, enforce_slot_dedup=True)
    second_run = worker.run_cycle(include_sandbox_samples=False, enforce_slot_dedup=True)
    assert "run_id" in first_run
    assert second_run["status"] == "skipped_duplicate_interval"


def test_simultaneous_workers_claim_task_only_once(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    db = DatabaseManager(cfg.db_path)
    queue = PersistentTaskQueue(db, lease_seconds=120)

    idem = compute_action_idempotency_key("project", 42, "execute_excel")
    t1 = queue.enqueue(
        task_type="execute_excel_cleanup",
        assigned_agent="WorkExecutionAgent",
        target_env="cloud",
        idempotency_key=idem,
    )
    t2 = queue.enqueue(
        task_type="execute_excel_cleanup",
        assigned_agent="WorkExecutionAgent",
        target_env="cloud",
        idempotency_key=idem,
    )
    assert t1.queue_id == t2.queue_id
    assert len(db.list_queued_tasks()) == 1

    def _try_claim(worker_num: int) -> str | None:
        q = PersistentTaskQueue(db, lease_seconds=120)
        claimed = q.lease(worker_id=f"worker_{worker_num}", target_env="cloud")
        return claimed.queue_id if claimed else None

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_try_claim, range(6)))

    winners = [r for r in results if r is not None]
    assert len(winners) == 1
    assert winners[0] == t1.queue_id
    active_leases = db.list_task_leases(active_only=True)
    assert len(active_leases) == 1
    assert active_leases[0]["fencing_token"] == 1


def test_stale_fencing_token_rejected_after_lease_reclaim(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    db = DatabaseManager(cfg.db_path)
    db.register_worker(WorkerRegistration(worker_id="w_old", worker_name="Old", environment="cloud"))
    db.register_worker(WorkerRegistration(worker_id="w_new", worker_name="New", environment="cloud"))

    queue = PersistentTaskQueue(db, lease_seconds=120)
    queued = queue.enqueue(task_type="data_cleaning", assigned_agent="WorkExecutionAgent", target_env="cloud")

    first_claim = queue.lease(worker_id="w_old", target_env="cloud")
    assert first_claim is not None
    assert first_claim.fencing_token == 1

    # Simulate lease expiration while w_old is stalled
    past_iso = (datetime.now(timezone.utc) - timedelta(seconds=300)).isoformat()
    with db.connect() as conn:
        conn.execute("UPDATE task_queue SET lease_expires_at = ? WHERE queue_id = ?", (past_iso, queued.queue_id))

    # w_new reclaims expired safe task with bumped fencing_token = 2
    second_claim = queue.lease(worker_id="w_new", target_env="cloud")
    assert second_claim is not None
    assert second_claim.fencing_token == 2
    assert second_claim.lease_owner == "w_new"

    # Zombie w_old trying to checkpoint or complete with stale fencing_token=1 MUST fail
    with pytest.raises(StaleFencingTokenError):
        queue.checkpoint(queued.queue_id, {"step": 1}, fencing_token=1, worker_id="w_old")
    with pytest.raises(StaleFencingTokenError):
        queue.complete(queued.queue_id, {"ok": True}, fencing_token=1, worker_id="w_old")

    # Active owner w_new with fencing_token=2 succeeds
    queue.heartbeat(second_claim, state={"step": 2})
    queue.complete(queued.queue_id, {"ok": True}, fencing_token=2, worker_id="w_new")
    completed = db.list_queued_tasks(status="completed")
    assert len(completed) == 1


def test_external_action_crash_reconciles_instead_of_duplicate_bid(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    db = DatabaseManager(cfg.db_path)
    queue = PersistentTaskQueue(db, lease_seconds=60)

    bid_task = queue.enqueue(
        task_type="submit_bid",
        assigned_agent="ProposalAgent",
        target_env="local",
        payload={"proposal_id": 77},
        idempotency_key=compute_action_idempotency_key("bid", 77, "submit"),
    )
    claimed = queue.lease(worker_id="win_laptop", target_env="local")
    assert claimed is not None

    # Simulate worker crash mid-submission (lease expires)
    past_iso = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
    with db.connect() as conn:
        conn.execute("UPDATE task_queue SET lease_expires_at = ? WHERE queue_id = ?", (past_iso, bid_task.queue_id))

    sweep = queue.sweep_expired_leases()
    assert bid_task.queue_id in sweep["reconciled"]
    assert sweep["requeued"] == []

    # Second worker MUST NOT pick it up while reconciliation is pending
    assert queue.lease(worker_id="win_laptop_2", target_env="local") is None
    assert len(queue.list_needs_reconciliation()) == 1

    # Reconcile as confirmed submitted on platform -> marked completed with confirmation ref (zero duplicate bid!)
    reconciled = queue.reconcile_external_action(
        bid_task.queue_id,
        confirmed_completed=True,
        confirmation_ref="PLATFORM-BID-9921",
    )
    assert reconciled.status == "completed"
    assert reconciled.result["confirmation_ref"] == "PLATFORM-BID-9921"
