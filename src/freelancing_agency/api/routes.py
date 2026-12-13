"""Unified authenticated API routes for all 21 dashboard pages, mobile control, NL commands, and local workers."""

from __future__ import annotations

import hmac
import json
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..agents.base import AgentContext
from ..browser import BrowserController
from ..cost_control import (
    CostController,
    build_pre_deploy_cost_disclosure,
    request_cloud_deploy_approval,
    verify_cloud_deploy_approval,
)
from ..database.schemas import AIProviderRecord
from ..workers.oracle_worker import detect_system_resources, evaluate_oracle_always_free_profile
from ..orchestrator.manager import MainManagerAgent
from ..orchestrator.task_queue import PersistentTaskQueue
from .auth import DashboardAuthManager, DashboardUnauthorizedError


def build_api_router(context: AgentContext, manager: MainManagerAgent) -> APIRouter:
    router = APIRouter()
    queue = PersistentTaskQueue(context.db, lease_seconds=context.config.task_lease_seconds)
    cost = CostController(context.config, context.db)
    auth = DashboardAuthManager(context.db)

    def _verify_local_auth(request: Request) -> bool:
        expected = context.secrets.get_local_agent_secret()
        if not expected:
            return False
        hdr = request.headers.get("Authorization", "")
        token = hdr.removeprefix("Bearer ").strip() if hdr.startswith("Bearer ") else ""
        return bool(token) and hmac.compare_digest(token, expected)

    def _require_dashboard_auth(request: Request) -> dict[str, Any] | JSONResponse:
        try:
            return auth.authenticate_header(request.headers.get("Authorization"))
        except DashboardUnauthorizedError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)

    # ------------------------------------------------------------------
    # Public Health, Legacy Compatibility & Local Worker Lease Endpoints
    # ------------------------------------------------------------------
    @router.get("/health")
    async def health() -> JSONResponse:
        checkpoints = [c.model_dump() for c in context.db.list_worker_checkpoints()]
        hc = manager.health_check()
        return JSONResponse({**hc, "worker_checkpoints": checkpoints})

    @router.get("/api/status")
    async def status() -> JSONResponse:
        return JSONResponse(
            {
                "paused": manager.is_paused(),
                "agency_status": manager.get_agency_status(),
                "execution_mode": manager.control_plane.get_execution_mode(),
                "platforms": len(context.db.list_platforms()),
                "shortlisted_jobs": len(context.db.list_verified_jobs(shortlisted_only=True)),
                "approved_skills": len(context.db.list_skills(approved_only=True)),
                "pending_proposals": len(context.db.list_proposals(approval_status="pending")),
                "financials": context.db.get_financial_summary(),
            }
        )

    @router.get("/api/skills")
    async def list_skills() -> JSONResponse:
        return JSONResponse({"skills": [s.model_dump() for s in context.db.list_skills(approved_only=False)]})

    @router.post("/api/local/lease")
    async def local_lease(request: Request) -> JSONResponse:
        if not _verify_local_auth(request):
            return JSONResponse({"error": "Unauthorized local agent"}, status_code=401)
        body = await request.json()
        agent_id = str(body.get("worker_id", "local_laptop_agent"))
        qtask = queue.lease(worker_id=agent_id, target_env="local")
        return JSONResponse({"task": qtask.model_dump() if qtask else None})

    @router.post("/api/local/complete")
    async def local_complete(request: Request) -> JSONResponse:
        if not _verify_local_auth(request):
            return JSONResponse({"error": "Unauthorized local agent"}, status_code=401)
        body = await request.json()
        qid = str(body["queue_id"])
        if bool(body.get("success", True)):
            queue.complete(qid, dict(body.get("result", {})))
        else:
            context.db.fail_queued_task(qid, str(body.get("error", "Local execution failed")), requeue=False)
        return JSONResponse({"ok": True, "queue_id": qid})

    # ------------------------------------------------------------------
    # Authentication, Mobile Sessions & Device Revocation
    # ------------------------------------------------------------------
    @router.get("/api/auth/status")
    async def auth_status() -> JSONResponse:
        return JSONResponse({"owner_configured": auth.has_owner_configured()})

    @router.post("/api/auth/setup")
    async def auth_setup(request: Request) -> JSONResponse:
        if auth.has_owner_configured():
            return JSONResponse({"error": "Owner passcode already configured."}, status_code=403)
        body = await request.json()
        try:
            res = auth.setup_owner(
                passcode=str(body.get("passcode", "")),
                username=str(body.get("username", "owner")),
                mfa_enabled=bool(body.get("mfa_enabled", False)),
            )
            return JSONResponse(res)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @router.post("/api/auth/login")
    async def auth_login(request: Request) -> JSONResponse:
        body = await request.json()
        try:
            sess = auth.login(
                username=str(body.get("username", "owner")),
                passcode=str(body.get("passcode", "")),
                device_name=str(body.get("device_name", "web_browser")),
                ttl_hours=int(body.get("ttl_hours", 12)),
            )
            return JSONResponse(sess)
        except DashboardUnauthorizedError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)

    @router.get("/api/auth/sessions")
    async def auth_sessions(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse({"current_session_id": guard["session_id"], "devices": auth.list_devices()})

    @router.post("/api/auth/revoke/{session_id}")
    async def auth_revoke(session_id: str, request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        revoked = auth.revoke_device(session_id, actor=str(guard["username"]))
        return JSONResponse({"revoked": revoked, "session_id": session_id})

    @router.post("/api/auth/logout")
    async def auth_logout(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        revoked = auth.revoke_device(str(guard["session_id"]), actor=str(guard["username"]))
        return JSONResponse({"logged_out": revoked})

    # ------------------------------------------------------------------
    # Executive Overview & 21 Dashboard Pages (Real Data Only)
    # ------------------------------------------------------------------
    @router.get("/api/dashboard/overview")
    async def dashboard_overview(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        jobs = context.db.list_jobs()
        jobs_today = sum(1 for j in jobs if j.discovered_at.startswith(today_prefix))
        verified_jobs = context.db.list_verified_jobs(shortlisted_only=False)
        suitable_jobs = context.db.list_verified_jobs(shortlisted_only=True)
        pending_props = context.db.list_proposals(approval_status="pending")
        submitted_props = context.db.list_proposals(status="submitted")
        client_msgs = context.db.list_client_messages()
        projects = context.db.list_projects()
        active_projs = [p for p in projects if p.status not in ("completed", "cancelled")]
        completed_projs = [p for p in projects if p.status == "completed"]
        awarded_projs = [p for p in projects if p.contract_approved]
        pending_approvals = context.db.list_approvals(status="pending")
        fin = context.db.get_financial_summary()
        spend = cost.get_spend_status()
        ai_exp = float(spend["monthly_by_category"].get("ai_api", 0.0))
        cloud_exp = float(spend["monthly_by_category"].get("cloud_compute", 0.0))

        # Build honest conversion funnel & deadline calendar from actual records
        funnel = [
            {"stage": "Discovered", "count": len(jobs)},
            {"stage": "Verified", "count": len(verified_jobs)},
            {"stage": "Suitable", "count": len(suitable_jobs)},
            {"stage": "Submitted", "count": len(submitted_props)},
            {"stage": "Awarded", "count": len(awarded_projs)},
            {"stage": "Completed", "count": len(completed_projs)},
        ]
        deadlines = [
            {"project_id": p.id, "title": p.title, "deadline_at": p.deadline_at, "status": p.status}
            for p in active_projs
            if p.deadline_at
        ]
        txs = [t for t in context.db.list_transactions() if t.get("tx_type") == "earning" and t.get("confirmed")]
        trend = [
            {"date": str(t["recorded_at"])[:10], "amount_usd": float(t["amount_usd"])}
            for t in reversed(txs[-14:])
        ]

        return JSONResponse(
            {
                "agency_status": manager.get_agency_status(),
                "paused": manager.is_paused(),
                "execution_mode": manager.control_plane.get_execution_mode(),
                "metrics": {
                    "jobs_discovered_today": jobs_today,
                    "verified_jobs": len(verified_jobs),
                    "suitable_jobs": len(suitable_jobs),
                    "pending_proposals": len(pending_props),
                    "submitted_proposals": len(submitted_props),
                    "client_responses": len(client_msgs),
                    "awarded_projects": len(awarded_projs),
                    "active_projects": len(active_projs),
                    "completed_projects": len(completed_projs),
                    "pending_approvals": len(pending_approvals),
                    "gross_earnings_usd": fin["confirmed_earnings_usd"],
                    "platform_fees_usd": fin["platform_fees_usd"],
                    "ai_expenses_usd": round(ai_exp, 4),
                    "cloud_expenses_usd": round(cloud_exp, 4),
                    "net_received_earnings_usd": fin["net_earnings_usd"],
                    "estimated_revenue_usd": fin["estimated_revenue_usd"],
                    "pending_payments_usd": fin["pending_payments_usd"],
                },
                "conversion_funnel": funnel,
                "earnings_trend": trend,
                "deadline_calendar": deadlines,
                "activity_timeline": context.db.list_task_history(limit=25),
                "workers": [w.model_dump() for w in context.db.list_workers()],
                "upcoming_tasks": [t.model_dump() for t in context.db.list_queued_tasks(status="queued", limit=15)],
            }
        )

    @router.get("/api/dashboard/agents")
    async def dashboard_agents(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        names = manager.registry.list_names()
        statuses = {s["agent_name"]: s for s in context.db.list_agent_statuses()}
        return JSONResponse(
            {
                "agent_count": len(names),
                "agents": [
                    {
                        "name": n,
                        "status": statuses.get(n, {}).get("status", "standby"),
                        "active_task_id": statuses.get(n, {}).get("active_task_id", ""),
                        "last_run_at": statuses.get(n, {}).get("last_run_at", ""),
                    }
                    for n in names
                ],
            }
        )

    @router.get("/api/dashboard/environments")
    async def dashboard_environments(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse(
            {
                **manager.control_plane.get_status_overview(),
                "colab": {
                    "environment": "colab",
                    "role": "interactive_notebook",
                    "always_online_worker": False,
                    "notebook_path": "notebooks/earn_for_me_colab.ipynb",
                },
            }
        )

    @router.get("/api/dashboard/jobs")
    async def dashboard_jobs(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse(
            {
                "verified_jobs": context.db.list_verified_jobs(shortlisted_only=False),
                "all_jobs": [j.model_dump() for j in context.db.list_jobs()],
            }
        )

    @router.get("/api/dashboard/proposals")
    async def dashboard_proposals(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse({"proposals": context.db.list_proposals()})

    @router.get("/api/dashboard/messages")
    async def dashboard_messages(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse({"messages": context.db.list_client_messages()})

    @router.get("/api/dashboard/accounts")
    async def dashboard_accounts(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse(
            {
                "platforms": [p.model_dump() for p in context.db.list_platforms()],
                "policies": [p.model_dump() for p in context.db.list_platform_policies()],
                "accounts": [a.model_dump() for a in context.db.list_approved_accounts()],
            }
        )

    @router.get("/api/dashboard/profile")
    async def dashboard_profile(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        prof = context.db.get_user_profile()
        return JSONResponse({"profile": prof.model_dump() if prof else None})

    @router.get("/api/dashboard/portfolio")
    async def dashboard_portfolio(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse({"items": context.db.list_portfolio_projects()})

    @router.get("/api/dashboard/skills")
    async def dashboard_skills(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse(
            {
                "skills": [s.model_dump() for s in context.db.list_skills(approved_only=False)],
                "opportunities": [o.model_dump() for o in context.db.list_service_opportunities()],
                "gaps": [g.model_dump() for g in context.db.list_skill_gaps()],
            }
        )

    @router.get("/api/dashboard/projects")
    async def dashboard_projects(request: Request, scope: str = "all") -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        projs = context.db.list_projects()
        if scope == "active":
            projs = [p for p in projs if p.status not in ("completed", "cancelled")]
        elif scope == "completed":
            projs = [p for p in projs if p.status == "completed"]
        return JSONResponse({"projects": [p.model_dump() for p in projs]})

    @router.get("/api/dashboard/qa")
    async def dashboard_qa(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        reports: list[dict[str, Any]] = []
        for p in context.db.list_projects():
            if p.id is not None:
                rep = context.db.get_latest_qa_report(p.id)
                if rep:
                    reports.append(rep.model_dump())
        return JSONResponse({"reports": reports})

    @router.get("/api/dashboard/earnings")
    async def dashboard_earnings(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse(
            {
                "summary": context.db.get_financial_summary(),
                "spend": cost.get_spend_status(),
                "transactions": context.db.list_transactions(),
            }
        )

    @router.get("/api/dashboard/cloud")
    async def dashboard_cloud(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse(
            {
                "worker_environment": context.config.worker_environment,
                "execution_mode": manager.control_plane.get_execution_mode(),
                "free_first_budget_target_inr": context.config.free_first_budget_target_inr,
                "require_approval_for_paid_resources": context.config.require_approval_for_paid_resources,
                "discovery_interval_seconds": context.config.scheduled_discovery_interval_seconds,
                "storage_backend": context.config.storage_backend,
                "gcs_bucket_name": context.config.gcs_bucket_name,
                "postgres_configured": bool(
                    context.config.database_url
                    and context.config.database_url.startswith(("postgres://", "postgresql://"))
                ),
                "cloud_run_spec": {
                    "min_instances": 0,
                    "max_instances": 1,
                    "job_parallelism": 1,
                    "memory_limit": "512Mi",
                    "cpu_limit": "1",
                    "discovery_cron": "*/30 * * * *",
                    "timezone": "Asia/Kolkata",
                    "fallback_mode": "LOCAL_ONLY",
                },
                "cost_disclosure": build_pre_deploy_cost_disclosure(),
                "deploy_approved": verify_cloud_deploy_approval(context.db),
                "oracle_profile": evaluate_oracle_always_free_profile(
                    **(lambda r: {"arch": r["arch"], "cpu_count": r["cpu_count"], "total_ram_mb": r["total_ram_mb"]})(
                        detect_system_resources()
                    )
                ),
                "workers": [w.model_dump() for w in context.db.list_workers()],
            }
        )

    @router.post("/api/dashboard/cloud/request-deploy-approval")
    async def request_cloud_deploy(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        body = await request.json() if await request.body() else {}
        region = str(body.get("region", "us-central1"))
        aid, chash, disclosure = request_cloud_deploy_approval(context.db, region=region)
        return JSONResponse(
            {
                "approval_id": aid,
                "content_hash": chash,
                "cost_disclosure": disclosure,
                "status": "pending_approval",
            }
        )

    @router.get("/api/dashboard/notifications")
    async def dashboard_notifications(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse({"notifications": context.db.list_notifications(limit=100)})

    @router.get("/api/dashboard/audit")
    async def dashboard_audit(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse(
            {
                "audit_logs": context.db.list_audit_logs(limit=100),
                "task_history": context.db.list_task_history(limit=100),
                "devices": auth.list_devices(),
            }
        )

    # ------------------------------------------------------------------
    # Control Buttons, NL Command Centre, Approvals, AI Gateway, Browser, Settings
    # ------------------------------------------------------------------
    @router.post("/api/control/action")
    async def control_action(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        body = await request.json()
        raw_action = str(body.get("action", "")).strip()
        try:
            res = manager.execute_command(raw_action, **{k: v for k, v in body.items() if k != "action"})
            return JSONResponse({"ok": True, "result": res})
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @router.post("/api/control/mode")
    async def switch_mode(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        body = await request.json()
        res = manager.control_plane.set_execution_mode(
            str(body.get("mode", "FREE_FIRST")), approved_by=str(guard["username"])
        )
        return JSONResponse(res)

    @router.post("/api/commands")
    async def run_nl_command(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        body = await request.json()
        raw_command = str(body.get("command", "")).strip()
        if not raw_command:
            return JSONResponse({"error": "Empty command"}, status_code=400)
        try:
            parsed = manager.parse_command(raw_command)
            res = manager.execute_command(raw_command)
            return JSONResponse({"ok": True, "canonical_command": parsed, "result": res})
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @router.get("/api/approvals")
    async def list_approvals(request: Request, status_filter: str | None = None) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse({"approvals": context.db.list_approvals(status=status_filter)})

    @router.post("/api/approvals/{approval_id}/decide")
    async def decide_approval(approval_id: int, request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        body = await request.json()
        approved = bool(body.get("approved", False))
        notes = str(body.get("notes", ""))
        context.db.resolve_approval(
            approval_id, approved=approved, decided_by=str(guard["username"]), notes=notes
        )
        return JSONResponse({"ok": True, "approval_id": approval_id, "approved": approved})

    @router.get("/api/ai-gateway/status")
    async def ai_gateway_status(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse(manager.ai_gateway.get_status_summary())

    @router.post("/api/ai-gateway/mode")
    async def ai_gateway_mode(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        body = await request.json()
        try:
            mode = manager.ai_gateway.set_routing_mode(str(body.get("mode", "free_first")))
            return JSONResponse({"ok": True, "routing_mode": mode})
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @router.post("/api/ai-gateway/test/{provider_id}")
    async def ai_gateway_test(provider_id: str, request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse(manager.ai_gateway.test_provider_connection(provider_id))

    @router.get("/api/browser/status")
    async def browser_status(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse(manager.browser.controller.get_status())

    @router.post("/api/browser/connect")
    async def browser_connect(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        body = await request.json()
        try:
            res = manager.browser.controller.connect(
                mode=body.get("mode", "chrome_mcp"),
                authorized_by_user=bool(body.get("authorized_by_user", False)),
                cdp_url=body.get("cdp_url"),
            )
            return JSONResponse(res)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @router.post("/api/browser/disconnect")
    async def browser_disconnect(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse(manager.browser.controller.disconnect())

    @router.post("/api/browser/emergency-stop")
    async def browser_emergency_stop(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        return JSONResponse(manager.browser.controller.emergency_stop(actor=str(guard["username"])))

    @router.post("/api/workers/disable/{worker_id}")
    async def disable_worker(worker_id: str, request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        manager.control_plane.disable_worker(worker_id, actor=str(guard["username"]))
        return JSONResponse({"ok": True, "worker_id": worker_id, "status": "disabled"})

    @router.get("/api/settings")
    async def get_settings(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        raw = context.db.get_system_state("agency_settings_json", "{}") or "{}"
        return JSONResponse({"settings": json.loads(raw)})

    @router.post("/api/settings")
    async def update_settings(request: Request) -> JSONResponse:
        guard = _require_dashboard_auth(request)
        if isinstance(guard, JSONResponse):
            return guard
        body = await request.json()
        settings = body.get("settings") if isinstance(body.get("settings"), dict) else body
        context.db.set_system_state("agency_settings_json", json.dumps(settings))
        context.db.log_audit(str(guard["username"]), "settings_updated", "system_state", "agency_settings_json")
        return JSONResponse({"ok": True, "settings": settings})

    return router
