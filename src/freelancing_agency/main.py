"""Main CLI entrypoint supporting 'START EARNING', 'serve', 'learn', 'status', and 'setup-profile'."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

from .agents.account_agent import AccountManagementAgent
from .agents.base import AgentContext
from .ai_gateway import AIGateway
from .config import AgencyConfig
from .database.repositories import DatabaseManager
from .integrations.gemini import GeminiClient
from .logging_config import configure_logging
from .orchestrator.manager import MainManagerAgent
from .security import SecretStore


def build_context(config: AgencyConfig | None = None) -> AgentContext:
    cfg = config or AgencyConfig.from_env()
    configure_logging(cfg.log_level)
    db = DatabaseManager(cfg.db_path, database_url=cfg.database_url)
    secrets = SecretStore()
    gemini = GeminiClient(
        default_model=cfg.gemini_model,
        fast_model=cfg.gemini_fast_model,
        max_retries=cfg.max_retries,
        retry_base_delay=cfg.retry_base_delay_seconds,
        secret_store=secrets,
    )
    gateway = AIGateway(cfg, db, secrets, gemini_client=gemini)
    return AgentContext(
        config=cfg,
        db=db,
        gemini=gemini,
        secrets=secrets,
        run_id=f"run_{uuid.uuid4().hex[:10]}",
        ai_gateway=gateway,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="freelancing-agency",
        description="Self-Learning Autonomous Multi-Agent Freelancing System",
    )
    parser.add_argument(
        "command",
        nargs="+",
        help="Command: 'START EARNING', 'learn', 'status', 'setup-profile', or 'serve'",
    )
    parser.add_argument("--sandbox-samples", action="store_true", help="Include labeled sandbox sample jobs")
    parser.add_argument("--feed-file", type=Path, default=None, help="Path to a JSON job feed file")
    parser.add_argument("--profile-file", type=Path, default=None, help="Path to a JSON UserProfile file")
    parser.add_argument("--enable-browser", action="store_true", help="Enable authorized browser automation")

    args = parser.parse_args(argv)
    joined_cmd = " ".join(args.command).strip()

    cfg = AgencyConfig.from_env()
    if args.enable_browser:
        cfg.browser_automation_enabled = True
    ctx = build_context(cfg)

    upper = joined_cmd.upper()
    if upper == "SERVE":  # pragma: no cover
        from .api.app import main as serve_main

        serve_main()
        return 0

    if joined_cmd.lower() == "setup-profile":
        if not args.profile_file or not args.profile_file.exists():
            print("Provide --profile-file <path/to/profile.json>", file=sys.stderr)
            return 2
        profile_data = json.loads(args.profile_file.read_text(encoding="utf-8"))
        profile = AccountManagementAgent(ctx).ensure_profile(profile_data)
        print(f"Saved real UserProfile for {profile.full_name} ({len(profile.skills)} skills).")
        return 0

    if joined_cmd.lower() == "status":
        summary = {
            "agency_status": ctx.db.get_system_state("agency_status", "idle"),
            "platforms": len(ctx.db.list_platforms()),
            "verified_jobs": len(ctx.db.list_verified_jobs(shortlisted_only=False)),
            "shortlisted_jobs": len(ctx.db.list_verified_jobs(shortlisted_only=True)),
            "approved_skills": len(ctx.db.list_skills(approved_only=True)),
            "pending_proposals": len(ctx.db.list_proposals(approval_status="pending")),
            "submitted_proposals": len(ctx.db.list_proposals(status="submitted")),
            "projects": len(ctx.db.list_projects()),
            "financials": ctx.db.get_financial_summary(),
        }
        print(json.dumps(summary, indent=2))
        return 0

    try:
        job_feeds = None
        if args.feed_file and args.feed_file.exists():
            raw = json.loads(args.feed_file.read_text(encoding="utf-8"))
            job_feeds = raw if isinstance(raw, list) else raw.get("jobs", [])
        result = MainManagerAgent(ctx).execute_command(
            joined_cmd,
            job_feeds=job_feeds,
            include_sandbox_samples=args.sandbox_samples,
        )
        print(json.dumps(result, indent=2))
        return 0
    except ValueError:
        print(f"Unknown command: {joined_cmd}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
