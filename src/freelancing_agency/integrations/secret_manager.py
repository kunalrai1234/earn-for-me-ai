"""Google Cloud Secret Manager adapter with safe local/env fallback and secret-ID mapping."""

from __future__ import annotations

import os
from typing import Any

CLOUD_RUN_REQUIRED_SECRETS: dict[str, str] = {
    "GEMINI_API_KEY": "gemini-api-key",
    "DATABASE_URL": "agency-postgres-url",
    "AGENCY_MASTER_KEY": "agency-master-key",
    "AGENCY_LOCAL_AGENT_SECRET": "agency-local-agent-secret",
    "TELEGRAM_BOT_TOKEN": "telegram-bot-token",
    "TELEGRAM_ALLOWED_USER_IDS": "telegram-allowed-user-ids",
}


class GCPSecretManagerClient:
    """Fetches Secret Manager secrets when GCP credentials are present; never logs secret values."""

    def __init__(self, project_id: str | None = None) -> None:
        self.project_id = (project_id or os.environ.get("GOOGLE_CLOUD_PROJECT") or "").strip()
        self._client: Any = None
        if self.project_id:
            try:  # pragma: no cover - requires google-cloud-secret-manager & ADC in GCP
                from google.cloud import secretmanager

                self._client = secretmanager.SecretManagerServiceClient()
            except Exception:
                self._client = None

    def is_available(self) -> bool:
        return self._client is not None and bool(self.project_id)

    def get_secret_version(self, secret_id: str, *, version: str = "latest") -> str | None:
        if self._client is not None and self.project_id:  # pragma: no cover
            name = f"projects/{self.project_id}/secrets/{secret_id}/versions/{version}"
            try:
                response = self._client.access_secret_version(request={"name": name})
                return response.payload.data.decode("utf-8")
            except Exception:
                return None
        return None

    def hydrate_env(self, *, overwrite: bool = False) -> dict[str, bool]:
        """Populate process env from Secret Manager when available, falling back cleanly to existing env."""
        status: dict[str, bool] = {}
        for env_key, secret_id in CLOUD_RUN_REQUIRED_SECRETS.items():
            if os.environ.get(env_key) and not overwrite:
                status[env_key] = True
                continue
            val = self.get_secret_version(secret_id)
            if val:
                os.environ[env_key] = val
                status[env_key] = True
            else:
                status[env_key] = bool(os.environ.get(env_key))
        return status
