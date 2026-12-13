#!/usr/bin/env bash
set -euo pipefail

PROJECT_ID="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID}"
REGION="${GCP_REGION:-us-central1}"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/earn-for-me-ai/worker:latest"
SA_EMAIL="freelancing-agency-sa@${PROJECT_ID}.iam.gserviceaccount.com"

echo "=== PRE-DEPLOY COST & BILLING DISCLOSURE ==="
python3 -m freelancing_agency.workers.cloud_run_job --print-cost-disclosure --region "${REGION}"

if [[ "${CONFIRM_BILLABLE_DEPLOY:-}" != "yes" ]]; then
  echo ""
  echo "[BLOCKED] Deployment aborted before provisioning billable Cloud Run resources."
  echo "To approve and proceed after checking billing limits, run:"
  echo "  CONFIRM_BILLABLE_DEPLOY=yes GCP_PROJECT_ID=${PROJECT_ID} GCP_REGION=${REGION} ./scripts/deploy.sh"
  exit 2
fi

gcloud builds submit --project "${PROJECT_ID}" --tag "${IMAGE}" .

sed -e "s/PROJECT_ID/${PROJECT_ID}/g" -e "s/CLOUD_REGION/${REGION}/g" \
  infrastructure/cloud_run/service.yaml > /tmp/cloudrun-service-rendered.yaml
gcloud run services replace /tmp/cloudrun-service-rendered.yaml \
  --project "${PROJECT_ID}" --region "${REGION}"
rm -f /tmp/cloudrun-service-rendered.yaml

sed -e "s/PROJECT_ID/${PROJECT_ID}/g" -e "s/CLOUD_REGION/${REGION}/g" \
  infrastructure/cloud_run/job-discovery.yaml > /tmp/cloudrun-job-rendered.yaml
gcloud run jobs replace /tmp/cloudrun-job-rendered.yaml \
  --project "${PROJECT_ID}" --region "${REGION}"
rm -f /tmp/cloudrun-job-rendered.yaml

JOB_RUN_URI="https://${REGION}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${PROJECT_ID}/jobs/earn-for-me-ai-discovery-job:run"
if gcloud scheduler jobs describe discovery-30min-cycle --location="${REGION}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud scheduler jobs update http discovery-30min-cycle \
    --location="${REGION}" --project="${PROJECT_ID}" \
    --schedule="*/30 * * * *" --time-zone="Asia/Kolkata" \
    --uri="${JOB_RUN_URI}" --http-method=POST \
    --oauth-service-account-email="${SA_EMAIL}"
else
  gcloud scheduler jobs create http discovery-30min-cycle \
    --location="${REGION}" --project="${PROJECT_ID}" \
    --schedule="*/30 * * * *" --time-zone="Asia/Kolkata" \
    --uri="${JOB_RUN_URI}" --http-method=POST \
    --oauth-service-account-email="${SA_EMAIL}"
fi

SERVICE_URL=$(gcloud run services describe earn-for-me-ai-service --region="${REGION}" --project="${PROJECT_ID}" --format='value(status.url)')
echo "Deployed service URL: ${SERVICE_URL}"
TOKEN=$(gcloud auth print-identity-token 2>/dev/null || true)
if [[ -n "${TOKEN}" && -n "${SERVICE_URL}" ]]; then
  curl -fsSL -H "Authorization: Bearer ${TOKEN}" "${SERVICE_URL}/health"
  echo ""
fi
