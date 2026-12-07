-- Migration 001: Initial 8-Agent Core Schema (SQLite & PostgreSQL compatible core types)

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

CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_idempotency
    ON tasks(idempotency_key)
    WHERE idempotency_key IS NOT NULL;

CREATE TABLE IF NOT EXISTS agent_messages (
    message_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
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
    id INTEGER PRIMARY KEY,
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
    platform_id INTEGER NOT NULL,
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
    platform_id INTEGER NOT NULL,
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
    status TEXT NOT NULL DEFAULT 'discovered',
    discovered_at TEXT NOT NULL,
    UNIQUE(platform_id, external_job_id)
);

CREATE TABLE IF NOT EXISTS job_verifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL UNIQUE,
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
    job_id INTEGER NOT NULL,
    account_id INTEGER,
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
    job_id INTEGER NOT NULL,
    proposal_id INTEGER,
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
    job_id INTEGER NOT NULL,
    proposal_id INTEGER,
    platform_id INTEGER NOT NULL,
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
    project_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    due_at TEXT NOT NULL,
    amount_usd REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    client_accepted INTEGER NOT NULL DEFAULT 0,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS qa_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    passed INTEGER NOT NULL,
    checks_json TEXT NOT NULL DEFAULT '{}',
    issues_json TEXT NOT NULL DEFAULT '[]',
    correction_instructions TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    checked_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER,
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
