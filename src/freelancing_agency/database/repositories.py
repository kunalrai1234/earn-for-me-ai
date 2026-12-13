"""SQLite persistent shared-state layer for all 8 agents, tasks, messages, and financials."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from .schemas import (
    AgentMessage,
    AgentTask,
    ApprovalStatus,
    ApprovedAccount,
    AIProviderRecord,
    AIUsageRecord,
    ClientMessage,
    ControlPlaneLease,
    CostEntry,
    DailyReport,
    JobPosting,
    JobVerification,
    Milestone,
    Platform,
    PlatformPolicy,
    Project,
    Proposal,
    QAReport,
    QueuedTask,
    SKILL_MATURITY_LABELS,
    ServiceOpportunity,
    SkillGap,
    SkillRecord,
    Transaction,
    UserProfile,
    WorkerCheckpoint,
    WorkerRegistration,
    new_id,
    utc_now_iso,
)
from .dedup import compute_job_fingerprint, is_external_mutating_action
from ..security import (
    ApprovalHashMismatchError,
    ApprovalRequiredError,
    DuplicateAccountError,
    UnconfirmedActionError,
    assert_no_plaintext_secrets,
    compute_content_hash,
)


class ControlPlaneConflictError(RuntimeError):
    """Raised when a competing manager tries to claim an active Control Plane lease."""


class StaleFencingTokenError(RuntimeError):
    """Raised when a worker attempts a queue checkpoint/completion with an expired or superseded fencing token."""


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    assigned_agent TEXT NOT NULL,
    action TEXT NOT NULL,
    input_data_json TEXT NOT NULL DEFAULT '{}',
    expected_output TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'queued',
    execution_timestamp TEXT NOT NULL,
    error_info TEXT NOT NULL DEFAULT '',
    approval_status TEXT NOT NULL DEFAULT 'not_required',
    output_data_json TEXT NOT NULL DEFAULT '{}',
    checkpoint_json TEXT NOT NULL DEFAULT '{}',
    idempotency_key TEXT,
    attempt INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS agent_messages (
    message_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    sender_agent TEXT NOT NULL,
    recipient_agent TEXT NOT NULL,
    message_type TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS platforms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    url TEXT NOT NULL,
    registration_fee_usd REAL NOT NULL DEFAULT 0.0,
    bidding_fee_usd REAL NOT NULL DEFAULT 0.0,
    free_bid_limit_per_month INTEGER NOT NULL DEFAULT 0,
    commission_rate_pct REAL NOT NULL DEFAULT 10.0,
    withdrawal_fee_pct REAL NOT NULL DEFAULT 0.0,
    withdrawal_fee_flat_usd REAL NOT NULL DEFAULT 0.0,
    regional_eligibility TEXT NOT NULL DEFAULT 'global',
    free_registration INTEGER NOT NULL DEFAULT 1,
    free_bidding INTEGER NOT NULL DEFAULT 1,
    payment_protection TEXT NOT NULL DEFAULT 'escrow',
    trust_score REAL NOT NULL DEFAULT 0.0,
    legitimacy_score REAL NOT NULL DEFAULT 0.0,
    priority_rank INTEGER NOT NULL DEFAULT 100,
    tos_automation_policy TEXT NOT NULL DEFAULT 'manual_session_only',
    supports_categories_json TEXT NOT NULL DEFAULT '[]',
    verification_report TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'discovered',
    notes TEXT NOT NULL DEFAULT '',
    discovered_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    full_name TEXT NOT NULL,
    headline TEXT NOT NULL,
    bio TEXT NOT NULL,
    skills_json TEXT NOT NULL DEFAULT '[]',
    hourly_rate_usd REAL NOT NULL DEFAULT 25.0,
    experience_years REAL NOT NULL DEFAULT 1.0,
    portfolio_items_json TEXT NOT NULL DEFAULT '[]',
    certifications_json TEXT NOT NULL DEFAULT '[]',
    languages_json TEXT NOT NULL DEFAULT '["English"]',
    availability_hours_per_week INTEGER NOT NULL DEFAULT 30,
    verified_real_identity INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approved_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform_id INTEGER NOT NULL REFERENCES platforms(id) ON DELETE CASCADE,
    platform_name TEXT NOT NULL,
    account_handle TEXT NOT NULL,
    profile_url TEXT NOT NULL DEFAULT '',
    auth_mode TEXT NOT NULL DEFAULT 'manual_browser_session',
    session_profile_dir TEXT NOT NULL DEFAULT '',
    auth_status TEXT NOT NULL DEFAULT 'manual_handoff_required',
    profile_completed INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    last_verified_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(platform_id, account_handle)
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform_id INTEGER NOT NULL REFERENCES platforms(id) ON DELETE CASCADE,
    platform_name TEXT NOT NULL,
    external_job_id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'other',
    skills_required_json TEXT NOT NULL DEFAULT '[]',
    requirements_json TEXT NOT NULL DEFAULT '[]',
    budget_min REAL NOT NULL DEFAULT 0.0,
    budget_max REAL NOT NULL DEFAULT 0.0,
    budget_type TEXT NOT NULL DEFAULT 'fixed',
    currency TEXT NOT NULL DEFAULT 'USD',
    deadline_days INTEGER NOT NULL DEFAULT 3,
    estimated_hours REAL NOT NULL DEFAULT 4.0,
    client_name TEXT NOT NULL DEFAULT 'Unknown Client',
    client_verified_payment INTEGER NOT NULL DEFAULT 0,
    client_rating REAL NOT NULL DEFAULT 0.0,
    client_jobs_posted INTEGER NOT NULL DEFAULT 0,
    client_hire_rate REAL NOT NULL DEFAULT 0.0,
    client_account_age_days INTEGER NOT NULL DEFAULT 0,
    url TEXT NOT NULL DEFAULT '',
    fingerprint TEXT NOT NULL DEFAULT '',
    expires_at TEXT,
    suitability_score REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'discovered',
    discovered_at TEXT NOT NULL,
    UNIQUE(platform_id, external_job_id)
);

CREATE TABLE IF NOT EXISTS job_verifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL UNIQUE REFERENCES jobs(id) ON DELETE CASCADE,
    platform_trust_score REAL NOT NULL DEFAULT 0.0,
    legitimacy_score REAL NOT NULL,
    scam_risk_score REAL NOT NULL,
    is_legitimate INTEGER NOT NULL,
    red_flags_json TEXT NOT NULL DEFAULT '[]',
    platform_fee_pct REAL NOT NULL DEFAULT 0.0,
    estimated_platform_fee_usd REAL NOT NULL DEFAULT 0.0,
    estimated_net_payout_usd REAL NOT NULL DEFAULT 0.0,
    skill_match_score REAL NOT NULL DEFAULT 0.0,
    profitability_score REAL NOT NULL DEFAULT 0.0,
    time_efficiency_score REAL NOT NULL DEFAULT 0.0,
    overall_score REAL NOT NULL DEFAULT 0.0,
    shortlisted INTEGER NOT NULL DEFAULT 0,
    rationale TEXT NOT NULL DEFAULT '',
    verified_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    account_id INTEGER REFERENCES approved_accounts(id) ON DELETE SET NULL,
    cover_letter TEXT NOT NULL,
    bid_amount_usd REAL NOT NULL,
    estimated_delivery_days INTEGER NOT NULL DEFAULT 2,
    grounded_skills_json TEXT NOT NULL DEFAULT '[]',
    grounded_portfolio_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending_approval',
    approval_status TEXT NOT NULL DEFAULT 'pending',
    approved_by TEXT,
    approved_at TEXT,
    platform_confirmation_id TEXT,
    submitted_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS client_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    proposal_id INTEGER REFERENCES proposals(id) ON DELETE SET NULL,
    sender TEXT NOT NULL,
    direction TEXT NOT NULL DEFAULT 'inbound',
    body TEXT NOT NULL,
    intent TEXT NOT NULL DEFAULT 'general',
    requires_reply INTEGER NOT NULL DEFAULT 1,
    draft_reply TEXT NOT NULL DEFAULT '',
    approval_status TEXT NOT NULL DEFAULT 'pending',
    platform_confirmation_id TEXT,
    sent_confirmed_at TEXT,
    received_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    proposal_id INTEGER REFERENCES proposals(id) ON DELETE SET NULL,
    platform_id INTEGER NOT NULL REFERENCES platforms(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    project_type TEXT NOT NULL,
    scope_requirements_json TEXT NOT NULL DEFAULT '[]',
    budget_usd REAL NOT NULL,
    platform_fee_usd REAL NOT NULL DEFAULT 0.0,
    net_expected_usd REAL NOT NULL DEFAULT 0.0,
    deadline_at TEXT,
    status TEXT NOT NULL DEFAULT 'awarded_pending_contract_approval',
    input_files_json TEXT NOT NULL DEFAULT '[]',
    deliverable_path TEXT NOT NULL DEFAULT '',
    correction_count INTEGER NOT NULL DEFAULT 0,
    contract_approved INTEGER NOT NULL DEFAULT 0,
    submission_approved INTEGER NOT NULL DEFAULT 0,
    client_accepted INTEGER NOT NULL DEFAULT 0,
    platform_submission_ref TEXT,
    started_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS milestones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    due_at TEXT NOT NULL,
    amount_usd REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    client_accepted INTEGER NOT NULL DEFAULT 0,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS qa_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    passed INTEGER NOT NULL,
    checks_json TEXT NOT NULL DEFAULT '{}',
    issues_json TEXT NOT NULL DEFAULT '[]',
    correction_instructions TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    checked_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    tx_type TEXT NOT NULL,
    amount_usd REAL NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD',
    description TEXT NOT NULL,
    platform_confirmation_id TEXT,
    approval_status TEXT NOT NULL DEFAULT 'not_required',
    confirmed INTEGER NOT NULL DEFAULT 0,
    recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_date TEXT NOT NULL,
    run_id TEXT NOT NULL,
    summary_json TEXT NOT NULL DEFAULT '{}',
    report_markdown TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    event_type TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL DEFAULT '',
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS skills_registry (
    skill_id TEXT PRIMARY KEY,
    skill_name TEXT NOT NULL,
    category TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '1.0.0',
    module_path TEXT NOT NULL,
    required_dependencies_json TEXT NOT NULL DEFAULT '[]',
    test_results_json TEXT NOT NULL DEFAULT '{}',
    accuracy_score REAL NOT NULL DEFAULT 0.0,
    avg_execution_ms REAL NOT NULL DEFAULT 0.0,
    error_rate REAL NOT NULL DEFAULT 0.0,
    practice_tasks_completed INTEGER NOT NULL DEFAULT 0,
    maturity_level INTEGER NOT NULL DEFAULT 1,
    maturity_label TEXT NOT NULL DEFAULT 'LEVEL 1: Learning',
    service_launch_proposal_json TEXT NOT NULL DEFAULT '{}',
    validation_status TEXT NOT NULL DEFAULT 'untested',
    production_approval_status TEXT NOT NULL DEFAULT 'pending_validation',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS service_opportunities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL UNIQUE,
    service_name TEXT NOT NULL,
    skill_id TEXT NOT NULL,
    market_demand REAL NOT NULL,
    available_jobs_count INTEGER NOT NULL DEFAULT 0,
    competition REAL NOT NULL,
    required_skill_level TEXT NOT NULL DEFAULT 'intermediate',
    learning_time_hours REAL NOT NULL DEFAULT 2.0,
    development_cost REAL NOT NULL,
    potential_project_budget_usd REAL NOT NULL,
    existing_skill_compatibility REAL NOT NULL DEFAULT 50.0,
    risk_and_platform_restrictions TEXT NOT NULL DEFAULT 'low_risk_permitted',
    priority_score REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'discovered',
    discovered_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS skill_gaps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    skill_name TEXT NOT NULL UNIQUE,
    demand_score REAL NOT NULL,
    competition_score REAL NOT NULL,
    earning_potential_score REAL NOT NULL,
    development_cost_score REAL NOT NULL,
    priority_score REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'recommended',
    discovered_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_queue (
    queue_id TEXT PRIMARY KEY,
    task_type TEXT NOT NULL,
    queue_lane TEXT NOT NULL DEFAULT 'client_work',
    priority INTEGER NOT NULL DEFAULT 1,
    target_env TEXT NOT NULL DEFAULT 'cloud',
    assigned_agent TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    idempotency_key TEXT,
    fencing_token INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'queued',
    lease_owner TEXT,
    lease_expires_at TEXT,
    attempt INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    checkpoint_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT NOT NULL DEFAULT '{}',
    error_info TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS worker_checkpoints (
    worker_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    last_task_id TEXT NOT NULL DEFAULT '',
    state_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'starting',
    heartbeat_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cost_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    provider TEXT NOT NULL,
    units REAL NOT NULL DEFAULT 0.0,
    unit_type TEXT NOT NULL DEFAULT 'unit',
    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
    details_json TEXT NOT NULL DEFAULT '{}',
    recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS system_state (
    state_key TEXT PRIMARY KEY,
    state_value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS telegram_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_user_id TEXT NOT NULL,
    command TEXT NOT NULL,
    authorized INTEGER NOT NULL DEFAULT 0,
    response_summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS encrypted_tokens (
    token_name TEXT PRIMARY KEY,
    ciphertext TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Part 6 Local Agency Standard Tables
CREATE TABLE IF NOT EXISTS platform_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform_id INTEGER NOT NULL REFERENCES platforms(id) ON DELETE CASCADE,
    platform_name TEXT NOT NULL,
    account_handle TEXT NOT NULL,
    profile_url TEXT NOT NULL DEFAULT '',
    auth_mode TEXT NOT NULL DEFAULT 'manual_browser_session',
    session_profile_dir TEXT NOT NULL DEFAULT '',
    auth_status TEXT NOT NULL DEFAULT 'manual_handoff_required',
    profile_completed INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    last_verified_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(platform_id, account_handle)
);

CREATE TABLE IF NOT EXISTS portfolio_projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT 'DEMO PROJECT',
    is_demo_sample INTEGER NOT NULL DEFAULT 1,
    description TEXT NOT NULL DEFAULT '',
    tools_used_json TEXT NOT NULL DEFAULT '[]',
    output_dir TEXT NOT NULL DEFAULT '',
    platform_variant TEXT NOT NULL DEFAULT 'general',
    approval_status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS skills (
    skill_id TEXT PRIMARY KEY,
    skill_name TEXT NOT NULL,
    category TEXT NOT NULL,
    active_version TEXT NOT NULL DEFAULT '1.0.0',
    status TEXT NOT NULL DEFAULT 'untested',
    approved_for_production INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS skill_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    skill_id TEXT NOT NULL,
    version TEXT NOT NULL,
    module_path TEXT NOT NULL,
    changelog TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(skill_id, version)
);

CREATE TABLE IF NOT EXISTS skill_tests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    skill_id TEXT NOT NULL,
    version TEXT NOT NULL,
    passed INTEGER NOT NULL,
    accuracy_score REAL NOT NULL DEFAULT 0.0,
    execution_ms REAL NOT NULL DEFAULT 0.0,
    report_json TEXT NOT NULL DEFAULT '{}',
    tested_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS deliverables (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    file_path TEXT NOT NULL,
    file_type TEXT NOT NULL DEFAULT 'xlsx',
    qa_passed INTEGER NOT NULL DEFAULT 0,
    approval_status TEXT NOT NULL DEFAULT 'pending',
    submitted_ref TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS earnings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    platform_id INTEGER REFERENCES platforms(id) ON DELETE SET NULL,
    gross_amount_usd REAL NOT NULL,
    platform_fee_usd REAL NOT NULL DEFAULT 0.0,
    net_amount_usd REAL NOT NULL DEFAULT 0.0,
    platform_confirmation_id TEXT,
    confirmed INTEGER NOT NULL DEFAULT 0,
    recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    category TEXT NOT NULL DEFAULT 'operations',
    amount_usd REAL NOT NULL,
    description TEXT NOT NULL,
    receipt_ref TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    action TEXT NOT NULL,
    requested_by TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    decided_by TEXT,
    notes TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL DEFAULT '',
    action_details_json TEXT NOT NULL DEFAULT '{}',
    requested_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS task_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    action TEXT NOT NULL,
    status TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    error_info TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    event_type TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL DEFAULT '',
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

-- Master Spec Section 4 & 12 Authoritative Control Plane & Shared Entities
CREATE TABLE IF NOT EXISTS control_plane_lease (
    lock_name TEXT PRIMARY KEY,
    leader_id TEXT NOT NULL,
    environment TEXT NOT NULL,
    fencing_token INTEGER NOT NULL DEFAULT 1,
    heartbeat_at TEXT NOT NULL,
    lease_expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workers (
    worker_id TEXT PRIMARY KEY,
    worker_name TEXT NOT NULL,
    environment TEXT NOT NULL,
    arch TEXT NOT NULL DEFAULT 'x86_64',
    capabilities_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'idle',
    active_task_id TEXT NOT NULL DEFAULT '',
    last_heartbeat TEXT NOT NULL,
    fencing_token INTEGER NOT NULL DEFAULT 0,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    registered_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_leases (
    lease_id TEXT PRIMARY KEY,
    queue_id TEXT NOT NULL UNIQUE,
    worker_id TEXT NOT NULL,
    fencing_token INTEGER NOT NULL DEFAULT 1,
    acquired_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    released_at TEXT
);

CREATE TABLE IF NOT EXISTS platform_policies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform_name TEXT NOT NULL UNIQUE,
    source_url TEXT NOT NULL DEFAULT '',
    automation_permitted INTEGER NOT NULL DEFAULT 0,
    tos_automation_policy TEXT NOT NULL DEFAULT 'manual_session_only',
    regional_eligibility TEXT NOT NULL DEFAULT 'global',
    withdrawal_fee_pct REAL NOT NULL DEFAULT 0.0,
    withdrawal_fee_flat_usd REAL NOT NULL DEFAULT 0.0,
    tos_summary TEXT NOT NULL DEFAULT '',
    last_verified_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_status (
    agent_name TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'standby',
    active_task_id TEXT NOT NULL DEFAULT '',
    last_run_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS ai_providers (
    provider_id TEXT PRIMARY KEY,
    provider_name TEXT NOT NULL,
    provider_type TEXT NOT NULL DEFAULT 'openai_compatible',
    base_url TEXT NOT NULL DEFAULT '',
    is_free_tier INTEGER NOT NULL DEFAULT 1,
    enabled INTEGER NOT NULL DEFAULT 1,
    priority_rank INTEGER NOT NULL DEFAULT 100,
    supports_tools INTEGER NOT NULL DEFAULT 1,
    supports_streaming INTEGER NOT NULL DEFAULT 1,
    supports_structured_output INTEGER NOT NULL DEFAULT 1,
    discovered_models_json TEXT NOT NULL DEFAULT '[]',
    combos_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT NOT NULL,
    model_name TEXT NOT NULL,
    agent_name TEXT NOT NULL DEFAULT '',
    task_complexity TEXT NOT NULL DEFAULT 'standard',
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
    latency_ms REAL NOT NULL DEFAULT 0.0,
    success INTEGER NOT NULL DEFAULT 1,
    error_info TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    channel TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    delivery_status TEXT NOT NULL DEFAULT 'sent',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    passcode_hash TEXT NOT NULL,
    mfa_enabled INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    device_name TEXT NOT NULL DEFAULT 'browser',
    expires_at TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
"""


