# EARN FOR ME AI — Codebase Inventory, Traceability Matrix & Phased Roadmap

> **Master Specification:** *PROJECT: EARN FOR ME AI — Hybrid Autonomous Multi-Agent Freelancing Agency (Sections 1–27)*  
> **Strategy:** Incremental migration reusing existing tested modules under `src/freelancing_agency/`. Zero duplicate agents, schedulers, or databases.

---

## 1. Environment & Existing Codebase Inspection

### 1.1 Development Environment
- **OS:** Windows (`E:\Autonomous multiagent system`)
- **Python:** `3.13.14` (`.venv\Scripts\python.exe`)
- **Frontend Tooling Available:** Node `v26.13.0`, npm `11.20.0` (needed for Phase 9 React + TypeScript PWA)
- **Browser Available:** Google Chrome installed at `C:\Program Files\Google\Chrome\Application\chrome.exe`
- **Cloud CLI Blockers (for Phases 11–12):** `docker` and `gcloud` CLI are not currently installed on `PATH` and will need installation prior to live container builds / GCP deploys.

### 1.2 Reusable Existing Modules (`src/freelancing_agency/`)
- **11 Logical Agents (Exact Match to Section 6):**
  - `MainManagerAgent` (`orchestrator/manager.py`)
  - `JobHunterAgent` (`agents/job_hunter.py`)
  - `PlatformVerifierAgent` (`agents/platform_verifier.py`)
  - `AccountManagementAgent` (`agents/account_agent.py`)
  - `ProposalAgent` (`agents/proposal_agent.py`)
  - `WorkExecutionAgent` (`agents/work_execution.py`)
  - `QualityCheckerAgent` (`agents/quality_checker.py`)
  - `DeliveryAndEarningsAgent` (`agents/delivery_earnings.py`)
  - `SkillDiscoveryAgent` (`agents/skill_discovery.py`)
  - `SkillBuilderAgent` (`agents/skill_builder.py`)
  - `SkillValidatorAgent` (`agents/skill_validator.py`)
- **Orchestration & Queue:** `agent_registry.py`, `task_router.py`, `task_queue.py`, `state_machine.py`
- **Persistence:** `database/schemas.py`, `database/repositories.py` (SQLite + `_PostgresConnectionAdapter`), `database/firestore.py`
- **Desktop & Workers:** `desktop/instance_lock.py`, `desktop/local_runner.py`, `desktop/tray_app.py`, `local_agent/cloud_sync.py`, `local_agent/local_executor.py`, `local_agent/windows_startup.py`
- **API, UI, Notifications & Security:** `api/app.py`, `api/routes.py`, `api/webhooks.py`, `dashboard/app.py` (Streamlit 15-section app), `notifications/`, `security.py`, `cost_control.py`, root `.bat` launchers, `infrastructure/` IaC templates.

---

## 2. Conflict Resolution Log

| Area | Prior Prompt / State | Master Spec Rule | Resolution |
|---|---|---|---|
| **Job discovery cadence** | `AgencyConfig.scheduled_discovery_interval_seconds = 3600.0` & `hourly_discovery.py` | Section 17: Default `30 minutes` across deployments | Set default interval to `1800.0` seconds (30 min); Phase 2 unifies scheduling into `PersistentTaskQueue` |
| **Default spending / Free-First** | `max_daily_spend_usd = 2.0`, `max_monthly_spend_usd = 25.0` | Sections 3 & 18: `FREE-FIRST` mode, INR 0 default target | Set default `execution_mode = FREE_FIRST` (`free_first_budget_target_inr = 0.0`, paid actions gated behind approval); preserve configurable caps |
| **Authoritative Control Plane vs Competing Managers** | Local + Cloud managers could run independently | Sections 4 & 12: One authoritative control plane + fenced leader election | Add `ControlPlane` with `control_plane_lease` fencing tokens & single authoritative DB per installation |
| **Dashboard UI stack** | Streamlit `dashboard/app.py` | Section 13: FastAPI backend + React/TS responsive PWA | Keep Streamlit working in Phases 1–8; migrate incrementally to FastAPI + React/TS PWA in Phase 9 |
| **Windows shortcut name & scripts** | Shortcut `AI Freelancing Agency.lnk`, 6 `.bat` files | Section 21: Shortcut `Earn for Me AI`, 7 `.bat` files (+ `start_browser_worker.bat`) | Add `start_browser_worker.bat` in Phase 6; update shortcut cleanly in Phase 10 |

---

## 3. Requirements Traceability Matrix (Sections 1–27)

