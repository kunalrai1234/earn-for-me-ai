"""Phase 9 tests: FastAPI 21-page backend, mobile auth & device revocation, NL commands, and built React PWA serving."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from freelancing_agency.api.app import create_app
from freelancing_agency.config import AgencyConfig
from freelancing_agency.main import build_context


def _cfg(tmp_path: Path) -> AgencyConfig:
    data_dir = tmp_path / "data"
    return AgencyConfig(
        project_root=Path(__file__).resolve().parents[2],
        data_dir=data_dir,
        db_path=data_dir / "phase9.db",
        deliverables_dir=data_dir / "deliverables",
        browser_profiles_dir=data_dir / "browser_profiles",
        skills_library_dir=data_dir / "skills",
    )


def test_pwa_static_serving_and_unauthorized_block(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    client = TestClient(create_app(ctx, start_background_worker=False))

    # Built React PWA routes must serve cleanly on root
    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "Earn for Me AI" in root_resp.text
    assert '<div id="root">' in root_resp.text

    mf_resp = client.get("/manifest.webmanifest")
    assert mf_resp.status_code == 200
    assert mf_resp.json()["name"] == "Earn for Me AI"

    sw_resp = client.get("/sw.js")
    assert sw_resp.status_code == 200

    # Protected dashboard & control endpoints MUST return 401 without Bearer session
    for path in (
        "/api/dashboard/overview",
        "/api/dashboard/agents",
        "/api/dashboard/environments",
        "/api/approvals",
        "/api/ai-gateway/status",
        "/api/browser/status",
        "/api/settings",
    ):
        assert client.get(path).status_code == 401

    assert client.post("/api/control/action", json={"action": "START EARNING"}).status_code == 401
    assert client.post("/api/commands", json={"command": "FIND JOBS"}).status_code == 401


def test_mobile_session_auth_device_revocation_and_21_page_endpoints(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    client = TestClient(create_app(ctx, start_background_worker=False))

    assert client.get("/api/auth/status").json()["owner_configured"] is False
    assert client.post("/api/auth/setup", json={"passcode": "123"}).status_code == 400
    assert client.post("/api/auth/setup", json={"passcode": "StrongPass99!"}).status_code == 200
    # Re-setup attempt once configured MUST be blocked (403)
    assert client.post("/api/auth/setup", json={"passcode": "HijackAttempt!"}).status_code == 403

    # Wrong passcode rejected
    assert client.post("/api/auth/login", json={"passcode": "wrong-pass"}).status_code == 401

    # Login desktop + mobile phone session
    desktop_sess = client.post(
        "/api/auth/login", json={"passcode": "StrongPass99!", "device_name": "Windows Desktop"}
    ).json()
    mobile_sess = client.post(
        "/api/auth/login", json={"passcode": "StrongPass99!", "device_name": "Android Phone PWA"}
    ).json()
    desk_headers = {"Authorization": f"Bearer {desktop_sess['token']}"}
    mob_headers = {"Authorization": f"Bearer {mobile_sess['token']}"}

    # Verify all dashboard endpoints return 200 with real structured data
    for ep in (
        "/api/dashboard/overview",
        "/api/dashboard/agents",
        "/api/dashboard/environments",
        "/api/dashboard/jobs",
        "/api/dashboard/proposals",
        "/api/dashboard/messages",
        "/api/dashboard/accounts",
        "/api/dashboard/profile",
        "/api/dashboard/portfolio",
        "/api/dashboard/skills",
        "/api/dashboard/projects?scope=active",
        "/api/dashboard/projects?scope=completed",
        "/api/dashboard/qa",
        "/api/dashboard/earnings",
        "/api/approvals",
        "/api/ai-gateway/status",
        "/api/browser/status",
        "/api/dashboard/cloud",
        "/api/dashboard/notifications",
        "/api/dashboard/audit",
        "/api/settings",
    ):
        resp = client.get(ep, headers=mob_headers)
        assert resp.status_code == 200, f"Endpoint failed: {ep}"

    # Overview starts honestly at 0 (no fabricated stats) and Colab is interactive_notebook (not always-online worker)
    ov = client.get("/api/dashboard/overview", headers=mob_headers).json()
    assert ov["metrics"]["gross_earnings_usd"] == 0.0
    envs = client.get("/api/dashboard/environments", headers=mob_headers).json()
    assert envs["colab"]["role"] == "interactive_notebook"
    assert envs["colab"]["always_online_worker"] is False
    assert client.get("/api/dashboard/agents", headers=mob_headers).json()["agent_count"] == 11

    # Mobile control: Hinglish NL command, execution mode switch, approval decision, and emergency stop
    nl_res = client.post(
        "/api/commands", headers=mob_headers, json={"command": "Mere liye Excel jobs dhundo."}
    )
    assert nl_res.status_code == 200
    assert nl_res.json()["canonical_command"] == "FIND JOBS"

    assert client.post("/api/control/mode", headers=mob_headers, json={"mode": "HYBRID"}).json()["execution_mode"] == "HYBRID"

    aid = ctx.db.create_approval(
        entity_type="portfolio", entity_id="1", action="portfolio_publication", requested_by="test"
    )
    assert client.post(f"/api/approvals/{aid}/decide", headers=mob_headers, json={"approved": True}).json()["approved"] is True

    em = client.post("/api/control/action", headers=mob_headers, json={"action": "EMERGENCY STOP"}).json()
    assert em["result"]["status"] == "emergency_stopped"

    # Device revocation: Desktop revokes mobile session -> mobile token MUST immediately return 401!
    rev = client.post(f"/api/auth/revoke/{mobile_sess['session_id']}", headers=desk_headers)
    assert rev.json()["revoked"] is True
    assert client.get("/api/dashboard/overview", headers=mob_headers).status_code == 401
    assert client.get("/api/dashboard/overview", headers=desk_headers).status_code == 200
