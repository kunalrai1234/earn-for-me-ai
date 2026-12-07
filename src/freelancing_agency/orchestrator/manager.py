"""Main Manager Agent / Central Orchestrator executing 'START EARNING', skill learning, and QA loops."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..agents.account_agent import AccountManagementAgent
from ..agents.base import AgentContext, BaseAgent
from ..agents.delivery_earnings import DeliveryAndEarningsAgent
from ..agents.job_hunter import JobHunterAgent
from ..agents.platform_verifier import PlatformVerifierAgent
from ..agents.proposal_agent import ProposalAgent
from ..agents.quality_checker import QualityCheckerAgent
from ..agents.skill_builder import SkillBuilderAgent
from ..agents.skill_discovery import SkillDiscoveryAgent
from ..agents.skill_validator import SkillValidatorAgent
from ..agents.work_execution import WorkExecutionAgent
from ..cost_control import CostController
from ..database.schemas import AgentMessage, AgentTask, DailyReport
from ..integrations.browser import BrowserAutomationAdapter
from .agent_registry import AgentRegistry
from .task_router import TaskRouter


class MainManagerAgent(BaseAgent):
    name = "MainManagerAgent"

    def __init__(
        self,
        ctx: AgentContext,
        browser_adapter: BrowserAutomationAdapter | None = None,
    ) -> None:
        super().__init__(ctx)
        self.browser = browser_adapter or BrowserAutomationAdapter(ctx.config, ctx.db)
        self.cost_controller = CostController(ctx.config, ctx.db)
        self.registry = AgentRegistry()
        self.router = TaskRouter(ctx, self.registry)
        # Keep `.bus` alias for seamless compatibility
        self.bus = self.router

        for agent in (
            self,
            JobHunterAgent(ctx),
            PlatformVerifierAgent(ctx),
            AccountManagementAgent(ctx, self.browser),
            ProposalAgent(ctx),
            WorkExecutionAgent(ctx),
            QualityCheckerAgent(ctx),
            DeliveryAndEarningsAgent(ctx),
            SkillDiscoveryAgent(ctx),
            SkillBuilderAgent(ctx),
            SkillValidatorAgent(ctx),
        ):
            self.registry.register(agent)

    def is_paused(self) -> bool:
        return self.ctx.db.get_system_state("paused", "false") == "true"

    def health_check(self) -> dict[str, Any]:
        """Verify database, Firestore shared state, registered 11 agents, and budget health."""
        from ..database.firestore import FirestoreDocumentStore

        db_ok = self.ctx.db.ping()
        fs = FirestoreDocumentStore(
            self.ctx.config.firestore_project_id,
            local_mirror_dir=(self.ctx.config.data_dir or self.ctx.config.project_root / "data") / "firestore_mirror",
        )
        agents = self.registry.list_names()
        spend = self.cost_controller.get_spend_status()
        return {
            "status": "ok" if db_ok and len(agents) == 11 else "degraded",
            "database_ok": db_ok,
            "firestore_mode": "live" if fs.is_live_firestore() else "local_mirror",
            "agent_count": len(agents),
            "registered_agents": agents,
            "paused": self.is_paused(),
            "within_budget": spend["within_budget"],
            "spend": spend,
        }

    def learn_skills(
        self,
        run_id: str,
        *,
        categories: list[str] | None = None,
        max_skills: int = 2,
        missing_category: str = "",
    ) -> dict[str, Any]:
        self.cost_controller.assert_within_budget(essential=False)
        _, disc_msg = self.router.dispatch(
            run_id=run_id,
            assigned_agent="SkillDiscoveryAgent",
            action="discover_skill_gaps",
            input_data={"categories": categories or [], "missing_category": missing_category},
            expected_output="Ranked skill gap recommendations",
        )
        recs = list(disc_msg.payload.get("recommended_skills") or [])
        if missing_category:
            recs = [r for r in recs if r["category"] == missing_category] + [
                r for r in recs if r["category"] != missing_category
            ]
        targets = recs[:max_skills]

        built_results: list[dict[str, Any]] = []
        max_build_attempts = max(1, self.ctx.config.max_skill_build_attempts)

        for rec in targets:
            feedback = ""
            approved = False
            last_val_payload: dict[str, Any] = {}
            for _attempt in range(max_build_attempts):
                _, build_msg = self.router.dispatch(
                    run_id=run_id,
                    assigned_agent="SkillBuilderAgent",
                    action="build_skill",
                    input_data={
                        "category": rec["category"],
                        "skill_id": rec["skill_id"],
                        "skill_name": rec["skill_name"],
                        "improvement_feedback": feedback,
                    },
                    expected_output="Versioned Python skill module with sample dataset and pytest suite",
                )
                if not build_msg.payload.get("success"):
                    last_val_payload = build_msg.payload
                    break

                _, val_msg = self.router.dispatch(
                    run_id=run_id,
                    assigned_agent="SkillValidatorAgent",
                    action="validate_skill",
                    input_data={"skill_id": build_msg.payload["skill_id"]},
                    expected_output="Benchmark accuracy score and production approval status",
                )
                last_val_payload = val_msg.payload
                if val_msg.payload.get("success"):
                    approved = True
                    break
                feedback = str(val_msg.payload.get("improvement_feedback", "Fix failing tests"))

            built_results.append(
                {
                    "category": rec["category"],
                    "skill_id": rec["skill_id"],
                    "approved": approved,
                    "validation": last_val_payload,
                }
            )

        return {
            "discovered_gaps": len(recs),
            "skills_processed": built_results,
            "approved_count": sum(1 for r in built_results if r["approved"]),
        }

    def execute_project_with_qa_loop(
        self, run_id: str, project_id: int, *, skill_ids: list[str] | None = None
    ) -> dict[str, Any]:
        correction_instructions = ""
        max_loops = max(1, self.ctx.config.max_qa_correction_loops)
        last_qa_payload: dict[str, Any] = {}
        learned_skill_triggered = False

        for loop_idx in range(max_loops + 1):
            _work_task, work_msg = self.router.dispatch(
                run_id=run_id,
                assigned_agent="WorkExecutionAgent",
                action="execute_project",
                input_data={
                    "project_id": project_id,
                    "correction_instructions": correction_instructions,
                    "skill_ids": skill_ids or [],
                },
                expected_output="Verified project deliverable saved in organized project folder",
            )
            if not work_msg.payload.get("success"):
                if work_msg.message_type == "missing_skill_notification" and not learned_skill_triggered:
                    learned_skill_triggered = True
                    missing_cat = str(work_msg.payload.get("missing_category", ""))
                    learn_res = self.learn_skills(
                        run_id, categories=[missing_cat], max_skills=1, missing_category=missing_cat
                    )
                    if learn_res["approved_count"] > 0:
                        continue
                    return {"success": False, "stage": "skill_learning", "details": learn_res}
                return {"success": False, "stage": "work_execution", "details": work_msg.payload}

            _qa_task, qa_msg = self.router.dispatch(
                run_id=run_id,
                assigned_agent="QualityCheckerAgent",
                action="inspect_deliverable",
                input_data={"project_id": project_id},
                expected_output="QAReport passing all missing-data, duplicate, formula, and format checks",
            )
            last_qa_payload = qa_msg.payload
            if qa_msg.payload.get("passed"):
                _prep_task, prep_msg = self.router.dispatch(
                    run_id=run_id,
                    assigned_agent="DeliveryAndEarningsAgent",
                    action="prepare_delivery",
                    input_data={"project_id": project_id},
                    expected_output="Approved delivery package awaiting final submission",
                )
                return {
                    "success": True,
                    "qa": last_qa_payload,
                    "delivery_prep": prep_msg.payload,
                    "correction_loops_used": loop_idx,
                    "auto_learned_skill": learned_skill_triggered,
                }

            correction_instructions = str(qa_msg.payload.get("correction_instructions", "Fix QA issues"))
            self.ctx.db.log_audit(
                self.name,
                "qa_correction_routed",
                "project",
                project_id,
                details={"loop": loop_idx + 1, "instructions": correction_instructions},
            )

        return {"success": False, "stage": "quality_checker", "details": last_qa_payload}

    def generate_daily_report(self, run_id: str, workflow_summary: dict[str, Any]) -> DailyReport:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        financials = self.ctx.db.get_financial_summary()
        platforms = self.ctx.db.list_platforms()
        verified_jobs = self.ctx.db.list_verified_jobs(shortlisted_only=False)
        shortlisted = self.ctx.db.list_verified_jobs(shortlisted_only=True)
        pending_props = self.ctx.db.list_proposals(approval_status="pending")
        submitted_props = self.ctx.db.list_proposals(status="submitted")
        projects = self.ctx.db.list_projects()
        completed_projects = [p for p in projects if p.status == "completed"]
        approved_skills = self.ctx.db.list_skills(approved_only=True)
        tasks = self.ctx.db.list_tasks(run_id=run_id)
        spend = self.cost_controller.get_spend_status()

        summary = {
            "report_date": today,
            "run_id": run_id,
            "platforms_total": len(platforms),
            "verified_jobs": len(verified_jobs),
            "shortlisted_jobs": len(shortlisted),
            "approved_skills": len(approved_skills),
            "proposals_pending_approval": len(pending_props),
            "proposals_submitted": len(submitted_props),
            "active_projects": len(projects) - len(completed_projects),
            "completed_projects": len(completed_projects),
            "tasks_executed": len(tasks),
            "tasks_failed": sum(1 for t in tasks if t["status"] == "failed"),
            "daily_spend_usd": spend["daily_spend_usd"],
            **financials,
        }
        md = (
            f"# Daily Freelancing Agency Report ({today})\n"
            f"- **Run ID**: `{run_id}`\n"
            f"- **Platforms Cataloged**: {summary['platforms_total']}\n"
            f"- **Verified Jobs / Shortlisted**: {summary['verified_jobs']} / {summary['shortlisted_jobs']}\n"
            f"- **Approved Reusable Skills**: {summary['approved_skills']}\n"
            f"- **Proposals Pending Approval / Submitted**: {summary['proposals_pending_approval']} / {summary['proposals_submitted']}\n"
            f"- **Active / Completed Projects**: {summary['active_projects']} / {summary['completed_projects']}\n"
            f"- **Confirmed Earnings**: ${summary['confirmed_earnings_usd']:.2f}\n"
            f"- **Platform Fees + Expenses**: ${summary['platform_fees_usd'] + summary['expenses_usd']:.2f}\n"
            f"- **Net Earnings**: ${summary['net_earnings_usd']:.2f}\n"
            f"- **Daily API/Cloud Spend**: ${summary['daily_spend_usd']:.4f}\n"
        )
        report = DailyReport(report_date=today, run_id=run_id, summary=summary, report_markdown=md)
        report.id = self.ctx.db.save_daily_report(report)
        return report

    def start_earning(
        self,
        *,
        job_feeds: list[dict[str, Any]] | None = None,
        custom_platforms: list[dict[str, Any]] | None = None,
        include_sandbox_samples: bool = False,
        inbound_messages: list[dict[str, Any]] | None = None,
        max_proposals: int = 5,
        auto_learn_skills: bool = False,
    ) -> dict[str, Any]:
        run_id = self.ctx.run_id or f"run_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
        if self.is_paused():
            return {
                "run_id": run_id,
                "paused": True,
                "message": "Agency operations are currently PAUSED. Use /resume or unpause to continue.",
            }

        self.cost_controller.assert_within_budget(essential=False)
        summary: dict[str, Any] = {"run_id": run_id}

        _, hunter_msg = self.router.dispatch(
            run_id=run_id,
            assigned_agent="JobHunterAgent",
            action="hunt_platforms_and_jobs",
            input_data={
                "job_feeds": job_feeds or [],
                "custom_platforms": custom_platforms or [],
                "include_sandbox_samples": include_sandbox_samples,
            },
            expected_output="Structured platform and deduplicated job records in SQLite",
        )
        summary["job_hunter"] = hunter_msg.payload

        _, verifier_msg = self.router.dispatch(
            run_id=run_id,
            assigned_agent="PlatformVerifierAgent",
            action="verify_platforms_and_jobs",
            input_data={},
            expected_output="Platform trust scores, fee calculations, scam rejections, and shortlisted jobs",
        )
        summary["platform_verifier"] = verifier_msg.payload

        if auto_learn_skills:
            summary["skill_learning"] = self.learn_skills(run_id, max_skills=1)

        _, account_msg = self.router.dispatch(
            run_id=run_id,
            assigned_agent="AccountManagementAgent",
            action="verify_accounts_and_sessions",
            input_data={"check_sessions": True},
            expected_output="Account readiness, expired session detection, and manual auth handoff list",
        )
        summary["account_management"] = account_msg.payload

        if account_msg.payload.get("profile_configured"):
            _, prop_msg = self.router.dispatch(
                run_id=run_id,
                assigned_agent="ProposalAgent",
                action="generate_proposals",
                input_data={"max_proposals": max_proposals},
                expected_output="Grounded personalized proposals queued for user approval",
            )
            summary["proposal_agent"] = prop_msg.payload
        else:
            summary["proposal_agent"] = {
                "skipped": True,
                "reason": "Configure your real UserProfile before generating proposals.",
            }

        approved_proposals = self.ctx.db.list_proposals(approval_status="approved")
        submitted_count = 0
        app_notes: list[str] = []
        for prop in approved_proposals:
            res = self.browser.submit_approved_proposal(prop)
            if res.get("confirmed") and res.get("platform_confirmation_id"):
                self.ctx.db.mark_proposal_submitted(int(prop["id"]), res["platform_confirmation_id"])
                submitted_count += 1
            else:
                app_notes.append(res.get("message", "Awaiting browser/manual confirmation."))
        summary["job_application"] = {
            "approved_ready": len(approved_proposals),
            "confirmed_submitted": submitted_count,
            "notes": app_notes,
        }

        if inbound_messages:
            _, reply_msg = self.router.dispatch(
                run_id=run_id,
                assigned_agent="ProposalAgent",
                action="draft_client_replies",
                input_data={"inbound_messages": inbound_messages},
                expected_output="Draft client replies pending human approval",
            )
            summary["client_replies"] = reply_msg.payload

        executed_projects: list[dict[str, Any]] = []
        for proj in self.ctx.db.list_projects():
            if proj.id is None or not proj.contract_approved:
                continue
            if proj.status in ("awarded_approved", "in_progress") and proj.input_files:
                exec_res = self.execute_project_with_qa_loop(run_id, proj.id)
                executed_projects.append({"project_id": proj.id, **exec_res})
        summary["project_execution"] = executed_projects

        _, earn_msg = self.router.dispatch(
            run_id=run_id,
            assigned_agent="DeliveryAndEarningsAgent",
            action="financial_status",
            input_data={},
            expected_output="Confirmed net earnings, fees, expenses, and deadline alerts",
        )
        summary["delivery_and_earnings"] = earn_msg.payload

        report = self.generate_daily_report(run_id, summary)
        summary["daily_report"] = report.summary
        summary["daily_report_markdown"] = report.report_markdown
        return summary

    def handle_task(self, task: AgentTask) -> AgentMessage:
        cmd = str(task.input_data.get("command", task.action)).strip().upper()
        if cmd in ("START EARNING", "START_EARNING", "START", "START FREELANCING"):
            summary = self.start_earning(
                job_feeds=task.input_data.get("job_feeds"),
                custom_platforms=task.input_data.get("custom_platforms"),
                include_sandbox_samples=bool(task.input_data.get("include_sandbox_samples", False)),
                inbound_messages=task.input_data.get("inbound_messages"),
                max_proposals=int(task.input_data.get("max_proposals", 5)),
                auto_learn_skills=bool(task.input_data.get("auto_learn_skills", False)),
            )
            return self.reply(
                task,
                recipient="User",
                payload={
                    "success": True,
                    **summary,
                    "message": (
                        f"START EARNING completed (run_id={summary['run_id']}): "
                        f"{summary.get('daily_report', {}).get('shortlisted_jobs', 0)} shortlisted jobs."
                    ),
                },
            )
        if cmd == "LEARN_SKILLS":
            learn_res = self.learn_skills(
                task.run_id,
                categories=task.input_data.get("categories"),
                max_skills=int(task.input_data.get("max_skills", 2)),
            )
            return self.reply(task, recipient="User", payload={"success": True, **learn_res})
        raise ValueError(f"Unsupported MainManagerAgent command: {cmd}")


OrchestratorManager = MainManagerAgent
