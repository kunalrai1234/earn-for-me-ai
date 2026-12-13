"""Configuration management for the Autonomous Freelancing Multi-Agent System."""

from __future__ import annotations

import os
import socket
from enum import Enum
from pathlib import Path
from pydantic import BaseModel, Field


class ExecutionMode(str, Enum):
    LOCAL_ONLY = "LOCAL_ONLY"
    CLOUD_ONLY = "CLOUD_ONLY"
    HYBRID = "HYBRID"
    FREE_FIRST = "FREE_FIRST"
    MANUAL = "MANUAL"


def get_project_root() -> Path:
    return Path(__file__).resolve().parents[2]


ALL_15_CATEGORIES: list[str] = [
    "excel_automation",
    "data_entry",
    "data_cleaning",
    "pdf_to_excel",
    "web_research",
    "web_scraping",
    "document_formatting",
    "word_google_docs",
    "powerpoint_presentations",
    "data_analysis",
    "product_listing_management",
    "image_processing",
    "python_automation",
    "research_and_reporting",
    "virtual_assistant",
]

LEGACY_CATEGORY_ALIASES: list[str] = [
    "excel",
    "pdf_conversion",
    "excel_dashboards",
    "data_visualization",
    "business_reports",
]


class AgencyConfig(BaseModel):
    """Runtime configuration with human-in-the-loop gates, cloud worker, skill benchmarks, and cost limits."""

    project_root: Path = Field(default_factory=get_project_root)
    data_dir: Path | None = None
    db_path: Path | None = None
    database_url: str | None = None
    firestore_project_id: str | None = None
    deliverables_dir: Path | None = None
    browser_profiles_dir: Path | None = None
    skills_library_dir: Path | None = None

    # Gemini API settings
    gemini_model: str = "gemini-4-hydrogen"
    gemini_fast_model: str = "gemini-3.5-flash-lite"

    # Browser automation starts disabled until discovery, verification, and proposals are tested.
    browser_automation_enabled: bool = False
    browser_headless: bool = False
    browser_mode: str = "manual_handoff"  # chrome_mcp | playwright_cdp | manual_handoff
    chrome_cdp_url: str = "http://127.0.0.1:9222"

    # Mandatory human-in-the-loop compliance gates
    require_human_approval_for_bids: bool = True
    require_human_approval_for_contracts: bool = True
    require_human_approval_for_submissions: bool = True
    require_human_approval_for_withdrawals: bool = True
    require_human_approval_for_replies: bool = True

    # Reliability & QA correction loop
    max_retries: int = 3
    retry_base_delay_seconds: float = 0.25
    max_qa_correction_loops: int = 2

    # Filtering & scoring thresholds
    min_job_score: float = 55.0
    min_budget_usd: float = 15.0
    max_scam_risk_score: float = 35.0
    min_platform_trust_score: float = 65.0
    target_categories: list[str] = Field(
        default_factory=lambda: [*ALL_15_CATEGORIES, *LEGACY_CATEGORY_ALIASES]
    )

    # Self-learning skill validation thresholds
    skill_benchmark_min_accuracy: float = 85.0
    max_skill_build_attempts: int = 2

    # Cloud, Storage, Queue, Email, GitHub & Telegram settings
    storage_backend: str = "local"  # local | gcs
    gcs_bucket_name: str = ""
    cloud_worker_url: str = "http://127.0.0.1:8080"
    cloud_poll_interval_seconds: float = 5.0
    scheduled_discovery_interval_seconds: float = 1800.0
    task_lease_seconds: int = 120

    # Hybrid Control Plane, Execution Modes & OmniRoute Defaults
    execution_mode: str = ExecutionMode.FREE_FIRST.value
    control_plane_id: str = "primary_control_plane"
    control_plane_role: str = "primary"  # primary | worker
    worker_environment: str = "windows_local"  # windows_local | cloud_run | oracle_free | colab
    user_region: str = "IN"
    omniroute_base_url: str = "http://localhost:20128/v1"
    free_first_budget_target_inr: float = 0.0
    require_approval_for_paid_resources: bool = True
    telegram_allowed_user_ids: list[str] = Field(default_factory=list)
    smtp_host: str = ""
    smtp_port: int = 587
    alert_email_to: str = ""
    github_repo: str = ""
    log_level: str = "INFO"

    # Cost Control
    low_cost_mode: bool = True
    max_daily_spend_usd: float = 2.0
    max_monthly_spend_usd: float = 25.0

    def model_post_init(self, __context: object) -> None:
        if self.data_dir is None:
            self.data_dir = self.project_root / "data"
        if self.db_path is None:
            self.db_path = self.data_dir / "agency.db"
        if self.deliverables_dir is None:
            self.deliverables_dir = self.data_dir / "deliverables"
        if self.browser_profiles_dir is None:
            self.browser_profiles_dir = self.data_dir / "browser_profiles"
        if self.skills_library_dir is None:
            self.skills_library_dir = self.project_root / "src" / "freelancing_agency" / "skills" / "library"

        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.deliverables_dir.mkdir(parents=True, exist_ok=True)
        self.browser_profiles_dir.mkdir(parents=True, exist_ok=True)
        self.skills_library_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_env(cls, project_root: Path | None = None) -> "AgencyConfig":
        root = project_root or get_project_root()
        db_override = os.environ.get("AGENCY_DB_PATH")
        allowed_raw = os.environ.get("TELEGRAM_ALLOWED_USER_IDS", "")
        allowed_ids = [uid.strip() for uid in allowed_raw.split(",") if uid.strip()]
        return cls(
            project_root=root,
            db_path=Path(db_override) if db_override else None,
            database_url=os.environ.get("DATABASE_URL") or None,
            firestore_project_id=os.environ.get("GOOGLE_CLOUD_PROJECT") or None,
            gemini_model=os.environ.get("AGENCY_GEMINI_MODEL", "gemini-4-hydrogen"),
            gemini_fast_model=os.environ.get("AGENCY_GEMINI_FAST_MODEL", "gemini-3.5-flash-lite"),
            browser_automation_enabled=os.environ.get("AGENCY_BROWSER_AUTOMATION", "false").lower() == "true",
            browser_mode=os.environ.get("AGENCY_BROWSER_MODE", "manual_handoff"),
            chrome_cdp_url=os.environ.get("CHROME_CDP_URL", "http://127.0.0.1:9222"),
            storage_backend=os.environ.get("AGENCY_STORAGE_BACKEND", "local"),
            gcs_bucket_name=os.environ.get("GCS_BUCKET_NAME", ""),
            cloud_worker_url=os.environ.get("CLOUD_WORKER_URL", "http://127.0.0.1:8080"),
            telegram_allowed_user_ids=allowed_ids,
            smtp_host=os.environ.get("SMTP_HOST", ""),
            smtp_port=int(os.environ.get("SMTP_PORT", "587")),
            alert_email_to=os.environ.get("ALERT_EMAIL_TO", ""),
            github_repo=os.environ.get("GITHUB_REPOSITORY", ""),
            log_level=os.environ.get("AGENCY_LOG_LEVEL", "INFO"),
            low_cost_mode=os.environ.get("AGENCY_LOW_COST_MODE", "true").lower() == "true",
            max_daily_spend_usd=float(os.environ.get("AGENCY_MAX_DAILY_SPEND_USD", "2.0")),
            max_monthly_spend_usd=float(os.environ.get("AGENCY_MAX_MONTHLY_SPEND_USD", "25.0")),
            execution_mode=os.environ.get("AGENCY_EXECUTION_MODE", ExecutionMode.FREE_FIRST.value),
            control_plane_id=os.environ.get("AGENCY_CONTROL_PLANE_ID", f"cp_{socket.gethostname()}"),
            control_plane_role=os.environ.get("AGENCY_CONTROL_PLANE_ROLE", "primary"),
            worker_environment=os.environ.get("AGENCY_WORKER_ENV", "windows_local"),
            scheduled_discovery_interval_seconds=float(
                os.environ.get("AGENCY_DISCOVERY_INTERVAL_SECONDS", "1800.0")
            ),
            omniroute_base_url=os.environ.get("OMNIROUTE_BASE_URL", "http://localhost:20128/v1"),
        )
