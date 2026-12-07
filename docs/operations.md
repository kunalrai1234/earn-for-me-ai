# 24/7 Operations & Cost Control Runbook

- **Start / Pause / Resume**: Use Telegram `/start`, `/pause`, `/resume` or the Streamlit Control Center.
- **Monitoring**: Check `/health`, `/api/status`, `worker_checkpoints`, and `daily_reports`.
- **Crash Recovery**: `PersistentTaskQueue` automatically reclaims expired leases (`lease_expires_at < now`) so interrupted cloud or local tasks resume without duplication.
- **Cost Control**: `CostController` tracks `ai_api`, `cloud_compute`, `database`, `storage`, and `automation` spend in `cost_ledger` and blocks nonessential tasks when `AGENCY_MAX_DAILY_SPEND_USD` or `AGENCY_MAX_MONTHLY_SPEND_USD` is reached.
