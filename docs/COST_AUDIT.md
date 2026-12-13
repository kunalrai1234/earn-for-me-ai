# Cost Audit & Free-First Controls — Earn for Me AI

## 1. Free-First Target & Hard Guardrails
- **Default Target Budget:** INR 0 / month (`free_first_budget_target_inr = 0.0`, `execution_mode = "FREE_FIRST"` in [config.py](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/config.py)).
- **Zero-Spend Budget Enforcement:** [CostController](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/cost_control.py) enforces strict `BudgetLimitExceededError` halting nonessential tasks whenever spend exceeds configurable daily/monthly caps (and allows `$0.00` free-tier execution when budget cap is `$0.00` while blocking any `$0.0001+` paid spend).
- **AI Gateway Paid-Switch Block:** [AIGateway](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/ai_gateway/gateway.py) raises `PaidProviderBlockedError` if free-first routing attempts to fall back silently onto a paid provider without explicit opt-in.

## 2. Cloud Run Bounded Resource Defaults
Verified in [service.yaml](file:///E:/Autonomous%20multiagent%20system/infrastructure/cloud_run/service.yaml) and [job-discovery.yaml](file:///E:/Autonomous%20multiagent%20system/infrastructure/cloud_run/job-discovery.yaml):
- **Cloud Run Service:** `minScale: "0"`, `maxScale: "1"`, `1` vCPU, `512Mi` RAM, request-based scaling, zero background worker daemon threads inside the web service.
- **Cloud Run Discovery Job:** `parallelism: 1`, `taskCount: 1`, `maxRetries: 1`, `timeoutSeconds: 300`, `1` vCPU, `512Mi` RAM, scheduled `*/30 * * * *` (`Asia/Kolkata`).
- **Automated Free-Tier Fallback:** `CostController.enforce_free_tier_or_fallback()` automatically switches `execution_mode` to `LOCAL_ONLY` and logs an audit event if Cloud Run compute spend or free-tier quota limits are reached.
- **Pre-Deploy Human Gate:** [setup_cloud.sh](file:///E:/Autonomous%20multiagent%20system/scripts/setup_cloud.sh), [deploy.sh](file:///E:/Autonomous%20multiagent%20system/scripts/deploy.sh), and [deploy.yml](file:///E:/Autonomous%20multiagent%20system/.github/workflows/deploy.yml) refuse to create billable GCP resources without explicit confirmation (`CONFIRM_BILLABLE_DEPLOY=yes` / `ALLOW_CLOUD_RUN_DEPLOY == 'true'`).

## 3. Oracle Cloud Always Free Bounds
Verified in [oracle_worker.py](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/workers/oracle_worker.py):
- Inspects `arm64` (`VM.Standard.A1.Flex`, up to 4 OCPUs / 24 GB tenancy limit) and `amd64` (`VM.Standard.E2.1.Micro`, 1 OCPU / 1 GB RAM), flagging `requires_paid_approval = True` if host specs exceed single-instance free limits.

## 4. Honest Billing Notice
> **Important:** Google Cloud billing alerts are **not** hard spending caps, and zero monthly charges cannot be guaranteed once an active billing account is linked. Always inspect active Cloud Run revisions, Artifact Registry storage, and GCS buckets and run teardown commands in [CLOUD_RUN_DEPLOYMENT.md](file:///E:/Autonomous%20multiagent%20system/docs/CLOUD_RUN_DEPLOYMENT.md) if retiring cloud services.
