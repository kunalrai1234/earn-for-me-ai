"""Windows startup registration and graceful lifecycle runner for Local Laptop Agent."""

from __future__ import annotations

import platform
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

from ..config import AgencyConfig
from .cloud_sync import CloudSyncClient


def build_schtasks_command(project_root: Path, task_name: str = "AutonomousFreelancingLocalAgent") -> list[str]:
    python_exe = project_root / ".venv" / "Scripts" / "python.exe"
    cmd = f'"{python_exe}" -m freelancing_agency.local_agent.windows_startup --run'
    return [
        "schtasks",
        "/Create",
        "/TN",
        task_name,
        "/TR",
        cmd,
        "/SC",
        "ONLOGON",
        "/F",
    ]


def register_windows_startup(project_root: Path, task_name: str = "AutonomousFreelancingLocalAgent") -> dict[str, Any]:
    if platform.system().lower() != "windows":
        return {"registered": False, "reason": "Windows Task Scheduler is only available on Windows."}
    args = build_schtasks_command(project_root, task_name)
    proc = subprocess.run(args, capture_output=True, text=True, timeout=15)
    return {
        "registered": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


class GracefulLocalRunner:
    def __init__(self, config: AgencyConfig) -> None:
        self.sync = CloudSyncClient(config)
        self._stop = False

    def request_shutdown(self) -> None:
        self._stop = True

    def run_forever(self, poll_seconds: float = 10.0) -> None:  # pragma: no cover
        def _stop(_sig: int, _frame: Any) -> None:
            self.request_shutdown()

        for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            sig = getattr(signal, sig_name, None)
            if sig is not None:
                try:
                    signal.signal(sig, _stop)
                except Exception:
                    pass

        while not self._stop:
            try:
                self.sync.poll_once()
            except Exception:
                pass
            time.sleep(poll_seconds)


if __name__ == "__main__":  # pragma: no cover
    import argparse

    parser = argparse.ArgumentParser(description="Windows Local Laptop Agent")
    parser.add_argument("--install", action="store_true", help="Register Windows ONLOGON scheduled task")
    parser.add_argument("--run", action="store_true", help="Run polling loop")
    parsed = parser.parse_args()
    cfg = AgencyConfig.from_env()
    if parsed.install:
        print(register_windows_startup(cfg.project_root))
    elif parsed.run:
        GracefulLocalRunner(cfg).run_forever()
