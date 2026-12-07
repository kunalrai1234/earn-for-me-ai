#!/usr/bin/env bash
set -euo pipefail

PROJECT_ID="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID}"
REGION="${GCP_REGION:-us-central1}"
IMAGE="gcr.io/${PROJECT_ID}/freelancing-agency-worker:latest"

gcloud builds submit --project "${PROJECT_ID}" --tag "${IMAGE}" .
sed "s/PROJECT_ID/${PROJECT_ID}/g" infrastructure/cloud_run/service.yaml > /tmp/cloudrun-rendered.yaml
gcloud run services replace /tmp/cloudrun-rendered.yaml --project "${PROJECT_ID}" --region "${REGION}"
rm -f /tmp/cloudrun-rendered.yaml
echo "Deployed freelancing-agency-worker to Cloud Run (${REGION})."
