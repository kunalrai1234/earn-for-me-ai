# Earn for Me AI — Oracle Cloud Always Free Deployment Guide (ARM64 + AMD64)

## 1. Always Free Resource Shapes & Important Notices

Oracle Cloud Infrastructure (OCI) offers two Always Free compute tiers (subject to Oracle's current tenancy quotas):
- **ARM64 (`aarch64` / `arm64`):** `VM.Standard.A1.Flex` (up to **4 OCPUs and 24 GB RAM** total across Always Free tenancy).
- **AMD64 (`x86_64` / `amd64`):** `VM.Standard.E2.1.Micro` (**1 OCPU and 1 GB RAM**).

**Critical Operational Warnings:**
1. **Capacity Limits (`OutOfHostCapacity`):** `A1.Flex` Always Free capacity is frequently constrained in busy regions/availability domains. Avoid paid shapes — never upgrade past Always Free bounds without explicit approval.
2. **7-Day Idle Reclamation:** Oracle may reclaim Always Free instances whose 95th-percentile CPU, network, and memory utilization all stay below 20% over 7 days. The `OraclePersistentWorker` handles `SIGTERM` and reboots cleanly via `handle_reclamation_signal()` and `startup_recover()`, checkpointing state and reconciling any uncertain external actions before re-queuing.
3. **No Local Chrome on Oracle:** Keep browser tasks routed to your Windows laptop (`start_browser_worker.bat`); Oracle executes non-browser discovery, drafting, analytics, and skill validation.

---

## 2. Deployment Steps (Ubuntu / Oracle Linux ARM64 or AMD64)

1. Clone repository to `/opt/earn-for-me-ai` and configure secrets:
   ```bash
   cp .env.example .env
   # Set strong POSTGRES_PASSWORD, AGENCY_MASTER_KEY, AGENCY_LOCAL_AGENT_SECRET, GEMINI_API_KEY, TELEGRAM_BOT_TOKEN
   ```
2. Inspect host architecture & Always Free limits before installing:
   ```bash
   ./scripts/linux/install_oracle.sh
   ```
3. Approve & launch Docker Compose + systemd recovery unit:
   ```bash
   CONFIRM_ORACLE_INSTALL=yes ./scripts/linux/install_oracle.sh
   ```
4. Optional Mobile HTTPS Reverse Proxy (TLS via Caddy on ports `80`/`443`):
   ```bash
   ORACLE_DOMAIN=agency.yourdomain.com docker compose --profile tls up -d
   ```
5. Optional Local OmniRoute Container on Oracle (`127.0.0.1:20128`):
   ```bash
   docker compose --profile omniroute up -d
   ```
6. Health Verification:
   ```bash
   ./scripts/linux/healthcheck.sh http://127.0.0.1:8080/health
   ```

---

## 3. Firewall, Backup, Rollback & Cleanup

- **Firewall:** Expose only `443/tcp` (if using HTTPS `Caddyfile`) or keep `8080/tcp` bound to `127.0.0.1` behind SSH tunnel / Tailscale / WireGuard. Never expose Postgres `5432` or OmniRoute `20128` publicly.
- **Database Backup:**
  ```bash
  docker compose exec postgres pg_dump -U agency earn_for_me_ai > backup_$(date +%F).sql
  ```
- **Rollback:**
  ```bash
  git checkout <previous-commit> && docker compose build && docker compose up -d
  ```
- **Full Teardown:**
  ```bash
  sudo systemctl disable --now earn-for-me-ai.service || true
  docker compose down -v
  ```
