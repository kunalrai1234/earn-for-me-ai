"""Telegram integration: all 17 remote commands, HMAC/hash-bound approval links, and bot poller."""

from __future__ import annotations

import hashlib
import hmac
import os
import time
from typing import Any, TYPE_CHECKING

import requests

from ..agents.base import AgentContext
from ..security import ApprovalHashMismatchError

if TYPE_CHECKING:
    from ..orchestrator.manager import MainManagerAgent


SUPPORTED_TELEGRAM_COMMANDS: tuple[str, ...] = (
    "/start",
    "/status",
    "/earn",
    "/pause",
    "/resume",
    "/stop",
    "/jobs",
    "/proposals",
    "/pending",
    "/projects",
    "/skills",
    "/learn",
    "/portfolio",
    "/earnings",
    "/workers",
    "/report",
    "/emergency",
)


def sign_approval_action(
    approval_id: int,
    content_hash: str,
    decision: str,
    *,
    signing_secret: str,
) -> str:
    msg = f"{approval_id}:{content_hash}:{decision}".encode("utf-8")
    return hmac.new(signing_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:24]


def verify_approval_signature(
    approval_id: int,
    content_hash: str,
    decision: str,
    signature: str,
    *,
    signing_secret: str,
) -> bool:
    expected = sign_approval_action(approval_id, content_hash, decision, signing_secret=signing_secret)
    return hmac.compare_digest(expected, signature.strip())


