"""Firestore cloud document store with local JSON-mirror fallback for offline testing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class FirestoreDocumentStore:
    """Provides Firestore collection read/write operations with offline mirror fallback."""

    def __init__(self, project_id: str | None = None, *, local_mirror_dir: Path | None = None) -> None:
        self.project_id = project_id
        self.local_mirror_dir = (local_mirror_dir or Path("data/firestore_mirror")).resolve()
        self._client: Any = None
        if project_id:
            try:  # pragma: no cover - requires google-cloud-firestore + GCP credentials
                from google.cloud import firestore

                self._client = firestore.Client(project=project_id)
            except Exception:
                self._client = None

    def is_live_firestore(self) -> bool:
        return self._client is not None

    def set_document(self, collection: str, doc_id: str, data: dict[str, Any]) -> None:
        if self._client is not None:  # pragma: no cover
            self._client.collection(collection).document(doc_id).set(data, merge=True)
            return
        col_dir = self.local_mirror_dir / collection
        col_dir.mkdir(parents=True, exist_ok=True)
        (col_dir / f"{doc_id}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")

    def get_document(self, collection: str, doc_id: str) -> dict[str, Any] | None:
        if self._client is not None:  # pragma: no cover
            snap = self._client.collection(collection).document(doc_id).get()
            return snap.to_dict() if snap.exists else None
        path = self.local_mirror_dir / collection / f"{doc_id}.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def list_documents(self, collection: str) -> list[dict[str, Any]]:
        if self._client is not None:  # pragma: no cover
            return [doc.to_dict() for doc in self._client.collection(collection).stream()]
        col_dir = self.local_mirror_dir / collection
        if not col_dir.exists():
            return []
        return [
            json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(col_dir.glob("*.json"))
        ]
