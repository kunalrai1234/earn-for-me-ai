"""8. Delivery and Earnings Agent: deadlines, milestones, approved submissions, and net earnings reporting."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..database.schemas import AgentMessage, AgentTask, ApprovalStatus, Milestone, Transaction, utc_now_iso
from ..security import ApprovalRequiredError, UnconfirmedActionError
from .base import BaseAgent


class DeliveryAndEarningsAgent(BaseAgent):
    name = "DeliveryAndEarningsAgent"

    def generate_invoice(self, project_id: int) -> dict[str, Any]:
        """Generate an invoice tracking gross budget, platform fees, net expected, and honest payment status."""
        project = self.ctx.db.get_project(project_id)
        if project is None:
            raise ValueError(f"Project {project_id} not found.")
        txs = [t for t in self.ctx.db.list_transactions() if t.get("project_id") == project_id and t.get("tx_type") == "earning" and t.get("confirmed")]
        payment_status = "paid" if txs else ("accepted_unpaid" if project.client_accepted else "pending_acceptance")

        inv_dir = (self.ctx.config.deliverables_dir or Path("data/deliverables")) / "invoices"
        inv_dir.mkdir(parents=True, exist_ok=True)
        invoice_id = f"INV-{project_id:04d}"
        invoice = {
            "invoice_id": invoice_id,
            "project_id": project_id,
            "title": project.title,
            "gross_amount_usd": round(project.budget_usd, 2),
            "platform_fee_usd": round(project.platform_fee_usd, 2),
            "net_expected_usd": round(project.net_expected_usd or (project.budget_usd - project.platform_fee_usd), 2),
            "payment_status": payment_status,
            "deadline_at": project.deadline_at,
            "generated_at": utc_now_iso(),
        }
        inv_json = inv_dir / f"{invoice_id}.json"
        inv_json.write_text(json.dumps(invoice, indent=2), encoding="utf-8")
        return {**invoice, "invoice_path": str(inv_json)}

    def prepare_delivery_package(self, project_id: int) -> dict[str, Any]:
        """Prepare final delivery bundle, draft message, invoice, and queue final_delivery approval."""
        base = self.prepare_delivery(project_id)
        project = self.ctx.db.get_project(project_id)
        assert project is not None
        invoice = self.generate_invoice(project_id)
        draft_message = (
            f"Hello,\n\nI have completed all QA-verified deliverables for '{project.title}'. "
            f"Please review the attached deliverable and confirm acceptance once verified.\n"
        )
        package_payload = {
            "project_id": project_id,
            "deliverable_path": project.deliverable_path,
            "invoice_id": invoice["invoice_id"],
            "draft_message": draft_message,
        }
        approval_id = self.ctx.db.create_approval(
            entity_type="project",
            entity_id=project_id,
            action="final_delivery",
            requested_by=self.name,
            notes=f"Final delivery package for project #{project_id} ({project.title}) awaiting human approval.",
            content_payload=package_payload,
        )
        return {
            **base,
            "invoice": invoice,
            "draft_delivery_message": draft_message,
            "approval_id": approval_id,
            "status": "awaiting_delivery_approval",
        }

    def prepare_delivery(self, project_id: int) -> dict[str, Any]:
        project = self.ctx.db.get_project(project_id)
        if project is None:
            raise ValueError(f"Project {project_id} not found.")
        qa = self.ctx.db.get_latest_qa_report(project_id)
        if qa is None or not qa.passed:
            raise ApprovalRequiredError(f"Project {project_id} cannot be prepared for delivery without passing QA.")
        return {
            "project_id": project_id,
            "deliverable_path": project.deliverable_path,
            "qa_passed": True,
            "submission_approved": project.submission_approved,
            "deadline_at": project.deadline_at,
        }

    def finalize_delivery(
        self,
        *,
        project_id: int,
        platform_submission_ref: str,
        client_accepted: bool = False,
        payment_confirmed: bool = False,
        payment_confirmation_id: str | None = None,
    ) -> dict[str, Any]:
        project = self.ctx.db.get_project(project_id)
        if project is None:
            raise ValueError(f"Project {project_id} not found.")
        qa = self.ctx.db.get_latest_qa_report(project_id)
        if qa is None or not qa.passed:
            raise ApprovalRequiredError(f"Project {project_id} has not passed QualityCheckerAgent.")
        if self.ctx.config.require_human_approval_for_submissions and not project.submission_approved:
            raise ApprovalRequiredError(f"Project {project_id} requires human approval before final submission.")
        if not platform_submission_ref or not platform_submission_ref.strip():
            raise UnconfirmedActionError("Platform submission confirmation reference is required.")

        new_status = "completed" if (client_accepted or payment_confirmed) else "delivered_awaiting_acceptance"
        self.ctx.db.update_project(
            project_id,
            status=new_status,
            client_accepted=client_accepted or payment_confirmed,
            platform_submission_ref=platform_submission_ref.strip(),
            completed_at=utc_now_iso(),
        )

        # Update any pending milestones
        for ms in self.ctx.db.list_milestones(project_id):
            if ms.id is not None and ms.status != "paid":
                self.ctx.db.update_milestone(
                    ms.id,
                    status="paid" if payment_confirmed else ("accepted" if client_accepted else "ready_for_review"),
                    client_accepted=client_accepted or payment_confirmed,
                )

        if payment_confirmed:
            if not payment_confirmation_id or not payment_confirmation_id.strip():
                raise UnconfirmedActionError("Platform payment confirmation ID required to record earnings.")
            self.ctx.db.record_transaction(
                Transaction(
                    project_id=project_id,
                    tx_type="earning",
                    amount_usd=project.budget_usd,
                    description=f"Platform payout for {project.title}",
                    platform_confirmation_id=payment_confirmation_id.strip(),
                    approval_status=ApprovalStatus.APPROVED.value,
                    confirmed=True,
                )
            )
            if project.platform_fee_usd > 0:
                self.ctx.db.record_transaction(
                    Transaction(
                        project_id=project_id,
                        tx_type="platform_fee",
                        amount_usd=project.platform_fee_usd,
                        description=f"Platform fee deduction for {project.title}",
                        platform_confirmation_id=payment_confirmation_id.strip(),
                        approval_status=ApprovalStatus.APPROVED.value,
                        confirmed=True,
                    )
                )

        self.ctx.db.log_audit(
            self.name,
            "delivery_confirmed",
            "project",
            project_id,
            details={
                "platform_submission_ref": platform_submission_ref,
                "client_accepted": client_accepted,
                "payment_confirmed": payment_confirmed,
            },
        )
        return {
            "project_id": project_id,
            "status": new_status,
            "financial_summary": self.ctx.db.get_financial_summary(),
        }

    def record_expense(
        self, *, amount_usd: float, description: str, project_id: int | None = None, receipt_ref: str = "manual"
    ) -> int:
        return self.ctx.db.record_transaction(
            Transaction(
                project_id=project_id,
                tx_type="expense",
                amount_usd=amount_usd,
                description=description,
                platform_confirmation_id=receipt_ref,
                approval_status=ApprovalStatus.APPROVED.value,
                confirmed=True,
            )
        )

    def request_or_execute_withdrawal(
        self, *, amount_usd: float, destination: str, approved: bool = False, confirmation_id: str | None = None
    ) -> int:
        if self.ctx.config.require_human_approval_for_withdrawals and not approved:
            raise ApprovalRequiredError("Withdrawals require explicit user approval.")
        if not confirmation_id:
            raise UnconfirmedActionError("Platform withdrawal confirmation ID required.")
        return self.ctx.db.record_transaction(
            Transaction(
                tx_type="withdrawal",
                amount_usd=amount_usd,
                description=f"Withdrawal to {destination}",
                platform_confirmation_id=confirmation_id,
                approval_status=ApprovalStatus.APPROVED.value,
                confirmed=True,
            )
        )

    def check_deadlines(self) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        alerts: list[dict[str, Any]] = []
        for proj in self.ctx.db.list_projects():
            if proj.status == "completed" or not proj.deadline_at:
                continue
            try:
                due = datetime.fromisoformat(proj.deadline_at.replace("Z", "+00:00"))
                hours_left = round((due - now).total_seconds() / 3600.0, 1)
                alerts.append({"project_id": proj.id, "title": proj.title, "hours_remaining": hours_left})
            except ValueError:
                pass
        return alerts

    def handle_task(self, task: AgentTask) -> AgentMessage:
        action = task.action
        input_data = task.input_data

        if action == "prepare_delivery":
            pkg = self.prepare_delivery(int(input_data["project_id"]))
            needs_approval = not pkg["submission_approved"]
            return self.reply(
                task,
                message_type="approval_request" if needs_approval else "task_result",
                payload={
                    "success": True,
                    **pkg,
                    "message": (
                        f"Deliverable prepared for project #{pkg['project_id']}; "
                        + ("awaiting user submission approval." if needs_approval else "approved for submission.")
                    ),
                },
            )

        if action == "finalize_delivery":
            res = self.finalize_delivery(
                project_id=int(input_data["project_id"]),
                platform_submission_ref=str(input_data["platform_submission_ref"]),
                client_accepted=bool(input_data.get("client_accepted", False)),
                payment_confirmed=bool(input_data.get("payment_confirmed", False)),
                payment_confirmation_id=input_data.get("payment_confirmation_id"),
            )
            return self.reply(task, payload={"success": True, **res, "message": "Delivery & financials updated."})

        summary = self.ctx.db.get_financial_summary()
        deadlines = self.check_deadlines()
        milestones = self.ctx.db.list_milestones()
        return self.reply(
            task,
            payload={
                "success": True,
                "financial_summary": summary,
                "deadline_alerts": deadlines,
                "milestones_count": len(milestones),
                "message": (
                    f"Financial summary: confirmed_earnings=${summary['confirmed_earnings_usd']:.2f}, "
                    f"fees=${summary['platform_fees_usd']:.2f}, expenses=${summary['expenses_usd']:.2f}, "
                    f"net=${summary['net_earnings_usd']:.2f}."
                ),
            },
        )

