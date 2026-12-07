# Cloud Deployment Guide

1. Run `bash scripts/setup_cloud.sh` with `GCP_PROJECT_ID` exported to enable Cloud Run, Secret Manager, Firestore, Cloud Scheduler, and GCS with lifecycle rules (`infrastructure/storage/bucket-lifecycle.json`).
2. Populate GCP Secret Manager secrets referenced in `infrastructure/cloud_run/service.yaml`.
3. Deploy via `bash scripts/deploy.sh` or push to `main` to trigger `.github/workflows/deploy.yml`.
4. Configure Telegram webhook to `https://<cloud-run-url>/webhooks/telegram`.
5. Optionally install the Windows startup companion:
   ```powershell
   .\.venv\Scripts\python.exe -m freelancing_agency.local_agent.windows_startup --install
   ```
