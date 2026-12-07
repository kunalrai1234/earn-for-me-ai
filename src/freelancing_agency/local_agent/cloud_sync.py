"""Cloud sync client connecting the Local Laptop Agent to the Cloud Worker & Cloud Storage."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import requests

from ..config import AgencyConfig
from ..integrations.storage import build_storage_backend
from ..security import SecretStore
from .local_executor import LocalExecutor


class CloudSyncClient:
    """Fetches local-assigned tasks from Cloud Worker, executes them, and syncs artifacts."""

    def __init__(
        self,
        config: AgencyConfig,
        *,
        worker_id: str | None = None,
        secret_store: SecretStore | None = None,
    ) -> None:
        self.config = config
        self.worker_id = worker_id or f"local_laptop_{uuid.uuid4().hex[:8]}"
        self.secrets = secret_store or SecretStore()
        self.storage = build_storage_backend(config)
        self.executor = LocalExecutor(config, worker_id=self.worker_id)

    def _headers(self) -> dict[str, str]:
        token = self.secrets.get_local_agent_secret() or ""
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def run_local_and_sync(self, queue_id: str, task_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        result = self.executor.execute(queue_id, task_type, payload)
        out_path = Path(result["output_file"])
        uri = self.storage.upload_file(out_path, f"local_tasks/{queue_id}/{out_path.name}")
        result["cloud_storage_uri"] = uri
        return result

    def poll_once(self) -> dict[str, Any]:  # pragma: no cover
        base = self.config.cloud_worker_url.rstrip("/")
        resp = requests.post(
            f"{base}/api/local/lease",
            headers=self._headers(),
            json={"worker_id": self.worker_id},
            timeout=15,
        )
        resp.raise_for_status()
        task_data = resp.json().get("task")
        if not task_data:
            return {"status": "idle"}

        qid = task_data["queue_id"]
        try:
            result = self.run_local_and_sync(qid, task_data["task_type"], task_data["payload"])
            requests.post(
                f"{base}/api/local/complete",
                headers=self._headers(),
                json={"queue_id": qid, "success": True, "result": result},
                timeout=15,
            ).raise_for_status()
            return {"status": "completed", "queue_id": qid, "result": result}
        except Exception as exc:
            requests.post(
                f"{base}/api/local/complete",
                headers=self._headers(),
                json={"queue_id": qid, "success": False, "error": f"{type(exc).__name__}: {exc}"},
                timeout=15,
            )
            return {"status": "failed", "queue_id": qid, "error": str(exc)}