| Spec Section | Requirement Summary | Existing Coverage | Phase 1 Delivery | Target Phase(s) |
|---|---|---|---|---|
| **§1–3** Objectives, Environments, Hybrid Modes | 4 environments + 5 selectable modes (`LOCAL_ONLY`, `CLOUD_ONLY`, `HYBRID`, `FREE_FIRST`, `MANUAL`) | Partial (`AgencyConfig`, `local_agent/`) | `ExecutionMode` enum + mode selection in `AgencyConfig` & `ControlPlane` | Phases 1, 11–13 |
| **§4** Central Control Plane | Authoritative control plane, worker reg, fencing protection, audit, backups | Partial (`manager.py`, `repositories.py`) | `ControlPlane` class + `control_plane_lease` + `workers` + `backup_database` | **Phase 1** |
| **§5** Duplicate Work Prevention | Unique IDs, fingerprints, leases, heartbeats, fencing tokens, external reconciliation | Partial (`task_queue.py`, `local_runner.py`) | `task_leases` table schema added; fencing & atomic claim logic queued | **Phase 2** |
| **§6** 11-Agent Architecture | Exactly 11 logical agents registered once | Complete (`manager.py`, `agent_registry.py`) | Verified 11 agents intact; `ControlPlane` attached to `MainManagerAgent` | **Phase 1** |
| **§7–8** Continuous Skill Dev & Portfolio | 13-step learning workflow, Levels 1–5, `DEMO PROJECT` portfolio system | Implemented (`skill_*`, `portfolio_projects`) | Preserved; approval-gated demo flow aligned | Phases 1, 7 |
| **§9–10** Chrome MCP, CDP & Remote Browser Worker | Chrome DevTools MCP (`chrome://inspect/#remote-debugging`), Playwright CDP, manual handoff, `WAITING_FOR_LOCAL_WORKER` | Partial (`integrations/browser.py`) | Matrix mapped | **Phase 6** |
| **§11** Multi-Provider AI Gateway | Shared gateway for OmniRoute (`localhost:20128/v1`), Gemini, OpenAI, Anthropic, OpenRouter, DeepSeek, Groq, Ollama | Gemini only (`integrations/gemini.py`) | `ai_providers` & `ai_usage` tables defined | **Phase 3** |
| **§12** Central Database & Storage | Single authoritative SQLite / PostgreSQL / Firestore, repository interface, backups | `DatabaseManager`, `FirestoreDocumentStore` | `AgencyRepository` Protocol (`repository_interface.py`) + 7 missing entity tables + `backup_database()` | **Phase 1** |
| **§13–14, §16** Responsive Dashboard, Mobile & NL | FastAPI + React/TS 21-page PWA, Light/Dark, Hindi/Hinglish/English | Streamlit 15-tab (`dashboard/app.py`), NL parser | Planned incremental migration | **Phase 9** |
| **§15** Telegram & Email | 17 Telegram commands (`/start`..`/emergency`), Gmail OAuth / SMTP | Partial (`integrations/telegram.py`, `notifications/`) | `notifications` table defined | **Phase 10** |
| **§17** Scheduling & Priority | 30-min discovery, Priority 1–8 queues, unified queue scheduler | APScheduler (`desktop/local_runner.py`), `hourly_discovery.py` | Default `1800.0`s set in `AgencyConfig` | **Phase 2** |
| **§18–20** Free-First, Security, Approvals | INR 0 target, keyring, redaction, 14 approval gates | `cost_control.py`, `security.py`, `approvals` table | Circular import fixed in `security.py` | Phases 1, 3, 5, 11 |
| **§21, §23, §27** Windows App, Deployments, Colab, Docs | Windows `.bat` + tray, Cloud Run, Oracle ARM64/AMD64, Colab notebook, Hinglish guide | Partial (`.bat`, `infrastructure/`, `USER_GUIDE_HINGLISH.md`) | Roadmap documented | Phases 10–14 |

---

## 4. Phased Implementation Roadmap (Phases 1–14)

