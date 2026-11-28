#!/usr/bin/env bash
# Deploy the pipeline as a Google Cloud Run job that runs every weekday morning.
# Run from the project root after `cli doctor --deployment $DEPLOYMENT` passes locally.
#
#   PROJECT=my-gcp-project DEPLOYMENT=test ./deploy/cloudrun/deploy.sh
#
# Optional: REGION (us-east1), RUN_AT ("45 7 * * 1-5", America/New_York), JOB (isd-pipeline).
# Secrets are read from the local files below once and stored in Secret Manager; the image
# itself never contains them (see .dockerignore).
set -euo pipefail

: "${PROJECT:?set PROJECT to the Google Cloud project id}"
: "${DEPLOYMENT:?set DEPLOYMENT to the deployment name (deployments/<name>.yaml)}"
REGION="${REGION:-us-east1}"
JOB="${JOB:-isd-pipeline}"
RUN_AT="${RUN_AT:-45 7 * * 1-5}"
RUNNER_SA="${JOB}-scheduler@${PROJECT}.iam.gserviceaccount.com"

[ -f "deployments/${DEPLOYMENT}.yaml" ] || { echo "deployments/${DEPLOYMENT}.yaml not found"; exit 1; }
gcloud config set project "$PROJECT" >/dev/null

echo "== Enabling APIs"
gcloud services enable run.googleapis.com cloudscheduler.googleapis.com secretmanager.googleapis.com \
  cloudbuild.googleapis.com artifactregistry.googleapis.com gmail.googleapis.com drive.googleapis.com \
  sheets.googleapis.com

put_secret() {   # name, file
  local name="$1" file="$2"
  [ -s "$file" ] || return 1
  if gcloud secrets describe "$name" >/dev/null 2>&1; then
    gcloud secrets versions add "$name" --data-file="$file" >/dev/null
  else
    gcloud secrets create "$name" --data-file="$file" --replication-policy=automatic >/dev/null
  fi
  echo "   secret $name updated from $file"
}

echo "== Storing secrets"
SECRETS=()
if put_secret isd-google-token secrets/token.json; then SECRETS+=("ISD_GOOGLE_TOKEN_JSON=isd-google-token:latest"); fi
if put_secret isd-google-service-account secrets/service_account.json; then
  SECRETS+=("ISD_GOOGLE_SERVICE_ACCOUNT_JSON=isd-google-service-account:latest"); fi
if put_secret isd-alert-webhook secrets/alert_webhook.txt; then SECRETS+=("ISD_ALERT_WEBHOOK=isd-alert-webhook:latest"); fi
if [ -n "${ISD_OUTLOOK_CLIENT_SECRET:-}" ]; then
  printf '%s' "$ISD_OUTLOOK_CLIENT_SECRET" > /tmp/isd_outlook_secret && put_secret isd-outlook-secret /tmp/isd_outlook_secret \
    && SECRETS+=("ISD_OUTLOOK_CLIENT_SECRET=isd-outlook-secret:latest"); rm -f /tmp/isd_outlook_secret
fi
SECRET_ARG=$(IFS=,; echo "${SECRETS[*]:-}")

# The job's runtime identity needs to read those secrets.
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
RUNTIME_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"
for s in isd-google-token isd-google-service-account isd-alert-webhook isd-outlook-secret; do
  gcloud secrets describe "$s" >/dev/null 2>&1 && gcloud secrets add-iam-policy-binding "$s" \
    --member="serviceAccount:${RUNTIME_SA}" --role=roles/secretmanager.secretAccessor >/dev/null
done

echo "== Building and deploying the job"
gcloud run jobs deploy "$JOB" --source . --region "$REGION" --tasks 1 --max-retries 1 --task-timeout 15m \
  --set-env-vars "ISD_DEPLOYMENT=${DEPLOYMENT}" ${SECRET_ARG:+--set-secrets "$SECRET_ARG"}

echo "== Scheduling: '${RUN_AT}' America/New_York"
gcloud iam service-accounts describe "$RUNNER_SA" >/dev/null 2>&1 || \
  gcloud iam service-accounts create "${JOB}-scheduler" --display-name "ISD pipeline scheduler"
gcloud run jobs add-iam-policy-binding "$JOB" --region "$REGION" \
  --member="serviceAccount:${RUNNER_SA}" --role=roles/run.invoker >/dev/null
URI="https://run.googleapis.com/v2/projects/${PROJECT}/locations/${REGION}/jobs/${JOB}:run"
if gcloud scheduler jobs describe "${JOB}-daily" --location "$REGION" >/dev/null 2>&1; then
  gcloud scheduler jobs update http "${JOB}-daily" --location "$REGION" --schedule "$RUN_AT" \
    --time-zone America/New_York --uri "$URI" --http-method POST --oauth-service-account-email "$RUNNER_SA"
else
  gcloud scheduler jobs create http "${JOB}-daily" --location "$REGION" --schedule "$RUN_AT" \
    --time-zone America/New_York --uri "$URI" --http-method POST --oauth-service-account-email "$RUNNER_SA"
fi

echo
echo "Done. Run it once now:   gcloud run jobs execute $JOB --region $REGION --wait"
echo "Logs:                    gcloud run jobs executions list --job $JOB --region $REGION"
echo "Check setup in the cloud: gcloud run jobs execute $JOB --region $REGION --args=doctor --wait"
