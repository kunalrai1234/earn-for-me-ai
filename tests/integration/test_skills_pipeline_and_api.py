"""Integration tests: Skill Discovery/Builder/Validator/Loader, API routes, Cloud Worker & Local Agent."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from starlette.testclient import TestClient

from freelancing_agency.agents.account_agent import AccountManagementAgent
from freelancing_agency.agents.base import AgentContext
from freelancing_agency.agents.skill_discovery import CATEGORY_SKILL_CATALOG
from freelancing_agency.api.app import create_app
from freelancing_agency.config import AgencyConfig
from freelancing_agency.database.firestore import FirestoreDocumentStore
from freelancing_agency.database.repositories import DatabaseManager
from freelancing_agency.integrations.gemini import GeminiClient
from freelancing_agency.integrations.telegram import TelegramCommandHandler
from freelancing_agency.local_agent.cloud_sync import CloudSyncClient
from freelancing_agency.orchestrator.manager import MainManagerAgent
from freelancing_agency.orchestrator.task_queue import PersistentTaskQueue
from freelancing_agency.security import SecretStore
from freelancing_agency.skills.loader import SkillLoader, SkillNotApprovedError
from freelancing_agency.workers.project_execution import ProjectExecutionWorker


@pytest.fixture
def ctx(tmp_path: Path) -> AgentContext:
    cfg = AgencyConfig(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        db_path=tmp_path / "data" / "integration.db",
        deliverables_dir=tmp_path / "data" / "deliverables",
        browser_profiles_dir=tmp_path / "data" / "browser_profiles",
        skills_library_dir=tmp_path / "skills_lib",
        retry_base_delay_seconds=0.01,
        telegram_allowed_user_ids=["999001"],
    )
    db = DatabaseManager(cfg.db_path)
    secrets = SecretStore(service_name="test_integration_agency")
    gemini = GeminiClient(secret_store=secrets)
    return AgentContext(config=cfg, db=db, gemini=gemini, secrets=secrets, run_id="int_run_01")


def test_skill_discovery_builder_validator_and_loader(ctx: AgentContext) -> None:
    mgr = MainManagerAgent(ctx)
    assert len(CATEGORY_SKILL_CATALOG) >= 15

    res = mgr.learn_skills(ctx.run_id, categories=["data_analysis", "product_listing_management"], max_skills=2)
    assert res["approved_count"] == 2

    loader = SkillLoader(ctx.db)
    assert {s.skill_id for s in loader.list_approved()} == {"data_analysis_kpi", "product_listing_normalizer"}

    # Broken skill must fail validation and be blocked from SkillLoader
    _, build_msg = mgr.router.dispatch(
        run_id=ctx.run_id,
        assigned_agent="SkillBuilderAgent",
        action="build_skill",
        input_data={"category": "web_scraping"},
    )
    Path(build_msg.payload["module_path"]).write_text("def run(i, o): raise RuntimeError('bad')\n", encoding="utf-8")
    _, val_msg = mgr.router.dispatch(
        run_id=ctx.run_id,
        assigned_agent="SkillValidatorAgent",
        action="validate_skill",
        input_data={"skill_id": build_msg.payload["skill_id"]},
    )
    assert val_msg.message_type == "skill_improvement_request"
    assert val_msg.payload["production_approval_status"] == "rejected"
    with pytest.raises(SkillNotApprovedError):
        loader.load_module(build_msg.payload["skill_id"])


def test_cloud_worker_queue_recovery_api_local_agent_and_telegram(
    ctx: AgentContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENCY_LOCAL_AGENT_SECRET", "local-secret-xyz")
    AccountManagementAgent(ctx).ensure_profile(
        {
            "full_name": "Alex Rivera",
            "headline": "Excel Specialist",
            "bio": "Excel and Pandas",
            "skills": ["Excel", "Pandas", "OpenPyXL"],
            "verified_real_identity": True,
        }
    )

    # Firestore offline mirror roundtrip
    fs = FirestoreDocumentStore(local_mirror_dir=tmp_path / "fs_mirror")
    fs.set_document("skills", "test_skill", {"status": "approved"})
    assert fs.get_document("skills", "test_skill") == {"status": "approved"}

    # Cloud worker lease recovery
    queue = PersistentTaskQueue(ctx.db, lease_seconds=60)
    q_cloud = queue.enqueue(
        task_type="learn_skills",
        assigned_agent="MainManagerAgent",
        payload={"categories": ["data_analysis"], "max_skills": 1},
        target_env="cloud",
    )
    expired = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
    with ctx.db.connect() as conn:
        conn.execute(
            "UPDATE task_queue SET status = 'leased', lease_owner = 'crashed', lease_expires_at = ? WHERE queue_id = ?",
            (expired, q_cloud.queue_id),
        )
    worker = ProjectExecutionWorker(ctx, worker_id="cloud_w1")
    tick = worker.run_once(run_scheduled_discovery=False)
    assert tick["status"] == "task_completed"
    assert queue.lease(worker_id="cloud_w2", target_env="cloud") is None

    # Local task + HTTP API + Local CloudSyncClient
    local_csv = tmp_path / "orders.csv"
    local_csv.write_text("Order,Amount\nA-1,$25.00\nA-1,$25.00\nA-2,$50.00\n", encoding="utf-8")
    q_local = queue.enqueue(
        task_type="local_excel_clean",
        assigned_agent="LocalLaptopAgent",
        payload={"input_file": str(local_csv)},
        target_env="local",
    )
    client = TestClient(create_app(ctx, start_background_worker=False))
    assert client.get("/health").status_code == 200
    assert client.get("/api/status").status_code == 200
    assert client.post("/api/local/lease", json={"worker_id": "laptop"}).status_code == 401

    headers = {"Authorization": "Bearer local-secret-xyz"}
    leased = client.post("/api/local/lease", headers=headers, json={"worker_id": "laptop"}).json()["task"]
    sync = CloudSyncClient(ctx.config, worker_id="laptop", secret_store=ctx.secrets)
    res = sync.run_local_and_sync(leased["queue_id"], leased["task_type"], leased["payload"])
    assert Path(res["output_file"]).exists()
    assert client.post("/api/local/complete", headers=headers, json={"queue_id": q_local.queue_id, "success": True, "result": res}).status_code == 200

    # Telegram webhook & commands
    tg = TelegramCommandHandler(ctx)
    assert tg.handle_command("111", "/status")["authorized"] is False
    for cmd in ("/pause", "/status", "/resume", "/start", "/jobs", "/skills", "/learn", "/pending", "/earnings"):
        assert tg.handle_command("999001", cmd)["authorized"] is True
    wh_resp = client.post("/webhooks/telegram", json={"message": {"from": {"id": 999001}, "text": "/status"}})
    assert wh_resp.status_code == 200
    assert wh_resp.json()["authorized"] is True
