"""Telegram integration: authorized remote command handler and live bot poller."""

from __future__ import annotations

import time
from typing import Any, TYPE_CHECKING

import requests

from ..agents.base import AgentContext

if TYPE_CHECKING:
    from ..orchestrator.manager import MainManagerAgent


class TelegramCommandHandler:
    """Executes authorized remote Telegram commands against shared SQLite/PostgreSQL state."""

    def __init__(self, ctx: AgentContext, *, manager: MainManagerAgent | None = None) -> None:
        self.ctx = ctx
        if manager is None:
            from ..orchestrator.manager import MainManagerAgent

            self.manager = MainManagerAgent(ctx)
        else:
            self.manager = manager

    def is_authorized(self, telegram_user_id: str | int) -> bool:
        allowed = set(self.ctx.config.telegram_allowed_user_ids)
        if not allowed:
            return False
        return str(telegram_user_id).strip() in allowed

    def handle_command(self, telegram_user_id: str | int, raw_text: str) -> dict[str, Any]:
        uid = str(telegram_user_id).strip()
        cmd_token = (raw_text or "").strip().split()[0].lower() if raw_text and raw_text.strip() else ""
        cmd = cmd_token.split("@")[0]

        if not self.is_authorized(uid):
            reply = "Unauthorized Telegram user. Access denied and logged."
            self.ctx.db.log_telegram_command(uid, cmd or raw_text, False, reply)
            self.ctx.db.log_audit(
                "TelegramCommandHandler",
                "unauthorized_telegram_access",
                "telegram",
                uid,
                details={"command": raw_text},
            )
            return {"authorized": False, "command": cmd, "text": reply}

        if cmd == "/pause":
            self.ctx.db.set_system_state("paused", "true")
            reply = "Paused new freelancing operations. Running tasks will checkpoint safely."
        elif cmd == "/resume":
            self.ctx.db.set_system_state("paused", "false")
            reply = "Resumed freelancing operations."
        elif cmd == "/start":
            if self.manager.is_paused():
                reply = "System is currently PAUSED. Send /resume first."
            else:
                res = self.manager.start_earning()
                dr = res.get("daily_report", {})
                reply = (
                    f"START EARNING complete (run_id={res['run_id']}).\n"
                    f"Shortlisted jobs: {dr.get('shortlisted_jobs', 0)} | "
                    f"Proposals pending approval: {dr.get('proposals_pending_approval', 0)}"
                )
        elif cmd == "/status":
            paused = self.manager.is_paused()
            checkpoints = self.ctx.db.list_worker_checkpoints()
            spend = self.manager.cost_controller.get_spend_status()
            approved_skills = self.ctx.db.list_skills(approved_only=True)
            queued = self.ctx.db.list_queued_tasks(status="queued")
            worker_summary = (
                f"{checkpoints[0].worker_id} ({checkpoints[0].status})"
                if checkpoints
                else "no active cloud worker heartbeat yet"
            )
            reply = (
                f"Status: {'PAUSED' if paused else 'ACTIVE'}\n"
                f"Worker: {worker_summary}\n"
                f"Queued tasks: {len(queued)} | Approved skills: {len(approved_skills)}\n"
                f"Daily spend: ${spend['daily_spend_usd']:.4f} / ${spend['max_daily_spend_usd']:.2f}"
            )
        elif cmd == "/jobs":
            shortlisted = self.ctx.db.list_verified_jobs(shortlisted_only=True)[:5]
            if not shortlisted:
                reply = "No shortlisted jobs currently."
            else:
                lines = [
                    f"- #{j['id']} {j['title']} ({j['platform_name']}) | Score={j['overall_score']} | Net=${j['estimated_net_payout_usd']:.2f}"
                    for j in shortlisted
                ]
                reply = "Shortlisted Jobs:\n" + "\n".join(lines)
        elif cmd == "/skills":
            approved = self.ctx.db.list_skills(approved_only=True)
            if not approved:
                reply = "No approved dynamic skills in SkillLibrary yet. Run /learn."
            else:
                lines = [
                    f"- {s.skill_id} v{s.version} ({s.category}) | Acc={s.accuracy_score}%"
                    for s in approved
                ]
                reply = "Approved Production Skills:\n" + "\n".join(lines)
        elif cmd == "/learn":
            if self.manager.is_paused():
                reply = "System is PAUSED. Send /resume before /learn."
            else:
                res = self.manager.learn_skills(self.ctx.run_id or "telegram_learn", max_skills=2)
                reply = (
                    f"Skill learning complete: discovered {res['discovered_gaps']} gap(s), "
                    f"validated & approved {res['approved_count']} new skill(s)."
                )
        elif cmd == "/pending":
            pending = self.ctx.db.list_proposals(approval_status="pending")
            if not pending:
                reply = "No proposals currently awaiting approval."
            else:
                lines = [
                    f"- Proposal #{p['id']}: {p['job_title']} ({p['platform_name']}) | Quote=${p['bid_amount_usd']:.2f}"
                    for p in pending[:10]
                ]
                reply = "Proposals Pending Approval:\n" + "\n".join(lines)
        elif cmd == "/earnings":
            fin = self.ctx.db.get_financial_summary()
            spend = self.manager.cost_controller.get_spend_status()
            reply = (
                f"Confirmed Earnings: ${fin['confirmed_earnings_usd']:.2f}\n"
                f"Platform Fees: ${fin['platform_fees_usd']:.2f} | Expenses: ${fin['expenses_usd']:.2f}\n"
                f"Net Earnings: ${fin['net_earnings_usd']:.2f}\n"
                f"Monthly Infra/API Spend: ${spend['monthly_spend_usd']:.4f}"
            )
        else:
            reply = (
                "Supported commands: /start, /status, /jobs, /skills, /learn, "
                "/pending, /earnings, /pause, /resume"
            )

        self.ctx.db.log_telegram_command(uid, cmd or raw_text, True, reply)
        return {"authorized": True, "command": cmd, "text": reply}


class TelegramBotPoller:  # pragma: no cover
    def __init__(self, bot_token: str, handler: TelegramCommandHandler) -> None:
        self.bot_token = bot_token
        self.handler = handler
        self.base_url = f"https://api.telegram.org/bot{bot_token}"
        self._offset = 0

    def poll_once(self, timeout: int = 20) -> int:
        resp = requests.get(
            f"{self.base_url}/getUpdates",
            params={"offset": self._offset, "timeout": timeout},
            timeout=timeout + 5,
        )
        resp.raise_for_status()
        updates = resp.json().get("result", [])
        for upd in updates:
            self._offset = max(self._offset, int(upd["update_id"]) + 1)
            msg = upd.get("message") or {}
            text = msg.get("text", "")
            sender = (msg.get("from") or {}).get("id")
            chat_id = (msg.get("chat") or {}).get("id")
            if sender is not None and chat_id is not None and text:
                out = self.handler.handle_command(sender, text)
                requests.post(
                    f"{self.base_url}/sendMessage",
                    json={"chat_id": chat_id, "text": out["text"]},
                    timeout=10,
                )
        return len(updates)

    def run_loop(self, stop_flag: Any) -> None:
        while not stop_flag():
            try:
                self.poll_once()
            except Exception:
                time.sleep(5)
