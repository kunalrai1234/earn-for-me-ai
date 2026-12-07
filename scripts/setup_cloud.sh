#!/usr/bin/env bash
set -euo pipefail

PROJECT_ID="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID}"
REGION="${GCP_REGION:-us-central1}"
SA_NAME="freelancing-agency-sa"
BUCKET="${PROJECT_ID}-freelancing-deliverables"

gcloud services enable run.googleapis.com cloudbuild.googleapis.com secretmanager.googleapis.com \
  firestore.googleapis.com cloudscheduler.googleapis.com storage.googleapis.com --project "${PROJECT_ID}"

gcloud iam service-accounts create "${SA_NAME}" --display-name="Autonomous Freelancing Agency" --project "${PROJECT_ID}" || true

for ROLE in roles/secretmanager.secretAccessor roles/storage.objectAdmin roles/datastore.user roles/cloudsql.client roles/logging.logWriter; do
  gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="serviceAccount:${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com" \
    --role="${ROLE}" >/dev/null
done

gsutil mb -p "${PROJECT_ID}" -l "${REGION}" "gs://${BUCKET}" || true
gsutil lifecycle set infrastructure/storage/bucket-lifecycle.json "gs://${BUCKET}"
echo "Cloud infrastructure bootstrap complete for ${PROJECT_ID}."
