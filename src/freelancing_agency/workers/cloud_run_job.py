"""One-shot Cloud Run Job entrypoint (discovery | execution | skill_training) with no persistent daemon threads."""

from __future__ import annotations

import json
import os
from typing import Any

from ..agents.base import AgentContext
from ..cost_control import CostController, build_pre_deploy_cost_disclosure
from ..database.schemas import WorkerRegistration
from .hourly_discovery import HourlyDiscoveryWorker
from .project_execution import ProjectExecutionWorker
from .skill_training import SkillTrainingWorker


def run_cloud_run_job(
    ctx: AgentContext,
    *,
    task: str = "discovery",
    include_sandbox_samples: bool = False,
) -> dict[str, Any]:
    """Execute one bounded Cloud Run Job invocation, enforce free-tier fallback, and exit cleanly."""
    cost = CostController(ctx.config, ctx.db)
    fallback = cost.enforce_free_tier_or_fallback()
    if fallback.get("fallback_triggered"):
        return {"status": "fallback_to_local_only", "fallback": fallback}

    exec_mode = ctx.db.get_system_state("execution_mode") or ctx.config.execution_mode
    if exec_mode == "LOCAL_ONLY":
        return {"status": "skipped_local_only_mode", "execution_mode": exec_mode}

    worker_id = os.environ.get("CLOUD_RUN_EXECUTION", f"cloud_run_{task}")
    ctx.db.register_worker(
        WorkerRegistration(
            worker_id=worker_id,
            worker_name=f"Cloud Run Job ({task})",
            environment="cloud_run",
            arch="x86_64",
            status="busy",
            active_task_id=f"cloud_run_job:{task}",
        )
    )

    try:
        if task == "discovery":
            result = HourlyDiscoveryWorker(ctx).run_cycle(
                include_sandbox_samples=include_sandbox_samples,
                enforce_slot_dedup=True,
            )
        elif task == "execution":
            result = ProjectExecutionWorker(ctx, worker_id=worker_id).run_once(
                run_scheduled_discovery=False
            )
        elif task == "skill_training":
            result = SkillTrainingWorker(ctx).run_once()
        else:
            raise ValueError(f"Unsupported Cloud Run job task: {task}")
        return {"status": "completed", "task": task, "worker_id": worker_id, "result": result}
    finally:
        ctx.db.register_worker(
            WorkerRegistration(
                worker_id=worker_id,
                worker_name=f"Cloud Run Job ({task})",
                environment="cloud_run",
                arch="x86_64",
                status="idle",
                active_task_id="",
            )
        )


def main() -> None:  # pragma: no cover
    import argparse

    from ..api.app import build_cloud_context

    parser = argparse.ArgumentParser(description="Earn for Me AI — Bounded Cloud Run Job")
    parser.add_argument(
        "--task",
        choices=("discovery", "execution", "skill_training"),
        default="discovery",
        help="Bounded one-shot job task to execute.",
    )
    parser.add_argument(
        "--print-cost-disclosure",
        action="store_true",
        help="Print pricing assumptions and billing warnings, then exit.",
    )
    parser.add_argument("--region", default=os.environ.get("GCP_REGION", "us-central1"))
    args = parser.parse_args()

    if args.print_cost_disclosure:
        print(json.dumps(build_pre_deploy_cost_disclosure(region=args.region), indent=2))
        return

    ctx = build_cloud_context()
    out = run_cloud_run_job(ctx, task=args.task)
    print(json.dumps(out, indent=2, default=str))


if __name__ == "__main__":  # pragma: no cover
    main()
