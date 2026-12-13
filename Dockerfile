FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    AGENCY_WORKER_ENV=cloud_run \
    AGENCY_EXECUTION_MODE=FREE_FIRST

WORKDIR /app

RUN useradd --create-home --shell /bin/bash appuser

COPY pyproject.toml requirements.txt ./
COPY src ./src
COPY migrations ./migrations
COPY dashboard ./dashboard
COPY apps/dashboard/dist ./apps/dashboard/dist

RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt && \
    pip install --no-cache-dir "psycopg[binary]>=3.2.0" "google-cloud-storage>=2.18.0" "google-cloud-secret-manager>=2.20.0" && \
    pip install --no-cache-dir --no-deps . && \
    mkdir -p /app/data && chown -R appuser:appuser /app

USER appuser

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=4)"

# Cloud Run Service runs request-driven ASGI without relying on background daemon threads;
# periodic 30-minute discovery runs via Cloud Run Jobs + Cloud Scheduler.
CMD ["uvicorn", "freelancing_agency.api.app:app", "--host", "0.0.0.0", "--port", "8080"]
