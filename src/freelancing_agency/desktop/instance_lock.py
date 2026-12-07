"""Single-instance lock preventing duplicate application launches on Windows."""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path
from typing import Any

import psutil


class DuplicateInstanceError(RuntimeError):
    """Raised when an active AI Freelancing Agency instance is already running."""


def is_port_in_use(host: str = "127.0.0.1", port: int = 8501) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


class SingleInstanceLock:
    """PID-file + process-liveness lock to prevent duplicate desktop launches."""

    def __init__(self, lock_path: Path) -> None:
        self.lock_path = Path(lock_path)
        self._acquired = False

    def read_existing(self) -> dict[str, Any] | None:
        if not self.lock_path.exists():
            return None
        try:
            data = json.loads(self.lock_path.read_text(encoding="utf-8"))
            pid = int(data.get("pid", 0))
            if pid > 0 and psutil.pid_exists(pid):
                return data
        except Exception:
            pass
        return None

    def acquire(self, *, dashboard_port: int = 8501, metadata: dict[str, Any] | None = None) -> None:
        existing = self.read_existing()
        if existing is not None:
            raise DuplicateInstanceError(
                f"AI Freelancing Agency is already running (PID={existing.get('pid')}, "
                f"URL=http://127.0.0.1:{existing.get('dashboard_port', dashboard_port)})."
            )
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "pid": os.getpid(),
            "dashboard_port": dashboard_port,
            **(metadata or {}),
        }
        self.lock_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        self._acquired = True

    def release(self) -> None:
        if self._acquired and self.lock_path.exists():
            try:
                data = json.loads(self.lock_path.read_text(encoding="utf-8"))
                if int(data.get("pid", 0)) == os.getpid():
                    self.lock_path.unlink(missing_ok=True)
            except Exception:
                self.lock_path.unlink(missing_ok=True)
        self._acquired = False

    def __enter__(self) -> "SingleInstanceLock":
        self.acquire()
        return self

    def __exit__(self, *_args: object) -> None:
        self.release()
