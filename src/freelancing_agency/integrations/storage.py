"""Cloud Storage integration supporting local mirror and Google Cloud Storage (GCS)."""

from __future__ import annotations

import shutil
from abc import ABC, abstractmethod
from pathlib import Path

from ..config import AgencyConfig


class StorageBackend(ABC):
    @abstractmethod
    def upload_file(self, local_path: Path, remote_key: str) -> str:
        """Upload local_path and return canonical URI."""

    @abstractmethod
    def download_file(self, remote_key: str, dest_path: Path) -> Path:
        """Download remote_key to dest_path."""

    @abstractmethod
    def list_objects(self, prefix: str = "") -> list[str]:
        """List stored object keys under prefix."""


class LocalStorageBackend(StorageBackend):
    def __init__(self, root_dir: Path) -> None:
        self.root_dir = Path(root_dir)
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def upload_file(self, local_path: Path, remote_key: str) -> str:
        src = Path(local_path)
        if not src.exists():
            raise FileNotFoundError(f"Cannot upload missing file: {src}")
        dest = (self.root_dir / remote_key.lstrip("/")).resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        return f"local://{remote_key.lstrip('/')}"

    def download_file(self, remote_key: str, dest_path: Path) -> Path:
        src = (self.root_dir / remote_key.lstrip("/")).resolve()
        if not src.exists():
            raise FileNotFoundError(f"Stored object not found: {remote_key}")
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest_path)
        return dest_path

    def list_objects(self, prefix: str = "") -> list[str]:
        results: list[str] = []
        for p in self.root_dir.rglob("*"):
            if p.is_file():
                rel = p.relative_to(self.root_dir).as_posix()
                if rel.startswith(prefix.lstrip("/")):
                    results.append(rel)
        return sorted(results)


class GCSStorageBackend(StorageBackend):  # pragma: no cover
    def __init__(self, bucket_name: str) -> None:
        if not bucket_name:
            raise ValueError("GCS_BUCKET_NAME must be set for GCSStorageBackend.")
        try:
            from google.cloud import storage
        except ImportError as exc:
            raise RuntimeError("Install 'google-cloud-storage' to use GCSStorageBackend.") from exc
        self.bucket_name = bucket_name
        self.client = storage.Client()
        self.bucket = self.client.bucket(bucket_name)

    def upload_file(self, local_path: Path, remote_key: str) -> str:
        blob = self.bucket.blob(remote_key.lstrip("/"))
        blob.upload_from_filename(str(local_path))
        return f"gs://{self.bucket_name}/{remote_key.lstrip('/')}"

    def download_file(self, remote_key: str, dest_path: Path) -> Path:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        blob = self.bucket.blob(remote_key.lstrip("/"))
        blob.download_to_filename(str(dest_path))
        return dest_path

    def list_objects(self, prefix: str = "") -> list[str]:
        return [b.name for b in self.client.list_blobs(self.bucket_name, prefix=prefix.lstrip("/"))]


def build_storage_backend(config: AgencyConfig) -> StorageBackend:
    if config.storage_backend == "gcs" and config.gcs_bucket_name:
        return GCSStorageBackend(config.gcs_bucket_name)
    mirror_dir = (config.data_dir or Path("data")) / "cloud_storage"
    return LocalStorageBackend(mirror_dir)
