"""Phase 10 tests: Windows launcher/shortcut, 17 Telegram commands, signed approvals, PII-redacted alerts."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from freelancing_agency.api.app import create_app
from freelancing_agency.config import AgencyConfig
from freelancing_agency.database.schemas import UserProfile
from freelancing_agency.desktop.tray_app import StandaloneDesktopLauncher
from freelancing_agency.integrations.telegram import (
    SUPPORTED_TELEGRAM_COMMANDS,
    TelegramCommandHandler,
)
from freelancing_agency.main import build_context
from freelancing_agency.notifications.dispatcher import (
    NOTIFICATION_EVENT_ALIASES,
    SUPPORTED_NOTIFICATION_EVENTS,
    NotificationDispatcher,
    redact_notification_text,
)
from freelancing_agency.security import ApprovalHashMismatchError


def _cfg(tmp_path: Path) -> AgencyConfig:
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
        telegram_allowed_user_ids=["999000111"],
    )


def test_telegram_all_17_commands_and_unauthorized_block(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    ctx.db.save_user_profile(
        UserProfile(
            full_name="Aarav Verma",
            headline="Excel & Automation Specialist",
            bio="Honest Excel, data cleaning, and Python automation specialist.",
            skills=["excel", "data_cleaning", "python_automation"],
            hourly_rate_usd=20.0,
        )
    )
    handler = TelegramCommandHandler(ctx)

    assert len(SUPPORTED_TELEGRAM_COMMANDS) == 17

    unauth = handler.handle_command("111222333", "/status")
    assert unauth["authorized"] is False
    assert "denied" in unauth["text"].lower()

    # Pause & Resume cycle + /earn + /stop + all read/report commands + /emergency
    for cmd in SUPPORTED_TELEGRAM_COMMANDS:
        res = handler.handle_command("999000111", cmd)
        assert res["authorized"] is True
        assert res["command"] == cmd
        assert isinstance(res["text"], str) and len(res["text"]) > 0
        if cmd == "/pause":
            assert ctx.db.get_system_state("paused") == "true"
        elif cmd == "/resume":
            assert ctx.db.get_system_state("paused") == "false"

    # Re-verify /earn runs when unpaused
    handler.handle_command("999000111", "/resume")
    ctx.db.set_system_state("emergency_stop", "false")
    earn_res = handler.handle_command("999000111", "/earn")
    assert earn_res["authorized"] is True
    assert "START EARNING" in earn_res["text"] or "Shortlisted jobs" in earn_res["text"]


def test_signed_telegram_approval_links_and_tamper_protection(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    handler = TelegramCommandHandler(ctx)

    aid = ctx.db.create_approval(
        entity_type="proposal",
        entity_id=42,
        action="job_application_submission",
        requested_by="ProposalAgent",
        content_payload={"bid_amount_usd": 120.0, "job_id": 7},
    )
    links = handler.build_approval_action_link(aid, base_url="http://127.0.0.1:8080")
    assert "/api/telegram/approve" in links["approve_url"]
    assert links["approve_cmd"].startswith(f"/approve {aid} ")

    # Tampered signature rejected
    with pytest.raises(PermissionError):
        handler.execute_signed_approval(
            approval_id=aid,
            content_hash="fakehash",
            decision="approve",
            signature="deadbeef0000111122223333",
        )

    # HTTP GET action link executes approval cleanly via FastAPI webhook route
    app = create_app(ctx, start_background_worker=False)
    client = TestClient(app)
    parsed = urlparse(links["approve_url"])
    qs = parse_qs(parsed.query)
    resp = client.get(
        parsed.path,
        params={
            "approval_id": qs["approval_id"][0],
            "hash": qs["hash"][0],
            "decision": qs["decision"][0],
            "sig": qs["sig"][0],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["approved"] is True

    # If content changes later, old signed hash link raises ApprovalHashMismatchError (HTTP 400)
    aid2 = ctx.db.create_approval(
        entity_type="proposal",
        entity_id=43,
        action="job_application_submission",
        requested_by="ProposalAgent",
        content_payload={"bid_amount_usd": 150.0, "job_id": 8},
    )
    links2 = handler.build_approval_action_link(aid2, base_url="http://127.0.0.1:8080")
    qs2 = parse_qs(urlparse(links2["approve_url"]).query)
    with ctx.db.connect() as conn:
        conn.execute("UPDATE approvals SET content_hash = 'mutated_hash_999' WHERE id = ?", (aid2,))
        conn.commit()
    with pytest.raises(ApprovalHashMismatchError):
        handler.execute_signed_approval(
            approval_id=aid2,
            content_hash=qs2["hash"][0],
            decision="approve",
            signature=qs2["sig"][0],
        )

    # /approve CLI command also blocks mismatched hash prefix
    mismatch = handler.handle_command("999000111", f"/approve {aid2} wrongprefix12")
    assert "mismatch" in mismatch["text"].lower()


def test_notification_redaction_persistence_and_section15_events(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    dispatcher = NotificationDispatcher(cfg, ctx.db, ctx.secrets)

    raw = (
        "Client client.name@acme-corp.com (phone +1 555-867-5309) sent key "
        "AIzaSyDemoSecretKey1234567890abcd and token=efm_secret_token_9876543210abcdef"
    )
    safe = redact_notification_text(raw)
    assert "client.name@acme-corp.com" not in safe
    assert "555-867-5309" not in safe
    assert "AIzaSyDemoSecretKey1234567890abcd" not in safe
    assert "efm_secret_token_9876543210abcdef" not in safe
    assert "[REDACTED_SECRET]" in safe
    assert "[REDACTED_PHONE]" in safe
    assert "c***@acme-corp.com" in safe

    required_sec15 = (
        "suitable_jobs",
        "pending_approvals",
        "client_messages",
        "awarded_projects",
        "upcoming_deadlines",
        "completed_work",
        "new_validated_skills",
        "worker_failures",
        "budget_warnings",
        "confirmed_payments",
    )
    for ev in required_sec15:
        assert ev in SUPPORTED_NOTIFICATION_EVENTS or ev in NOTIFICATION_EVENT_ALIASES
        out = dispatcher.notify(ev, f"Alert {ev}", raw)
        assert "[REDACTED_SECRET]" in out["redacted_body"]

    saved = ctx.db.list_notifications(limit=50)
    assert len(saved) >= len(required_sec15)


def test_windows_launcher_defaults_and_user_guide(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    launcher = StandaloneDesktopLauncher(cfg)
    try:
        assert launcher.dashboard_port == 8080
        assert launcher.dashboard_url == "http://127.0.0.1:8080"
    finally:
        launcher.shutdown()

    root = Path(__file__).resolve().parents[2]
    for script_name in (
        "setup.bat",
        "start_agency.bat",
        "stop_agency.bat",
        "restart_agency.bat",
        "update_agency.bat",
        "diagnostics.bat",
        "start_browser_worker.bat",
    ):
        assert (root / script_name).exists(), f"Missing Windows script: {script_name}"

    guide = (root / "docs" / "USER_GUIDE_HINGLISH.md").read_text(encoding="utf-8")
    assert "Earn for Me AI" in guide
    for cmd in SUPPORTED_TELEGRAM_COMMANDS:
        assert cmd in guide
