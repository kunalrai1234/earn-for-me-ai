"""Notification templates for Telegram and Email alerts."""

from __future__ import annotations

from typing import Any


def render_proposal_approval_alert(proposal: dict[str, Any]) -> str:
    return (
        f"[APPROVAL REQUIRED] Proposal #{proposal.get('id')}\n"
        f"Job: {proposal.get('job_title')} ({proposal.get('platform_name')})\n"
        f"Proposed Quote: ${float(proposal.get('bid_amount_usd', 0.0)):.2f}\n"
        "Review and approve in the Streamlit dashboard before submission."
    )


def render_daily_summary_alert(summary: dict[str, Any]) -> str:
    return (
        f"Daily Agency Summary ({summary.get('report_date')}):\n"
        f"- Shortlisted Jobs: {summary.get('shortlisted_jobs', 0)}\n"
        f"- Proposals Pending: {summary.get('proposals_pending_approval', 0)}\n"
        f"- Confirmed Net Earnings: ${float(summary.get('net_earnings_usd', 0.0)):.2f}\n"
        f"- Daily Spend: ${float(summary.get('daily_spend_usd', 0.0)):.4f}"
    )


def render_skill_validation_alert(skill_id: str, passed: bool, accuracy: float) -> str:
    status = "APPROVED" if passed else "REJECTED"
    return f"[SKILL {status}] {skill_id} | Accuracy: {accuracy:.1f}%"
