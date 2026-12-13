"""5. Proposal Agent: analyzes shortlisted jobs, calculates bid pricing, drafts proposals & client replies."""

from __future__ import annotations

import json
import re
from typing import Any

from ..ai_gateway import GatewayGeminiBridge
from ..database.schemas import AgentMessage, AgentTask, ApprovalStatus, ClientMessage, Proposal, UserProfile
from ..security import FabricationDetectedError, verify_proposal_grounding
from .base import BaseAgent


def classify_message_intent(body: str) -> tuple[str, bool]:
    lowered = body.lower()
    if any(w in lowered for w in ("telegram", "whatsapp", "pay off platform", "crypto", "deposit")):
        return "off_platform_red_flag", True
    if any(w in lowered for w in ("discount", "lower price", "change budget", "extra scope", "add more", "reduce fee", "price change")):
        return "scope_price_change", True
    if any(w in lowered for w in ("awarded", "offer", "contract", "hire you", "send contract")):
        return "award_offer", True
    if any(w in lowered for w in ("interview", "call", "availability", "when can you start")):
        return "interview_invite", True
    if any(w in lowered for w in ("?", "clarify", "sample", "format", "column", "deadline", "cost")):
        return "clarification_question", True
    return "general", True


SENSITIVE_INTENT_ACTIONS: dict[str, str] = {
    "award_offer": "contract_acceptance",
    "scope_price_change": "scope_price_change",
    "off_platform_red_flag": "client_commitment",
    "interview_invite": "client_commitment",
    "clarification_question": "client_commitment",
    "general": "client_commitment",
}


