# Earn for Me AI — Hybrid Autonomous Multi-Agent Freelancing Agency

A local-first, cloud-ready **11-agent freelancing agency** built in Python + FastAPI + React/TypeScript PWA supporting **Windows Local**, **Google Cloud Run**, **Oracle Cloud Always Free (ARM64 + AMD64)**, and **Google Colab** interactive execution.

## Architecture Highlights

- **11 Logical Agents (Zero Duplicates):**
  - `MainManagerAgent` (Hindi / Hinglish / English NL Command Centre, priority queue, budgets, single-control-plane coordination)
  - 10 Specialized Agents: `JobHunterAgent`, `PlatformVerifierAgent`, `AccountManagementAgent`, `ProposalAgent`, `WorkExecutionAgent`, `QualityCheckerAgent`, `DeliveryAndEarningsAgent`, `SkillDiscoveryAgent`, `SkillBuilderAgent`, `SkillValidatorAgent`
- **Multi-Provider AI Gateway (`Free-First` Default):** Local OmniRoute (`http://localhost:20128/v1`), Google Gemini, OpenAI, Anthropic, OpenRouter, DeepSeek, Groq, and local Ollama with fallback chains and paid-switch protection.
- **Authorized Browser Control:** Chrome DevTools MCP, localhost-only Playwright CDP (`127.0.0.1:9222`), outbound-only `LocalBrowserWorker`, and fail-closed `manual_handoff` for CAPTCHA/2FA or prohibited automation.
- **Duplicate Work Prevention:** Distributed queue leases, deterministic job/payment fingerprints, 30-min interval slot keys, fencing tokens, and unconfirmed external-action crash reconciliation.
- **Mobile-First PWA Dashboard (`http://127.0.0.1:8080`):** 21 real-data views, PBKDF2 passcode login, expiring device sessions & revocation, SVG analytics, light/dark themes, and 17-command Telegram bot with HMAC + SHA-256 signed approval links.

---

## Quickstart (Windows Local)

1. Double-click `setup.bat` once (creates `.venv`, initializes `data/agency.db`, creates Desktop shortcut **`Earn for Me AI`**).
2. Double-click **`Earn for Me AI`** on your Desktop (or run `start_agency.bat`) to start in **Standby Mode** and open `http://127.0.0.1:8080`.
3. Run verification tests anytime:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```

---

## Documentation Index

- **Hindi / Hinglish User Guide:** [docs/USER_GUIDE_HINGLISH.md](docs/USER_GUIDE_HINGLISH.md)
- **Requirements Traceability & 14-Phase Roadmap:** [docs/TRACEABILITY_MATRIX_AND_ROADMAP.md](docs/TRACEABILITY_MATRIX_AND_ROADMAP.md)
- **Google Cloud Run Deployment:** [docs/CLOUD_RUN_DEPLOYMENT.md](docs/CLOUD_RUN_DEPLOYMENT.md)
- **Oracle Cloud Always Free (ARM64/AMD64):** [docs/ORACLE_CLOUD_DEPLOYMENT.md](docs/ORACLE_CLOUD_DEPLOYMENT.md)
- **Google Colab Workbench (9-Cell Guide):** [docs/COLAB_GUIDE.md](docs/COLAB_GUIDE.md)
- **Security Review:** [docs/SECURITY_REVIEW.md](docs/SECURITY_REVIEW.md)
- **Cost Audit & Free-First Policy:** [docs/COST_AUDIT.md](docs/COST_AUDIT.md)
- **Operations & Skills:** [docs/architecture.md](docs/architecture.md), [docs/skills.md](docs/skills.md), [docs/operations.md](docs/operations.md)
