# Autonomous Local Freelancing Agency — Architecture & 10-Phase Plan

## 1. Local-First Windows Architecture

The system runs locally on Windows using Python, SQLite, Streamlit, APScheduler, Windows Credential Manager (`keyring`), Playwright (where permitted), and Google Gemini (`google-genai` Interactions API) without requiring permanent cloud hosting.

```text
User (CLI / Streamlit Dashboard / Natural-Language Commands)
                         |
                         v
              +----------------------+
              |  MainManagerAgent    |  <-- Command Parser, State (active/paused/stopped),
              |  (Orchestrator)      |      Approvals, TaskRouter, Daily Reports
              +----------+-----------+
                         |
     +-------------------+-------------------+
     |  10 Specialized Agents                |
     |  1. JobHunterAgent                    |
     |  2. PlatformVerifierAgent             |
     |  3. AccountManagementAgent            |
     |  4. ProposalAgent (Proposals & Comms) |
     |  5. WorkExecutionAgent                |
     |  6. QualityCheckerAgent               |
     |  7. DeliveryAndEarningsAgent          |
     |  8. SkillDiscoveryAgent               |
     |  9. SkillBuilderAgent (Sandbox)       |
     | 10. SkillValidatorAgent (Registry)    |
     +-------------------+-------------------+
                         |
                         v
     +---------------------------------------+
     | Local SQLite Shared Memory (17+ tables)|
     | user_profile, platform_accounts,      |
     | platforms, jobs, proposals,           |
     | client_messages, portfolio_projects,  |
     | skills, skill_versions, skill_tests,  |
     | projects, deliverables, earnings,     |
     | expenses, approvals, task_history,    |
     | audit_logs (+ task_queue, checkpoints)|
     +---------------------------------------+
```

## 2. Supported Main Manager Commands

- `START EARNING` — Activate agency operations and run discovery -> verification -> proposals -> approved work
- `STOP EARNING` — Gracefully stop active operations and preserve checkpoints
- `PAUSE` — Pause scheduled discovery and new outbound/learning tasks
- `RESUME` — Resume paused operations
- `FIND JOBS` — Run `JobHunterAgent` + `PlatformVerifierAgent`
- `UPDATE MY PROFILE` — Run `AccountManagementAgent` profile audit & update suggestions
- `BUILD MY PORTFOLIO` — Trigger synthetic `DEMO PROJECT / SAMPLE WORK` portfolio creation (approval-gated)
- `LEARN NEW SKILLS` — Run `SkillDiscoveryAgent` -> `SkillBuilderAgent` -> `SkillValidatorAgent`
- `SHOW MY JOBS` — Return verified & shortlisted jobs
- `SHOW MY PROPOSALS` — Return pending, approved, and submitted proposals
- `SHOW MY PROJECTS` — Return active and completed projects
- `SHOW MY EARNINGS` — Return gross earnings, fees, expenses, and net earnings
- `GENERATE DAILY REPORT` — Generate and persist daily activity & financial report

## 3. 10-Phase Implementation Plan

- **Phase 1 (Current):** Project foundation, local SQLite 17-table schema (`Part 6`), and `MainManagerAgent` with all 13 commands, natural-language command routing, start/pause/resume/stop lifecycle, approvals, task history, and shared memory.
- **Phase 2:** `JobHunterAgent` (17 target categories, 30-min cadence, dedup, suitability scoring) and `PlatformVerifierAgent` (fee audit, free-bid prioritization, regional/TOS/payment protection checks).
- **Phase 3:** `AccountManagementAgent` (central truthful profile, profile update recommendations, approval-gated changes) and `ProposalAgent` (9-part personalized proposal structure, client message replies).
- **Phase 4:** `SkillDiscoveryAgent`, `SkillBuilderAgent` (isolated sandbox), and `SkillValidatorAgent` (benchmark registry).
- **Phase 5:** Dedicated Portfolio Builder (`DEMO PROJECT / SAMPLE WORK` across 10 sample categories, folder organization, approval-gated upload).
- **Phase 6:** `WorkExecutionAgent` (`Pandas`, `OpenPyXL`, `PyMuPDF`, `pdfplumber`, `python-docx`, `python-pptx`) and `QualityCheckerAgent`.
- **Phase 7:** `DeliveryAndEarningsAgent` (deadlines, deliverables, commissions, expenses, net earnings, approvals).
- **Phase 8:** APScheduler 30-min local scheduler, Windows startup integration, shutdown checkpointing, and Streamlit dashboard upgrades.
- **Phase 9:** Human-quality Playwright browser automation (no fake mouse movement, no CAPTCHA/anti-bot evasion, manual handoffs).
- **Phase 10:** End-to-end testing and full local security review.
