"""GitHub integration for repository status, skill versioning metadata, and workflow dispatch."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import requests

from ..config import AgencyConfig
from ..security import SecretStore


class GitHubIntegration:
    """Provides local Git status/tagging for skills and GitHub REST workflow dispatch."""

    def __init__(self, config: AgencyConfig, secrets: SecretStore | None = None) -> None:
        self.config = config
        self.secrets = secrets or SecretStore()

    def current_commit(self) -> str:
        root = Path(self.config.project_root)
        if not (root / ".git").exists():
            return "untracked"
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=10,
        )
        return proc.stdout.strip() if proc.returncode == 0 else "unknown"

    def trigger_workflow(self, workflow_file: str, ref: str = "main") -> dict[str, Any]:  # pragma: no cover
        token = self.secrets.get_secret("github_token", "GITHUB_TOKEN")
        repo = self.config.github_repo
        if not token or not repo:
            return {"dispatched": False, "reason": "GITHUB_TOKEN or GITHUB_REPOSITORY not set."}
        resp = requests.post(
            f"https://api.github.com/repos/{repo}/actions/workflows/{workflow_file}/dispatches",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            },
            json={"ref": ref},
            timeout=15,
        )
        return {"dispatched": resp.status_code in (201, 204), "status_code": resp.status_code}