class ProposalAgent(BaseAgent):
    name = "ProposalAgent"

    def _match_skills_and_portfolio(
        self, title: str, description: str, req_skills: list[str], profile: UserProfile
    ) -> tuple[list[str], list[str]]:
        text = f"{title} {description} {' '.join(req_skills)}".lower()
        matched_skills = [s for s in profile.skills if s.lower() in text]
        if not matched_skills:
            matched_skills = profile.skills[:3]

        matched_portfolio: list[str] = []
        tokens = [t for t in re.findall(r"[a-z]{4,}", text)]
        for item in profile.portfolio_items:
            ptitle = item.get("title", "")
            psummary = item.get("summary", "")
            hay = f"{ptitle} {psummary}".lower()
            if ptitle and any(tok in hay for tok in tokens):
                matched_portfolio.append(ptitle)
        if not matched_portfolio and profile.portfolio_items:
            first = profile.portfolio_items[0].get("title", "")
            if first:
                matched_portfolio.append(first)
        return matched_skills, matched_portfolio

    def calculate_proposed_price(self, job_row: dict[str, Any], profile: UserProfile) -> float:
        budget_min = float(job_row.get("budget_min") or 0.0)
        budget_max = float(job_row.get("budget_max") or budget_min or 50.0)
        est_hours = max(0.5, float(job_row.get("estimated_hours") or 4.0))
        fee_pct = float(job_row.get("platform_fee_pct") or 10.0)

        if job_row.get("budget_type") == "hourly":
            rate = profile.hourly_rate_usd
            if budget_max > 0:
                rate = min(budget_max, max(budget_min or rate, rate))
            return round(rate, 2)

        # Fixed price: target user's hourly value adjusted for fee, bounded inside client's budget range
        target_gross = (profile.hourly_rate_usd * est_hours) / max(0.5, (1.0 - fee_pct / 100.0))
        floor = budget_min if budget_min > 0 else budget_max * 0.8
        ceiling = budget_max if budget_max >= floor else floor
        competitive = min(ceiling, max(floor, round(target_gross, 2)))
        return round(competitive, 2)

    def _personalized_fallback_letter(
        self,
        job_row: dict[str, Any],
        requirements: list[str],
        profile: UserProfile,
        matched_skills: list[str],
        matched_portfolio: list[str],
        proposed_price: float,
    ) -> str:
        req_bullets = "\n".join(f"- {r}" for r in requirements[:3]) or f"- Complete {job_row['title']} accurately"
        portfolio_note = (
            f"Relevant sample work: {', '.join(matched_portfolio)} (demonstrated sample)."
            if matched_portfolio
            else "Sample work: I can prepare a small labeled DEMO PROJECT slice of your dataset up front to confirm exact formatting."
        )
        delivery_days = max(1, int(job_row.get("deadline_days", 2)))
        first_req = requirements[0] if requirements else job_row["title"]
        return (
            f"Hello {job_row.get('client_name', 'there')},\n\n"
            f"I reviewed your project \"{job_row['title']}\" and specifically noted the need to handle: {first_req}.\n\n"
            f"Key Requirements Understood:\n{req_bullets}\n\n"
            f"Demonstrated Capabilities: {', '.join(matched_skills)} "
            f"({profile.headline}, {profile.experience_years:.1f} years verified experience).\n\n"
            f"Execution Plan:\n"
            f"1. Inspect input schema and edge cases.\n"
            f"2. Process and transform deliverables cleanly using {', '.join(matched_skills[:2])}.\n"
            f"3. Run automated QA validation for missing values, duplicates, and formula accuracy.\n\n"
            f"{portfolio_note}\n\n"
            f"Quote & Timeline: ${proposed_price:.2f} ({job_row.get('budget_type', 'fixed')}) with delivery in {delivery_days} day(s).\n\n"
            f"Clarification question: Are there specific column headers, date formats, or template styles you want preserved?\n\n"
            f"Best regards,\n{profile.full_name}"
        )

    def _draft_proposals(self, max_proposals: int) -> list[int]:
        profile = self.ctx.db.get_user_profile()
        if profile is None:
            raise ValueError("Cannot generate proposals without a configured truthful UserProfile.")

        shortlisted = self.ctx.db.list_verified_jobs(shortlisted_only=True)[:max_proposals]
        accounts_by_plat = {a.platform_id: a for a in self.ctx.db.list_approved_accounts() if a.is_active}
        created_ids: list[int] = []

        for job_row in shortlisted:
            job_id = int(job_row["id"])
            req_skills = json.loads(job_row.get("skills_required_json", "[]") or "[]")
            requirements = json.loads(job_row.get("requirements_json", "[]") or "[]")
            matched_skills, matched_portfolio = self._match_skills_and_portfolio(
                job_row["title"], job_row["description"], req_skills, profile
            )
            proposed_price = self.calculate_proposed_price(job_row, profile)
            delivery_days = max(1, min(int(job_row.get("deadline_days", 3)), max(1, round(float(job_row.get("estimated_hours", 4.0)) / 4.0))))

            fallback_letter = self._personalized_fallback_letter(
                job_row, requirements, profile, matched_skills, matched_portfolio, proposed_price
            )
            prompt = (
                "Write a tailored, non-generic freelance proposal strictly grounded in verified facts.\n"
                "RULES:\n"
                "- Never fabricate skills, tools, clients, or years of experience.\n"
                "- Address specific job requirements directly.\n"
                f"Freelancer: {profile.full_name} ({profile.headline}, {profile.experience_years} years)\n"
                f"Verified Skills: {matched_skills}\n"
                f"Verified Portfolio Titles: {matched_portfolio}\n"
                f"Job Title: {job_row['title']}\n"
                f"Job Requirements: {requirements}\n"
                f"Job Description: {job_row['description']}\n"
                f"Proposed Price USD: {proposed_price}\n"
                "Return JSON with keys: cover_letter (string), estimated_delivery_days (integer)."
            )
            llm = GatewayGeminiBridge(self.ctx.ai_gateway, self.name) if self.ctx.ai_gateway is not None else self.ctx.gemini
            parsed, _resp = llm.generate_json(
                prompt,
                system_instruction="You write truthful, personalized freelance proposals.",
                fallback_fn=lambda l=fallback_letter, d=delivery_days: {
                    "cover_letter": l,
                    "estimated_delivery_days": d,
                },
            )
            cover_letter = str(parsed.get("cover_letter") or fallback_letter).strip()
            est_days = max(1, int(parsed.get("estimated_delivery_days", delivery_days)))

            approved_skill_names = {s.skill_name for s in self.ctx.db.list_skills(approved_only=True)}
            ok, issues = verify_proposal_grounding(
                cover_letter,
                profile,
                matched_skills,
                matched_portfolio,
                approved_skill_names=approved_skill_names,
            )
            if not ok:
                raise FabricationDetectedError("; ".join(issues))

            account = accounts_by_plat.get(int(job_row["platform_id"]))
            existing_for_job = [p for p in self.ctx.db.list_proposals() if int(p["job_id"]) == job_id and p["approval_status"] != "rejected"]
            pid = self.ctx.db.create_proposal(
                Proposal(
                    job_id=job_id,
                    account_id=account.id if account else None,
                    cover_letter=cover_letter,
                    bid_amount_usd=proposed_price,
                    estimated_delivery_days=est_days,
                    grounded_skills=matched_skills,
                    grounded_portfolio=matched_portfolio,
                    status="pending_approval",
                    approval_status=ApprovalStatus.PENDING.value,
                )
            )
            if not existing_for_job:
                self.ctx.db.create_approval(
                    entity_type="proposal",
                    entity_id=pid,
                    action="job_application",
                    requested_by=self.name,
                    notes=f"Proposal draft for '{job_row['title']}' (${proposed_price:.2f}).",
                    content_payload={"job_id": job_id, "cover_letter": cover_letter, "bid_amount_usd": proposed_price},
                )
            created_ids.append(pid)
        return created_ids

    def _draft_client_replies(self, inbound_messages: list[dict[str, Any]]) -> list[int]:
        profile = self.ctx.db.get_user_profile()
        profile_name = profile.full_name if profile else "Freelancer"
        msg_ids: list[int] = []

        for raw in inbound_messages:
            body = str(raw["body"])
            intent, requires_reply = classify_message_intent(body)
            if intent == "off_platform_red_flag":
                fallback = (
                    "Thank you for reaching out. For security and platform compliance, I keep all "
                    "communications, milestones, and payments strictly on the platform."
                )
            elif intent == "award_offer":
                fallback = (
                    f"Thank you for selecting me for this project. I am ready to start as soon as the "
                    f"contract and source files are shared on the platform.\n\nBest regards,\n{profile_name}"
                )
            elif intent == "scope_price_change":
                fallback = (
                    f"Thank you for sharing the updated scope details. Before confirming any pricing or timeline "
                    f"adjustment, let me review the added deliverables and send a revised quote.\n\nBest regards,\n{profile_name}"
                )
            else:
                fallback = (
                    f"Thank you for the clarification. I have noted your requirements and will verify "
                    f"everything through quality checks before delivery.\n\nBest regards,\n{profile_name}"
                )

            prompt = (
                "Draft a concise, truthful client reply pending human approval.\n"
                f"Client message: {body}\nIntent: {intent}\nFreelancer: {profile_name}\n"
            )
            llm = GatewayGeminiBridge(self.ctx.ai_gateway, self.name) if self.ctx.ai_gateway is not None else self.ctx.gemini
            resp = llm.generate_text(
                prompt,
                system_instruction="Draft polite platform-compliant client replies.",
                fast=True,
                fallback_fn=lambda f=fallback: f,
            )
            mid = self.ctx.db.add_client_message(
                ClientMessage(
                    job_id=int(raw["job_id"]),
                    proposal_id=raw.get("proposal_id"),
                    sender=str(raw.get("sender", "Client")),
                    direction="inbound",
                    body=body,
                    intent=intent,
                    requires_reply=requires_reply,
                    draft_reply=resp.text or fallback,
                    approval_status=ApprovalStatus.PENDING.value,
                )
            )
            approval_action = SENSITIVE_INTENT_ACTIONS.get(intent, "client_commitment")
            self.ctx.db.create_approval(
                entity_type="client_message",
                entity_id=mid,
                action=approval_action,
                requested_by=self.name,
                notes=f"Client message reply ({intent}) requires human approval.",
                content_payload={"message_id": mid, "intent": intent, "draft_reply": resp.text or fallback},
            )
            msg_ids.append(mid)
        return msg_ids

    def handle_task(self, task: AgentTask) -> AgentMessage:
        input_data = task.input_data
        action = task.action

        if action == "draft_client_replies":
            inbound = input_data.get("inbound_messages") or []
            msg_ids = self._draft_client_replies(inbound)
            pending = [m for m in self.ctx.db.list_client_messages() if m["approval_status"] == "pending"]
            return self.reply(
                task,
                message_type="approval_request" if pending else "task_result",
                payload={
                    "success": True,
                    "new_message_ids": msg_ids,
                    "pending_reply_approvals": len(pending),
                    "message": f"Processed {len(msg_ids)} client message(s); {len(pending)} reply draft(s) pending approval.",
                },
            )

        max_proposals = int(input_data.get("max_proposals", 5))
        created_ids = self._draft_proposals(max_proposals)
        pending_count = len(self.ctx.db.list_proposals(approval_status="pending"))
        self.ctx.db.log_audit(
            self.name,
            "proposals_drafted",
            "proposal",
            details={"proposal_ids": created_ids, "pending_approval": pending_count},
        )
        return self.reply(
            task,
            message_type="approval_request" if pending_count > 0 else "task_result",
            payload={
                "success": True,
                "proposal_ids": created_ids,
                "pending_approval_count": pending_count,
                "message": f"Generated {len(created_ids)} personalized proposal(s); {pending_count} awaiting human approval.",
            },
        )

