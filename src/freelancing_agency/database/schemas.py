"""Domain, orchestration, skill registry, cloud queue, and cost schemas."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str = "") -> str:
    uid = uuid.uuid4().hex[:12]
    return f"{prefix}_{uid}" if prefix else uid


class JobCategory(str, Enum):
    EXCEL = "excel"
    EXCEL_AUTOMATION = "excel_automation"
    DATA_ENTRY = "data_entry"
    DATA_CLEANING = "data_cleaning"
    PDF_CONVERSION = "pdf_conversion"
    PDF_TO_EXCEL = "pdf_to_excel"
    WEB_RESEARCH = "web_research"
    WEB_SCRAPING = "web_scraping"
    DOCUMENT_FORMATTING = "document_formatting"
    WORD_GOOGLE_DOCS = "word_google_docs"
    POWERPOINT_PRESENTATIONS = "powerpoint_presentations"
    DATA_ANALYSIS = "data_analysis"
    PRODUCT_LISTING_MANAGEMENT = "product_listing_management"
    IMAGE_PROCESSING = "image_processing"
    PYTHON_AUTOMATION = "python_automation"
    RESEARCH_AND_REPORTING = "research_and_reporting"
    VIRTUAL_ASSISTANT = "virtual_assistant"
    OTHER = "other"


class ApprovalStatus(str, Enum):
    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"


class TaskStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    RETRYING = "retrying"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"


class AgentTask(BaseModel):
    task_id: str = Field(default_factory=lambda: new_id("task"))
    run_id: str
    assigned_agent: str
    action: str
    input_data: dict[str, Any] = Field(default_factory=dict)
    expected_output: str = ""
    status: str = TaskStatus.QUEUED.value
    execution_timestamp: str = Field(default_factory=utc_now_iso)
    error_info: str = ""
    approval_status: str = ApprovalStatus.NOT_REQUIRED.value
    output_data: dict[str, Any] = Field(default_factory=dict)
    checkpoint: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = None
    attempt: int = 1


class AgentMessage(BaseModel):
    message_id: str = Field(default_factory=lambda: new_id("msg"))
    run_id: str
    task_id: str
    sender_agent: str
    recipient_agent: str
    message_type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)


class Platform(BaseModel):
    id: int | None = None
    name: str
    url: str
    registration_fee_usd: float = 0.0
    bidding_fee_usd: float = 0.0
    free_bid_limit_per_month: int = 0
    commission_rate_pct: float = 10.0
    withdrawal_fee_pct: float = 0.0
    withdrawal_fee_flat_usd: float = 0.0
    regional_eligibility: str = "global"
    free_registration: bool = True
    free_bidding: bool = True
    payment_protection: str = "escrow"
    trust_score: float = 0.0
    legitimacy_score: float = 0.0
    priority_rank: int = 100
    tos_automation_policy: str = "manual_session_only"
    supports_categories: list[str] = Field(default_factory=list)
    verification_report: str = ""
    status: str = "discovered"
    notes: str = ""
    discovered_at: str = Field(default_factory=utc_now_iso)


class UserProfile(BaseModel):
    full_name: str
    headline: str
    bio: str
    skills: list[str] = Field(default_factory=list)
    hourly_rate_usd: float = 25.0
    experience_years: float = 1.0
    portfolio_items: list[dict[str, str]] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=lambda: ["English"])
    availability_hours_per_week: int = 30
    verified_real_identity: bool = True
    updated_at: str = Field(default_factory=utc_now_iso)


class ApprovedAccount(BaseModel):
    id: int | None = None
    platform_id: int
    platform_name: str
    account_handle: str
    profile_url: str = ""
    auth_mode: str = "manual_browser_session"
    session_profile_dir: str = ""
    auth_status: str = "manual_handoff_required"
    profile_completed: bool = False
    is_active: bool = True
    last_verified_at: str | None = None
    created_at: str = Field(default_factory=utc_now_iso)


class JobPosting(BaseModel):
    id: int | None = None
    platform_id: int
    platform_name: str
    external_job_id: str
    title: str
    description: str
    category: str = JobCategory.OTHER.value
    skills_required: list[str] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    budget_min: float = 0.0
    budget_max: float = 0.0
    budget_type: str = "fixed"
    currency: str = "USD"
    deadline_days: int = 3
    estimated_hours: float = 4.0
    client_name: str = "Unknown Client"
    client_verified_payment: bool = False
    client_rating: float = 0.0
    client_jobs_posted: int = 0
    client_hire_rate: float = 0.0
    client_account_age_days: int = 0
    url: str = ""
    fingerprint: str = ""
    expires_at: str | None = None
    suitability_score: float = 0.0
    status: str = "discovered"
    discovered_at: str = Field(default_factory=utc_now_iso)


class JobVerification(BaseModel):
    id: int | None = None
    job_id: int
    platform_trust_score: float = 0.0
    legitimacy_score: float
    scam_risk_score: float
    is_legitimate: bool
    red_flags: list[str] = Field(default_factory=list)
    platform_fee_pct: float = 0.0
    estimated_platform_fee_usd: float = 0.0
    estimated_net_payout_usd: float = 0.0
    skill_match_score: float = 0.0
    profitability_score: float = 0.0
    time_efficiency_score: float = 0.0
    overall_score: float = 0.0
    shortlisted: bool = False
    rationale: str = ""
    verified_at: str = Field(default_factory=utc_now_iso)


class Proposal(BaseModel):
    id: int | None = None
    job_id: int
    account_id: int | None = None
    cover_letter: str
    bid_amount_usd: float
    estimated_delivery_days: int = 2
    grounded_skills: list[str] = Field(default_factory=list)
    grounded_portfolio: list[str] = Field(default_factory=list)
    status: str = "pending_approval"
    approval_status: str = ApprovalStatus.PENDING.value
    approved_by: str | None = None
    approved_at: str | None = None
    platform_confirmation_id: str | None = None
    submitted_at: str | None = None
    created_at: str = Field(default_factory=utc_now_iso)


class ClientMessage(BaseModel):
    id: int | None = None
    job_id: int
    proposal_id: int | None = None
    sender: str
    direction: str = "inbound"
    body: str
    intent: str = "general"
    requires_reply: bool = True
    draft_reply: str = ""
    approval_status: str = ApprovalStatus.PENDING.value
    platform_confirmation_id: str | None = None
    sent_confirmed_at: str | None = None
    received_at: str = Field(default_factory=utc_now_iso)


class Project(BaseModel):
    id: int | None = None
    job_id: int
    proposal_id: int | None = None
    platform_id: int
    title: str
    project_type: str
    scope_requirements: list[str] = Field(default_factory=list)
    budget_usd: float
    platform_fee_usd: float = 0.0
    net_expected_usd: float = 0.0
    deadline_at: str | None = None
    status: str = "awarded_pending_contract_approval"
    input_files: list[str] = Field(default_factory=list)
    deliverable_path: str = ""
    correction_count: int = 0
    contract_approved: bool = False
    submission_approved: bool = False
    client_accepted: bool = False
    platform_submission_ref: str | None = None
    started_at: str = Field(default_factory=utc_now_iso)
    completed_at: str | None = None


class Milestone(BaseModel):
    id: int | None = None
    project_id: int
    title: str
    due_at: str
    amount_usd: float
    status: str = "pending"
    client_accepted: bool = False
    completed_at: str | None = None


class QAReport(BaseModel):
    id: int | None = None
    project_id: int
    passed: bool
    checks: dict[str, Any] = Field(default_factory=dict)
    issues: list[str] = Field(default_factory=list)
    correction_instructions: str = ""
    summary: str = ""
    checked_at: str = Field(default_factory=utc_now_iso)


class Transaction(BaseModel):
    id: int | None = None
    project_id: int | None = None
    tx_type: str
    amount_usd: float
    currency: str = "USD"
    description: str
    platform_confirmation_id: str | None = None
    approval_status: str = ApprovalStatus.NOT_REQUIRED.value
    confirmed: bool = False
    recorded_at: str = Field(default_factory=utc_now_iso)


class DailyReport(BaseModel):
    id: int | None = None
    report_date: str
    run_id: str
    summary: dict[str, Any] = Field(default_factory=dict)
    report_markdown: str
    created_at: str = Field(default_factory=utc_now_iso)


class SkillMaturityLevel(int, Enum):
    LEARNING = 1
    BASIC_IMPLEMENTATION = 2
    TESTED_CAPABILITY = 3
    PRODUCTION_READY = 4
    ADVANCED_CAPABILITY = 5


SKILL_MATURITY_LABELS: dict[int, str] = {
    1: "LEVEL 1: Learning",
    2: "LEVEL 2: Basic implementation",
    3: "LEVEL 3: Tested capability",
    4: "LEVEL 4: Production-ready",
    5: "LEVEL 5: Advanced capability",
}


class SkillRecord(BaseModel):
    skill_id: str
    skill_name: str
    category: str
    version: str = "1.0.0"
    module_path: str
    required_dependencies: list[str] = Field(default_factory=list)
    test_results: dict[str, Any] = Field(default_factory=dict)
    accuracy_score: float = 0.0
    avg_execution_ms: float = 0.0
    error_rate: float = 0.0
    practice_tasks_completed: int = 0
    maturity_level: int = SkillMaturityLevel.LEARNING.value
    maturity_label: str = SKILL_MATURITY_LABELS[1]
    service_launch_proposal: dict[str, Any] = Field(default_factory=dict)
    validation_status: str = "untested"  # untested | passed | failed
    production_approval_status: str = "pending_validation"  # pending_validation | approved | rejected
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class ServiceOpportunity(BaseModel):
    id: int | None = None
    category: str
    service_name: str
    skill_id: str
    market_demand: float
    available_jobs_count: int = 0
    competition: float
    required_skill_level: str = "intermediate"
    learning_time_hours: float = 2.0
    development_cost: float
    potential_project_budget_usd: float
    existing_skill_compatibility: float = 50.0
    risk_and_platform_restrictions: str = "low_risk_permitted"
    priority_score: float
    status: str = "discovered"  # discovered | developing | validated | launched
    discovered_at: str = Field(default_factory=utc_now_iso)


class SkillGap(BaseModel):
    id: int | None = None
    category: str
    skill_name: str
    demand_score: float
    competition_score: float
    earning_potential_score: float
    development_cost_score: float
    priority_score: float
    status: str = "recommended"  # recommended | built | approved
    discovered_at: str = Field(default_factory=utc_now_iso)


class QueuedTask(BaseModel):
    queue_id: str = Field(default_factory=lambda: new_id("qtask"))
    task_type: str
    queue_lane: str = "client_work"  # client_work | job_discovery | skill_development | portfolio_development | quality_testing
    priority: int = 1
    target_env: str = "cloud"  # cloud | local
    assigned_agent: str
    payload: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = None
    fencing_token: int = 0
    status: str = "queued"  # queued | leased | completed | failed | needs_reconciliation
    lease_owner: str | None = None
    lease_expires_at: str | None = None
    attempt: int = 0
    max_attempts: int = 3
    checkpoint: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] = Field(default_factory=dict)
    error_info: str = ""
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class TaskLease(BaseModel):
    lease_id: str = Field(default_factory=lambda: new_id("lease"))
    queue_id: str
    worker_id: str
    fencing_token: int = 1
    acquired_at: str = Field(default_factory=utc_now_iso)
    expires_at: str = Field(default_factory=utc_now_iso)
    released_at: str | None = None


class WorkerCheckpoint(BaseModel):
    worker_id: str
    run_id: str
    last_task_id: str = ""
    state: dict[str, Any] = Field(default_factory=dict)
    status: str = "running"
    heartbeat_at: str = Field(default_factory=utc_now_iso)


class CostEntry(BaseModel):
    id: int | None = None
    category: str  # ai_api | cloud_compute | database | storage | automation
    provider: str
    units: float = 0.0
    unit_type: str = "unit"
    estimated_cost_usd: float = 0.0
    details: dict[str, Any] = Field(default_factory=dict)
    recorded_at: str = Field(default_factory=utc_now_iso)


class ControlPlaneLease(BaseModel):
    lock_name: str = "primary_control_plane"
    leader_id: str
    environment: str = "windows_local"
    fencing_token: int = 1
    heartbeat_at: str = Field(default_factory=utc_now_iso)
    lease_expires_at: str = Field(default_factory=utc_now_iso)


class WorkerRegistration(BaseModel):
    worker_id: str
    worker_name: str
    environment: str  # windows_local | cloud_run | oracle_free | colab
    arch: str = "x86_64"
    capabilities: list[str] = Field(default_factory=list)
    status: str = "idle"  # idle | busy | paused | offline | disabled
    active_task_id: str = ""
    last_heartbeat: str = Field(default_factory=utc_now_iso)
    fencing_token: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)
    registered_at: str = Field(default_factory=utc_now_iso)


class AgentStatusSnapshot(BaseModel):
    agent_name: str
    status: str = "standby"
    active_task_id: str = ""
    last_run_at: str = Field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AIProviderRecord(BaseModel):
    provider_id: str
    provider_name: str
    provider_type: str = "openai_compatible"  # omniroute | gemini | openai | anthropic | openrouter | deepseek | groq | ollama | custom_openai
    base_url: str = ""
    is_free_tier: bool = True
    enabled: bool = True
    priority_rank: int = 100
    supports_tools: bool = True
    supports_streaming: bool = True
    supports_structured_output: bool = True
    discovered_models: list[str] = Field(default_factory=list)
    combos: list[str] = Field(default_factory=list)
    updated_at: str = Field(default_factory=utc_now_iso)


class PlatformPolicy(BaseModel):
    id: int | None = None
    platform_name: str
    source_url: str = ""
    automation_permitted: bool = False
    tos_automation_policy: str = "manual_session_only"  # permitted | manual_session_only | prohibited | unclear
    regional_eligibility: str = "global"
    withdrawal_fee_pct: float = 0.0
    withdrawal_fee_flat_usd: float = 0.0
    tos_summary: str = ""
    last_verified_at: str = Field(default_factory=utc_now_iso)


class AIUsageRecord(BaseModel):
    id: int | None = None
    provider_id: str
    model_name: str
    agent_name: str = ""
    task_complexity: str = "standard"
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0
    latency_ms: float = 0.0
    success: bool = True
    error_info: str = ""
    created_at: str = Field(default_factory=utc_now_iso)
