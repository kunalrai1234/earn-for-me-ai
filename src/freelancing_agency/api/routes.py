"""HTTP API routes for health, status, approvals, skills, and local agent lease/sync."""

from __future__ import annotations

import hmac
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ..agents.base import AgentContext
from ..cost_control import CostController
from ..orchestrator.manager import MainManagerAgent
from ..orchestrator.task_queue import PersistentTaskQueue


def build_api_routes(context: AgentContext, manager: MainManagerAgent) -> list[Route]:
    queue = PersistentTaskQueue(context.db, lease_seconds=context.config.task_lease_seconds)
    cost = CostController(context.config, context.db)

    def _verify_local_auth(request: Request) -> bool:
        expected = context.secrets.get_local_agent_secret()
        if not expected:
            return False
        auth = request.headers.get("Authorization", "")
        token = auth.removeprefix("Bearer ").strip() if auth.startswith("Bearer ") else ""
        return bool(token) and hmac.compare_digest(token, expected)

    async def health(request: Request) -> JSONResponse:
        checkpoints = [c.model_dump() for c in context.db.list_worker_checkpoints()]
        hc = manager.health_check()
        return JSONResponse(
            {
                **hc,
                "worker_checkpoints": checkpoints,
            }
        )

    async def status(request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "paused": manager.is_paused(),
                "platforms": len(context.db.list_platforms()),
                "shortlisted_jobs": len(context.db.list_verified_jobs(shortlisted_only=True)),
                "approved_skills": len(context.db.list_skills(approved_only=True)),
                "pending_proposals": len(context.db.list_proposals(approval_status="pending")),
                "financials": context.db.get_financial_summary(),
            }
        )

    async def list_skills(request: Request) -> JSONResponse:
        skills = [s.model_dump() for s in context.db.list_skills(approved_only=False)]
        return JSONResponse({"skills": skills})

    async def local_lease(request: Request) -> JSONResponse:
        if not _verify_local_auth(request):
            return JSONResponse({"error": "Unauthorized local agent"}, status_code=401)
        body = await request.json()
        agent_id = str(body.get("worker_id", "local_laptop_agent"))
        qtask = queue.lease(worker_id=agent_id, target_env="local")
        if qtask is None:
            return JSONResponse({"task": None})
        return JSONResponse({"task": qtask.model_dump()})

    async def local_complete(request: Request) -> JSONResponse:
        if not _verify_local_auth(request):
            return JSONResponse({"error": "Unauthorized local agent"}, status_code=401)
        body = await request.json()
        qid = str(body["queue_id"])
        success = bool(body.get("success", True))
        if success:
            queue.complete(qid, dict(body.get("result", {})))
        else:
            context.db.fail_queued_task(qid, str(body.get("error", "Local execution failed")), requeue=False)
        return JSONResponse({"ok": True, "queue_id": qid})

    return [
        Route("/health", health, methods=["GET"]),
        Route("/api/status", status, methods=["GET"]),
        Route("/api/skills", list_skills, methods=["GET"]),
        Route("/api/local/lease", local_lease, methods=["POST"]),
        Route("/api/local/complete", local_complete, methods=["POST"]),
    ]
