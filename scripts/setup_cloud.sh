#!/usr/bin/env bash
set -euo pipefail

PROJECT_ID="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID}"
REGION="${GCP_REGION:-us-central1}"
SA_NAME="freelancing-agency-sa"
BUCKET="${PROJECT_ID}-freelancing-deliverables"
AR_REPO="earn-for-me-ai"

echo "=== PRE-SETUP BILLING & RESOURCE DISCLOSURE ==="
python3 -m freelancing_agency.workers.cloud_run_job --print-cost-disclosure --region "${REGION}"

if [[ "${CONFIRM_BILLABLE_SETUP:-}" != "yes" ]]; then
  echo ""
  echo "[BLOCKED] Creating GCP resources requires explicit approval."
  echo "Review the pricing assumptions above and re-run with: CONFIRM_BILLABLE_SETUP=yes GCP_PROJECT_ID=${PROJECT_ID} ./scripts/setup_cloud.sh"
  exit 2
fi

gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  cloudbuild.googleapis.com \
  secretmanager.googleapis.com \
  firestore.googleapis.com \
  cloudscheduler.googleapis.com \
  storage.googleapis.com \
  --project "${PROJECT_ID}"

gcloud iam service-accounts create "${SA_NAME}" \
  --display-name="Earn for Me AI Cloud Run Service Account" \
  --project "${PROJECT_ID}" || true

for ROLE in \
  roles/secretmanager.secretAccessor \
  roles/storage.objectAdmin \
  roles/datastore.user \
  roles/cloudsql.client \
  roles/logging.logWriter \
  roles/run.invoker; do
  gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="serviceAccount:${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com" \
    --role="${ROLE}" >/dev/null
done

gcloud artifacts repositories create "${AR_REPO}" \
  --repository-format=docker \
  --location="${REGION}" \
  --project="${PROJECT_ID}" || true

gsutil mb -p "${PROJECT_ID}" -l "${REGION}" "gs://${BUCKET}" || true
gsutil lifecycle set infrastructure/storage/bucket-lifecycle.json "gs://${BUCKET}"

for SECRET_NAME in \
  gemini-api-key \
  agency-postgres-url \
  agency-master-key \
  agency-local-agent-secret \
  telegram-bot-token \
  telegram-allowed-user-ids; do
  gcloud secrets create "${SECRET_NAME}" --replication-policy="automatic" --project "${PROJECT_ID}" || true
done

echo "Cloud Run prerequisite setup complete for ${PROJECT_ID} (${REGION})."
echo "Populate secrets via: printf 'VALUE' | gcloud secrets versions add <secret-name> --data-file=- --project ${PROJECT_ID}"