class TelegramCommandHandler:
    """Executes all 17 authorized remote Telegram commands and content-hash bound approvals."""

    def __init__(self, ctx: AgentContext, *, manager: MainManagerAgent | None = None) -> None:
        self.ctx = ctx
        if manager is None:
            from ..orchestrator.manager import MainManagerAgent

            self.manager = MainManagerAgent(ctx)
        else:
            self.manager = manager

    def _signing_secret(self) -> str:
        return (
            self.ctx.secrets.get_local_agent_secret()
            or os.environ.get("AGENCY_MASTER_KEY")
            or self.ctx.config.control_plane_id
        )

    def build_approval_action_link(self, approval_id: int, *, base_url: str = "") -> dict[str, str]:
        """Generate HMAC-signed, content-hash bound approve/reject action URLs & commands."""
        rows = [a for a in self.ctx.db.list_approvals() if int(a["id"]) == approval_id]
        if not rows:
            raise ValueError(f"Approval #{approval_id} not found.")
        content_hash = str(rows[0].get("content_hash") or "no_hash")
        secret = self._signing_secret()
        sig_ok = sign_approval_action(approval_id, content_hash, "approve", signing_secret=secret)
        sig_rej = sign_approval_action(approval_id, content_hash, "reject", signing_secret=secret)
        root = (base_url or self.ctx.config.cloud_worker_url).rstrip("/")
        return {
            "approve_url": f"{root}/api/telegram/approve?approval_id={approval_id}&hash={content_hash}&decision=approve&sig={sig_ok}",
            "reject_url": f"{root}/api/telegram/approve?approval_id={approval_id}&hash={content_hash}&decision=reject&sig={sig_rej}",
            "approve_cmd": f"/approve {approval_id} {content_hash[:12]}",
            "reject_cmd": f"/reject {approval_id} {content_hash[:12]}",
        }

    def execute_signed_approval(
        self,
        *,
        approval_id: int,
        content_hash: str,
        decision: str,
        signature: str,
        actor: str = "telegram_link",
    ) -> dict[str, Any]:
        if not verify_approval_signature(
            approval_id, content_hash, decision, signature, signing_secret=self._signing_secret()
        ):
            raise PermissionError("Invalid approval link signature.")
        rows = [a for a in self.ctx.db.list_approvals() if int(a["id"]) == approval_id]
        if not rows:
            raise ValueError(f"Approval #{approval_id} not found.")
        stored_hash = str(rows[0].get("content_hash") or "")
        if stored_hash and stored_hash != content_hash:
            raise ApprovalHashMismatchError(
                f"Approval #{approval_id} content changed since link creation; re-approval required."
            )
        approved = decision == "approve"
        self.ctx.db.resolve_approval(
            approval_id,
            approved=approved,
            decided_by=actor,
            notes=f"Decided via signed Telegram action ({decision})",
        )
        return {"ok": True, "approval_id": approval_id, "approved": approved, "content_hash": stored_hash}

    def is_authorized(self, telegram_user_id: str | int) -> bool:
        allowed = set(self.ctx.config.telegram_allowed_user_ids)
        if not allowed:
            return False
        return str(telegram_user_id).strip() in allowed

    def handle_command(self, telegram_user_id: str | int, raw_text: str) -> dict[str, Any]:
        uid = str(telegram_user_id).strip()
        parts = (raw_text or "").strip().split()
        cmd_token = parts[0].lower() if parts else ""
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
        elif cmd == "/stop":
            res = self.manager.execute_command("STOP EARNING")
            reply = f"Stopped scheduled freelancing operations (status={res.get('status')})."
        elif cmd == "/emergency":
            res = self.manager.control_plane.emergency_stop(
                actor=f"telegram:{uid}", reason="Telegram /emergency command"
            )
            reply = f"EMERGENCY STOP activated: all operations and workers paused ({res.get('timestamp')})."
        elif cmd in ("/start", "/earn"):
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
            mode = self.manager.control_plane.get_execution_mode()
            worker_summary = (
                f"{checkpoints[0].worker_id} ({checkpoints[0].status})"
                if checkpoints
                else "standby / local interactive"
            )
            reply = (
                f"Status: {'PAUSED' if paused else 'ACTIVE'} | Mode: {mode}\n"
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
        elif cmd == "/proposals":
            props = self.ctx.db.list_proposals()[:10]
            if not props:
                reply = "No proposals generated yet."
            else:
                lines = [
                    f"- #{p['id']} {p['job_title']} ({p['status']} / {p['approval_status']}) | ${p['bid_amount_usd']:.2f}"
                    for p in props
                ]
                reply = "Proposals:\n" + "\n".join(lines)
        elif cmd == "/pending":
            pending = self.ctx.db.list_proposals(approval_status="pending")
            app_pending = self.ctx.db.list_approvals(status="pending")
            if not pending and not app_pending:
                reply = "No items currently awaiting approval."
            else:
                lines = [
                    f"- Proposal #{p['id']}: {p['job_title']} ({p['platform_name']}) | Quote=${p['bid_amount_usd']:.2f}"
                    for p in pending[:5]
                ]
                lines.extend(
                    f"- Approval #{a['id']}: {a['action']} ({a['entity_type']}:{a['entity_id']})"
                    for a in app_pending[:5]
                )
                reply = "Pending Approvals:\n" + "\n".join(lines)
        elif cmd == "/projects":
            projs = self.ctx.db.list_projects()[:8]
            if not projs:
                reply = "No client projects recorded yet."
            else:
                lines = [
                    f"- #{p.id} {p.title} ({p.status}) | Budget=${p.budget_usd:.2f}"
                    for p in projs
                ]
                reply = "Projects:\n" + "\n".join(lines)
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
        elif cmd == "/portfolio":
            port = self.ctx.db.list_portfolio_projects()[:5]
            if not port:
                reply = "No DEMO PROJECT portfolio samples yet. Use BUILD PORTFOLIO to create one."
            else:
                lines = [
                    f"- #{p['id']} [{p['label']}] {p['title']} ({p['approval_status']})"
                    for p in port
                ]
                reply = "Portfolio Samples:\n" + "\n".join(lines)
        elif cmd == "/earnings":
            fin = self.ctx.db.get_financial_summary()
            spend = self.manager.cost_controller.get_spend_status()
            reply = (
                f"Confirmed Earnings: ${fin['confirmed_earnings_usd']:.2f}\n"
                f"Pending Payments: ${fin.get('pending_payments_usd', 0.0):.2f} | Estimated Pipeline: ${fin.get('estimated_revenue_usd', 0.0):.2f}\n"
                f"Platform Fees: ${fin['platform_fees_usd']:.2f} | Expenses: ${fin['expenses_usd']:.2f}\n"
                f"Net Received: ${fin['net_earnings_usd']:.2f}\n"
                f"Monthly Infra/API Spend: ${spend['monthly_spend_usd']:.4f}"
            )
        elif cmd == "/workers":
            workers = self.ctx.db.list_workers()
            if not workers:
                reply = "No execution workers registered yet."
            else:
                lines = [
                    f"- {w.worker_id} [{w.environment}/{w.arch}] status={w.status}"
                    for w in workers
                ]
                reply = "Registered Workers:\n" + "\n".join(lines)
        elif cmd == "/report":
            rep = self.manager.generate_daily_report(self.ctx.run_id or "telegram_report", {})
            reply = rep.report_markdown[:1500]
        elif cmd in ("/approve", "/reject") and len(parts) >= 2 and parts[1].isdigit():
            aid = int(parts[1])
            expected_prefix = parts[2] if len(parts) >= 3 else ""
            rows = [a for a in self.ctx.db.list_approvals() if int(a["id"]) == aid]
            if not rows:
                reply = f"Approval #{aid} not found."
            else:
                stored_hash = str(rows[0].get("content_hash") or "")
                if stored_hash and expected_prefix and not stored_hash.startswith(expected_prefix):
                    reply = f"Content hash mismatch for Approval #{aid}; open dashboard to inspect latest payload."
                else:
                    approved = cmd == "/approve"
                    self.ctx.db.resolve_approval(aid, approved=approved, decided_by=f"telegram:{uid}")
                    reply = f"Approval #{aid} marked {'APPROVED' if approved else 'REJECTED'} (hash={stored_hash[:12] or 'none'})."
        else:
            reply = "Supported commands: " + ", ".join(SUPPORTED_TELEGRAM_COMMANDS)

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
            sender = (msg.get("from") or {}).get("id")
            text = msg.get("text", "")
            if sender and text:
                result = self.handler.handle_command(sender, text)
                chat_id = (msg.get("chat") or {}).get("id", sender)
                requests.post(
                    f"{self.base_url}/sendMessage",
                    json={"chat_id": chat_id, "text": result["text"]},
                    timeout=10,
                )
        return len(updates)

    def run_forever(self) -> None:
        while True:
            try:
                self.poll_once()
            except Exception:
                time.sleep(5)