class _PostgresConnectionAdapter:
    """Thin dialect adapter so DatabaseManager queries run on both SQLite and PostgreSQL (psycopg)."""

    def __init__(self, pg_conn: Any) -> None:
        self._conn = pg_conn

    def _translate(self, sql: str) -> str:
        return sql.replace("?", "%s")

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> Any:
        return self._conn.execute(self._translate(sql), params)

    def executescript(self, script: str) -> None:
        pg_script = (
            script.replace("PRAGMA foreign_keys = ON;", "")
            .replace("PRAGMA journal_mode = WAL;", "")
            .replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")
            .replace("INTEGER PRIMARY KEY CHECK (id = 1)", "INTEGER PRIMARY KEY")
        )
        for stmt in pg_script.split(";"):
            cleaned = stmt.strip()
            if cleaned:
                self._conn.execute(cleaned)


class DatabaseManager:
    """Thread-safe shared-state manager supporting SQLite (default) and PostgreSQL via DATABASE_URL."""

    def __init__(self, db_path: Path, database_url: str | None = None) -> None:
        self.db_path = Path(db_path)
        self.database_url = database_url
        self.is_postgres = bool(database_url and database_url.startswith(("postgres://", "postgresql://")))
        if not self.is_postgres:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[Any]:
        if self.is_postgres:  # pragma: no cover - used in Cloud Run / Postgres deployments
            try:
                import psycopg
                from psycopg.rows import dict_row
            except ImportError as exc:
                raise RuntimeError("DATABASE_URL is PostgreSQL, but 'psycopg' is not installed.") from exc
            pg_conn = psycopg.connect(self.database_url, row_factory=dict_row)
            adapter = _PostgresConnectionAdapter(pg_conn)
            try:
                yield adapter
                pg_conn.commit()
            except Exception:
                pg_conn.rollback()
                raise
            finally:
                pg_conn.close()
            return

        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            if not self.is_postgres:
                cols = {r["name"] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
                if "checkpoint_json" not in cols:
                    conn.execute("ALTER TABLE tasks ADD COLUMN checkpoint_json TEXT NOT NULL DEFAULT '{}'")
                if "idempotency_key" not in cols:
                    conn.execute("ALTER TABLE tasks ADD COLUMN idempotency_key TEXT")
                sr_cols = {r["name"] for r in conn.execute("PRAGMA table_info(skills_registry)").fetchall()}
                for col_name, col_def in (
                    ("error_rate", "REAL NOT NULL DEFAULT 0.0"),
                    ("practice_tasks_completed", "INTEGER NOT NULL DEFAULT 0"),
                    ("maturity_level", "INTEGER NOT NULL DEFAULT 1"),
                    ("maturity_label", "TEXT NOT NULL DEFAULT 'LEVEL 1: Learning'"),
                    ("service_launch_proposal_json", "TEXT NOT NULL DEFAULT '{}'"),
                ):
                    if col_name not in sr_cols:
                        conn.execute(f"ALTER TABLE skills_registry ADD COLUMN {col_name} {col_def}")
                tq_cols = {r["name"] for r in conn.execute("PRAGMA table_info(task_queue)").fetchall()}
                if "queue_lane" not in tq_cols:
                    conn.execute("ALTER TABLE task_queue ADD COLUMN queue_lane TEXT NOT NULL DEFAULT 'client_work'")
                if "priority" not in tq_cols:
                    conn.execute("ALTER TABLE task_queue ADD COLUMN priority INTEGER NOT NULL DEFAULT 1")
                if "idempotency_key" not in tq_cols:
                    conn.execute("ALTER TABLE task_queue ADD COLUMN idempotency_key TEXT")
                if "fencing_token" not in tq_cols:
                    conn.execute("ALTER TABLE task_queue ADD COLUMN fencing_token INTEGER NOT NULL DEFAULT 0")
                job_cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()}
                if "fingerprint" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN fingerprint TEXT NOT NULL DEFAULT ''")
                if "expires_at" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN expires_at TEXT")
                if "suitability_score" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN suitability_score REAL NOT NULL DEFAULT 0.0")
                plat_cols = {r["name"] for r in conn.execute("PRAGMA table_info(platforms)").fetchall()}
                for col_name, col_def in (
                    ("withdrawal_fee_pct", "REAL NOT NULL DEFAULT 0.0"),
                    ("withdrawal_fee_flat_usd", "REAL NOT NULL DEFAULT 0.0"),
                    ("regional_eligibility", "TEXT NOT NULL DEFAULT 'global'"),
                ):
                    if col_name not in plat_cols:
                        conn.execute(f"ALTER TABLE platforms ADD COLUMN {col_name} {col_def}")
                pp_cols = {r["name"] for r in conn.execute("PRAGMA table_info(platform_policies)").fetchall()}
                for col_name, col_def in (
                    ("tos_automation_policy", "TEXT NOT NULL DEFAULT 'manual_session_only'"),
                    ("regional_eligibility", "TEXT NOT NULL DEFAULT 'global'"),
                    ("withdrawal_fee_pct", "REAL NOT NULL DEFAULT 0.0"),
                    ("withdrawal_fee_flat_usd", "REAL NOT NULL DEFAULT 0.0"),
                ):
                    if col_name not in pp_cols:
                        conn.execute(f"ALTER TABLE platform_policies ADD COLUMN {col_name} {col_def}")
                app_cols = {r["name"] for r in conn.execute("PRAGMA table_info(approvals)").fetchall()}
                if "content_hash" not in app_cols:
                    conn.execute("ALTER TABLE approvals ADD COLUMN content_hash TEXT NOT NULL DEFAULT ''")
                if "action_details_json" not in app_cols:
                    conn.execute("ALTER TABLE approvals ADD COLUMN action_details_json TEXT NOT NULL DEFAULT '{}'")
                prop_cols = {r["name"] for r in conn.execute("PRAGMA table_info(proposals)").fetchall()}
                if "content_hash" not in prop_cols:
                    conn.execute("ALTER TABLE proposals ADD COLUMN content_hash TEXT NOT NULL DEFAULT ''")
                aip_cols = {r["name"] for r in conn.execute("PRAGMA table_info(ai_providers)").fetchall()}
                for col_name, col_def in (
                    ("provider_type", "TEXT NOT NULL DEFAULT 'openai_compatible'"),
                    ("supports_tools", "INTEGER NOT NULL DEFAULT 1"),
                    ("supports_streaming", "INTEGER NOT NULL DEFAULT 1"),
                    ("supports_structured_output", "INTEGER NOT NULL DEFAULT 1"),
                    ("discovered_models_json", "TEXT NOT NULL DEFAULT '[]'"),
                    ("combos_json", "TEXT NOT NULL DEFAULT '[]'"),
                ):
                    if col_name not in aip_cols:
                        conn.execute(f"ALTER TABLE ai_providers ADD COLUMN {col_name} {col_def}")
                aiu_cols = {r["name"] for r in conn.execute("PRAGMA table_info(ai_usage)").fetchall()}
                for col_name, col_def in (
                    ("agent_name", "TEXT NOT NULL DEFAULT ''"),
                    ("task_complexity", "TEXT NOT NULL DEFAULT 'standard'"),
                    ("success", "INTEGER NOT NULL DEFAULT 1"),
                    ("error_info", "TEXT NOT NULL DEFAULT ''"),
                ):
                    if col_name not in aiu_cols:
                        conn.execute(f"ALTER TABLE ai_usage ADD COLUMN {col_name} {col_def}")
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_idempotency
                    ON tasks(idempotency_key)
                    WHERE idempotency_key IS NOT NULL
                """
            )
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_task_queue_idempotency
                    ON task_queue(idempotency_key)
                    WHERE idempotency_key IS NOT NULL
                """
            )
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_fingerprint
                    ON jobs(fingerprint)
                    WHERE fingerprint != ''
                """
            )

    # ------------------------------------------------------------------
    # Tasks, Messages & Audit
    # ------------------------------------------------------------------
    def ping(self) -> bool:
        with self.connect() as conn:
            conn.execute("SELECT 1").fetchone()
            return True

    def create_task(self, task: AgentTask) -> None:
        assert_no_plaintext_secrets(task.input_data)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO tasks (
                    task_id, run_id, assigned_agent, action, input_data_json,
                    expected_output, status, execution_timestamp, error_info,
                    approval_status, output_data_json, checkpoint_json, idempotency_key, attempt
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task.task_id,
                    task.run_id,
                    task.assigned_agent,
                    task.action,
                    json.dumps(task.input_data),
                    task.expected_output,
                    task.status,
                    task.execution_timestamp,
                    task.error_info,
                    task.approval_status,
                    json.dumps(task.output_data),
                    json.dumps(task.checkpoint),
                    task.idempotency_key,
                    task.attempt,
                ),
            )

    def get_task_by_idempotency_key(self, idempotency_key: str) -> AgentTask | None:
        with self.connect() as conn:
            r = conn.execute(
                "SELECT * FROM tasks WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()
            if not r:
                return None
            return AgentTask(
                task_id=r["task_id"],
                run_id=r["run_id"],
                assigned_agent=r["assigned_agent"],
                action=r["action"],
                input_data=json.loads(r["input_data_json"]),
                expected_output=r["expected_output"],
                status=r["status"],
                execution_timestamp=r["execution_timestamp"],
                error_info=r["error_info"],
                approval_status=r["approval_status"],
                output_data=json.loads(r["output_data_json"]),
                checkpoint=json.loads(r["checkpoint_json"]),
                idempotency_key=r["idempotency_key"],
                attempt=r["attempt"],
            )

    def save_task_checkpoint(self, task_id: str, checkpoint: dict[str, Any]) -> None:
        assert_no_plaintext_secrets(checkpoint)
        with self.connect() as conn:
            conn.execute(
                "UPDATE tasks SET checkpoint_json = ?, execution_timestamp = ? WHERE task_id = ?",
                (json.dumps(checkpoint), utc_now_iso(), task_id),
            )

    def update_task(
        self,
        task_id: str,
        *,
        status: str | None = None,
        error_info: str | None = None,
        approval_status: str | None = None,
        output_data: dict[str, Any] | None = None,
        checkpoint: dict[str, Any] | None = None,
        attempt: int | None = None,
    ) -> None:
        updates: list[str] = ["execution_timestamp = ?"]
        params: list[Any] = [utc_now_iso()]
        if status is not None:
            updates.append("status = ?")
            params.append(status)
        if error_info is not None:
            updates.append("error_info = ?")
            params.append(error_info)
        if approval_status is not None:
            updates.append("approval_status = ?")
            params.append(approval_status)
        if output_data is not None:
            assert_no_plaintext_secrets(output_data)
            updates.append("output_data_json = ?")
            params.append(json.dumps(output_data))
        if checkpoint is not None:
            assert_no_plaintext_secrets(checkpoint)
            updates.append("checkpoint_json = ?")
            params.append(json.dumps(checkpoint))
        if attempt is not None:
            updates.append("attempt = ?")
            params.append(attempt)
        params.append(task_id)
        with self.connect() as conn:
            conn.execute(f"UPDATE tasks SET {', '.join(updates)} WHERE task_id = ?", params)

    def list_tasks(self, run_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if run_id:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE run_id = ? ORDER BY rowid DESC LIMIT ?", (run_id, limit)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM tasks ORDER BY rowid DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def record_agent_message(self, msg: AgentMessage) -> None:
        assert_no_plaintext_secrets(msg.payload)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_messages (
                    message_id, run_id, task_id, sender_agent, recipient_agent,
                    message_type, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg.message_id,
                    msg.run_id,
                    msg.task_id,
                    msg.sender_agent,
                    msg.recipient_agent,
                    msg.message_type,
                    json.dumps(msg.payload),
                    msg.created_at,
                ),
            )

    def list_agent_messages(self, run_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if run_id:
                rows = conn.execute(
                    "SELECT * FROM agent_messages WHERE run_id = ? ORDER BY rowid DESC LIMIT ?",
                    (run_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM agent_messages ORDER BY rowid DESC LIMIT ?", (limit,)
                ).fetchall()
            return [dict(r) for r in rows]

    def log_audit(
        self,
        actor: str,
        event_type: str,
        entity_type: str,
        entity_id: str | int = "",
        details: dict[str, Any] | None = None,
    ) -> int:
        payload = details or {}
        assert_no_plaintext_secrets(payload)
        now = utc_now_iso()
        serialized = json.dumps(payload)
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO audit_log (actor, event_type, entity_type, entity_id, details_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (actor, event_type, entity_type, str(entity_id), serialized, now),
            )
            conn.execute(
                """
                INSERT INTO audit_logs (actor, event_type, entity_type, entity_id, details_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (actor, event_type, entity_type, str(entity_id), serialized, now),
            )
            return int(cur.lastrowid)

    def list_audit_log(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Platforms
    # ------------------------------------------------------------------
    def upsert_platform(self, platform: Platform) -> int:
        with self.connect() as conn:
            existing = conn.execute("SELECT id FROM platforms WHERE name = ?", (platform.name,)).fetchone()
            if existing:
                pid = int(existing["id"])
                conn.execute(
                    """
                    UPDATE platforms SET
                        url = ?, registration_fee_usd = ?, bidding_fee_usd = ?,
                        free_bid_limit_per_month = ?, commission_rate_pct = ?,
                        withdrawal_fee_pct = ?, withdrawal_fee_flat_usd = ?, regional_eligibility = ?,
                        free_registration = ?, free_bidding = ?, payment_protection = ?,
                        trust_score = ?, legitimacy_score = ?, priority_rank = ?,
                        tos_automation_policy = ?, supports_categories_json = ?,
                        verification_report = ?, status = ?, notes = ?
                    WHERE id = ?
                    """,
                    (
                        platform.url,
                        platform.registration_fee_usd,
                        platform.bidding_fee_usd,
                        platform.free_bid_limit_per_month,
                        platform.commission_rate_pct,
                        platform.withdrawal_fee_pct,
                        platform.withdrawal_fee_flat_usd,
                        platform.regional_eligibility,
                        int(platform.free_registration),
                        int(platform.free_bidding),
                        platform.payment_protection,
                        platform.trust_score,
                        platform.legitimacy_score,
                        platform.priority_rank,
                        platform.tos_automation_policy,
                        json.dumps(platform.supports_categories),
                        platform.verification_report,
                        platform.status,
                        platform.notes,
                        pid,
                    ),
                )
                return pid
            cur = conn.execute(
                """
                INSERT INTO platforms (
                    name, url, registration_fee_usd, bidding_fee_usd, free_bid_limit_per_month,
                    commission_rate_pct, withdrawal_fee_pct, withdrawal_fee_flat_usd, regional_eligibility,
                    free_registration, free_bidding, payment_protection,
                    trust_score, legitimacy_score, priority_rank, tos_automation_policy,
                    supports_categories_json, verification_report, status, notes, discovered_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    platform.name,
                    platform.url,
                    platform.registration_fee_usd,
                    platform.bidding_fee_usd,
                    platform.free_bid_limit_per_month,
                    platform.commission_rate_pct,
                    platform.withdrawal_fee_pct,
                    platform.withdrawal_fee_flat_usd,
                    platform.regional_eligibility,
                    int(platform.free_registration),
                    int(platform.free_bidding),
                    platform.payment_protection,
                    platform.trust_score,
                    platform.legitimacy_score,
                    platform.priority_rank,
                    platform.tos_automation_policy,
                    json.dumps(platform.supports_categories),
                    platform.verification_report,
                    platform.status,
                    platform.notes,
                    platform.discovered_at,
                ),
            )
            return int(cur.lastrowid)

    def list_platforms(self) -> list[Platform]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM platforms
                ORDER BY
                    CASE WHEN status = 'rejected_upfront_fee' THEN 1 ELSE 0 END ASC,
                    free_registration DESC,
                    free_bidding DESC,
                    priority_rank ASC,
                    trust_score DESC
                """
            ).fetchall()
            out: list[Platform] = []
            for r in rows:
                keys = set(r.keys()) if hasattr(r, "keys") else set()
                out.append(
                    Platform(
                        id=r["id"],
                        name=r["name"],
                        url=r["url"],
                        registration_fee_usd=r["registration_fee_usd"],
                        bidding_fee_usd=r["bidding_fee_usd"],
                        free_bid_limit_per_month=r["free_bid_limit_per_month"],
                        commission_rate_pct=r["commission_rate_pct"],
                        withdrawal_fee_pct=float(r["withdrawal_fee_pct"]) if "withdrawal_fee_pct" in keys else 0.0,
                        withdrawal_fee_flat_usd=float(r["withdrawal_fee_flat_usd"]) if "withdrawal_fee_flat_usd" in keys else 0.0,
                        regional_eligibility=str(r["regional_eligibility"]) if "regional_eligibility" in keys else "global",
                        free_registration=bool(r["free_registration"]),
                        free_bidding=bool(r["free_bidding"]),
                        payment_protection=r["payment_protection"],
                        trust_score=r["trust_score"],
                        legitimacy_score=r["legitimacy_score"],
                        priority_rank=r["priority_rank"],
                        tos_automation_policy=r["tos_automation_policy"],
                        supports_categories=json.loads(r["supports_categories_json"]),
                        verification_report=r["verification_report"],
                        status=r["status"],
                        notes=r["notes"],
                        discovered_at=r["discovered_at"],
                    )
                )
            return out

    def upsert_platform_policy(self, policy: PlatformPolicy) -> PlatformPolicy:
        now_iso = policy.last_verified_at or utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO platform_policies (
                    platform_name, source_url, automation_permitted, tos_automation_policy,
                    regional_eligibility, withdrawal_fee_pct, withdrawal_fee_flat_usd, tos_summary, last_verified_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(platform_name) DO UPDATE SET
                    source_url = excluded.source_url,
                    automation_permitted = excluded.automation_permitted,
                    tos_automation_policy = excluded.tos_automation_policy,
                    regional_eligibility = excluded.regional_eligibility,
                    withdrawal_fee_pct = excluded.withdrawal_fee_pct,
                    withdrawal_fee_flat_usd = excluded.withdrawal_fee_flat_usd,
                    tos_summary = excluded.tos_summary,
                    last_verified_at = excluded.last_verified_at
                """,
                (
                    policy.platform_name,
                    policy.source_url,
                    int(policy.automation_permitted and policy.tos_automation_policy == "permitted"),
                    policy.tos_automation_policy,
                    policy.regional_eligibility,
                    policy.withdrawal_fee_pct,
                    policy.withdrawal_fee_flat_usd,
                    policy.tos_summary,
                    now_iso,
                ),
            )
            row = conn.execute(
                "SELECT id FROM platform_policies WHERE platform_name = ?", (policy.platform_name,)
            ).fetchone()
            if row:
                policy.id = int(row["id"])
        policy.last_verified_at = now_iso
        return policy

    def _row_to_platform_policy(self, r: sqlite3.Row) -> PlatformPolicy:
        keys = set(r.keys()) if hasattr(r, "keys") else set()
        return PlatformPolicy(
            id=int(r["id"]),
            platform_name=str(r["platform_name"]),
            source_url=str(r["source_url"]),
            automation_permitted=bool(r["automation_permitted"]),
            tos_automation_policy=str(r["tos_automation_policy"]) if "tos_automation_policy" in keys else "manual_session_only",
            regional_eligibility=str(r["regional_eligibility"]) if "regional_eligibility" in keys else "global",
            withdrawal_fee_pct=float(r["withdrawal_fee_pct"]) if "withdrawal_fee_pct" in keys else 0.0,
            withdrawal_fee_flat_usd=float(r["withdrawal_fee_flat_usd"]) if "withdrawal_fee_flat_usd" in keys else 0.0,
            tos_summary=str(r["tos_summary"]),
            last_verified_at=str(r["last_verified_at"]),
        )

    def get_platform_policy(self, platform_name: str) -> PlatformPolicy | None:
        with self.connect() as conn:
            r = conn.execute(
                "SELECT * FROM platform_policies WHERE LOWER(platform_name) = LOWER(?)", (platform_name,)
            ).fetchone()
            return self._row_to_platform_policy(r) if r else None

    def list_platform_policies(self) -> list[PlatformPolicy]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM platform_policies ORDER BY platform_name ASC").fetchall()
            return [self._row_to_platform_policy(r) for r in rows]

    def is_platform_automation_permitted(self, platform_name: str) -> tuple[bool, str]:
        """Fail-closed check: disable automated actions when permission is unclear or unverified."""
        policy = self.get_platform_policy(platform_name)
        if policy is None:
            return False, f"No verified policy recorded for '{platform_name}'; automated actions disabled."
        if policy.tos_automation_policy != "permitted" or not policy.automation_permitted:
            return (
                False,
                f"Automated actions disabled for '{platform_name}' (policy='{policy.tos_automation_policy}', "
                f"source='{policy.source_url}', verified={policy.last_verified_at}).",
            )
        return True, f"Verified automated permission recorded at {policy.source_url}"

    def get_platform_by_name(self, name: str) -> Platform | None:
        for p in self.list_platforms():
            if p.name.lower() == name.lower():
                return p
        return None

    # ------------------------------------------------------------------
    # User Profile & Accounts
    # ------------------------------------------------------------------
    def save_user_profile(self, profile: UserProfile) -> None:
        assert_no_plaintext_secrets(profile.model_dump())
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO user_profile (
                    id, full_name, headline, bio, skills_json, hourly_rate_usd,
                    experience_years, portfolio_items_json, certifications_json,
                    languages_json, availability_hours_per_week, verified_real_identity, updated_at
                ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    full_name = excluded.full_name,
                    headline = excluded.headline,
                    bio = excluded.bio,
                    skills_json = excluded.skills_json,
                    hourly_rate_usd = excluded.hourly_rate_usd,
                    experience_years = excluded.experience_years,
                    portfolio_items_json = excluded.portfolio_items_json,
                    certifications_json = excluded.certifications_json,
                    languages_json = excluded.languages_json,
                    availability_hours_per_week = excluded.availability_hours_per_week,
                    verified_real_identity = excluded.verified_real_identity,
                    updated_at = excluded.updated_at
                """,
                (
                    profile.full_name,
                    profile.headline,
                    profile.bio,
                    json.dumps(profile.skills),
                    profile.hourly_rate_usd,
                    profile.experience_years,
                    json.dumps(profile.portfolio_items),
                    json.dumps(profile.certifications),
                    json.dumps(profile.languages),
                    profile.availability_hours_per_week,
                    int(profile.verified_real_identity),
                    utc_now_iso(),
                ),
            )

    def get_user_profile(self) -> UserProfile | None:
        with self.connect() as conn:
            r = conn.execute("SELECT * FROM user_profile WHERE id = 1").fetchone()
            if not r:
                return None
            return UserProfile(
                full_name=r["full_name"],
                headline=r["headline"],
                bio=r["bio"],
                skills=json.loads(r["skills_json"]),
                hourly_rate_usd=r["hourly_rate_usd"],
                experience_years=r["experience_years"],
                portfolio_items=json.loads(r["portfolio_items_json"]),
                certifications=json.loads(r["certifications_json"]),
                languages=json.loads(r["languages_json"]),
                availability_hours_per_week=r["availability_hours_per_week"],
                verified_real_identity=bool(r["verified_real_identity"]),
                updated_at=r["updated_at"],
            )

    def register_approved_account(self, account: ApprovedAccount) -> int:
        assert_no_plaintext_secrets(account.model_dump())
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT id, account_handle FROM approved_accounts WHERE platform_id = ?",
                (account.platform_id,),
            ).fetchone()
            if existing:
                if existing["account_handle"] != account.account_handle:
                    raise DuplicateAccountError(
                        f"Platform '{account.platform_name}' already has registered account "
                        f"'{existing['account_handle']}'. Duplicate accounts are prohibited."
                    )
                aid = int(existing["id"])
                conn.execute(
                    """
                    UPDATE approved_accounts SET
                        profile_url = ?, auth_mode = ?, session_profile_dir = ?,
                        auth_status = ?, profile_completed = ?, is_active = ?, last_verified_at = ?
                    WHERE id = ?
                    """,
                    (
                        account.profile_url,
                        account.auth_mode,
                        account.session_profile_dir,
                        account.auth_status,
                        int(account.profile_completed),
                        int(account.is_active),
                        account.last_verified_at,
                        aid,
                    ),
                )
                return aid

            cur = conn.execute(
                """
                INSERT INTO approved_accounts (
                    platform_id, platform_name, account_handle, profile_url, auth_mode,
                    session_profile_dir, auth_status, profile_completed, is_active,
                    last_verified_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    account.platform_id,
                    account.platform_name,
                    account.account_handle,
                    account.profile_url,
                    account.auth_mode,
                    account.session_profile_dir,
                    account.auth_status,
                    int(account.profile_completed),
                    int(account.is_active),
                    account.last_verified_at,
                    account.created_at,
                ),
            )
            return int(cur.lastrowid)

    def list_approved_accounts(self) -> list[ApprovedAccount]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM approved_accounts ORDER BY id ASC").fetchall()
            return [
                ApprovedAccount(
                    id=r["id"],
                    platform_id=r["platform_id"],
                    platform_name=r["platform_name"],
                    account_handle=r["account_handle"],
                    profile_url=r["profile_url"],
                    auth_mode=r["auth_mode"],
                    session_profile_dir=r["session_profile_dir"],
                    auth_status=r["auth_status"],
                    profile_completed=bool(r["profile_completed"]),
                    is_active=bool(r["is_active"]),
                    last_verified_at=r["last_verified_at"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]

    def update_account_status(
        self, account_id: int, *, auth_status: str | None = None, profile_completed: bool | None = None
    ) -> None:
        updates = ["last_verified_at = ?"]
        params: list[Any] = [utc_now_iso()]
        if auth_status is not None:
            updates.append("auth_status = ?")
            params.append(auth_status)
        if profile_completed is not None:
            updates.append("profile_completed = ?")
            params.append(int(profile_completed))
        params.append(account_id)
        with self.connect() as conn:
            conn.execute(f"UPDATE approved_accounts SET {', '.join(updates)} WHERE id = ?", params)

    # ------------------------------------------------------------------
    # Jobs & Verifications
    # ------------------------------------------------------------------
    def upsert_job(self, job: JobPosting) -> tuple[int, bool]:
        fp = job.fingerprint or compute_job_fingerprint(
            platform_name=job.platform_name,
            title=job.title,
            client_name=job.client_name,
            url=job.url,
            external_job_id=job.external_job_id,
        )
        with self.connect() as conn:
            existing = conn.execute(
                """
                SELECT id FROM jobs
                WHERE (platform_id = ? AND external_job_id = ?) OR (fingerprint != '' AND fingerprint = ?)
                LIMIT 1
                """,
                (job.platform_id, job.external_job_id, fp),
            ).fetchone()
            if existing:
                jid = int(existing["id"])
                return jid, False
            cur = conn.execute(
                """
                INSERT INTO jobs (
                    platform_id, platform_name, external_job_id, title, description, category,
                    skills_required_json, requirements_json, budget_min, budget_max, budget_type,
                    currency, deadline_days, estimated_hours, client_name, client_verified_payment,
                    client_rating, client_jobs_posted, client_hire_rate, client_account_age_days,
                    url, fingerprint, expires_at, suitability_score, status, discovered_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job.platform_id,
                    job.platform_name,
                    job.external_job_id,
                    job.title,
                    job.description,
                    job.category,
                    json.dumps(job.skills_required),
                    json.dumps(job.requirements),
                    job.budget_min,
                    job.budget_max,
                    job.budget_type,
                    job.currency,
                    job.deadline_days,
                    job.estimated_hours,
                    job.client_name,
                    int(job.client_verified_payment),
                    job.client_rating,
                    job.client_jobs_posted,
                    job.client_hire_rate,
                    job.client_account_age_days,
                    job.url,
                    fp,
                    job.expires_at,
                    job.suitability_score,
                    job.status,
                    job.discovered_at,
                ),
            )
            return int(cur.lastrowid), True

    def _row_to_job(self, r: sqlite3.Row) -> JobPosting:
        keys = set(r.keys()) if hasattr(r, "keys") else set()
        return JobPosting(
            id=r["id"],
            platform_id=r["platform_id"],
            platform_name=r["platform_name"],
            external_job_id=r["external_job_id"],
            title=r["title"],
            description=r["description"],
            category=r["category"],
            skills_required=json.loads(r["skills_required_json"]),
            requirements=json.loads(r["requirements_json"]),
            budget_min=r["budget_min"],
            budget_max=r["budget_max"],
            budget_type=r["budget_type"],
            currency=r["currency"],
            deadline_days=r["deadline_days"],
            estimated_hours=r["estimated_hours"],
            client_name=r["client_name"],
            client_verified_payment=bool(r["client_verified_payment"]),
            client_rating=r["client_rating"],
            client_jobs_posted=r["client_jobs_posted"],
            client_hire_rate=r["client_hire_rate"],
            client_account_age_days=r["client_account_age_days"],
            url=r["url"],
            fingerprint=r["fingerprint"] if "fingerprint" in keys else "",
            expires_at=r["expires_at"] if "expires_at" in keys else None,
            suitability_score=float(r["suitability_score"]) if "suitability_score" in keys else 0.0,
            status=r["status"],
            discovered_at=r["discovered_at"],
        )

    def list_jobs(self, status: str | None = None) -> list[JobPosting]:
        with self.connect() as conn:
            if status:
                rows = conn.execute("SELECT * FROM jobs WHERE status = ? ORDER BY id DESC", (status,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM jobs ORDER BY id DESC").fetchall()
            return [self._row_to_job(r) for r in rows]

    def get_job(self, job_id: int) -> JobPosting | None:
        with self.connect() as conn:
            r = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_job(r) if r else None

    def save_job_verification(self, ver: JobVerification) -> int:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO job_verifications (
                    job_id, platform_trust_score, legitimacy_score, scam_risk_score, is_legitimate,
                    red_flags_json, platform_fee_pct, estimated_platform_fee_usd,
                    estimated_net_payout_usd, skill_match_score, profitability_score,
                    time_efficiency_score, overall_score, shortlisted, rationale, verified_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    platform_trust_score = excluded.platform_trust_score,
                    legitimacy_score = excluded.legitimacy_score,
                    scam_risk_score = excluded.scam_risk_score,
                    is_legitimate = excluded.is_legitimate,
                    red_flags_json = excluded.red_flags_json,
                    platform_fee_pct = excluded.platform_fee_pct,
                    estimated_platform_fee_usd = excluded.estimated_platform_fee_usd,
                    estimated_net_payout_usd = excluded.estimated_net_payout_usd,
                    skill_match_score = excluded.skill_match_score,
                    profitability_score = excluded.profitability_score,
                    time_efficiency_score = excluded.time_efficiency_score,
                    overall_score = excluded.overall_score,
                    shortlisted = excluded.shortlisted,
                    rationale = excluded.rationale,
                    verified_at = excluded.verified_at
                """,
                (
                    ver.job_id,
                    ver.platform_trust_score,
                    ver.legitimacy_score,
                    ver.scam_risk_score,
                    int(ver.is_legitimate),
                    json.dumps(ver.red_flags),
                    ver.platform_fee_pct,
                    ver.estimated_platform_fee_usd,
                    ver.estimated_net_payout_usd,
                    ver.skill_match_score,
                    ver.profitability_score,
                    ver.time_efficiency_score,
                    ver.overall_score,
                    int(ver.shortlisted),
                    ver.rationale,
                    ver.verified_at,
                ),
            )
            new_status = (
                "shortlisted"
                if ver.shortlisted
                else ("verified" if ver.is_legitimate else "rejected_scam_risk")
            )
            conn.execute("UPDATE jobs SET status = ? WHERE id = ?", (new_status, ver.job_id))
            row = conn.execute("SELECT id FROM job_verifications WHERE job_id = ?", (ver.job_id,)).fetchone()
            return int(row["id"])

    def list_verified_jobs(self, shortlisted_only: bool = False) -> list[dict[str, Any]]:
        with self.connect() as conn:
            where = "WHERE jv.is_legitimate = 1"
            if shortlisted_only:
                where += " AND jv.shortlisted = 1"
            rows = conn.execute(
                f"""
                SELECT j.*, jv.platform_trust_score, jv.legitimacy_score, jv.scam_risk_score,
                       jv.is_legitimate, jv.red_flags_json, jv.platform_fee_pct,
                       jv.estimated_platform_fee_usd, jv.estimated_net_payout_usd,
                       jv.skill_match_score, jv.profitability_score, jv.time_efficiency_score,
                       jv.overall_score, jv.shortlisted, jv.rationale, jv.verified_at
                FROM jobs j
                JOIN job_verifications jv ON j.id = jv.job_id
                {where}
                ORDER BY jv.overall_score DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Proposals & Client Messages
    # ------------------------------------------------------------------
    def create_proposal(self, proposal: Proposal) -> int:
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT id FROM proposals WHERE job_id = ? AND approval_status != 'rejected'",
                (proposal.job_id,),
            ).fetchone()
            if existing:
                return int(existing["id"])
            cur = conn.execute(
                """
                INSERT INTO proposals (
                    job_id, account_id, cover_letter, bid_amount_usd, estimated_delivery_days,
                    grounded_skills_json, grounded_portfolio_json, status, approval_status,
                    approved_by, approved_at, platform_confirmation_id, submitted_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    proposal.job_id,
                    proposal.account_id,
                    proposal.cover_letter,
                    proposal.bid_amount_usd,
                    proposal.estimated_delivery_days,
                    json.dumps(proposal.grounded_skills),
                    json.dumps(proposal.grounded_portfolio),
                    proposal.status,
                    proposal.approval_status,
                    proposal.approved_by,
                    proposal.approved_at,
                    proposal.platform_confirmation_id,
                    proposal.submitted_at,
                    proposal.created_at,
                ),
            )
            return int(cur.lastrowid)

    def list_proposals(self, approval_status: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            clauses = []
            params: list[Any] = []
            if approval_status:
                clauses.append("p.approval_status = ?")
                params.append(approval_status)
            if status:
                clauses.append("p.status = ?")
                params.append(status)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                f"""
                SELECT p.*, j.title AS job_title, j.platform_name, j.url AS job_url
                FROM proposals p
                JOIN jobs j ON p.job_id = j.id
                {where}
                ORDER BY p.id DESC
                """,
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    def set_proposal_approval(self, proposal_id: int, approved: bool, actor: str = "human_owner") -> None:
        approval = ApprovalStatus.APPROVED.value if approved else ApprovalStatus.REJECTED.value
        status = "approved" if approved else "rejected"
        with self.connect() as conn:
            row = conn.execute(
                "SELECT job_id, cover_letter, bid_amount_usd FROM proposals WHERE id = ?", (proposal_id,)
            ).fetchone()
            content_hash = (
                compute_content_hash(
                    {
                        "job_id": int(row["job_id"]),
                        "cover_letter": str(row["cover_letter"]),
                        "bid_amount_usd": round(float(row["bid_amount_usd"]), 2),
                    }
                )
                if row
                else ""
            )
            conn.execute(
                """
                UPDATE proposals SET approval_status = ?, status = ?, approved_by = ?, approved_at = ?, content_hash = ?
                WHERE id = ?
                """,
                (approval, status, actor, utc_now_iso(), content_hash, proposal_id),
            )
        self.log_audit(actor, f"proposal_{approval}", "proposal", proposal_id, {"content_hash": content_hash})

    def mark_proposal_submitted(self, proposal_id: int, platform_confirmation_id: str) -> None:
        if not platform_confirmation_id or not platform_confirmation_id.strip():
            raise UnconfirmedActionError("Cannot mark proposal submitted without platform confirmation ID.")
        with self.connect() as conn:
            row = conn.execute(
                "SELECT job_id, cover_letter, bid_amount_usd, approval_status, content_hash FROM proposals WHERE id = ?",
                (proposal_id,),
            ).fetchone()
            if not row or row["approval_status"] != ApprovalStatus.APPROVED.value:
                raise ApprovalRequiredError("Proposal must be approved by human before submission.")
            stored_hash = str(row["content_hash"] or "")
            if stored_hash:
                current_hash = compute_content_hash(
                    {
                        "job_id": int(row["job_id"]),
                        "cover_letter": str(row["cover_letter"]),
                        "bid_amount_usd": round(float(row["bid_amount_usd"]), 2),
                    }
                )
                if current_hash != stored_hash:
                    raise ApprovalHashMismatchError(
                        "Proposal content was modified after human approval; re-approval is required before submission."
                    )
            conn.execute(
                """
                UPDATE proposals SET status = 'submitted', approval_status = 'executed',
                    platform_confirmation_id = ?, submitted_at = ?
                WHERE id = ?
                """,
                (platform_confirmation_id.strip(), utc_now_iso(), proposal_id),
            )

    def update_proposal_outcome(self, proposal_id: int, outcome_status: str) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE proposals SET status = ? WHERE id = ?", (outcome_status, proposal_id))

    def add_client_message(self, msg: ClientMessage) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO client_messages (
                    job_id, proposal_id, sender, direction, body, intent,
                    requires_reply, draft_reply, approval_status,
                    platform_confirmation_id, sent_confirmed_at, received_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg.job_id,
                    msg.proposal_id,
                    msg.sender,
                    msg.direction,
                    msg.body,
                    msg.intent,
                    int(msg.requires_reply),
                    msg.draft_reply,
                    msg.approval_status,
                    msg.platform_confirmation_id,
                    msg.sent_confirmed_at,
                    msg.received_at,
                ),
            )
            return int(cur.lastrowid)

    def list_client_messages(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT m.*, j.title AS job_title, j.platform_name
                FROM client_messages m
                JOIN jobs j ON m.job_id = j.id
                ORDER BY m.id DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def set_message_reply_approval(
        self, message_id: int, approved: bool, edited_reply: str | None = None
    ) -> None:
        approval = ApprovalStatus.APPROVED.value if approved else ApprovalStatus.REJECTED.value
        with self.connect() as conn:
            if edited_reply is not None:
                conn.execute(
                    "UPDATE client_messages SET draft_reply = ?, approval_status = ? WHERE id = ?",
                    (edited_reply, approval, message_id),
                )
            else:
                conn.execute(
                    "UPDATE client_messages SET approval_status = ? WHERE id = ?",
                    (approval, message_id),
                )

    # ------------------------------------------------------------------
    # Projects, Milestones, QA, Transactions & Daily Reports
    # ------------------------------------------------------------------
    def create_project(self, project: Project) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO projects (
                    job_id, proposal_id, platform_id, title, project_type, scope_requirements_json,
                    budget_usd, platform_fee_usd, net_expected_usd, deadline_at, status,
                    input_files_json, deliverable_path, correction_count, contract_approved,
                    submission_approved, client_accepted, platform_submission_ref, started_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project.job_id,
                    project.proposal_id,
                    project.platform_id,
                    project.title,
                    project.project_type,
                    json.dumps(project.scope_requirements),
                    project.budget_usd,
                    project.platform_fee_usd,
                    project.net_expected_usd,
                    project.deadline_at,
                    project.status,
                    json.dumps(project.input_files),
                    project.deliverable_path,
                    project.correction_count,
                    int(project.contract_approved),
                    int(project.submission_approved),
                    int(project.client_accepted),
                    project.platform_submission_ref,
                    project.started_at,
                    project.completed_at,
                ),
            )
            return int(cur.lastrowid)

    def _row_to_project(self, r: sqlite3.Row) -> Project:
        return Project(
            id=r["id"],
            job_id=r["job_id"],
            proposal_id=r["proposal_id"],
            platform_id=r["platform_id"],
            title=r["title"],
            project_type=r["project_type"],
            scope_requirements=json.loads(r["scope_requirements_json"]),
            budget_usd=r["budget_usd"],
            platform_fee_usd=r["platform_fee_usd"],
            net_expected_usd=r["net_expected_usd"],
            deadline_at=r["deadline_at"],
            status=r["status"],
            input_files=json.loads(r["input_files_json"]),
            deliverable_path=r["deliverable_path"],
            correction_count=r["correction_count"],
            contract_approved=bool(r["contract_approved"]),
            submission_approved=bool(r["submission_approved"]),
            client_accepted=bool(r["client_accepted"]),
            platform_submission_ref=r["platform_submission_ref"],
            started_at=r["started_at"],
            completed_at=r["completed_at"],
        )

    def get_project(self, project_id: int) -> Project | None:
        with self.connect() as conn:
            r = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            return self._row_to_project(r) if r else None

    def list_projects(self, status: str | None = None) -> list[Project]:
        with self.connect() as conn:
            if status:
                rows = conn.execute("SELECT * FROM projects WHERE status = ? ORDER BY id DESC", (status,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM projects ORDER BY id DESC").fetchall()
            return [self._row_to_project(r) for r in rows]

    def update_project(
        self,
        project_id: int,
        *,
        status: str | None = None,
        deliverable_path: str | None = None,
        correction_count: int | None = None,
        contract_approved: bool | None = None,
        submission_approved: bool | None = None,
        client_accepted: bool | None = None,
        platform_submission_ref: str | None = None,
        completed_at: str | None = None,
    ) -> None:
        updates: list[str] = []
        params: list[Any] = []
        if status is not None:
            updates.append("status = ?")
            params.append(status)
        if deliverable_path is not None:
            updates.append("deliverable_path = ?")
            params.append(deliverable_path)
        if correction_count is not None:
            updates.append("correction_count = ?")
            params.append(correction_count)
        if contract_approved is not None:
            updates.append("contract_approved = ?")
            params.append(int(contract_approved))
        if submission_approved is not None:
            updates.append("submission_approved = ?")
            params.append(int(submission_approved))
        if client_accepted is not None:
            updates.append("client_accepted = ?")
            params.append(int(client_accepted))
        if platform_submission_ref is not None:
            updates.append("platform_submission_ref = ?")
            params.append(platform_submission_ref)
        if completed_at is not None:
            updates.append("completed_at = ?")
            params.append(completed_at)
        if not updates:
            return
        params.append(project_id)
        with self.connect() as conn:
            conn.execute(f"UPDATE projects SET {', '.join(updates)} WHERE id = ?", params)

    def create_milestone(self, ms: Milestone) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO milestones (project_id, title, due_at, amount_usd, status, client_accepted, completed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (ms.project_id, ms.title, ms.due_at, ms.amount_usd, ms.status, int(ms.client_accepted), ms.completed_at),
            )
            return int(cur.lastrowid)

    def list_milestones(self, project_id: int | None = None) -> list[Milestone]:
        with self.connect() as conn:
            if project_id is not None:
                rows = conn.execute("SELECT * FROM milestones WHERE project_id = ? ORDER BY id ASC", (project_id,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM milestones ORDER BY id DESC").fetchall()
            return [
                Milestone(
                    id=r["id"],
                    project_id=r["project_id"],
                    title=r["title"],
                    due_at=r["due_at"],
                    amount_usd=r["amount_usd"],
                    status=r["status"],
                    client_accepted=bool(r["client_accepted"]),
                    completed_at=r["completed_at"],
                )
                for r in rows
            ]

    def update_milestone(self, milestone_id: int, *, status: str, client_accepted: bool = False) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE milestones SET status = ?, client_accepted = ?, completed_at = ? WHERE id = ?",
                (status, int(client_accepted), utc_now_iso() if client_accepted else None, milestone_id),
            )

    def save_qa_report(self, report: QAReport) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO qa_reports (project_id, passed, checks_json, issues_json, correction_instructions, summary, checked_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report.project_id,
                    int(report.passed),
                    json.dumps(report.checks),
                    json.dumps(report.issues),
                    report.correction_instructions,
                    report.summary,
                    report.checked_at,
                ),
            )
            return int(cur.lastrowid)

    def get_latest_qa_report(self, project_id: int) -> QAReport | None:
        with self.connect() as conn:
            r = conn.execute(
                "SELECT * FROM qa_reports WHERE project_id = ? ORDER BY id DESC LIMIT 1", (project_id,)
            ).fetchone()
            if not r:
                return None
            return QAReport(
                id=r["id"],
                project_id=r["project_id"],
                passed=bool(r["passed"]),
                checks=json.loads(r["checks_json"]),
                issues=json.loads(r["issues_json"]),
                correction_instructions=r["correction_instructions"],
                summary=r["summary"],
                checked_at=r["checked_at"],
            )

    def record_transaction(self, tx: Transaction) -> int:
        if tx.tx_type == "earning" and (not tx.confirmed or not tx.platform_confirmation_id):
            raise UnconfirmedActionError("Earnings cannot be recorded without platform confirmation ID.")
        if tx.tx_type == "withdrawal" and tx.approval_status != ApprovalStatus.APPROVED.value:
            raise ApprovalRequiredError("Withdrawals require explicit human approval.")
        with self.connect() as conn:
            if tx.tx_type == "earning" and tx.platform_confirmation_id:
                existing = conn.execute(
                    "SELECT id FROM transactions WHERE tx_type = 'earning' AND platform_confirmation_id = ?",
                    (tx.platform_confirmation_id.strip(),),
                ).fetchone()
                if existing:
                    return int(existing["id"])
            cur = conn.execute(
                """
                INSERT INTO transactions (
                    project_id, tx_type, amount_usd, currency, description,
                    platform_confirmation_id, approval_status, confirmed, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tx.project_id,
                    tx.tx_type,
                    tx.amount_usd,
                    tx.currency,
                    tx.description,
                    tx.platform_confirmation_id,
                    tx.approval_status,
                    int(tx.confirmed),
                    tx.recorded_at,
                ),
            )
            return int(cur.lastrowid)

    def list_transactions(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM transactions ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    def get_financial_summary(self) -> dict[str, float]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT tx_type, SUM(amount_usd) AS total FROM transactions WHERE confirmed = 1 GROUP BY tx_type"
            ).fetchall()
            totals = {r["tx_type"]: float(r["total"] or 0.0) for r in rows}
            earnings = totals.get("earning", 0.0)
            expenses = totals.get("expense", 0.0)
            fees = totals.get("platform_fee", 0.0)
            withdrawals = totals.get("withdrawal", 0.0)

            estimated_pipeline = 0.0
            pending_payments = 0.0
            paid_proj_ids = {
                int(r["project_id"])
                for r in conn.execute(
                    "SELECT DISTINCT project_id FROM transactions WHERE tx_type = 'earning' AND confirmed = 1 AND project_id IS NOT NULL"
                ).fetchall()
            }
            all_projs = conn.execute(
                "SELECT id, status, budget_usd, net_expected_usd FROM projects"
            ).fetchall()
            for p in all_projs:
                pid = int(p["id"])
                if pid in paid_proj_ids:
                    continue
                net_exp = float(p["net_expected_usd"] or p["budget_usd"] or 0.0)
                st = str(p["status"])
                if st in ("delivered_awaiting_acceptance", "completed"):
                    pending_payments += net_exp
                elif st in ("awarded_pending_approval", "awarded_approved", "in_progress", "deliverable_ready_for_qa", "qa_failed_correction_requested"):
                    estimated_pipeline += net_exp

            return {
                "confirmed_earnings_usd": round(earnings, 2),
                "pending_payments_usd": round(pending_payments, 2),
                "estimated_revenue_usd": round(estimated_pipeline, 2),
                "expenses_usd": round(expenses, 2),
                "platform_fees_usd": round(fees, 2),
                "withdrawals_usd": round(withdrawals, 2),
                "net_earnings_usd": round(earnings - expenses - fees, 2),
                "available_balance_usd": round(earnings - expenses - fees - withdrawals, 2),
            }

    def save_daily_report(self, report: DailyReport) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO daily_reports (report_date, run_id, summary_json, report_markdown, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    report.report_date,
                    report.run_id,
                    json.dumps(report.summary),
                    report.report_markdown,
                    report.created_at,
                ),
            )
            return int(cur.lastrowid)

    def list_daily_reports(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM daily_reports ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Skill Registry, Versions, Tests, Service Opportunities & Portfolio
    # ------------------------------------------------------------------
    def upsert_skill(self, skill: SkillRecord, *, changelog: str = "") -> None:
        now = utc_now_iso()
        label = skill.maturity_label or SKILL_MATURITY_LABELS.get(skill.maturity_level, "LEVEL 1: Learning")
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO skills_registry (
                    skill_id, skill_name, category, version, module_path,
                    required_dependencies_json, test_results_json, accuracy_score,
                    avg_execution_ms, error_rate, practice_tasks_completed,
                    maturity_level, maturity_label, service_launch_proposal_json,
                    validation_status, production_approval_status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(skill_id) DO UPDATE SET
                    skill_name = excluded.skill_name,
                    category = excluded.category,
                    version = excluded.version,
                    module_path = excluded.module_path,
                    required_dependencies_json = excluded.required_dependencies_json,
                    test_results_json = excluded.test_results_json,
                    accuracy_score = excluded.accuracy_score,
                    avg_execution_ms = excluded.avg_execution_ms,
                    error_rate = excluded.error_rate,
                    practice_tasks_completed = excluded.practice_tasks_completed,
                    maturity_level = excluded.maturity_level,
                    maturity_label = excluded.maturity_label,
                    service_launch_proposal_json = excluded.service_launch_proposal_json,
                    validation_status = excluded.validation_status,
                    production_approval_status = excluded.production_approval_status,
                    updated_at = excluded.updated_at
                """,
                (
                    skill.skill_id,
                    skill.skill_name,
                    skill.category,
                    skill.version,
                    skill.module_path,
                    json.dumps(skill.required_dependencies),
                    json.dumps(skill.test_results),
                    skill.accuracy_score,
                    skill.avg_execution_ms,
                    skill.error_rate,
                    skill.practice_tasks_completed,
                    skill.maturity_level,
                    label,
                    json.dumps(skill.service_launch_proposal),
                    skill.validation_status,
                    skill.production_approval_status,
                    skill.created_at,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO skills (skill_id, skill_name, category, active_version, status, approved_for_production, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(skill_id) DO UPDATE SET
                    skill_name = excluded.skill_name,
                    category = excluded.category,
                    active_version = excluded.active_version,
                    status = excluded.status,
                    approved_for_production = excluded.approved_for_production,
                    updated_at = excluded.updated_at
                """,
                (
                    skill.skill_id,
                    skill.skill_name,
                    skill.category,
                    skill.version,
                    skill.validation_status,
                    int(skill.production_approval_status == "approved" and skill.maturity_level >= 4),
                    skill.created_at,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO skill_versions (skill_id, version, module_path, changelog, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(skill_id, version) DO UPDATE SET
                    module_path = excluded.module_path,
                    changelog = excluded.changelog
                """,
                (skill.skill_id, skill.version, skill.module_path, changelog or f"Updated to v{skill.version}", now),
            )

    def _row_to_skill(self, r: sqlite3.Row) -> SkillRecord:
        return SkillRecord(
            skill_id=r["skill_id"],
            skill_name=r["skill_name"],
            category=r["category"],
            version=r["version"],
            module_path=r["module_path"],
            required_dependencies=json.loads(r["required_dependencies_json"]),
            test_results=json.loads(r["test_results_json"]),
            accuracy_score=r["accuracy_score"],
            avg_execution_ms=r["avg_execution_ms"],
            error_rate=r["error_rate"],
            practice_tasks_completed=r["practice_tasks_completed"],
            maturity_level=r["maturity_level"],
            maturity_label=r["maturity_label"],
            service_launch_proposal=json.loads(r["service_launch_proposal_json"]),
            validation_status=r["validation_status"],
            production_approval_status=r["production_approval_status"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )

    def list_skill_versions(self, skill_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM skill_versions WHERE skill_id = ? ORDER BY id DESC", (skill_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    def save_skill_test(
        self,
        *,
        skill_id: str,
        version: str,
        passed: bool,
        accuracy_score: float,
        execution_ms: float,
        report: dict[str, Any],
    ) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO skill_tests (skill_id, version, passed, accuracy_score, execution_ms, report_json, tested_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (skill_id, version, int(passed), accuracy_score, execution_ms, json.dumps(report), utc_now_iso()),
            )
            return int(cur.lastrowid)

    def list_skill_tests(self, skill_id: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if skill_id:
                rows = conn.execute(
                    "SELECT * FROM skill_tests WHERE skill_id = ? ORDER BY id DESC", (skill_id,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM skill_tests ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    def upsert_service_opportunity(self, opp: ServiceOpportunity) -> int:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO service_opportunities (
                    category, service_name, skill_id, market_demand, available_jobs_count,
                    competition, required_skill_level, learning_time_hours, development_cost,
                    potential_project_budget_usd, existing_skill_compatibility,
                    risk_and_platform_restrictions, priority_score, status, discovered_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(category) DO UPDATE SET
                    service_name = excluded.service_name,
                    skill_id = excluded.skill_id,
                    market_demand = excluded.market_demand,
                    available_jobs_count = excluded.available_jobs_count,
                    competition = excluded.competition,
                    required_skill_level = excluded.required_skill_level,
                    learning_time_hours = excluded.learning_time_hours,
                    development_cost = excluded.development_cost,
                    potential_project_budget_usd = excluded.potential_project_budget_usd,
                    existing_skill_compatibility = excluded.existing_skill_compatibility,
                    risk_and_platform_restrictions = excluded.risk_and_platform_restrictions,
                    priority_score = excluded.priority_score,
                    status = excluded.status
                """,
                (
                    opp.category,
                    opp.service_name,
                    opp.skill_id,
                    opp.market_demand,
                    opp.available_jobs_count,
                    opp.competition,
                    opp.required_skill_level,
                    opp.learning_time_hours,
                    opp.development_cost,
                    opp.potential_project_budget_usd,
                    opp.existing_skill_compatibility,
                    opp.risk_and_platform_restrictions,
                    opp.priority_score,
                    opp.status,
                    opp.discovered_at,
                ),
            )
            row = conn.execute("SELECT id FROM service_opportunities WHERE category = ?", (opp.category,)).fetchone()
            return int(row["id"])

    def list_service_opportunities(self) -> list[ServiceOpportunity]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM service_opportunities ORDER BY priority_score DESC").fetchall()
            return [
                ServiceOpportunity(
                    id=r["id"],
                    category=r["category"],
                    service_name=r["service_name"],
                    skill_id=r["skill_id"],
                    market_demand=r["market_demand"],
                    available_jobs_count=r["available_jobs_count"],
                    competition=r["competition"],
                    required_skill_level=r["required_skill_level"],
                    learning_time_hours=r["learning_time_hours"],
                    development_cost=r["development_cost"],
                    potential_project_budget_usd=r["potential_project_budget_usd"],
                    existing_skill_compatibility=r["existing_skill_compatibility"],
                    risk_and_platform_restrictions=r["risk_and_platform_restrictions"],
                    priority_score=r["priority_score"],
                    status=r["status"],
                    discovered_at=r["discovered_at"],
                )
                for r in rows
            ]

    def save_portfolio_project(
        self,
        *,
        category: str,
        title: str,
        description: str,
        tools_used: list[str],
        output_dir: str,
        platform_variant: str = "general",
        label: str = "DEMO PROJECT",
        approval_status: str = "pending",
    ) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO portfolio_projects (
                    category, title, label, is_demo_sample, description,
                    tools_used_json, output_dir, platform_variant, approval_status, created_at
                ) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?)
                """,
                (
                    category,
                    title,
                    label,
                    description,
                    json.dumps(tools_used),
                    output_dir,
                    platform_variant,
                    approval_status,
                    utc_now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def list_portfolio_projects(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM portfolio_projects ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    def get_skill(self, skill_id: str) -> SkillRecord | None:
        with self.connect() as conn:
            r = conn.execute("SELECT * FROM skills_registry WHERE skill_id = ?", (skill_id,)).fetchone()
            return self._row_to_skill(r) if r else None

    def list_skills(self, approved_only: bool = False) -> list[SkillRecord]:
        with self.connect() as conn:
            if approved_only:
                rows = conn.execute(
                    """
                    SELECT * FROM skills_registry
                    WHERE validation_status = 'passed' AND production_approval_status = 'approved'
                    ORDER BY accuracy_score DESC
                    """
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM skills_registry ORDER BY updated_at DESC").fetchall()
            return [self._row_to_skill(r) for r in rows]

    def upsert_skill_gap(self, gap: SkillGap) -> int:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO skill_gaps (
                    category, skill_name, demand_score, competition_score,
                    earning_potential_score, development_cost_score, priority_score,
                    status, discovered_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(skill_name) DO UPDATE SET
                    category = excluded.category,
                    demand_score = excluded.demand_score,
                    competition_score = excluded.competition_score,
                    earning_potential_score = excluded.earning_potential_score,
                    development_cost_score = excluded.development_cost_score,
                    priority_score = excluded.priority_score,
                    status = excluded.status
                """,
                (
                    gap.category,
                    gap.skill_name,
                    gap.demand_score,
                    gap.competition_score,
                    gap.earning_potential_score,
                    gap.development_cost_score,
                    gap.priority_score,
                    gap.status,
                    gap.discovered_at,
                ),
            )
            row = conn.execute("SELECT id FROM skill_gaps WHERE skill_name = ?", (gap.skill_name,)).fetchone()
            return int(row["id"])

    def list_skill_gaps(self, status: str | None = None) -> list[SkillGap]:
        with self.connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM skill_gaps WHERE status = ? ORDER BY priority_score DESC", (status,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM skill_gaps ORDER BY priority_score DESC").fetchall()
            return [
                SkillGap(
                    id=r["id"],
                    category=r["category"],
                    skill_name=r["skill_name"],
                    demand_score=r["demand_score"],
                    competition_score=r["competition_score"],
                    earning_potential_score=r["earning_potential_score"],
                    development_cost_score=r["development_cost_score"],
                    priority_score=r["priority_score"],
                    status=r["status"],
                    discovered_at=r["discovered_at"],
                )
                for r in rows
            ]

    def update_skill_gap_status(self, skill_name: str, status: str) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE skill_gaps SET status = ? WHERE skill_name = ?", (status, skill_name))

    # ------------------------------------------------------------------
    # Distributed Task Queue, Fenced Task Leases & Reconciliation
    # ------------------------------------------------------------------
    def enqueue_task(self, qtask: QueuedTask) -> str:
        assert_no_plaintext_secrets(qtask.payload)
        with self.connect() as conn:
            if not self.is_postgres:
                conn.execute("BEGIN IMMEDIATE")
            if qtask.idempotency_key:
                existing = conn.execute(
                    "SELECT queue_id FROM task_queue WHERE idempotency_key = ?",
                    (qtask.idempotency_key,),
                ).fetchone()
                if existing:
                    return str(existing["queue_id"])
            conn.execute(
                """
                INSERT INTO task_queue (
                    queue_id, task_type, queue_lane, priority, target_env, assigned_agent, payload_json,
                    idempotency_key, fencing_token, status, lease_owner, lease_expires_at,
                    attempt, max_attempts, checkpoint_json, result_json, error_info, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    qtask.queue_id,
                    qtask.task_type,
                    qtask.queue_lane,
                    qtask.priority,
                    qtask.target_env,
                    qtask.assigned_agent,
                    json.dumps(qtask.payload),
                    qtask.idempotency_key,
                    qtask.fencing_token,
                    qtask.status,
                    qtask.lease_owner,
                    qtask.lease_expires_at,
                    qtask.attempt,
                    qtask.max_attempts,
                    json.dumps(qtask.checkpoint),
                    json.dumps(qtask.result),
                    qtask.error_info,
                    qtask.created_at,
                    qtask.updated_at,
                ),
            )
            return qtask.queue_id

    def _row_to_queued_task(self, r: sqlite3.Row) -> QueuedTask:
        keys = set(r.keys()) if hasattr(r, "keys") else set()
        return QueuedTask(
            queue_id=r["queue_id"],
            task_type=r["task_type"],
            queue_lane=r["queue_lane"],
            priority=r["priority"],
            target_env=r["target_env"],
            assigned_agent=r["assigned_agent"],
            payload=json.loads(r["payload_json"]),
            idempotency_key=r["idempotency_key"] if "idempotency_key" in keys else None,
            fencing_token=int(r["fencing_token"]) if "fencing_token" in keys else 0,
            status=r["status"],
            lease_owner=r["lease_owner"],
            lease_expires_at=r["lease_expires_at"],
            attempt=r["attempt"],
            max_attempts=r["max_attempts"],
            checkpoint=json.loads(r["checkpoint_json"]),
            result=json.loads(r["result_json"]),
            error_info=r["error_info"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )

    def _sweep_expired_leases_tx(self, conn: Any, now: str) -> dict[str, list[str]]:
        """Reclaim expired leases inside an active DB transaction, reconciling external mutations safely."""
        expired = conn.execute(
            """
            SELECT queue_id, task_type FROM task_queue
            WHERE status = 'leased' AND lease_expires_at IS NOT NULL AND lease_expires_at < ?
            """,
            (now,),
        ).fetchall()
        reconciled: list[str] = []
        requeued: list[str] = []
        for row in expired:
            qid = str(row["queue_id"])
            if is_external_mutating_action(str(row["task_type"])):
                conn.execute(
                    """
                    UPDATE task_queue
                    SET status = 'needs_reconciliation', lease_owner = NULL, lease_expires_at = NULL,
                        error_info = 'Worker lease expired during external action; reconcile before retry.',
                        updated_at = ?
                    WHERE queue_id = ? AND status = 'leased'
                    """,
                    (now, qid),
                )
                reconciled.append(qid)
            else:
                conn.execute(
                    """
                    UPDATE task_queue
                    SET status = 'queued', lease_owner = NULL, lease_expires_at = NULL, updated_at = ?
                    WHERE queue_id = ? AND status = 'leased'
                    """,
                    (now, qid),
                )
                requeued.append(qid)
            conn.execute(
                "UPDATE task_leases SET released_at = ? WHERE queue_id = ? AND released_at IS NULL",
                (now, qid),
            )
        return {"reconciled": reconciled, "requeued": requeued}

    def sweep_expired_leases(self) -> dict[str, list[str]]:
        now = utc_now_iso()
        with self.connect() as conn:
            if not self.is_postgres:
                conn.execute("BEGIN IMMEDIATE")
            return self._sweep_expired_leases_tx(conn, now)

    def lease_next_task(
        self, *, worker_id: str, target_env: str, lease_expires_at: str, queue_lane: str | None = None
    ) -> QueuedTask | None:
        now = utc_now_iso()
        with self.connect() as conn:
            if not self.is_postgres:
                conn.execute("BEGIN IMMEDIATE")
            self._sweep_expired_leases_tx(conn, now)
            if queue_lane:
                row = conn.execute(
                    """
                    SELECT * FROM task_queue
                    WHERE status = 'queued' AND target_env = ? AND queue_lane = ? AND attempt < max_attempts
                    ORDER BY priority ASC, created_at ASC LIMIT 1
                    """,
                    (target_env, queue_lane),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM task_queue
                    WHERE status = 'queued' AND target_env = ? AND attempt < max_attempts
                    ORDER BY priority ASC, created_at ASC LIMIT 1
                    """,
                    (target_env,),
                ).fetchone()
            if not row:
                return None
            qid = str(row["queue_id"])
            keys = set(row.keys()) if hasattr(row, "keys") else set()
            next_token = (int(row["fencing_token"]) if "fencing_token" in keys else 0) + 1
            cur = conn.execute(
                """
                UPDATE task_queue
                SET status = 'leased', lease_owner = ?, lease_expires_at = ?,
                    fencing_token = ?, attempt = attempt + 1, updated_at = ?
                WHERE queue_id = ? AND status = 'queued'
                """,
                (worker_id, lease_expires_at, next_token, now, qid),
            )
            if cur.rowcount == 0:
                return None
            conn.execute(
                """
                INSERT INTO task_leases (lease_id, queue_id, worker_id, fencing_token, acquired_at, expires_at, released_at)
                VALUES (?, ?, ?, ?, ?, ?, NULL)
                ON CONFLICT(queue_id) DO UPDATE SET
                    lease_id = excluded.lease_id,
                    worker_id = excluded.worker_id,
                    fencing_token = excluded.fencing_token,
                    acquired_at = excluded.acquired_at,
                    expires_at = excluded.expires_at,
                    released_at = NULL
                """,
                (new_id("lease"), qid, worker_id, next_token, now, lease_expires_at),
            )
            conn.execute(
                """
                UPDATE workers SET status = 'busy', active_task_id = ?, last_heartbeat = ?
                WHERE worker_id = ? AND status != 'disabled'
                """,
                (qid, now, worker_id),
            )
            updated = conn.execute("SELECT * FROM task_queue WHERE queue_id = ?", (qid,)).fetchone()
            return self._row_to_queued_task(updated) if updated else None

    def _assert_lease_fencing(
        self, conn: Any, queue_id: str, fencing_token: int | None, worker_id: str | None
    ) -> sqlite3.Row:
        row = conn.execute(
            "SELECT queue_id, task_type, status, lease_owner, fencing_token FROM task_queue WHERE queue_id = ?",
            (queue_id,),
        ).fetchone()
        if not row:
            raise KeyError(f"Queued task '{queue_id}' does not exist.")
        if fencing_token is not None:
            if row["status"] != "leased" or int(row["fencing_token"]) != fencing_token:
                raise StaleFencingTokenError(
                    f"Stale fencing token {fencing_token} for '{queue_id}' "
                    f"(active status={row['status']}, token={row['fencing_token']})."
                )
        if worker_id is not None and row["lease_owner"] != worker_id:
            raise StaleFencingTokenError(
                f"Worker '{worker_id}' does not hold active lease on '{queue_id}' (owner={row['lease_owner']})."
            )
        return row

    def update_queued_task_checkpoint(
        self,
        queue_id: str,
        checkpoint: dict[str, Any],
        lease_expires_at: str,
        *,
        fencing_token: int | None = None,
        worker_id: str | None = None,
    ) -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            if not self.is_postgres:
                conn.execute("BEGIN IMMEDIATE")
            if fencing_token is not None or worker_id is not None:
                self._assert_lease_fencing(conn, queue_id, fencing_token, worker_id)
            conn.execute(
                "UPDATE task_queue SET checkpoint_json = ?, lease_expires_at = ?, updated_at = ? WHERE queue_id = ?",
                (json.dumps(checkpoint), lease_expires_at, now, queue_id),
            )
            conn.execute(
                "UPDATE task_leases SET expires_at = ? WHERE queue_id = ? AND released_at IS NULL",
                (lease_expires_at, queue_id),
            )

    def complete_queued_task(
        self,
        queue_id: str,
        result: dict[str, Any],
        *,
        fencing_token: int | None = None,
        worker_id: str | None = None,
    ) -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            if not self.is_postgres:
                conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT lease_owner FROM task_queue WHERE queue_id = ?", (queue_id,)
            ).fetchone()
            if fencing_token is not None or worker_id is not None:
                row = self._assert_lease_fencing(conn, queue_id, fencing_token, worker_id)
            conn.execute(
                """
                UPDATE task_queue
                SET status = 'completed', lease_owner = NULL, lease_expires_at = NULL,
                    result_json = ?, updated_at = ?
                WHERE queue_id = ?
                """,
                (json.dumps(result), now, queue_id),
            )
            conn.execute(
                "UPDATE task_leases SET released_at = ? WHERE queue_id = ? AND released_at IS NULL",
                (now, queue_id),
            )
            if row and row["lease_owner"]:
                conn.execute(
                    """
                    UPDATE workers SET status = 'idle', active_task_id = '', last_heartbeat = ?
                    WHERE worker_id = ? AND status != 'disabled'
                    """,
                    (now, row["lease_owner"]),
                )

    def fail_queued_task(
        self,
        queue_id: str,
        error_info: str,
        *,
        requeue: bool = False,
        fencing_token: int | None = None,
        worker_id: str | None = None,
        needs_reconciliation: bool = False,
    ) -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            if not self.is_postgres:
                conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT task_type, lease_owner FROM task_queue WHERE queue_id = ?", (queue_id,)
            ).fetchone()
            if fencing_token is not None or worker_id is not None:
                row = self._assert_lease_fencing(conn, queue_id, fencing_token, worker_id)
            if needs_reconciliation:
                new_status = "needs_reconciliation"
            elif requeue:
                if row and is_external_mutating_action(str(row["task_type"])):
                    new_status = "needs_reconciliation"
                else:
                    new_status = "queued"
            else:
                new_status = "failed"
            conn.execute(
                """
                UPDATE task_queue
                SET status = ?, lease_owner = NULL, lease_expires_at = NULL,
                    error_info = ?, updated_at = ?
                WHERE queue_id = ?
                """,
                (new_status, error_info, now, queue_id),
            )
            conn.execute(
                "UPDATE task_leases SET released_at = ? WHERE queue_id = ? AND released_at IS NULL",
                (now, queue_id),
            )
            if row and row["lease_owner"]:
                conn.execute(
                    """
                    UPDATE workers SET status = 'idle', active_task_id = '', last_heartbeat = ?
                    WHERE worker_id = ? AND status != 'disabled'
                    """,
                    (now, row["lease_owner"]),
                )

    def reconcile_queued_task(
        self,
        queue_id: str,
        *,
        confirmed_completed: bool,
        confirmation_ref: str = "",
        actor: str = "human_owner",
    ) -> QueuedTask:
        """Resolve an uncertain external-action task safely without duplicate execution."""
        now = utc_now_iso()
        with self.connect() as conn:
            if not self.is_postgres:
                conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM task_queue WHERE queue_id = ?", (queue_id,)).fetchone()
            if not row:
                raise KeyError(f"Queued task '{queue_id}' not found for reconciliation.")
            if confirmed_completed:
                result_payload = {
                    "reconciled": True,
                    "confirmed_completed": True,
                    "confirmation_ref": confirmation_ref,
                    "reconciled_at": now,
                }
                conn.execute(
                    """
                    UPDATE task_queue
                    SET status = 'completed', lease_owner = NULL, lease_expires_at = NULL,
                        result_json = ?, error_info = '', updated_at = ?
                    WHERE queue_id = ?
                    """,
                    (json.dumps(result_payload), now, queue_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE task_queue
                    SET status = 'queued', lease_owner = NULL, lease_expires_at = NULL,
                        error_info = 'Reconciled as not executed; safe to retry', updated_at = ?
                    WHERE queue_id = ?
                    """,
                    (now, queue_id),
                )
            updated = conn.execute("SELECT * FROM task_queue WHERE queue_id = ?", (queue_id,)).fetchone()
            assert updated is not None
            task_obj = self._row_to_queued_task(updated)
        self.log_audit(
            actor,
            "external_action_reconciled",
            "task_queue",
            queue_id,
            {"confirmed_completed": confirmed_completed, "confirmation_ref": confirmation_ref},
        )
        return task_obj

    def list_task_leases(self, active_only: bool = False) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if active_only:
                rows = conn.execute(
                    "SELECT * FROM task_leases WHERE released_at IS NULL ORDER BY acquired_at DESC"
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM task_leases ORDER BY acquired_at DESC").fetchall()
            return [dict(r) for r in rows]

    def list_queued_tasks(self, status: str | None = None, limit: int = 100) -> list[QueuedTask]:
        with self.connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM task_queue WHERE status = ? ORDER BY created_at DESC LIMIT ?", (status, limit)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM task_queue ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
            return [self._row_to_queued_task(r) for r in rows]

    def save_worker_checkpoint(self, cp: WorkerCheckpoint) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO worker_checkpoints (worker_id, run_id, last_task_id, state_json, status, heartbeat_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(worker_id) DO UPDATE SET
                    run_id = excluded.run_id,
                    last_task_id = excluded.last_task_id,
                    state_json = excluded.state_json,
                    status = excluded.status,
                    heartbeat_at = excluded.heartbeat_at
                """,
                (cp.worker_id, cp.run_id, cp.last_task_id, json.dumps(cp.state), cp.status, utc_now_iso()),
            )

    def list_worker_checkpoints(self) -> list[WorkerCheckpoint]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM worker_checkpoints ORDER BY heartbeat_at DESC").fetchall()
            return [
                WorkerCheckpoint(
                    worker_id=r["worker_id"],
                    run_id=r["run_id"],
                    last_task_id=r["last_task_id"],
                    state=json.loads(r["state_json"]),
                    status=r["status"],
                    heartbeat_at=r["heartbeat_at"],
                )
                for r in rows
            ]

    # ------------------------------------------------------------------
    # Cost Ledger, System State, Telegram Logs & Encrypted Tokens
    # ------------------------------------------------------------------
    def record_cost(self, entry: CostEntry) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO cost_ledger (category, provider, units, unit_type, estimated_cost_usd, details_json, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.category,
                    entry.provider,
                    entry.units,
                    entry.unit_type,
                    entry.estimated_cost_usd,
                    json.dumps(entry.details),
                    entry.recorded_at,
                ),
            )
            return int(cur.lastrowid)

    def get_cost_summary(self, *, since_prefix: str | None = None) -> dict[str, Any]:
        with self.connect() as conn:
            if since_prefix:
                rows = conn.execute(
                    """
                    SELECT category, SUM(estimated_cost_usd) AS total
                    FROM cost_ledger WHERE recorded_at LIKE ?
                    GROUP BY category
                    """,
                    (f"{since_prefix}%",),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT category, SUM(estimated_cost_usd) AS total FROM cost_ledger GROUP BY category"
                ).fetchall()
            by_cat = {r["category"]: round(float(r["total"] or 0.0), 4) for r in rows}
            total = round(sum(by_cat.values()), 4)
            return {"total_usd": total, "by_category": by_cat}

    def list_costs(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM cost_ledger ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def set_system_state(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO system_state (state_key, state_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(state_key) DO UPDATE SET
                    state_value = excluded.state_value,
                    updated_at = excluded.updated_at
                """,
                (key, value, utc_now_iso()),
            )

    def get_system_state(self, key: str, default: str | None = None) -> str | None:
        with self.connect() as conn:
            r = conn.execute("SELECT state_value FROM system_state WHERE state_key = ?", (key,)).fetchone()
            return str(r["state_value"]) if r else default

    def log_telegram_command(
        self, telegram_user_id: str, command: str, authorized: bool, response_summary: str
    ) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO telegram_logs (telegram_user_id, command, authorized, response_summary, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (telegram_user_id, command, int(authorized), response_summary[:500], utc_now_iso()),
            )
            return int(cur.lastrowid)

    def save_encrypted_token(self, token_name: str, ciphertext: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO encrypted_tokens (token_name, ciphertext, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(token_name) DO UPDATE SET
                    ciphertext = excluded.ciphertext,
                    updated_at = excluded.updated_at
                """,
                (token_name, ciphertext, utc_now_iso()),
            )

    def get_encrypted_token(self, token_name: str) -> str | None:
        with self.connect() as conn:
            r = conn.execute(
                "SELECT ciphertext FROM encrypted_tokens WHERE token_name = ?", (token_name,)
            ).fetchone()
            return str(r["ciphertext"]) if r else None

    # ------------------------------------------------------------------
    # Approvals, Task History & Schema Inspection
    # ------------------------------------------------------------------
    def list_tables(self) -> list[str]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            ).fetchall()
            return [str(r["name"]) for r in rows]

    def create_approval(
        self,
        *,
        entity_type: str,
        entity_id: str | int,
        action: str,
        requested_by: str,
        notes: str = "",
        content_payload: dict[str, Any] | str | None = None,
        content_hash: str = "",
    ) -> int:
        resolved_hash = content_hash or compute_content_hash(content_payload)
        details_json = (
            json.dumps(content_payload if isinstance(content_payload, dict) else {"summary": content_payload})
            if content_payload is not None
            else "{}"
        )
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO approvals (
                    entity_type, entity_id, action, requested_by, status, notes,
                    content_hash, action_details_json, requested_at
                )
                VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?)
                """,
                (entity_type, str(entity_id), action, requested_by, notes, resolved_hash, details_json, utc_now_iso()),
            )
            return int(cur.lastrowid)

    def verify_approval_for_action(
        self,
        *,
        entity_type: str,
        entity_id: str | int,
        action: str,
        content_payload: dict[str, Any] | str | None = None,
        approval_id: int | None = None,
    ) -> dict[str, Any]:
        """Verify an active human approval exists AND matches the payload content hash."""
        with self.connect() as conn:
            if approval_id is not None:
                row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM approvals
                    WHERE entity_type = ? AND entity_id = ? AND action = ?
                    ORDER BY id DESC LIMIT 1
                    """,
                    (entity_type, str(entity_id), action),
                ).fetchone()
        if not row:
            raise ApprovalRequiredError(
                f"No approval record found for {entity_type}:{entity_id} action='{action}'."
            )
        rec = dict(row)
        if rec["status"] != "approved":
            raise ApprovalRequiredError(
                f"Action '{action}' on {entity_type}:{entity_id} has status='{rec['status']}'; approval required."
            )
        stored_hash = str(rec.get("content_hash") or "")
        if stored_hash and content_payload is not None:
            actual_hash = compute_content_hash(content_payload)
            if actual_hash != stored_hash:
                raise ApprovalHashMismatchError(
                    f"Content hash mismatch for approval {rec['id']} ({action}); re-approval required."
                )
        return rec

    def resolve_approval(
        self,
        approval_id: int,
        *,
        approved: bool,
        decided_by: str = "human_owner",
        notes: str = "",
    ) -> None:
        status = "approved" if approved else "rejected"
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE approvals SET status = ?, decided_by = ?, notes = ?, decided_at = ?
                WHERE id = ?
                """,
                (status, decided_by, notes, utc_now_iso(), approval_id),
            )
        self.log_audit(decided_by, f"approval_{status}", "approval", approval_id, {"notes": notes})

    def list_approvals(self, status: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM approvals WHERE status = ? ORDER BY id DESC", (status,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM approvals ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    def record_task_history(
        self,
        *,
        task_id: str,
        run_id: str,
        agent_name: str,
        action: str,
        status: str,
        summary: str = "",
        error_info: str = "",
    ) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO task_history (task_id, run_id, agent_name, action, status, summary, error_info, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (task_id, run_id, agent_name, action, status, summary[:400], error_info[:400], utc_now_iso()),
            )
            return int(cur.lastrowid)

    def list_task_history(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM task_history ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Central Control Plane Lease, Workers, Agent Status & Backup (Phase 1)
    # ------------------------------------------------------------------
    def claim_control_plane_lease(
        self,
        leader_id: str,
        environment: str,
        *,
        lease_seconds: int = 60,
        lock_name: str = "primary_control_plane",
    ) -> ControlPlaneLease:
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        expires_iso = (now_dt + timedelta(seconds=lease_seconds)).isoformat()
        with self.connect() as conn:
            if not self.is_postgres:
                conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM control_plane_lease WHERE lock_name = ?", (lock_name,)
            ).fetchone()
            if row is None:
                conn.execute(
                    """
                    INSERT INTO control_plane_lease (
                        lock_name, leader_id, environment, fencing_token, heartbeat_at, lease_expires_at
                    ) VALUES (?, ?, ?, 1, ?, ?)
                    """,
                    (lock_name, leader_id, environment, now_iso, expires_iso),
                )
                return ControlPlaneLease(
                    lock_name=lock_name,
                    leader_id=leader_id,
                    environment=environment,
                    fencing_token=1,
                    heartbeat_at=now_iso,
                    lease_expires_at=expires_iso,
                )

            existing_leader = str(row["leader_id"])
            is_expired = (not existing_leader) or (str(row["lease_expires_at"]) <= now_iso)
            if existing_leader and existing_leader != leader_id and not is_expired:
                raise ControlPlaneConflictError(
                    f"Control Plane lease '{lock_name}' actively held by '{existing_leader}' until {row['lease_expires_at']}."
                )

            new_token = int(row["fencing_token"]) + (1 if existing_leader != leader_id or is_expired else 0)
            conn.execute(
                """
                UPDATE control_plane_lease
                SET leader_id = ?, environment = ?, fencing_token = ?, heartbeat_at = ?, lease_expires_at = ?
                WHERE lock_name = ?
                """,
                (leader_id, environment, new_token, now_iso, expires_iso, lock_name),
            )
            return ControlPlaneLease(
                lock_name=lock_name,
                leader_id=leader_id,
                environment=environment,
                fencing_token=new_token,
                heartbeat_at=now_iso,
                lease_expires_at=expires_iso,
            )

    def get_control_plane_lease(self, lock_name: str = "primary_control_plane") -> ControlPlaneLease | None:
        with self.connect() as conn:
            r = conn.execute(
                "SELECT * FROM control_plane_lease WHERE lock_name = ?", (lock_name,)
            ).fetchone()
            if not r or not str(r["leader_id"]):
                return None
            return ControlPlaneLease(
                lock_name=str(r["lock_name"]),
                leader_id=str(r["leader_id"]),
                environment=str(r["environment"]),
                fencing_token=int(r["fencing_token"]),
                heartbeat_at=str(r["heartbeat_at"]),
                lease_expires_at=str(r["lease_expires_at"]),
            )

    def release_control_plane_lease(
        self, leader_id: str, fencing_token: int, *, lock_name: str = "primary_control_plane"
    ) -> bool:
        # Preserve row & monotonic fencing_token across releases by expiring lease and clearing owner.
        with self.connect() as conn:
            cur = conn.execute(
                """
                UPDATE control_plane_lease
                SET leader_id = '', lease_expires_at = '1970-01-01T00:00:00+00:00'
                WHERE lock_name = ? AND leader_id = ? AND fencing_token = ?
                """,
                (lock_name, leader_id, fencing_token),
            )
            return cur.rowcount > 0

    def validate_fencing_token(
        self, leader_id: str, fencing_token: int, *, lock_name: str = "primary_control_plane"
    ) -> bool:
        now_iso = utc_now_iso()
        with self.connect() as conn:
            r = conn.execute(
                """
                SELECT leader_id, fencing_token, lease_expires_at
                FROM control_plane_lease WHERE lock_name = ?
                """,
                (lock_name,),
            ).fetchone()
            if not r:
                return False
            return (
                str(r["leader_id"]) == leader_id
                and int(r["fencing_token"]) == fencing_token
                and str(r["lease_expires_at"]) > now_iso
            )

    def register_worker(self, worker: WorkerRegistration) -> WorkerRegistration:
        now_iso = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO workers (
                    worker_id, worker_name, environment, arch, capabilities_json,
                    status, active_task_id, last_heartbeat, fencing_token, metadata_json, registered_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(worker_id) DO UPDATE SET
                    worker_name = excluded.worker_name,
                    environment = excluded.environment,
                    arch = excluded.arch,
                    capabilities_json = excluded.capabilities_json,
                    status = excluded.status,
                    active_task_id = excluded.active_task_id,
                    last_heartbeat = excluded.last_heartbeat,
                    fencing_token = excluded.fencing_token,
                    metadata_json = excluded.metadata_json
                """,
                (
                    worker.worker_id,
                    worker.worker_name,
                    worker.environment,
                    worker.arch,
                    json.dumps(worker.capabilities),
                    worker.status,
                    worker.active_task_id,
                    now_iso,
                    worker.fencing_token,
                    json.dumps(worker.metadata),
                    worker.registered_at or now_iso,
                ),
            )
        worker.last_heartbeat = now_iso
        return worker

    def heartbeat_worker(self, worker_id: str, *, status: str = "idle", active_task_id: str = "") -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                """
                UPDATE workers SET status = ?, active_task_id = ?, last_heartbeat = ?
                WHERE worker_id = ? AND status != 'disabled'
                """,
                (status, active_task_id, utc_now_iso(), worker_id),
            )
            return cur.rowcount > 0

    def set_worker_status(self, worker_id: str, status: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE workers SET status = ?, last_heartbeat = ? WHERE worker_id = ?",
                (status, utc_now_iso(), worker_id),
            )

    def list_workers(self, environment: str | None = None) -> list[WorkerRegistration]:
        with self.connect() as conn:
            if environment:
                rows = conn.execute(
                    "SELECT * FROM workers WHERE environment = ? ORDER BY registered_at ASC", (environment,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM workers ORDER BY registered_at ASC").fetchall()
            return [
                WorkerRegistration(
                    worker_id=str(r["worker_id"]),
                    worker_name=str(r["worker_name"]),
                    environment=str(r["environment"]),
                    arch=str(r["arch"]),
                    capabilities=json.loads(r["capabilities_json"]),
                    status=str(r["status"]),
                    active_task_id=str(r["active_task_id"]),
                    last_heartbeat=str(r["last_heartbeat"]),
                    fencing_token=int(r["fencing_token"]),
                    metadata=json.loads(r["metadata_json"]),
                    registered_at=str(r["registered_at"]),
                )
                for r in rows
            ]

    def upsert_agent_status(
        self, agent_name: str, status: str, *, active_task_id: str = "", metadata: dict[str, Any] | None = None
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_status (agent_name, status, active_task_id, last_run_at, metadata_json)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(agent_name) DO UPDATE SET
                    status = excluded.status,
                    active_task_id = excluded.active_task_id,
                    last_run_at = excluded.last_run_at,
                    metadata_json = excluded.metadata_json
                """,
                (agent_name, status, active_task_id, utc_now_iso(), json.dumps(metadata or {})),
            )

    def list_agent_statuses(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM agent_status ORDER BY agent_name ASC").fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["metadata"] = json.loads(d.pop("metadata_json", "{}"))
                out.append(d)
            return out

    def backup_database(self, destination_path: Path) -> Path:
        """Create a consistent backup copy of the active database."""
        dest = Path(destination_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not self.is_postgres:
            src_conn = sqlite3.connect(str(self.db_path), timeout=30.0)
            dst_conn = sqlite3.connect(str(dest))
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
                src_conn.close()
            self.log_audit("DatabaseManager", "database_backup_created", "database", str(dest))
            return dest
        # PostgreSQL logical snapshot export
        snapshot = {
            "tables": self.list_tables(),
            "exported_at": utc_now_iso(),
        }
        dest.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
        return dest

    # ------------------------------------------------------------------
    # Multi-Provider AI Gateway Persistence (Phase 3)
    # ------------------------------------------------------------------
    def upsert_ai_provider(self, provider: AIProviderRecord) -> AIProviderRecord:
        now_iso = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO ai_providers (
                    provider_id, provider_name, provider_type, base_url, is_free_tier,
                    enabled, priority_rank, supports_tools, supports_streaming,
                    supports_structured_output, discovered_models_json, combos_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(provider_id) DO UPDATE SET
                    provider_name = excluded.provider_name,
                    provider_type = excluded.provider_type,
                    base_url = excluded.base_url,
                    is_free_tier = excluded.is_free_tier,
                    enabled = excluded.enabled,
                    priority_rank = excluded.priority_rank,
                    supports_tools = excluded.supports_tools,
                    supports_streaming = excluded.supports_streaming,
                    supports_structured_output = excluded.supports_structured_output,
                    discovered_models_json = excluded.discovered_models_json,
                    combos_json = excluded.combos_json,
                    updated_at = excluded.updated_at
                """,
                (
                    provider.provider_id,
                    provider.provider_name,
                    provider.provider_type,
                    provider.base_url,
                    int(provider.is_free_tier),
                    int(provider.enabled),
                    provider.priority_rank,
                    int(provider.supports_tools),
                    int(provider.supports_streaming),
                    int(provider.supports_structured_output),
                    json.dumps(provider.discovered_models),
                    json.dumps(provider.combos),
                    now_iso,
                ),
            )
        provider.updated_at = now_iso
        return provider

    def list_ai_providers(self, enabled_only: bool = False) -> list[AIProviderRecord]:
        with self.connect() as conn:
            if enabled_only:
                rows = conn.execute(
                    "SELECT * FROM ai_providers WHERE enabled = 1 ORDER BY priority_rank ASC, provider_id ASC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM ai_providers ORDER BY priority_rank ASC, provider_id ASC"
                ).fetchall()
            out: list[AIProviderRecord] = []
            for r in rows:
                keys = set(r.keys()) if hasattr(r, "keys") else set()
                out.append(
                    AIProviderRecord(
                        provider_id=str(r["provider_id"]),
                        provider_name=str(r["provider_name"]),
                        provider_type=str(r["provider_type"]) if "provider_type" in keys else "openai_compatible",
                        base_url=str(r["base_url"]),
                        is_free_tier=bool(r["is_free_tier"]),
                        enabled=bool(r["enabled"]),
                        priority_rank=int(r["priority_rank"]),
                        supports_tools=bool(r["supports_tools"]) if "supports_tools" in keys else True,
                        supports_streaming=bool(r["supports_streaming"]) if "supports_streaming" in keys else True,
                        supports_structured_output=(
                            bool(r["supports_structured_output"]) if "supports_structured_output" in keys else True
                        ),
                        discovered_models=json.loads(r["discovered_models_json"]) if "discovered_models_json" in keys else [],
                        combos=json.loads(r["combos_json"]) if "combos_json" in keys else [],
                        updated_at=str(r["updated_at"]),
                    )
                )
            return out

    def record_ai_usage(self, usage: AIUsageRecord) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO ai_usage (
                    provider_id, model_name, agent_name, task_complexity,
                    prompt_tokens, completion_tokens, estimated_cost_usd,
                    latency_ms, success, error_info, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    usage.provider_id,
                    usage.model_name,
                    usage.agent_name,
                    usage.task_complexity,
                    usage.prompt_tokens,
                    usage.completion_tokens,
                    usage.estimated_cost_usd,
                    usage.latency_ms,
                    int(usage.success),
                    usage.error_info[:400],
                    usage.created_at,
                ),
            )
            return int(cur.lastrowid)

    def list_ai_usage(self, limit: int = 100) -> list[AIUsageRecord]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM ai_usage ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            out: list[AIUsageRecord] = []
            for r in rows:
                keys = set(r.keys()) if hasattr(r, "keys") else set()
                out.append(
                    AIUsageRecord(
                        id=int(r["id"]),
                        provider_id=str(r["provider_id"]),
                        model_name=str(r["model_name"]),
                        agent_name=str(r["agent_name"]) if "agent_name" in keys else "",
                        task_complexity=str(r["task_complexity"]) if "task_complexity" in keys else "standard",
                        prompt_tokens=int(r["prompt_tokens"]),
                        completion_tokens=int(r["completion_tokens"]),
                        estimated_cost_usd=float(r["estimated_cost_usd"]),
                        latency_ms=float(r["latency_ms"]),
                        success=bool(r["success"]) if "success" in keys else True,
                        error_info=str(r["error_info"]) if "error_info" in keys else "",
                        created_at=str(r["created_at"]),
                    )
                )
            return out

    def get_provider_performance_stats(self) -> dict[str, dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT provider_id,
                       COUNT(*) AS total_calls,
                       SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END) AS ok_calls,
                       AVG(latency_ms) AS avg_latency_ms,
                       SUM(estimated_cost_usd) AS total_cost_usd
                FROM ai_usage
                GROUP BY provider_id
                """
            ).fetchall()
            stats: dict[str, dict[str, Any]] = {}
            for r in rows:
                total = int(r["total_calls"] or 0)
                ok = int(r["ok_calls"] or 0)
                stats[str(r["provider_id"])] = {
                    "total_calls": total,
                    "success_rate": round(ok / total, 4) if total else 1.0,
                    "avg_latency_ms": round(float(r["avg_latency_ms"] or 0.0), 2),
                    "total_cost_usd": round(float(r["total_cost_usd"] or 0.0), 6),
                }
            return stats

    # ------------------------------------------------------------------
    # Users, Authenticated Mobile/Web Sessions & Device Revocation
    # ------------------------------------------------------------------
    def upsert_user(
        self, *, user_id: str, username: str, passcode_hash: str, mfa_enabled: bool = False
    ) -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO users (user_id, username, passcode_hash, mfa_enabled, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(username) DO UPDATE SET
                    passcode_hash = excluded.passcode_hash,
                    mfa_enabled = excluded.mfa_enabled,
                    updated_at = excluded.updated_at
                """,
                (user_id, username, passcode_hash, int(mfa_enabled), now, now),
            )

    def get_user(self, username: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            r = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
            return dict(r) if r else None

    def create_user_session(
        self, *, session_id: str, user_id: str, token_hash: str, device_name: str, expires_at: str
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO user_sessions (session_id, user_id, token_hash, device_name, expires_at, revoked, created_at)
                VALUES (?, ?, ?, ?, ?, 0, ?)
                """,
                (session_id, user_id, token_hash, device_name, expires_at, utc_now_iso()),
            )

    def validate_user_session(self, token_hash: str) -> dict[str, Any] | None:
        now = utc_now_iso()
        with self.connect() as conn:
            r = conn.execute(
                """
                SELECT s.session_id, s.user_id, s.device_name, s.expires_at, s.revoked, u.username
                FROM user_sessions s
                JOIN users u ON s.user_id = u.user_id
                WHERE s.token_hash = ? AND s.revoked = 0 AND s.expires_at > ?
                """,
                (token_hash, now),
            ).fetchone()
            return dict(r) if r else None

    def list_user_sessions(self, user_id: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if user_id:
                rows = conn.execute(
                    "SELECT session_id, user_id, device_name, expires_at, revoked, created_at FROM user_sessions WHERE user_id = ? ORDER BY created_at DESC",
                    (user_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT session_id, user_id, device_name, expires_at, revoked, created_at FROM user_sessions ORDER BY created_at DESC"
                ).fetchall()
            return [dict(r) for r in rows]

    def revoke_user_session(self, session_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                "UPDATE user_sessions SET revoked = 1 WHERE session_id = ? AND revoked = 0",
                (session_id,),
            )
            return cur.rowcount > 0

    def list_audit_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def list_notifications(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def record_notification(
        self,
        *,
        event_type: str,
        channel: str,
        title: str,
        body: str,
        delivery_status: str = "sent",
    ) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO notifications (event_type, channel, title, body, delivery_status, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (event_type, channel, title, body, delivery_status, utc_now_iso()),
            )
            return int(cur.lastrowid)

