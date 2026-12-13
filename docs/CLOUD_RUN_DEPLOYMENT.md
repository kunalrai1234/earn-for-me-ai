# Earn for Me AI — Google Cloud Run Deployment Guide

## 1. Cost Disclosure & Free-First Notice (Read First)

> **Important:** Google Cloud requires an active billing account. **Cloud billing alerts are not hard spending caps, and zero monthly charges cannot be guaranteed.**

Default bounded configuration:
- **Cloud Run Service** ([service.yaml](file:///E:/Autonomous%20multiagent%20system/infrastructure/cloud_run/service.yaml)): `minScale: 0`, `maxScale: 1`, `1` vCPU, `512Mi` RAM, request-based scaling (no background worker thread inside the HTTP service).
- **Cloud Run Discovery Job** ([job-discovery.yaml](file:///E:/Autonomous%20multiagent%20system/infrastructure/cloud_run/job-discovery.yaml)): `parallelism: 1`, `taskCount: 1`, `maxRetries: 1`, `timeoutSeconds: 300`, `1` vCPU, `512Mi` RAM.
- **Cloud Scheduler** ([jobs.yaml](file:///E:/Autonomous%20multiagent%20system/infrastructure/scheduler/jobs.yaml)): `*/30 * * * *` in `Asia/Kolkata` invoking the bounded discovery job via OIDC (`freelancing-agency-sa`).
- **Free-Tier Fallback:** `CostController.enforce_free_tier_or_fallback()` automatically flips `execution_mode` to `LOCAL_ONLY` if cloud compute budgets/free-tier quotas are reached.

---

## 2. Prerequisites & Secret Manager Setup

1. Run cost disclosure check locally before provisioning anything:
   ```bash
   python -m freelancing_agency.workers.cloud_run_job --print-cost-disclosure --region us-central1
   ```
2. Approve setup explicitly (`CONFIRM_BILLABLE_SETUP=yes`):
   ```bash
   CONFIRM_BILLABLE_SETUP=yes GCP_PROJECT_ID=your-project-id GCP_REGION=us-central1 ./scripts/setup_cloud.sh
   ```
3. Populate Secret Manager secrets (never store in Git or `service.yaml`):
   - `gemini-api-key`
   - `agency-postgres-url` (`postgresql://...` connection string; `DatabaseManager` uses `psycopg` automatically when `DATABASE_URL` is Postgres)
   - `agency-master-key`
   - `agency-local-agent-secret`
   - `telegram-bot-token`
   - `telegram-allowed-user-ids`

---

## 3. Pre-Deploy Human Approval & Deployment

- Inside the dashboard/CLI, `request_cloud_deploy_approval(db, region=...)` creates a `paid_cloud_resource` approval linked to the cost disclosure SHA-256 hash.
- Deploy manually via [deploy.sh](file:///E:/Autonomous%20multiagent%20system/scripts/deploy.sh) (only executes when `CONFIRM_BILLABLE_DEPLOY=yes`):
  ```bash
  CONFIRM_BILLABLE_DEPLOY=yes GCP_PROJECT_ID=your-project-id GCP_REGION=us-central1 ./scripts/deploy.sh
  ```
- GitHub Actions workflow [.github/workflows/deploy.yml](file:///E:/Autonomous%20multiagent%20system/.github/workflows/deploy.yml) requires **both** repository variable `GCP_PROJECT_ID` and `ALLOW_CLOUD_RUN_DEPLOY == 'true'` before deploying.

---

## 4. Backup, Rollback & Full Cleanup

- **Database Backup:** Use `DatabaseManager.export_backup()` (for SQLite/control-plane export) or managed `pg_dump` for PostgreSQL.
- **Rollback:**
  ```bash
  gcloud run revisions list --service earn-for-me-ai-service --region "${GCP_REGION:-us-central1}"
  gcloud run services update-traffic earn-for-me-ai-service --to-revisions=<PREVIOUS_REVISION>=100 --region "${GCP_REGION:-us-central1}"
  ```
- **Cleanup / Stop All Cloud Billing:**
  ```bash
  gcloud scheduler jobs delete discovery-30min-cycle --location="${GCP_REGION:-us-central1}" --quiet
  gcloud run jobs delete earn-for-me-ai-discovery-job --region="${GCP_REGION:-us-central1}" --quiet
  gcloud run services delete earn-for-me-ai-service --region="${GCP_REGION:-us-central1}" --quiet
  gcloud storage rm -r "gs://${GCP_PROJECT_ID}-freelancing-deliverables"
  ```
