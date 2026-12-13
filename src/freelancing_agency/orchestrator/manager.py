"""Main Manager Agent / Central Orchestrator executing 'START EARNING', skill learning, and QA loops."""

from __future__ import annotations

import re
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
from ..ai_gateway import AIGateway
from ..cost_control import CostController
from ..database.schemas import AgentMessage, AgentTask, DailyReport
from ..integrations.browser import BrowserAutomationAdapter
from .agent_registry import AgentRegistry
from .control_plane import ControlPlane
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
        self.control_plane = ControlPlane(ctx.config, ctx.db)
        self.ai_gateway = ctx.ai_gateway or AIGateway(ctx.config, ctx.db, ctx.secrets, gemini_client=ctx.gemini)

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

    def get_agency_status(self) -> str:
        return self.ctx.db.get_system_state("agency_status", "idle") or "idle"

    def request_approval(
        self, *, entity_type: str, entity_id: str | int, action: str, notes: str = ""
    ) -> int:
        return self.ctx.db.create_approval(
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            requested_by=self.name,
            notes=notes,
        )

    def resolve_approval(self, approval_id: int, *, approved: bool, notes: str = "") -> None:
        self.ctx.db.resolve_approval(approval_id, approved=approved, decided_by="human_owner", notes=notes)

    @staticmethod
    def parse_command(raw_input: str) -> str:
        """Map Hindi, Hinglish, or English natural-language input to canonical Manager commands."""
        stripped = re.sub(r"[.!?।,]+$", "", (raw_input or "").strip())
        cleaned = re.sub(r"\s+", " ", stripped.upper())
        exact_commands = {
            "START EARNING",
            "STOP EARNING",
            "PAUSE",
            "RESUME",
            "FIND JOBS",
            "UPDATE MY PROFILE",
            "BUILD MY PORTFOLIO",
            "LEARN NEW SKILLS",
            "SHOW MY JOBS",
            "SHOW MY PROPOSALS",
            "SHOW MY PROJECTS",
            "SHOW MY EARNINGS",
            "GENERATE DAILY REPORT",
            "DISCOVER NEW SERVICES",
            "DEVELOP NEW SKILLS",
            "SHOW SKILL ROADMAP",
            "SHOW SKILL PROGRESS",
            "TEST NEW SKILLS",
            "BUILD NEW PORTFOLIO",
            "EXPAND SERVICE CATEGORIES",
            "GENERATE SKILL DEVELOPMENT REPORT",
            "COMPLETE PENDING PROJECTS",
            "SWITCH EXECUTION MODE",
            "EMERGENCY STOP",
            "SET PRIMARY AI PROVIDER",
            "SET AI ROUTING MODE",
        }
        if cleaned in exact_commands:
            return cleaned
        if cleaned in ("START", "START FREELANCING"):
            return "START EARNING"
        if cleaned in ("STOP", "HALT"):
            return "STOP EARNING"
        if cleaned == "LEARN":
            return "LEARN NEW SKILLS"

        low = cleaned.lower()
        rules: list[tuple[tuple[str, ...], str]] = [
            (("emergency stop", "kill switch", "panic stop"), "EMERGENCY STOP"),
            (("primary provider banao", "primary provider", "set ai provider"), "SET PRIMARY AI PROVIDER"),
            (("routing mode", "ai mode"), "SET AI ROUTING MODE"),
            (("switch execution mode", "execution mode", "switch mode"), "SWITCH EXECUTION MODE"),
            (("stop all operations", "stop earning", "stop operations", "shut down", "stop agency", "band karo", "sab band"), "STOP EARNING"),
            (("pause", "hold on", "take a break", "ruko", "rok do"), "PAUSE"),
            (("resume", "continue", "unpause", "wapas chalu", "phir se shuru"), "RESUME"),
            (("start earning", "begin earning", "start freelancing", "start working", "kamai shuru", "chalu karo"), "START EARNING"),
            (("complete pending projects", "pending projects complete", "projects complete karo", "finish pending projects"), "COMPLETE PENDING PROJECTS"),
            (("skill development report", "skill report"), "GENERATE SKILL DEVELOPMENT REPORT"),
            (("daily report", "generate report", "activity report", "aaj ki report"), "GENERATE DAILY REPORT"),
            (("discover new services", "new services", "service discovery", "nayi services"), "DISCOVER NEW SERVICES"),
            (("expand service categories", "expand services", "new categories"), "EXPAND SERVICE CATEGORIES"),
            (("develop new skills", "develop skills", "train new skills", "naya skill develop", "skill develop karo"), "DEVELOP NEW SKILLS"),
            (("show skill roadmap", "skill roadmap", "roadmap"), "SHOW SKILL ROADMAP"),
            (("show skill progress", "skill progress", "skill maturity"), "SHOW SKILL PROGRESS"),
            (("test new skills", "test skills", "validate skills"), "TEST NEW SKILLS"),
            (("build new portfolio", "expand portfolio", "portfolio ke liye examples", "portfolio examples"), "BUILD NEW PORTFOLIO"),
            (("show my earnings", "earnings", "income", "revenue", "money", "kamai"), "SHOW MY EARNINGS"),
            (("show my proposals", "proposals", "bids", "applications"), "SHOW MY PROPOSALS"),
            (("show my projects", "active projects", "completed projects", "projects"), "SHOW MY PROJECTS"),
            (("show my jobs", "list jobs", "my jobs"), "SHOW MY JOBS"),
            (("find jobs", "search jobs", "discover jobs", "hunt jobs", "jobs dhundo", "kaam dhundo"), "FIND JOBS"),
            (("update my profile", "update profile", "improve profile", "profiles update", "profile update"), "UPDATE MY PROFILE"),
            (("build my portfolio", "portfolio", "sample projects", "demo work"), "BUILD MY PORTFOLIO"),
            (("learn new skills", "learn skills", "skill gap", "train skills", "naye skills"), "LEARN NEW SKILLS"),
        ]
        for keywords, canonical in rules:
            if any(kw in low for kw in keywords):
                return canonical

        # Flexible multi-word Hindi/Hinglish/English intent fallback
        if ("find" in low or "search" in low or "discover" in low or "dhund" in low or "khoj" in low) and "job" in low:
            return "FIND JOBS"
        if ("show" in low or "view" in low or "list" in low or "dikha" in low) and "job" in low:
            return "SHOW MY JOBS"
        if ("update" in low or "improve" in low) and "profile" in low:
            return "UPDATE MY PROFILE"
        if ("complete" in low or "finish" in low or "execute" in low) and "project" in low:
            return "COMPLETE PENDING PROJECTS"
        if ("develop" in low or "learn" in low or "sikh" in low) and "skill" in low:
            return "DEVELOP NEW SKILLS"
        if "portfolio" in low:
            return "BUILD NEW PORTFOLIO"
        if "report" in low:
            return "GENERATE DAILY REPORT"
        raise ValueError(f"Unrecognized MainManagerAgent command: '{raw_input}'")

    def execute_command(self, raw_command: str, **kwargs: Any) -> dict[str, Any]:
        """Execute any of the 13 supported natural-language or exact Main Manager commands."""
        cmd = self.parse_command(raw_command)
        run_id = self.ctx.run_id or f"cmd_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"

        if cmd == "START EARNING":
            self.ctx.db.set_system_state("paused", "false")
            self.ctx.db.set_system_state("agency_status", "running")
            return {"command": cmd, **self.start_earning(**kwargs)}

        if cmd == "STOP EARNING":
            self.ctx.db.set_system_state("paused", "true")
            self.ctx.db.set_system_state("agency_status", "stopped")
            self.ctx.db.log_audit(self.name, "agency_stopped", "system", details={"run_id": run_id})
            return {"command": cmd, "status": "stopped", "message": "Stopped earning operations safely."}

        if cmd == "PAUSE":
            self.ctx.db.set_system_state("paused", "true")
            self.ctx.db.set_system_state("agency_status", "paused")
            self.ctx.db.log_audit(self.name, "agency_paused", "system", details={"run_id": run_id})
            return {"command": cmd, "status": "paused", "message": "Paused agency operations."}

        if cmd == "RESUME":
            self.ctx.db.set_system_state("paused", "false")
            self.ctx.db.set_system_state("agency_status", "running")
            self.ctx.db.log_audit(self.name, "agency_resumed", "system", details={"run_id": run_id})
            return {"command": cmd, "status": "running", "message": "Resumed agency operations."}

        if cmd == "FIND JOBS":
            _, h_msg = self.router.dispatch(
                run_id=run_id,
                assigned_agent="JobHunterAgent",
                action="hunt_platforms_and_jobs",
                input_data={
                    "job_feeds": kwargs.get("job_feeds", []),
                    "custom_platforms": kwargs.get("custom_platforms", []),
                    "include_sandbox_samples": bool(kwargs.get("include_sandbox_samples", False)),
                },
                expected_output="Discovered platforms and deduplicated jobs",
            )
            _, v_msg = self.router.dispatch(
                run_id=run_id,
                assigned_agent="PlatformVerifierAgent",
                action="verify_platforms_and_jobs",
                input_data={},
                expected_output="Verified platforms, scam checks, and shortlisted jobs",
            )
            return {"command": cmd, "job_hunter": h_msg.payload, "platform_verifier": v_msg.payload}

        if cmd == "UPDATE MY PROFILE":
            _, a_msg = self.router.dispatch(
                run_id=run_id,
                assigned_agent="AccountManagementAgent",
                action="audit_and_update_profile",
                input_data={
                    "profile_data": kwargs.get("profile_data"),
                    "accounts_to_register": kwargs.get("accounts_to_register", []),
                    "check_sessions": False,
                },
                expected_output="Truthful profile readiness and account status",
            )
            return {"command": cmd, **a_msg.payload}

        if cmd == "BUILD MY PORTFOLIO":
            return {"command": cmd, **self._create_local_demo_portfolio_sample(run_id)}

        if cmd == "LEARN NEW SKILLS":
            return {
                "command": cmd,
                **self.learn_skills(
                    run_id,
                    categories=kwargs.get("categories"),
                    max_skills=int(kwargs.get("max_skills", 2)),
                ),
            }

        if cmd == "SHOW MY JOBS":
            return {
                "command": cmd,
                "shortlisted": self.ctx.db.list_verified_jobs(shortlisted_only=True),
                "verified": self.ctx.db.list_verified_jobs(shortlisted_only=False),
                "all_jobs_count": len(self.ctx.db.list_jobs()),
            }

        if cmd == "SHOW MY PROPOSALS":
            return {
                "command": cmd,
                "pending_approval": self.ctx.db.list_proposals(approval_status="pending"),
                "approved": self.ctx.db.list_proposals(approval_status="approved"),
                "submitted": self.ctx.db.list_proposals(status="submitted"),
            }

        if cmd == "SHOW MY PROJECTS":
            projects = self.ctx.db.list_projects()
            return {
                "command": cmd,
                "active": [p.model_dump() for p in projects if p.status != "completed"],
                "completed": [p.model_dump() for p in projects if p.status == "completed"],
            }

        if cmd == "SHOW MY EARNINGS":
            return {
                "command": cmd,
                "summary": self.ctx.db.get_financial_summary(),
                "transactions": self.ctx.db.list_transactions(),
            }

        if cmd == "GENERATE DAILY REPORT":
            rep = self.generate_daily_report(run_id, {})
            return {"command": cmd, "summary": rep.summary, "report_markdown": rep.report_markdown}

        if cmd == "DISCOVER NEW SERVICES":
            _, d_msg = self.router.dispatch(
                run_id=run_id,
                assigned_agent="SkillDiscoveryAgent",
                action="discover_new_services",
                input_data={
                    "categories": kwargs.get("categories") or [],
                    "custom_opportunities": kwargs.get("custom_opportunities") or [],
                },
                expected_output="Evaluated service opportunities across 9 factors",
            )
            return {"command": cmd, **d_msg.payload}

        if cmd == "DEVELOP NEW SKILLS":
            if not kwargs.get("force") and self.has_urgent_client_work():
                return {
                    "command": cmd,
                    "deferred": True,
                    "reason": "Priority 1/2 urgent client work or deadline pending; skill development deferred to idle time.",
                }
            return {
                "command": cmd,
                **self.learn_skills(
                    run_id,
                    categories=kwargs.get("categories"),
                    max_skills=int(kwargs.get("max_skills", 2)),
                    prepare_launch=True,
                ),
            }

        if cmd == "SHOW SKILL ROADMAP":
            opps = [o.model_dump() for o in self.ctx.db.list_service_opportunities()]
            gaps = [g.model_dump() for g in self.ctx.db.list_skill_gaps(status="recommended")]
            return {"command": cmd, "service_opportunities": opps, "recommended_gaps": gaps}

        if cmd == "SHOW SKILL PROGRESS":
            all_skills = [s.model_dump() for s in self.ctx.db.list_skills(approved_only=False)]
            return {
                "command": cmd,
                "total_skills": len(all_skills),
                "production_ready_count": sum(1 for s in all_skills if s["maturity_level"] >= 4 and s["validation_status"] == "passed"),
                "skills": all_skills,
            }

        if cmd == "TEST NEW SKILLS":
            target_id = kwargs.get("skill_id")
            candidates = (
                [self.ctx.db.get_skill(str(target_id))]
                if target_id
                else [s for s in self.ctx.db.list_skills(approved_only=False) if s.validation_status != "passed"]
            )
            results: list[dict[str, Any]] = []
            for sk in candidates:
                if sk is None:
                    continue
                _, v_msg = self.router.dispatch(
                    run_id=run_id,
                    assigned_agent="SkillValidatorAgent",
                    action="validate_skill",
                    input_data={"skill_id": sk.skill_id},
                    expected_output="Maturity level classification and benchmark report",
                )
                results.append(v_msg.payload)
            return {"command": cmd, "tested_count": len(results), "results": results}

        if cmd == "BUILD NEW PORTFOLIO":
            approved_skills = self.ctx.db.list_skills(approved_only=True)
            launches: list[dict[str, Any]] = []
            for sk in approved_skills:
                if not sk.service_launch_proposal:
                    _, l_msg = self.router.dispatch(
                        run_id=run_id,
                        assigned_agent="SkillBuilderAgent",
                        action="prepare_service_launch",
                        input_data={"skill_id": sk.skill_id},
                        expected_output="DEMO PROJECT portfolio sample & service launch proposal pending approval",
                    )
                    launches.append(l_msg.payload)
            if not launches:
                demo = self._create_local_demo_portfolio_sample(run_id)
                return {"command": cmd, "generated_demos": 1, "launches": [demo], **demo}
            return {"command": cmd, "generated_demos": len(launches), "launches": launches}

        if cmd == "EXPAND SERVICE CATEGORIES":
            _, d_msg = self.router.dispatch(
                run_id=run_id,
                assigned_agent="SkillDiscoveryAgent",
                action="expand_service_categories",
                input_data={"custom_opportunities": kwargs.get("custom_opportunities") or []},
                expected_output="Expanded service opportunity catalog",
            )
            learn_out = (
                self.learn_skills(run_id, max_skills=int(kwargs.get("max_skills", 1)), prepare_launch=True)
                if not self.has_urgent_client_work()
                else {"deferred": True}
            )
            return {"command": cmd, "discovery": d_msg.payload, "skill_development": learn_out}

        if cmd == "GENERATE SKILL DEVELOPMENT REPORT":
            return {"command": cmd, **self.generate_skill_development_report()}

        if cmd == "EMERGENCY STOP":
            return {"command": cmd, **self.control_plane.emergency_stop(reason=str(kwargs.get("reason", "Manual emergency stop")))}

        if cmd == "SWITCH EXECUTION MODE":
            target_mode = kwargs.get("mode")
            if not target_mode:
                upper_raw = raw_command.upper()
                for candidate in ("LOCAL_ONLY", "CLOUD_ONLY", "HYBRID", "FREE_FIRST", "MANUAL"):
                    if candidate in upper_raw or candidate.replace("_", " ") in upper_raw:
                        target_mode = candidate
                        break
            target_mode = target_mode or self.control_plane.get_execution_mode()
            return {"command": cmd, **self.control_plane.set_execution_mode(str(target_mode))}

        if cmd == "SET PRIMARY AI PROVIDER":
            target_pid = kwargs.get("provider_id")
            if not target_pid:
                low_raw = raw_command.lower()
                for pid in ("omniroute", "gemini", "groq", "openrouter", "ollama", "openai", "anthropic", "deepseek"):
                    if pid in low_raw:
                        target_pid = pid
                        break
            target_pid = str(target_pid or "omniroute")
            updated = self.ai_gateway.set_primary_provider(target_pid)
            return {"command": cmd, "primary_provider": updated.model_dump()}

        if cmd == "SET AI ROUTING MODE":
            mode = kwargs.get("mode")
            if not mode:
                low_raw = raw_command.lower()
                for cand in ("free_first", "balanced", "high_quality", "manual"):
                    if cand in low_raw or cand.replace("_", " ") in low_raw:
                        mode = cand
                        break
            applied = self.ai_gateway.set_routing_mode(str(mode or "free_first"))
            return {"command": cmd, "ai_routing_mode": applied}

        if cmd == "COMPLETE PENDING PROJECTS":
            executed: list[dict[str, Any]] = []
            for proj in self.ctx.db.list_projects():
                if proj.id is not None and proj.contract_approved and proj.status in ("awarded_approved", "in_progress", "qa_failed_correction_requested") and proj.input_files:
                    res = self.execute_project_with_qa_loop(run_id, proj.id)
                    executed.append({"project_id": proj.id, **res})
            return {
                "command": cmd,
                "executed_count": len(executed),
                "projects": executed,
                "message": f"Processed {len(executed)} pending contract-approved project(s).",
            }

        raise ValueError(f"Unhandled command: {cmd}")

    def _create_local_demo_portfolio_sample(self, run_id: str) -> dict[str, Any]:
        """Generate an honest local DEMO PROJECT portfolio sample gated behind approval."""
        sample_dir = self.ctx.config.deliverables_dir / "portfolio_samples" / run_id
        sample_dir.mkdir(parents=True, exist_ok=True)
        readme_file = sample_dir / "DEMO_PROJECT_README.md"
        readme_file.write_text(
            "# DEMO PROJECT - Local Portfolio Sample\n\n"
            "Prepared locally using agency automation tools.\n"
            "Disclosed honestly as a demonstration sample (not a paid external client engagement).\n",
            encoding="utf-8",
        )
        portfolio_id = self.ctx.db.save_portfolio_project(
            category="excel_automation",
            title="Excel & Data Automation Showcase (DEMO PROJECT)",
            description="Local demonstration portfolio sample prepared for user review prior to publishing.",
            tools_used=["python", "openpyxl", "pandas"],
            output_dir=str(sample_dir),
            platform_variant="general",
            label="DEMO PROJECT",
            approval_status="pending",
        )
        approval_id = self.request_approval(
            entity_type="portfolio",
            entity_id=str(portfolio_id),
            action="build_demo_portfolio",
            notes="Local DEMO PROJECT sample prepared; awaiting approval before external publishing.",
        )
        return {
            "approval_id": approval_id,
            "portfolio_id": portfolio_id,
            "output_dir": str(sample_dir),
            "status": "awaiting_approval",
            "message": "Local DEMO PROJECT portfolio sample created and queued for approval before publishing.",
        }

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
            "control_plane": self.control_plane.get_status_overview(),
            "ai_routing_mode": self.ai_gateway.get_routing_mode(),
        }

    def has_urgent_client_work(self) -> bool:
        """Priority 1 & 2 check: awarded projects or pending client responses prevent idle skill building."""
        active_client_work = [
            p
            for p in self.ctx.db.list_projects()
            if p.contract_approved and p.status in ("awarded_approved", "in_progress", "qa_failed_correction_requested")
        ]
        pending_client_msgs = [
            m for m in self.ctx.db.list_client_messages() if m["approval_status"] == "pending" and m["requires_reply"]
        ]
        return bool(active_client_work or pending_client_msgs)

    def run_priority_cycle(self, run_id: str) -> dict[str, Any]:
        """Execute highest-priority work first across Priorities 1-6 without interrupting client work."""
        if self.is_paused():
            return {"status": "paused", "executed_priority": None}

        # Priority 1: Existing awarded client projects
        for proj in self.ctx.db.list_projects():
            if proj.id is not None and proj.contract_approved and proj.status in ("awarded_approved", "in_progress") and proj.input_files:
                res = self.execute_project_with_qa_loop(run_id, proj.id)
                return {"executed_priority": 1, "category": "client_work", "project_id": proj.id, "result": res}

        # Priority 2: Client deadlines & pending client communication
        pending_msgs = [m for m in self.ctx.db.list_client_messages() if m["approval_status"] == "pending"]
        if pending_msgs:
            return {
                "executed_priority": 2,
                "category": "client_deadlines_and_comms",
                "pending_client_replies": len(pending_msgs),
            }

        # Priority 3: Job discovery & approved proposals
        shortlisted = self.ctx.db.list_verified_jobs(shortlisted_only=True)
        if not shortlisted:
            find_res = self.execute_command("FIND JOBS")
            return {"executed_priority": 3, "category": "job_discovery", "result": find_res}

        # Priority 4: Quality improvements on past projects
        qa_failed = [p for p in self.ctx.db.list_projects() if p.status == "qa_failed_correction_requested"]
        if qa_failed and qa_failed[0].id is not None:
            res = self.execute_project_with_qa_loop(run_id, qa_failed[0].id)
            return {"executed_priority": 4, "category": "quality_improvement", "project_id": qa_failed[0].id, "result": res}

        # Priority 5: Independent skill development (only during idle time & within API budget)
        spend = self.cost_controller.get_spend_status()
        if spend["within_budget"]:
            learn_res = self.learn_skills(run_id, max_skills=1, prepare_launch=True)
            if learn_res["approved_count"] > 0:
                return {"executed_priority": 5, "category": "skill_development", "result": learn_res}

        # Priority 6: Portfolio expansion
        port_res = self.execute_command("BUILD NEW PORTFOLIO")
        return {"executed_priority": 6, "category": "portfolio_expansion", "result": port_res}

    def generate_skill_development_report(self) -> dict[str, Any]:
        """Generate comprehensive Section 9 Skill Development Report."""
        opps = self.ctx.db.list_service_opportunities()
        all_skills = self.ctx.db.list_skills(approved_only=False)
        gaps = self.ctx.db.list_skill_gaps(status="recommended")
        portfolio = self.ctx.db.list_portfolio_projects()

        in_dev = [s for s in all_skills if s.validation_status == "untested"]
        validated = [s for s in all_skills if s.validation_status == "passed" and s.maturity_level >= 4]
        rejected = [s for s in all_skills if s.validation_status == "failed" or s.production_approval_status == "rejected"]
        practice_completed = sum(s.practice_tasks_completed for s in all_skills)
        est_learning_hours = round(sum(o.learning_time_hours for o in opps if o.status != "validated"), 1)
        earning_potential_total = round(sum(o.potential_project_budget_usd for o in opps if o.status != "validated"), 2)

        report_md = (
            "# Skill Development & Service Expansion Report\n"
            f"- **New Services Discovered**: {len(opps)}\n"
            f"- **Skills Currently Developing**: {len(in_dev)}\n"
            f"- **Skills Successfully Validated (Level 4/5)**: {len(validated)}\n"
            f"- **Skills Rejected**: {len(rejected)}\n"
            f"- **Practice Tasks Completed**: {practice_completed}\n"
            f"- **Estimated Remaining Learning Time**: {est_learning_hours} hours\n"
            f"- **Demo Portfolio Projects Generated**: {len(portfolio)}\n"
            f"- **New Earning Potential Identified**: ${earning_potential_total:,.2f} avg project value sum\n"
            f"- **Top Recommended Next Skill**: {gaps[0].skill_name if gaps else 'None'}\n"
        )
        return {
            "new_services_discovered": [o.model_dump() for o in opps],
            "skills_in_development": [s.skill_id for s in in_dev],
            "skills_validated": [f"{s.skill_id} ({s.maturity_label})" for s in validated],
            "skills_rejected": [s.skill_id for s in rejected],
            "practice_projects_completed": practice_completed,
            "estimated_learning_time_hours": est_learning_hours,
            "portfolio_projects_generated": len(portfolio),
            "new_earning_opportunities_usd": earning_potential_total,
            "recommended_next_skills": [g.model_dump() for g in gaps[:5]],
            "report_markdown": report_md,
        }

    def learn_skills(
        self,
        run_id: str,
        *,
        categories: list[str] | None = None,
        max_skills: int = 2,
        missing_category: str = "",
        prepare_launch: bool = True,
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
                    if prepare_launch:
                        self.router.dispatch(
                            run_id=run_id,
                            assigned_agent="SkillBuilderAgent",
                            action="prepare_service_launch",
                            input_data={"skill_id": build_msg.payload["skill_id"]},
                            expected_output="Demo portfolio & service launch approval request",
                        )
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
        raw_cmd = str(task.input_data.get("command", task.action)).strip()
        canonical = self.parse_command(raw_cmd)
        if canonical == "START EARNING":
            self.ctx.db.set_system_state("paused", "false")
            self.ctx.db.set_system_state("agency_status", "running")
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
        result = self.execute_command(raw_cmd, **task.input_data)
        return self.reply(task, recipient="User", payload={"success": True, **result})


OrchestratorManager = MainManagerAgent
