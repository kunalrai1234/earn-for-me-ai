"""Bootstrap truthful UserProfile and approved admin configuration into the agency database."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from freelancing_agency.agents.account_agent import AccountManagementAgent
from freelancing_agency.main import build_context


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize real UserProfile and allowed Telegram admin ID.")
    parser.add_argument("--profile-json", type=Path, required=True, help="Path to truthful UserProfile JSON")
    parser.add_argument("--telegram-admin-id", type=str, default="", help="Authorized Telegram numeric user ID")
    args = parser.parse_args()

    ctx = build_context()
    profile_data = json.loads(args.profile_json.read_text(encoding="utf-8"))
    profile = AccountManagementAgent(ctx).ensure_profile(profile_data)
    if args.telegram_admin_id:
        ctx.db.set_system_state("telegram_admin_id", args.telegram_admin_id.strip())
    ctx.db.log_audit("create_admin", "admin_initialized", "user_profile", details={"full_name": profile.full_name})
    print(f"Initialized admin profile for {profile.full_name}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
