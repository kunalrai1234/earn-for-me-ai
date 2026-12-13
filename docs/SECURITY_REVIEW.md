# Security Review — Earn for Me AI

## 1. Authentication, Credentials & Secret Storage
- **No Plaintext Secrets:** `assert_no_plaintext_secrets()` in [security.py](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/security.py) blocks persisting sensitive keys (`password`, `passwd`, `secret_key`, `private_key`, `session_cookie`, `auth_token`) into the database or config payloads.
- **Local Keyring & Cloud Secret Manager:** [SecretStore](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/security.py) delegates local API keys to Windows Credential Manager (`keyring`) and Fernet encryption ([CredentialCipher](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/security.py)). Cloud Run services use [secret_manager.py](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/integrations/secret_manager.py) + Knative `secretKeyRef` without bundling credentials in container images.
- **Dashboard & Mobile Auth:** [auth.py](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/api/auth.py) uses per-owner salted PBKDF2-HMAC (`200,000` iterations) passcode verification, expiring Bearer session tokens, and per-device revocation (`POST /api/auth/devices/{id}/revoke`).
- **Git Hygiene Check:** `.github/workflows/security.yml` blocks committed `.env`, `data/agency.db`, or live key/private-key patterns.

## 2. Browser Security & Prompt-Injection Defenses
- **Localhost-Only Debugging:** [security_shield.py](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/browser/security_shield.py) enforces `127.0.0.1` / `localhost` for CDP endpoints (`assert_localhost_debug_endpoint`), forbidding `0.0.0.0` or remote exposure.
- **Zero Cookie Export:** `assert_no_cookie_export()` forbids shipping local browser session cookies to cloud workers.
- **Outbound-Only Browser Worker:** [local_worker.py](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/browser/local_worker.py) pulls tasks from the control plane rather than opening inbound ports to the laptop.
- **Fail-Closed Automation & Anti-Evasion Ban:** Unclear/disallowed platform automation policies, CAPTCHAs, or 2FA/OTP prompts automatically trigger `manual_handoff` without evasion or spoofed mouse/fingerprint code.
- **Untrusted Web Data Sanitization:** `sanitize_untrusted_web_content()` strips instruction-override strings before LLM consumption.

## 3. Sandbox, Approvals & Remote Commands
- **Isolated Skill Execution:** [sandbox.py](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/skills/sandbox.py) applies AST inspection + subprocess isolation with filesystem boundaries and CPU/memory/timeout limits before allowing newly built skills into production (`Level 4/5`).
- **Content-Hash Bound Approvals:** Sensitive actions (`job_application`, `profile_publication`, `portfolio_publication`, `final_delivery`, `financial_transaction`, `paid_cloud_resource`, etc.) lock an immutable SHA-256 `content_hash`; any payload edit raises `ApprovalHashMismatchError`.
- **Telegram Auth & PII Redaction:** [telegram.py](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/integrations/telegram.py) allows only `TELEGRAM_ALLOWED_USER_IDS`, signs one-click approval links with HMAC + SHA-256, and [dispatcher.py](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/notifications/dispatcher.py) masks emails, phones, and API keys before external dispatch.
- **Colab Guardrails:** [colab_session.py](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/workers/colab_session.py) rejects `web_server`, `remote_desktop`, `persistent_worker`, `background_daemon`, and `keep_alive`.

## 4. Residual Risks & Operational Boundaries
- Ensure `AGENCY_MASTER_KEY` and `POSTGRES_PASSWORD` are randomly generated per installation before production deployment.
- Keep Cloud Run (`--no-allow-unauthenticated` or HTTPS proxy + dashboard passcode) and Oracle firewall rules restricted (`443/tcp` behind Caddy TLS or private VPN/Tailscale; never expose `5432` or `20128` publicly).
- Cloud Run and Oracle Always Free live credentials were intentionally **not** provisioned in this workspace; deploy only after explicit review.
