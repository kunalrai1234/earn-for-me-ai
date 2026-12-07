"""Security & compliance tests: secrets, encryption, CAPTCHA/session expiry, approvals, cost caps."""

from __future__ import annotations

from pathlib import Path
import pytest

from freelancing_agency.agents.account_agent import AccountManagementAgent
from freelancing_agency.agents.base import AgentContext
from freelancing_agency.agents.job_hunter import JobHunterAgent
from freelancing_agency.config import AgencyConfig
from freelancing_agency.cost_control import CostController
from freelancing_agency.database.repositories import DatabaseManager
from freelancing_agency.database.schemas import AgentTask, Transaction, UserProfile
from freelancing_agency.integrations.gemini import GeminiClient
from freelancing_agency.security import (
    ApprovalRequiredError,
    BudgetLimitExceededError,
    CredentialCipher,
    DuplicateAccountError,
    SecurityViolationError,
    SecretStore,
    UnconfirmedActionError,
    assert_no_plaintext_secrets,
    detect_captcha_or_verification,
    detect_expired_session,
    verify_proposal_grounding,
)


@pytest.fixture
def ctx(tmp_path: Path) -> AgentContext:
    cfg = AgencyConfig(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        db_path=tmp_path / "data" / "security.db",
        max_daily_spend_usd=1.0,
        max_monthly_spend_usd=5.0,
    )
    db = DatabaseManager(cfg.db_path)
    secrets = SecretStore(service_name="test_security_agency")
    gemini = GeminiClient(secret_store=secrets)
    return AgentContext(config=cfg, db=db, gemini=gemini, secrets=secrets, run_id="sec_run")


def test_plaintext_secret_rejection_and_fernet_cipher(ctx: AgentContext) -> None:
    with pytest.raises(SecurityViolationError):
        assert_no_plaintext_secrets({"password": "plaintext-password"})

    cipher = CredentialCipher(master_secret="strong-test-key")
    ct = cipher.encrypt("session-token-123")
    assert ct != "session-token-123"
    ctx.db.save_encrypted_token("upwork_tok", ct)
    assert cipher.decrypt(ctx.db.get_encrypted_token("upwork_tok") or "") == "session-token-123"


def test_duplicate_account_and_fabrication_and_unconfirmed_guards(ctx: AgentContext) -> None:
    JobHunterAgent(ctx).handle_task(
        AgentTask(run_id=ctx.run_id, assigned_agent="JobHunterAgent", action="hunt")
    )
    acc = AccountManagementAgent(ctx)
    acc.register_account(platform_name="Contra", account_handle="real_user")
    with pytest.raises(DuplicateAccountError):
        acc.register_account(platform_name="Contra", account_handle="second_account")

    profile = UserProfile(
        full_name="Alex Rivera",
        headline="Data Specialist",
        bio="Excel and Pandas",
        skills=["Excel", "Pandas"],
        experience_years=3.0,
        portfolio_items=[{"title": "Sales Cleanup", "summary": "CSV cleanup"}],
        verified_real_identity=True,
    )
    ok, issues = verify_proposal_grounding(
        "I have 12 years of experience in Quantum Physics.",
        profile,
        ["Quantum Physics"],
        ["Fake App"],
    )
    assert not ok
    assert len(issues) == 3

    with pytest.raises(UnconfirmedActionError):
        ctx.db.record_transaction(
            Transaction(tx_type="earning", amount_usd=50.0, description="Unconfirmed", confirmed=False)
        )
    with pytest.raises(ApprovalRequiredError):
        ctx.db.record_transaction(
            Transaction(tx_type="withdrawal", amount_usd=50.0, description="Unapproved", confirmed=True)
        )


def test_captcha_expired_session_and_cost_limits(ctx: AgentContext) -> None:
    assert detect_captcha_or_verification("Please solve reCAPTCHA to verify you are human")
    assert detect_expired_session("Your session has timed out. Please log in.", "https://site.test/app")
    assert detect_expired_session("Sign in", "https://site.test/login")

    cost = CostController(ctx.config, ctx.db)
    cost.record_usage(category="ai_api", provider="gemini", units=1000.0, unit_type="1k_tokens", unit_cost_usd=0.002)
    with pytest.raises(BudgetLimitExceededError):
        cost.assert_within_budget(essential=False)
    cost.assert_within_budget(essential=True)
