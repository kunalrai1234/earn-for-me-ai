"""Phase 12 tests: Oracle Cloud Always Free ARM64/AMD64, Compose, systemd, reclamation & crash recovery."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from freelancing_agency.api.app import create_app
from freelancing_agency.config import AgencyConfig, ExecutionMode
from freelancing_agency.database.schemas import UserProfile
from freelancing_agency.main import build_context
from freelancing_agency.orchestrator.task_queue import PersistentTaskQueue
from freelancing_agency.workers.oracle_worker import (
    OraclePersistentWorker,
    detect_system_architecture,
    evaluate_oracle_always_free_profile,
)


def _cfg(tmp_path: Path, *, mode: str = ExecutionMode.HYBRID.value) -> AgencyConfig:
    data_dir = tmp_path / "data"
    deliverables = data_dir / "deliverables"
    profiles = data_dir / "browser_profiles"
    logs = tmp_path / "logs"
    for d in (data_dir, deliverables, profiles, logs):
        d.mkdir(parents=True, exist_ok=True)
    return AgencyConfig(
        project_root=Path(__file__).resolve().parents[2],
        data_dir=data_dir,
        db_path=data_dir / "agency.db",
        deliverables_dir=deliverables,
        browser_profiles_dir=profiles,
        logs_dir=logs,
        mock_mode=True,
        execution_mode=mode,
        worker_environment="oracle_free",
    )


def test_oracle_architecture_detection_and_always_free_shapes() -> None:
    assert detect_system_architecture("aarch64") == "arm64"
    assert detect_system_architecture("ARM64") == "arm64"
    assert detect_system_architecture("x86_64") == "amd64"
    assert detect_system_architecture("AMD64") == "amd64"

    arm_free = evaluate_oracle_always_free_profile(arch="aarch64", cpu_count=4, total_ram_mb=24576)
    assert arm_free["arch"] == "arm64"
    assert arm_free["recommended_shape"] == "VM.Standard.A1.Flex"
    assert arm_free["within_always_free_limits"] is True
    assert arm_free["requires_paid_approval"] is False
    assert arm_free["max_concurrent_tasks"] == 2
    assert arm_free["local_browser_on_oracle_allowed"] is False

    amd_free = evaluate_oracle_always_free_profile(arch="x86_64", cpu_count=1, total_ram_mb=1024)
    assert amd_free["arch"] == "amd64"
    assert amd_free["recommended_shape"] == "VM.Standard.E2.1.Micro"
    assert amd_free["within_always_free_limits"] is True
    assert amd_free["max_concurrent_tasks"] == 1

    paid_overage = evaluate_oracle_always_free_profile(arch="aarch64", cpu_count=8, total_ram_mb=32768)
    assert paid_overage["within_always_free_limits"] is False
    assert paid_overage["requires_paid_approval"] is True
    assert "VM.Standard.A1.Flex" in paid_overage["paid_risk_warning"]


def test_oracle_worker_lifecycle_reclamation_and_boot_reconciliation(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    ctx.db.save_user_profile(
        UserProfile(
            full_name="Oracle Free Operator",
            headline="Excel & Data Specialist",
            bio="Truthful freelance profile.",
            skills=["excel", "data_entry"],
            hourly_rate_usd=18.0,
        )
    )

    worker = OraclePersistentWorker(
        ctx,
        worker_id="oracle_arm64_test",
        resources_override={
            "arch": "arm64",
            "cpu_count": 4,
            "total_ram_mb": 24576,
            "free_disk_gb": 50.0,
            "os": "linux",
        },
    )
    reg = worker.register()
    assert reg.environment == "oracle_free"
    assert reg.arch == "arm64"

    # Discovery + execution cycle runs cleanly once and deduplicates slot cleanly
    cycle1 = worker.run_once(run_discovery_slot=True, include_sandbox_samples=True)
    assert cycle1["status"] == "completed"
    cycle2 = worker.run_once(run_discovery_slot=True, include_sandbox_samples=True)
    assert cycle2["discovery"]["status"] == "skipped_duplicate_interval"

    # Simulate an interrupted external bid before shutdown/reclamation
    q = PersistentTaskQueue(ctx.db, lease_seconds=5)
    qtask = q.enqueue(
        task_type="submit_proposal",
        assigned_agent="ProposalAgent",
        payload={"proposal_id": 99},
        target_env="cloud",
        idempotency_key="oracle_reclaim_ext_1",
    )
    qid = qtask.queue_id
    leased = q.lease(worker_id="previous_oracle_worker", target_env="cloud")
    assert leased is not None and leased.queue_id == qid
    q.checkpoint(qid, {"external_submitted_unconfirmed": True}, fencing_token=leased.fencing_token)

    # Simulate idle-instance reclamation / SIGTERM handling
    reclaim_res = worker.handle_reclamation_signal(reason="idle_reclamation_notice")
    assert reclaim_res["status"] == "reclaimed_gracefully"
    checkpoints = [c for c in ctx.db.list_worker_checkpoints() if c.worker_id == "oracle_arm64_test"]
    assert checkpoints and checkpoints[0].status == "reclaimed_gracefully"
    notifs = ctx.db.list_notifications(limit=10)
    assert any(n["event_type"] == "worker_failures" for n in notifs)

    # Expire old lease to simulate crash/reboot recovery -> must NOT resubmit unconfirmed bid!
    past = (datetime.now(timezone.utc) - timedelta(seconds=60)).isoformat()
    with ctx.db.connect() as conn:
        conn.execute("UPDATE task_queue SET lease_expires_at = ? WHERE queue_id = ?", (past, qid))
        conn.commit()
    boot = worker.startup_recover()
    assert qid in boot["swept"]["reconciled"]
    assert boot["needs_reconciliation_count"] >= 1
    with ctx.db.connect() as conn:
        row = conn.execute("SELECT status FROM task_queue WHERE queue_id = ?", (qid,)).fetchone()
        assert row["status"] == "needs_reconciliation"


def test_oracle_compose_systemd_scripts_docs_and_cloud_api_profile(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
    caddy = (root / "infrastructure" / "oracle" / "Caddyfile").read_text(encoding="utf-8")
    svc_compose = (root / "infrastructure" / "oracle" / "earn-for-me-ai.service").read_text(encoding="utf-8")
    svc_worker = (root / "infrastructure" / "oracle" / "earn-for-me-ai-worker.service").read_text(encoding="utf-8")
    install_sh = (root / "scripts" / "linux" / "install_oracle.sh").read_text(encoding="utf-8")
    health_sh = (root / "scripts" / "linux" / "healthcheck.sh").read_text(encoding="utf-8")
    oracle_doc = (root / "docs" / "ORACLE_CLOUD_DEPLOYMENT.md").read_text(encoding="utf-8")

    assert "postgres:16-alpine" in compose
    assert "127.0.0.1:8080:8080" in compose
    assert "127.0.0.1:20128:20128" in compose
    assert "freelancing_agency.workers.oracle_worker" in compose
    assert "Strict-Transport-Security" in caddy
    assert "docker compose up -d" in svc_compose
    assert "KillSignal=SIGTERM" in svc_worker
    assert "TimeoutStopSec=30" in svc_worker
    assert "CONFIRM_ORACLE_INSTALL" in install_sh
    assert "aarch64|arm64" in install_sh
    assert "/health" in health_sh
    assert "OutOfHostCapacity" in oracle_doc

    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    client = TestClient(create_app(ctx, start_background_worker=False))
    client.post("/api/auth/setup", json={"passcode": "StrongPass99!"})
    tok = client.post("/api/auth/login", json={"passcode": "StrongPass99!"}).json()["token"]
    resp = client.get("/api/dashboard/cloud", headers={"Authorization": f"Bearer {tok}"})
    assert resp.status_code == 200
    assert "oracle_profile" in resp.json()
    assert resp.json()["oracle_profile"]["recommended_shape"] in (
        "VM.Standard.A1.Flex",
        "VM.Standard.E2.1.Micro",
    )
