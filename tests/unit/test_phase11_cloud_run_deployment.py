"""Phase 11 tests: Cloud Run Service/Job specs, Scheduler (30m IST), Secret Manager, pre-deploy gate & fallback."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from freelancing_agency.api.app import create_app
from freelancing_agency.cost_control import (
    CostController,
    build_pre_deploy_cost_disclosure,
    request_cloud_deploy_approval,
    verify_cloud_deploy_approval,
)
from freelancing_agency.config import AgencyConfig, ExecutionMode
from freelancing_agency.database.schemas import UserProfile
from freelancing_agency.integrations.secret_manager import (
    CLOUD_RUN_REQUIRED_SECRETS,
    GCPSecretManagerClient,
)
from freelancing_agency.main import build_context
from freelancing_agency.workers.cloud_run_job import run_cloud_run_job


def _cfg(tmp_path: Path, *, mode: str = ExecutionMode.FREE_FIRST.value) -> AgencyConfig:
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
        worker_environment="cloud_run",
        max_daily_spend_usd=0.0,
        max_monthly_spend_usd=0.0,
    )


def test_cloud_run_service_job_scheduler_iam_and_dockerfile_specs() -> None:
    root = Path(__file__).resolve().parents[2]
    svc = (root / "infrastructure" / "cloud_run" / "service.yaml").read_text(encoding="utf-8")
    job = (root / "infrastructure" / "cloud_run" / "job-discovery.yaml").read_text(encoding="utf-8")
    sched = (root / "infrastructure" / "scheduler" / "jobs.yaml").read_text(encoding="utf-8")
    iam = (root / "infrastructure" / "iam" / "service-account-roles.yaml").read_text(encoding="utf-8")
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    deploy_sh = (root / "scripts" / "deploy.sh").read_text(encoding="utf-8")
    setup_sh = (root / "scripts" / "setup_cloud.sh").read_text(encoding="utf-8")
    gh_deploy = (root / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8")

    # Cloud Run Service bounds
    assert 'minScale: "0"' in svc
    assert 'maxScale: "1"' in svc
    assert 'memory: "512Mi"' in svc
    assert 'cpu: "1"' in svc
    assert "AGENCY_MAX_DAILY_SPEND_USD" in svc
    for secret_id in CLOUD_RUN_REQUIRED_SECRETS.values():
        assert secret_id in svc
        assert secret_id in job

    # Cloud Run Job bounds
    assert "kind: Job" in job
    assert "parallelism: 1" in job
    assert "taskCount: 1" in job
    assert "maxRetries: 1" in job
    assert "freelancing_agency.workers.cloud_run_job" in job

    # Scheduler 30-min IST
    assert 'schedule: "*/30 * * * *"' in sched
    assert 'timeZone: "Asia/Kolkata"' in sched
    assert "earn-for-me-ai-discovery-job:run" in sched

    # IAM least privilege + run.invoker for scheduler OIDC
    for role in (
        "roles/secretmanager.secretAccessor",
        "roles/storage.objectAdmin",
        "roles/datastore.user",
        "roles/cloudsql.client",
        "roles/logging.logWriter",
        "roles/run.invoker",
    ):
        assert role in iam

    # Dockerfile serves built PWA & installs Cloud deps without background daemon thread
    assert "apps/dashboard/dist" in dockerfile
    assert "google-cloud-storage" in dockerfile
    assert "google-cloud-secret-manager" in dockerfile
    assert "psycopg[binary]" in dockerfile
    assert "uvicorn" in dockerfile

    # Pre-deploy confirmation gates
    assert "CONFIRM_BILLABLE_DEPLOY" in deploy_sh
    assert "CONFIRM_BILLABLE_SETUP" in setup_sh
    assert "ALLOW_CLOUD_RUN_DEPLOY" in gh_deploy


def test_secret_manager_fallback_pre_deploy_gate_and_free_tier_fallback(tmp_path: Path, monkeypatch) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)

    monkeypatch.setenv("GEMINI_API_KEY", "test_env_gemini_key")
    sm = GCPSecretManagerClient(project_id="")
    assert sm.is_available() is False
    hydrated = sm.hydrate_env()
    assert hydrated["GEMINI_API_KEY"] is True

    # Pre-deploy cost disclosure & approval gate
    disclosure = build_pre_deploy_cost_disclosure(region="asia-south1")
    assert disclosure["billing_required"] is True
    assert disclosure["zero_cost_guaranteed"] is False
    assert disclosure["min_instances"] == 0
    assert disclosure["max_instances"] == 1
    assert disclosure["free_tier_fallback"] == "LOCAL_ONLY"
    assert verify_cloud_deploy_approval(ctx.db, region="asia-south1") is False

    aid, chash, _ = request_cloud_deploy_approval(ctx.db, region="asia-south1")
    assert len(chash) == 64
    assert verify_cloud_deploy_approval(ctx.db, region="asia-south1", approval_id=aid) is False

    ctx.db.resolve_approval(aid, approved=True, decided_by="owner")
    assert verify_cloud_deploy_approval(ctx.db, region="asia-south1", approval_id=aid) is True

    # Free-tier limit reached -> automatic fallback to LOCAL_ONLY
    cost = CostController(cfg, ctx.db)
    fb = cost.enforce_free_tier_or_fallback(cloud_free_units_used=180000, cloud_free_units_limit=180000)
    assert fb["fallback_triggered"] is True
    assert fb["new_execution_mode"] == ExecutionMode.LOCAL_ONLY.value
    assert ctx.db.get_system_state("execution_mode") == ExecutionMode.LOCAL_ONLY.value


def test_cloud_run_job_bounded_execution_and_api_cloud_endpoint(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, mode=ExecutionMode.HYBRID.value)
    ctx = build_context(cfg)
    ctx.db.save_user_profile(
        UserProfile(
            full_name="Test Cloud Operator",
            headline="Excel & Automation Specialist",
            bio="Honest automation specialist.",
            skills=["excel", "data_cleaning"],
            hourly_rate_usd=20.0,
        )
    )

    # Run bounded Cloud Run discovery job (no background daemon threads)
    first = run_cloud_run_job(ctx, task="discovery", include_sandbox_samples=True)
    assert first["status"] == "completed"
    assert first["task"] == "discovery"

    # Same 30-min interval slot is deduplicated cleanly
    second = run_cloud_run_job(ctx, task="discovery", include_sandbox_samples=True)
    assert second["status"] == "completed"
    assert second["result"]["status"] == "skipped_duplicate_interval"

    # LOCAL_ONLY mode cleanly skips cloud execution
    ctx.db.set_system_state("execution_mode", ExecutionMode.LOCAL_ONLY.value)
    skipped = run_cloud_run_job(ctx, task="discovery")
    assert skipped["status"] == "skipped_local_only_mode"

    # Verify /api/dashboard/cloud returns Cloud Run spec + cost disclosure & deploy approval API
    app = create_app(ctx, start_background_worker=False)
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"passcode": "StrongPass99!"}).status_code == 200
    login = client.post("/api/auth/login", json={"passcode": "StrongPass99!", "device_name": "pytest"})
    assert login.status_code == 200
    token = login.json()["token"]

    cloud_resp = client.get("/api/dashboard/cloud", headers={"Authorization": f"Bearer {token}"})
    assert cloud_resp.status_code == 200
    cdata = cloud_resp.json()
    assert cdata["cloud_run_spec"]["min_instances"] == 0
    assert cdata["cloud_run_spec"]["max_instances"] == 1
    assert cdata["cloud_run_spec"]["discovery_cron"] == "*/30 * * * *"
    assert cdata["cloud_run_spec"]["timezone"] == "Asia/Kolkata"
    assert cdata["cost_disclosure"]["billing_required"] is True
    assert cdata["deploy_approved"] is False

    req_resp = client.post(
        "/api/dashboard/cloud/request-deploy-approval",
        headers={"Authorization": f"Bearer {token}"},
        json={"region": "us-central1"},
    )
    assert req_resp.status_code == 200
    assert req_resp.json()["status"] == "pending_approval"
