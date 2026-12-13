"""Oracle Cloud Always Free persistent worker (ARM64 + AMD64) with capacity/reclamation recovery."""

from __future__ import annotations

import os
import platform
import shutil
import signal
import time
import uuid
from pathlib import Path
from typing import Any

from ..agents.base import AgentContext
from ..config import ExecutionMode
from ..database.schemas import WorkerCheckpoint, WorkerRegistration
from ..notifications.dispatcher import NotificationDispatcher
from .hourly_discovery import HourlyDiscoveryWorker
from .project_execution import ProjectExecutionWorker


def detect_system_architecture(machine: str | None = None) -> str:
    """Normalize host architecture to 'arm64', 'amd64', or lowercase raw machine."""
    raw = (machine or platform.machine() or "").strip().lower()
    if raw in {"aarch64", "arm64", "armv8l"}:
        return "arm64"
    if raw in {"x86_64", "amd64", "x64"}:
        return "amd64"
    return raw or "amd64"


def _read_linux_meminfo_mb() -> int | None:
    meminfo = Path("/proc/meminfo")
    if not meminfo.exists():
        return None
    try:
        for line in meminfo.read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                kb = int(line.split()[1])
                return max(1, kb // 1024)
    except Exception:
        return None
    return None


def detect_system_resources(
    *,
    machine_override: str | None = None,
    cpu_override: int | None = None,
    ram_mb_override: int | None = None,
) -> dict[str, Any]:
    """Inspect host architecture, CPU cores, total RAM MB, and free disk space."""
    arch = detect_system_architecture(machine_override)
    cpus = int(cpu_override or os.cpu_count() or 1)
    ram_mb = ram_mb_override if ram_mb_override is not None else (_read_linux_meminfo_mb() or 1024)
    disk = shutil.disk_usage(Path.cwd())
    return {
        "arch": arch,
        "cpu_count": cpus,
        "total_ram_mb": int(ram_mb),
        "free_disk_gb": round(disk.free / (1024**3), 2),
        "os": platform.system().lower(),
    }


def evaluate_oracle_always_free_profile(
    *,
    arch: str,
    cpu_count: int,
    total_ram_mb: int,
    enforce_free_only: bool = True,
) -> dict[str, Any]:
    """Evaluate Oracle Cloud Always Free eligibility, concurrency bounds, and reclamation warnings."""
    norm_arch = detect_system_architecture(arch)
    ram_gb = round(total_ram_mb / 1024.0, 2)

    if norm_arch == "arm64":
        within_free_shape = cpu_count <= 4 and ram_gb <= 24.5
        recommended_shape = "VM.Standard.A1.Flex"
        max_concurrent = 2 if total_ram_mb >= 4096 else 1
        browser_supported = False
    else:
        within_free_shape = cpu_count <= 1 and ram_gb <= 1.25
        recommended_shape = "VM.Standard.E2.1.Micro"
        max_concurrent = 1
        browser_supported = False

    if enforce_free_only and not within_free_shape:
        paid_risk_warning = (
            f"Detected {norm_arch} host ({cpu_count} CPU, {ram_gb} GB RAM) exceeds single-instance "
            f"Oracle Always Free limits for {recommended_shape}; verify tenancy quotas before billing."
        )
    else:
        paid_risk_warning = ""

    return {
        "arch": norm_arch,
        "recommended_shape": recommended_shape,
        "within_always_free_limits": within_free_shape,
        "requires_paid_approval": (not within_free_shape),
        "max_concurrent_tasks": max_concurrent,
        "local_browser_on_oracle_allowed": browser_supported,
        "paid_risk_warning": paid_risk_warning,
        "capacity_and_reclamation_notice": (
            "Oracle Always Free A1.Flex instances may encounter OutOfHostCapacity during provisioning, "
            "and idle compute instances (<20% CPU/network/memory over 7 days) can be reclaimed by Oracle."
        ),
    }


class OraclePersistentWorker:
    """Persistent Linux / Docker Compose worker for Oracle Cloud Always Free VMs."""

    def __init__(
        self,
        ctx: AgentContext,
        *,
        worker_id: str | None = None,
        resources_override: dict[str, Any] | None = None,
    ) -> None:
        self.ctx = ctx
        self.resources = resources_override or detect_system_resources()
        self.profile = evaluate_oracle_always_free_profile(
            arch=self.resources["arch"],
            cpu_count=self.resources["cpu_count"],
            total_ram_mb=self.resources["total_ram_mb"],
            enforce_free_only=(ctx.config.execution_mode == ExecutionMode.FREE_FIRST.value),
        )
        self.worker_id = worker_id or f"oracle_{self.resources['arch']}_{uuid.uuid4().hex[:8]}"
        self.exec_worker = ProjectExecutionWorker(ctx, worker_id=self.worker_id)
        self.discovery_worker = HourlyDiscoveryWorker(ctx)
        self.notifier = NotificationDispatcher(ctx.config, ctx.db, ctx.secrets)
        self._stop_requested = False
        self._reclaimed = False

    def register(self, *, status: str = "idle", active_task_id: str = "") -> WorkerRegistration:
        reg = WorkerRegistration(
            worker_id=self.worker_id,
            worker_name=f"Oracle Always Free ({self.profile['recommended_shape']})",
            environment="oracle_free",
            arch=self.resources["arch"],
            capabilities=[
                "job_discovery",
                "platform_verification",
                "proposal_drafting",
                "excel_data_processing",
                "pdf_conversion",
                "skill_validation",
            ],
            status=status,
            active_task_id=active_task_id,
            metadata={
                "shape": self.profile["recommended_shape"],
                "cpu_count": self.resources["cpu_count"],
                "total_ram_mb": self.resources["total_ram_mb"],
                "free_disk_gb": self.resources["free_disk_gb"],
                "max_concurrent_tasks": self.profile["max_concurrent_tasks"],
                "within_always_free_limits": self.profile["within_always_free_limits"],
            },
        )
        self.ctx.db.register_worker(reg)
        return reg

    def startup_recover(self) -> dict[str, Any]:
        """Sweep expired leases and move interrupted external actions to reconciliation after reboot."""
        self.register(status="recovering")
        swept = self.exec_worker.queue.sweep_expired_leases()
        needs_recon = len(self.exec_worker.queue.list_needs_reconciliation())
        self.ctx.db.log_audit(
            "OraclePersistentWorker",
            "oracle_startup_recovery",
            "worker",
            self.worker_id,
            details={
                "arch": self.resources["arch"],
                "swept": swept,
                "needs_reconciliation_count": needs_recon,
            },
        )
        self.register(status="idle")
        return {
            "worker_id": self.worker_id,
            "arch": self.resources["arch"],
            "swept": swept,
            "needs_reconciliation_count": needs_recon,
        }

    def handle_reclamation_signal(self, *, reason: str = "oracle_reclamation_or_shutdown") -> dict[str, Any]:
        """Checkpoint active work, mark worker offline, notify owner, and avoid duplicate bids."""
        self._stop_requested = True
        self._reclaimed = True
        self.exec_worker.request_shutdown()
        self.ctx.db.save_worker_checkpoint(
            WorkerCheckpoint(
                worker_id=self.worker_id,
                run_id=self.ctx.run_id or self.worker_id,
                last_task_id="graceful_reclamation",
                state={
                    "reason": reason,
                    "arch": self.resources["arch"],
                    "recovery_action": "reconcile_on_next_boot",
                },
                status="reclaimed_gracefully",
            )
        )
        self.register(status="offline")
        self.ctx.db.log_audit(
            "OraclePersistentWorker",
            "oracle_reclamation_handled",
            "worker",
            self.worker_id,
            details={"reason": reason, "arch": self.resources["arch"]},
        )
        self.notifier.notify(
            "worker_failures",
            f"Oracle Worker Stopping ({self.resources['arch']})",
            f"Worker {self.worker_id} received {reason}. Checkpoints saved for clean recovery.",
        )
        return {"status": "reclaimed_gracefully", "worker_id": self.worker_id, "reason": reason}

    def run_once(self, *, run_discovery_slot: bool = True, include_sandbox_samples: bool = False) -> dict[str, Any]:
        if self._stop_requested:
            return {"status": "stopped", "worker_id": self.worker_id}

        exec_mode = self.ctx.db.get_system_state("execution_mode") or self.ctx.config.execution_mode
        if exec_mode == ExecutionMode.LOCAL_ONLY.value:
            self.register(status="paused")
            return {"status": "skipped_local_only_mode", "worker_id": self.worker_id}

        if self.exec_worker.manager.is_paused():
            self.register(status="paused")
            return {"status": "paused", "worker_id": self.worker_id}

        self.register(status="busy", active_task_id="oracle_cycle")
        discovery_res: dict[str, Any] = {"status": "not_run"}
        if run_discovery_slot:
            discovery_res = self.discovery_worker.run_cycle(
                include_sandbox_samples=include_sandbox_samples,
                enforce_slot_dedup=True,
            )

        exec_res = self.exec_worker.run_once(run_scheduled_discovery=False)
        self.register(status="idle")
        return {
            "status": "completed",
            "worker_id": self.worker_id,
            "arch": self.resources["arch"],
            "discovery": discovery_res,
            "execution": exec_res,
        }

    def run_forever(self, *, poll_seconds: float = 15.0) -> None:  # pragma: no cover
        def _on_signal(_sig: int, _frame: Any) -> None:
            self.handle_reclamation_signal(reason="sigterm_or_sigint")

        for sig_name in ("SIGINT", "SIGTERM"):
            sig = getattr(signal, sig_name, None)
            if sig is not None:
                try:
                    signal.signal(sig, _on_signal)
                except Exception:
                    pass

        self.startup_recover()
        while not self._stop_requested:
            try:
                self.run_once(run_discovery_slot=True)
            except Exception as exc:
                self.ctx.db.log_audit(
                    "OraclePersistentWorker",
                    "oracle_cycle_error",
                    "worker",
                    self.worker_id,
                    details={"error": str(exc)},
                )
            time.sleep(poll_seconds)


def main() -> None:  # pragma: no cover
    import argparse
    import json

    from ..api.app import build_cloud_context

    parser = argparse.ArgumentParser(description="Earn for Me AI — Oracle Cloud Always Free Worker")
    parser.add_argument("--once", action="store_true", help="Run startup recovery and one bounded cycle, then exit")
    parser.add_argument("--inspect-arch", action="store_true", help="Print host arch & Oracle Always Free evaluation")
    parser.add_argument("--poll-seconds", type=float, default=15.0)
    args = parser.parse_args()

    res = detect_system_resources()
    prof = evaluate_oracle_always_free_profile(
        arch=res["arch"],
        cpu_count=res["cpu_count"],
        total_ram_mb=res["total_ram_mb"],
    )
    if args.inspect_arch:
        print(json.dumps({"resources": res, "oracle_profile": prof}, indent=2))
        return

    ctx = build_cloud_context()
    worker = OraclePersistentWorker(ctx, resources_override=res)
    if args.once:
        rec = worker.startup_recover()
        out = worker.run_once(run_discovery_slot=True)
        print(json.dumps({"recovery": rec, "cycle": out}, indent=2, default=str))
        return

    worker.run_forever(poll_seconds=args.poll_seconds)


if __name__ == "__main__":  # pragma: no cover
    main()