- **Phase 1 (Done):** Inspection, Traceability Matrix, `ExecutionMode` & 30m default alignment, `AgencyRepository` protocol, Control Plane (`ControlPlane` leader fencing, worker registry, emergency stop, backups), missing Section 12 schema tables, `MainManagerAgent` integration, unit/integration verification (`a534179`).
- **Phase 2 (Done):** Deterministic job fingerprints (`jobfp_*`), action idempotency keys & unique DB constraints, 30-min unified discovery scheduling keys, fenced `task_leases` with `StaleFencingTokenError`, atomic multi-worker task claim, and uncertain external-action crash reconciliation (`needs_reconciliation`).
- **Phase 3 (Done):** Centralized Multi-Provider AI Gateway (`src/freelancing_agency/ai_gateway/`) with OmniRoute (`http://localhost:20128/v1` + dynamic model discovery), Direct Gemini, OpenAI/Anthropic/OpenRouter/DeepSeek/Groq/Ollama/custom OpenAI-compatible adapters, routing modes (`free_first`, `balanced`, `high_quality`, `manual`), fallback chains, recursion guard, cloud reachability check, per-agent overrides, and INR 0 strict paid-provider guard.
- **Phase 4 (Done):** Job Hunter + Platform Verifier upgrades: `PlatformPolicy` / `platform_policies` registry (source URLs, last verification dates, ToS automation gating disabling unclear/prohibited automation), regional eligibility & withdrawal fee checks, expired job filtering, and validated capability suitability scoring.
- **Phase 5 (Done):** Content-hash bound `approvals` & `ApprovalHashMismatchError` across all 14 `GATED_APPROVAL_ACTIONS`; `AccountManagementAgent` profile completeness audit, meaningful-diff guard (skipping redundant updates), and `account_registration`/`profile_publication`/`portfolio_publication` approvals; `ProposalAgent` 8-part proposals, proposal bid tamper protection, and sensitive reply gating (`scope_price_change`, `contract_acceptance`, `client_commitment`).
- **Phase 6 (Done):** Three-mode `BrowserController` (`chrome_mcp`, `playwright_cdp`, `manual_handoff`), `security_shield.py` (localhost-only CDP check, cookie export ban, prompt-injection sanitization), fail-closed ToS -> Manual Handoff fallback, `RemoteBrowserTaskCoordinator` (`WAITING_FOR_LOCAL_WORKER`), `LocalBrowserWorker`, and `start_browser_worker.bat`.
- **Phase 7 (Done):** Hardened isolated `SkillSandbox` (AST import/call audit blocking network & core `freelancing_agency` imports, subprocess isolation per practice task, filesystem boundary checks, CPU/memory/timeout limits), `SkillBuilderAgent` path-escape guard, and `SharedPortfolioGenerator` across 11+ categories with synthetic datasets, XLSX outputs, watermarked PNG previews, QA reports, case studies, and content-hash `portfolio_publication` approvals.
- **Phase 8 (Done):** `WorkExecutionAgent` expanded capabilities (`document_formatting`, `word_google_docs`, `research_and_reporting`, `business_reports`, `data_visualization`, `excel_dashboards` with charts, `workspace_manifest.json`); `QualityCheckerAgent` confidentiality/PII/key-leak scan + text deliverable QA; `DeliveryAndEarningsAgent` invoice generation (`prepare_delivery_package`, `generate_invoice`) + strict 3-tier ledger separating `estimated_revenue_usd`, `pending_payments_usd`, and `confirmed_earnings_usd`.
- **Phase 9 (Done):** Unified FastAPI backend (`api/app.py`, `api/routes.py`, `api/auth.py`) with PBKDF2 passcode login, expiring sessions, mobile device revocation, and all 21 real-data endpoints + built React/TypeScript PWA (`apps/dashboard/`) featuring light/dark themes, SVG funnel & earnings charts, 10 control buttons, Colab non-worker indicator, and Hindi/Hinglish/English command centre.
- **Phase 10 (Done):** Windows desktop launcher (`Earn for Me AI.lnk` shortcut, FastAPI PWA + Streamlit fallback tray launcher, updated `.bat` tools), full 17-command authorized Telegram bot with HMAC + content-hash bound `/api/telegram/approve` action links, PII/credential redacting notification & email dispatcher persisted to `notifications`, and updated Hindi/Hinglish user guide (`docs/USER_GUIDE_HINGLISH.md`).
- **Phase 11 (Done):** Google Cloud Run Service (`minScale=0, maxScale=1, 512Mi`), bounded Cloud Run Discovery Job (`job-discovery.yaml` + `workers/cloud_run_job.py`, zero persistent daemon threads), Cloud Scheduler (`*/30 * * * *`, `Asia/Kolkata`), `GCPSecretManagerClient` + Secret Manager refs, Postgres/GCS wiring + PWA copy in `Dockerfile`, pre-deploy cost disclosure & `paid_cloud_resource` approval gate (`setup_cloud.sh`, `deploy.sh`, `deploy.yml`), and automatic `LOCAL_ONLY` free-tier fallback (`CostController.enforce_free_tier_or_fallback`).
- **Phase 12 (Done):** Oracle Cloud Always Free `ARM64` + `AMD64` support: `OraclePersistentWorker` (`detect_system_architecture`, `evaluate_oracle_always_free_profile`, `startup_recover` lease/external reconciliation, graceful `handle_reclamation_signal`), multi-arch `docker-compose.yml` (Postgres, API/PWA, persistent worker, localhost-bound optional OmniRoute & TLS Caddy), systemd units (`earn-for-me-ai.service`, `earn-for-me-ai-worker.service`), `scripts/linux/install_oracle.sh` / `healthcheck.sh`, `docs/ORACLE_CLOUD_DEPLOYMENT.md`, and `oracle_profile` exposed on `/api/dashboard/cloud`.
- **Phase 13 (Done):** Google Colab interactive workbench (`notebooks/earn_for_me_colab.ipynb` with all 9 interactive cells), policy-guarded `ColabSessionRunner` (`src/freelancing_agency/workers/colab_session.py` allowing only permitted interactive tasks, blocking web servers / keep-alive / unattended daemons, validating, exporting, checkpointing, and ending sessions cleanly), and `docs/COLAB_GUIDE.md`.
- **Phase 14 (Done):** Full 30-item Section 24 acceptance test suite (`tests/end_to_end/test_section24_30_item_acceptance_matrix.py`), simultaneous multi-worker lock contention & external-action crash reconciliation tests, security review (`docs/SECURITY_REVIEW.md`), cost audit (`docs/COST_AUDIT.md`), CI workflow sync (`.github/workflows/tests.yml` & `security.yml`), and final `README.md` documentation. **All 14 Phases Complete.**
