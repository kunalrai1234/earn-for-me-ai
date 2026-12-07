"""Authoritative Central Control Plane with fenced leadership, worker registry, mode routing, and emergency stop."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import AgencyConfig, ExecutionMode
from ..database.repositories import ControlPlaneConflictError
from ..database.repository_interface import AgencyRepository
from ..database.schemas import ControlPlaneLease, WorkerRegistration


class ControlPlaneAuthorityError(RuntimeError):
    """Raised when an instance attempts control mutations without an active authoritative lease."""


class ControlPlane:
    """Single authoritative logical control plane governing execution modes, workers, fencing, and safety."""

    def __init__(self, config: AgencyConfig, repo: AgencyRepository) -> None:
        self.config = config
        self.repo = repo
        self.lease: ControlPlaneLease | None = None

    def claim_authority(self, *, lease_seconds: int = 60) -> ControlPlaneLease:
        if self.config.control_plane_role != "primary":
            raise ControlPlaneAuthorityError(
                f"Node role is '{self.config.control_plane_role}'; only 'primary' may claim Control Plane authority."
            )
        lease = self.repo.claim_control_plane_lease(
            leader_id=self.config.control_plane_id,
            environment=self.config.worker_environment,
            lease_seconds=lease_seconds,
        )
        self.lease = lease
        self.repo.log_audit(
            self.config.control_plane_id,
            "control_plane_authority_claimed",
            "control_plane",
            self.config.control_plane_id,
            {"fencing_token": lease.fencing_token, "environment": lease.environment},
        )
        return lease

    def renew_authority(self, *, lease_seconds: int = 60) -> ControlPlaneLease:
        return self.claim_authority(lease_seconds=lease_seconds)

    def release_authority(self) -> bool:
        if self.lease is None:
            return False
        released = self.repo.release_control_plane_lease(
            self.config.control_plane_id, self.lease.fencing_token
        )
        if released:
            self.repo.log_audit(
                self.config.control_plane_id,
                "control_plane_authority_released",
                "control_plane",
                self.config.control_plane_id,
            )
        self.lease = None
        return released

    def assert_authority(self) -> int:
        if self.lease is None:
            raise ControlPlaneAuthorityError("Control Plane authority has not been claimed by this instance.")
        if not self.repo.validate_fencing_token(self.config.control_plane_id, self.lease.fencing_token):
            raise ControlPlaneConflictError(
                f"Fencing token {self.lease.fencing_token} for '{self.config.control_plane_id}' is expired or superseded."
            )
        return self.lease.fencing_token

    def get_execution_mode(self) -> str:
        stored = self.repo.get_system_state("execution_mode")
        return stored or self.config.execution_mode

    def set_execution_mode(self, mode: str | ExecutionMode, *, approved_by: str = "human_owner") -> dict[str, Any]:
        normalized = mode.value if isinstance(mode, ExecutionMode) else ExecutionMode(str(mode).upper()).value
        self.repo.set_system_state("execution_mode", normalized)
        self.config.execution_mode = normalized
        self.repo.log_audit(
            approved_by,
            "execution_mode_changed",
            "control_plane",
            self.config.control_plane_id,
            {"execution_mode": normalized},
        )
        return {"execution_mode": normalized, "control_plane_id": self.config.control_plane_id}

    def select_execution_environment(
        self,
        *,
        requires_local_browser: bool = False,
        manual_target: str | None = None,
    ) -> str:
        """Choose target execution environment cleanly from active mode and registered workers."""
        mode = self.get_execution_mode()
        if requires_local_browser:
            return "windows_local"
        if mode == ExecutionMode.LOCAL_ONLY.value:
            return "windows_local"
        if mode == ExecutionMode.MANUAL.value:
            if not manual_target:
                raise ValueError("MANUAL execution mode requires an explicit target environment.")
            return manual_target

        workers = [w for w in self.repo.list_workers() if w.status in ("idle", "busy")]
        worker_envs = {w.environment for w in workers}
        if mode == ExecutionMode.CLOUD_ONLY.value:
            if "oracle_free" in worker_envs:
                return "oracle_free"
            return "cloud_run"

        # HYBRID or FREE_FIRST: prefer Always-Free Oracle / Local Windows before Cloud Run
        if "oracle_free" in worker_envs:
            return "oracle_free"
        if "windows_local" in worker_envs or mode == ExecutionMode.FREE_FIRST.value:
            return "windows_local"
        if "cloud_run" in worker_envs:
            return "cloud_run"
        return self.config.worker_environment

    def register_worker(self, worker: WorkerRegistration) -> WorkerRegistration:
        if self.lease is not None:
            worker.fencing_token = self.lease.fencing_token
        saved = self.repo.register_worker(worker)
        self.repo.log_audit(
            self.config.control_plane_id,
            "worker_registered",
            "worker",
            saved.worker_id,
            {"environment": saved.environment, "arch": saved.arch},
        )
        return saved

    def record_worker_heartbeat(self, worker_id: str, *, status: str = "idle", active_task_id: str = "") -> bool:
        return self.repo.heartbeat_worker(worker_id, status=status, active_task_id=active_task_id)

    def disable_worker(self, worker_id: str, *, actor: str = "human_owner") -> None:
        self.repo.set_worker_status(worker_id, "disabled")
        self.repo.log_audit(actor, "worker_disabled", "worker", worker_id)

    def emergency_stop(self, *, actor: str = "human_owner", reason: str = "Emergency stop triggered") -> dict[str, Any]:
        self.repo.set_system_state("paused", "true")
        self.repo.set_system_state("agency_status", "emergency_stopped")
        self.repo.set_system_state("emergency_stop_reason", reason)
        for w in self.repo.list_workers():
            if w.status in ("idle", "busy"):
                self.repo.set_worker_status(w.worker_id, "paused")
        self.repo.log_audit(
            actor,
            "emergency_stop_activated",
            "control_plane",
            self.config.control_plane_id,
            {"reason": reason},
        )
        return {
            "status": "emergency_stopped",
            "paused": True,
            "reason": reason,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    def get_status_overview(self) -> dict[str, Any]:
        lease = self.repo.get_control_plane_lease()
        workers = self.repo.list_workers()
        return {
            "control_plane_id": self.config.control_plane_id,
            "role": self.config.control_plane_role,
            "execution_mode": self.get_execution_mode(),
            "discovery_interval_seconds": self.config.scheduled_discovery_interval_seconds,
            "authority_lease": lease.model_dump() if lease else None,
            "workers": [w.model_dump() for w in workers],
            "paused": self.repo.get_system_state("paused", "false") == "true",
            "agency_status": self.repo.get_system_state("agency_status", "idle"),
        }

    def create_backup(self, destination_dir: Path | None = None) -> Path:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        target_dir = destination_dir or ((self.config.data_dir or Path("data")) / "backups")
        return self.repo.backup_database(target_dir / f"agency_backup_{stamp}.db")
