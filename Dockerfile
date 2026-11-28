# ISD permit inspection pipeline: one daily run per container start.
# Secrets are NOT baked in. Pass them at run time as environment variables:
#   ISD_DEPLOYMENT                     deployment name (deployments/<name>.yaml, mounted or baked)
#   ISD_GOOGLE_TOKEN_JSON              contents of secrets/token.json        (google.auth: oauth_user)
#   ISD_GOOGLE_SERVICE_ACCOUNT_JSON    contents of a service-account key     (google.auth: service_account)
#   ISD_OUTLOOK_CLIENT_SECRET          Entra client secret                   (outlook.auth: app)
#   ISD_ALERT_WEBHOOK                  alert channel webhook URL
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=America/New_York
WORKDIR /app

COPY requirements-pipeline.txt .
RUN pip install --no-cache-dir -r requirements-pipeline.txt

COPY isd_pipeline/ isd_pipeline/
COPY deployments/ deployments/

RUN useradd --create-home pipeline && chown -R pipeline /app
USER pipeline

# Default: today's run (America/New_York). Override the command for backfill/doctor/etc.
ENTRYPOINT ["python", "-m", "isd_pipeline.cli"]
CMD ["run", "--trigger", "scheduled"]
