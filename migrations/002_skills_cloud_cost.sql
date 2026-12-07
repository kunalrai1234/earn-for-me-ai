-- Migration 002: Self-Learning Skill Registry, Cloud Task Queue, Checkpoints, Cost Ledger & Remote Commands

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
    validation_status TEXT NOT NULL DEFAULT 'untested',
    production_approval_status TEXT NOT NULL DEFAULT 'pending_validation',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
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
    target_env TEXT NOT NULL DEFAULT 'cloud',
    assigned_agent TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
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
