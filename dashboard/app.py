"""Streamlit Control & Earnings Dashboard for the Autonomous 8-Agent Freelancing System."""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from freelancing_agency.agents.account_agent import AccountManagementAgent  # noqa: E402
from freelancing_agency.agents.base import AgentContext  # noqa: E402
from freelancing_agency.agents.delivery_earnings import DeliveryAndEarningsAgent  # noqa: E402
from freelancing_agency.config import AgencyConfig  # noqa: E402
from freelancing_agency.cost_control import CostController  # noqa: E402
from freelancing_agency.database.repositories import DatabaseManager  # noqa: E402
from freelancing_agency.integrations.gemini import GeminiClient  # noqa: E402
from freelancing_agency.orchestrator.manager import MainManagerAgent  # noqa: E402
from freelancing_agency.security import SecretStore  # noqa: E402


st.set_page_config(
    page_title="Autonomous 8-Agent Freelancing System",
    page_icon="💼",
    layout="wide",
)


def get_context(browser_enabled: bool) -> AgentContext:
    cfg = AgencyConfig.from_env(ROOT_DIR)
    cfg.browser_automation_enabled = browser_enabled
    db = DatabaseManager(cfg.db_path)
    secrets = SecretStore()
    gemini = GeminiClient(
        default_model=cfg.gemini_model,
        fast_model=cfg.gemini_fast_model,
        max_retries=cfg.max_retries,
        retry_base_delay=cfg.retry_base_delay_seconds,
        secret_store=secrets,
    )
    return AgentContext(
        config=cfg,
        db=db,
        gemini=gemini,
        secrets=secrets,
        run_id=f"ui_{uuid.uuid4().hex[:10]}",
    )


st.sidebar.title("8-Agent Control Center")
browser_enabled = st.sidebar.checkbox("Enable Authorized Browser Automation", value=False)
include_sandbox = st.sidebar.checkbox("Include Labeled Sandbox Sample Jobs", value=False)
ctx = get_context(browser_enabled)
db = ctx.db

st.sidebar.markdown("---")
st.sidebar.write(f"**Gemini Live API:** {'Connected' if ctx.gemini.is_live_available() else 'Offline Fallback'}")
st.sidebar.write(f"**SQLite DB:** `{ctx.config.db_path.name}`")

st.title("Autonomous Multi-Agent Freelancing System")
st.caption("8 specialized agents coordinated via MainManagerAgent (`START EARNING`) and persistent SQLite state.")

if st.button("🚀 START EARNING", type="primary"):
    summary = MainManagerAgent(ctx).start_earning(include_sandbox_samples=include_sandbox)
    st.success(
        f"START EARNING completed (run_id={summary['run_id']}): "
        f"{summary['daily_report']['shortlisted_jobs']} shortlisted jobs, "
        f"{summary['daily_report']['proposals_pending_approval']} proposals awaiting approval."
    )

platforms = db.list_platforms()
verified_jobs = db.list_verified_jobs(shortlisted_only=False)
shortlisted_jobs = db.list_verified_jobs(shortlisted_only=True)
pending_proposals = db.list_proposals(approval_status="pending")
submitted_proposals = db.list_proposals(status="submitted")
client_messages = db.list_client_messages()
all_projects = db.list_projects()
active_projects = [p for p in all_projects if p.status != "completed"]
completed_projects = [p for p in all_projects if p.status == "completed"]
financials = db.get_financial_summary()

m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Platforms Cataloged", len(platforms))
m2.metric("Verified Jobs", len(verified_jobs))
m3.metric("Jobs Shortlisted", len(shortlisted_jobs))
m4.metric("Proposals Pending Approval", len(pending_proposals))
m5.metric("Proposals Submitted", len(submitted_proposals))

m6, m7, m8, m9, m10 = st.columns(5)
m6.metric("Client Messages", len(client_messages))
m7.metric("Active Projects", len(active_projects))
m8.metric("Completed Projects", len(completed_projects))
m9.metric("Confirmed Earnings", f"${financials['confirmed_earnings_usd']:,.2f}")
m10.metric("Net Earnings", f"${financials['net_earnings_usd']:,.2f}")

tabs = st.tabs(
    [
        "1. Platforms & Verifier",
        "2. Jobs & Shortlist",
        "3. Proposals & Approvals",
        "4. Client Messages",
        "5. Projects, QA & Delivery",
        "6. Earnings & Daily Reports",
        "7. Identity & Accounts",
        "8. Tasks & Agent Messages",
        "9. Self-Learning Skills",
        "10. Cloud, Queue & Cost Control",
    ]
)

with tabs[0]:
    st.subheader("Platform Verification Reports (Trust Scores, Fee Deductions & Upfront-Fee Filtering)")
    if platforms:
        st.dataframe(pd.DataFrame([p.model_dump() for p in platforms]), use_container_width=True)
    else:
        st.info("Click START EARNING to discover and verify platforms.")

with tabs[1]:
    st.subheader("Shortlisted Jobs")
    if shortlisted_jobs:
        st.dataframe(pd.DataFrame(shortlisted_jobs), use_container_width=True)
    st.subheader("All Verified Jobs")
    if verified_jobs:
        st.dataframe(pd.DataFrame(verified_jobs), use_container_width=True)

with tabs[2]:
    st.subheader("Proposals Pending Human Approval")
    for prop in pending_proposals:
        with st.expander(
            f"Proposal #{prop['id']} — {prop['job_title']} ({prop['platform_name']}) | Quote: ${prop['bid_amount_usd']:.2f}",
            expanded=True,
        ):
            st.text_area("Personalized Cover Letter", value=prop["cover_letter"], height=180, key=f"cl_{prop['id']}", disabled=True)
            st.write(f"Matched Skills: `{prop['grounded_skills_json']}` | Portfolio: `{prop['grounded_portfolio_json']}`")
            c1, c2 = st.columns(2)
            if c1.button("✅ Approve", key=f"app_{prop['id']}"):
                db.set_proposal_approval(int(prop["id"]), True)
                st.rerun()
            if c2.button("❌ Reject", key=f"rej_{prop['id']}"):
                db.set_proposal_approval(int(prop["id"]), False)
                st.rerun()

    st.subheader("Approved Proposals (Record Confirmation After Submission)")
    for prop in db.list_proposals(approval_status="approved"):
        with st.expander(f"Approved Proposal #{prop['id']} — {prop['job_title']}"):
            conf = st.text_input("Platform Confirmation ID", key=f"conf_{prop['id']}")
            if st.button("Confirm Submission", key=f"sub_{prop['id']}"):
                if conf.strip():
                    db.mark_proposal_submitted(int(prop["id"]), conf.strip())
                    st.rerun()

    st.subheader("Submitted Proposals")
    if submitted_proposals:
        st.dataframe(pd.DataFrame(submitted_proposals), use_container_width=True)

with tabs[3]:
    st.subheader("Client Messages & Draft Replies")
    for msg in client_messages:
        with st.expander(f"Message #{msg['id']} | {msg['job_title']} | Intent: {msg['intent']} | {msg['approval_status']}"):
            st.info(msg["body"])
            edited = st.text_area("Draft Reply", value=msg["draft_reply"], key=f"rep_{msg['id']}")
            c1, c2 = st.columns(2)
            if c1.button("Approve Reply", key=f"ar_{msg['id']}"):
                db.set_message_reply_approval(int(msg["id"]), True, edited)
                st.rerun()
            if c2.button("Reject Reply", key=f"rr_{msg['id']}"):
                db.set_message_reply_approval(int(msg["id"]), False)
                st.rerun()

with tabs[4]:
    st.subheader("Active Projects, QA Loop & Delivery Gates")
    for proj in active_projects:
        with st.expander(f"Project #{proj.id}: {proj.title} [{proj.status}]", expanded=True):
            st.write(f"Type: `{proj.project_type}` | Budget: `${proj.budget_usd:.2f}` | Corrections: `{proj.correction_count}`")
            c1, c2, c3 = st.columns(3)
            if not proj.contract_approved and c1.button("Approve Contract", key=f"ca_{proj.id}"):
                db.update_project(int(proj.id), contract_approved=True, status="awarded_approved")
                st.rerun()
            if proj.contract_approved and proj.input_files and c2.button("Execute + QA Loop", key=f"ex_{proj.id}"):
                res = MainManagerAgent(ctx).execute_project_with_qa_loop(ctx.run_id, int(proj.id))
                st.info(f"Execution result: success={res.get('success')}")
                st.rerun()
            if not proj.submission_approved and proj.deliverable_path and c3.button("Approve Final Submission", key=f"sa_{proj.id}"):
                db.update_project(int(proj.id), submission_approved=True)
                st.rerun()

            qa = db.get_latest_qa_report(int(proj.id))
            if qa:
                st.write(f"**Latest QA Report:** {qa.summary}")
            if proj.submission_approved:
                sub_ref = st.text_input("Platform Submission Ref", key=f"sr_{proj.id}")
                pay_ref = st.text_input("Platform Payment Confirmation ID (optional)", key=f"pr_{proj.id}")
                if st.button("Confirm Delivery", key=f"fd_{proj.id}") and sub_ref.strip():
                    DeliveryAndEarningsAgent(ctx).finalize_delivery(
                        project_id=int(proj.id),
                        platform_submission_ref=sub_ref.strip(),
                        client_accepted=True,
                        payment_confirmed=bool(pay_ref.strip()),
                        payment_confirmation_id=pay_ref.strip() or None,
                    )
                    st.rerun()

    st.subheader("Completed Projects")
    if completed_projects:
        st.dataframe(pd.DataFrame([p.model_dump() for p in completed_projects]), use_container_width=True)

with tabs[5]:
    st.subheader("Financial Summary & Transactions")
    st.json(financials)
    txs = db.list_transactions()
    if txs:
        st.dataframe(pd.DataFrame(txs), use_container_width=True)
    st.subheader("Daily Activity & Earnings Reports")
    for rep in db.list_daily_reports(limit=10):
        with st.expander(f"Report {rep['report_date']} (run_id={rep['run_id']})"):
            st.markdown(rep["report_markdown"])

with tabs[6]:
    st.subheader("Truthful User Profile & Approved Platform Accounts")
    cur = db.get_user_profile()
    with st.form("profile_form"):
        full_name = st.text_input("Full Name", value=cur.full_name if cur else "")
        headline = st.text_input("Headline", value=cur.headline if cur else "")
        bio = st.text_area("Bio", value=cur.bio if cur else "")
        skills_csv = st.text_input(
            "Verified Skills (comma-separated)",
            value=", ".join(cur.skills) if cur else "Excel, Pandas, OpenPyXL, Data Cleaning, PyMuPDF, PDF Conversion, Web Research, Data Entry",
        )
        hourly_rate = st.number_input("Hourly Rate (USD)", min_value=5.0, value=float(cur.hourly_rate_usd if cur else 25.0))
        exp_years = st.number_input("Real Experience (Years)", min_value=0.0, value=float(cur.experience_years if cur else 3.0))
        portfolio_json = st.text_area(
            "Verified Portfolio Items (JSON)",
            value=json.dumps(cur.portfolio_items if cur else [], indent=2),
        )
        if st.form_submit_button("Save Truthful Profile"):
            AccountManagementAgent(ctx).ensure_profile(
                {
                    "full_name": full_name.strip(),
                    "headline": headline.strip(),
                    "bio": bio.strip(),
                    "skills": [s.strip() for s in skills_csv.split(",") if s.strip()],
                    "hourly_rate_usd": hourly_rate,
                    "experience_years": exp_years,
                    "portfolio_items": json.loads(portfolio_json or "[]"),
                    "verified_real_identity": True,
                }
            )
            st.success("Truthful UserProfile saved.")
            st.rerun()

    accounts = db.list_approved_accounts()
    if accounts:
        st.dataframe(pd.DataFrame([a.model_dump() for a in accounts]), use_container_width=True)

with tabs[7]:
    st.subheader("Shared Task Records (tasks)")
    tasks = db.list_tasks(limit=100)
    if tasks:
        st.dataframe(pd.DataFrame(tasks), use_container_width=True)
    st.subheader("Structured Inter-Agent Messages (agent_messages)")
    msgs = db.list_agent_messages(limit=100)
    if msgs:
        st.dataframe(pd.DataFrame(msgs), use_container_width=True)
    st.subheader("Compliance Audit Log")
    audits = db.list_audit_log(limit=100)
    if audits:
        st.dataframe(pd.DataFrame(audits), use_container_width=True)

with tabs[8]:
    st.subheader("Self-Learning Skill Library & Skill Discovery")
    c_learn, c_info = st.columns([1, 2])
    if c_learn.button("🧠 Discover, Build & Validate Next Skill"):
        learn_out = MainManagerAgent(ctx).learn_skills(ctx.run_id, max_skills=1)
        st.success(f"Approved {learn_out['approved_count']} new skill(s).")
        st.rerun()

    approved_skills = db.list_skills(approved_only=False)
    if approved_skills:
        st.write("**Skill Registry**")
        st.dataframe(pd.DataFrame([s.model_dump() for s in approved_skills]), use_container_width=True)
    gaps = db.list_skill_gaps()
    if gaps:
        st.write("**Prioritized Skill Gaps (15 Categories)**")
        st.dataframe(pd.DataFrame([g.model_dump() for g in gaps]), use_container_width=True)

with tabs[9]:
    st.subheader("24/7 Cloud Worker, Task Queue & Cost Control")
    cost_ctl = CostController(ctx.config, db)
    spend = cost_ctl.get_spend_status()
    paused_state = db.get_system_state("paused", "false") == "true"

    p1, p2, p3 = st.columns(3)
    p1.metric("Operation Mode", "PAUSED" if paused_state else "ACTIVE")
    p2.metric("Daily Spend", f"${spend['daily_spend_usd']:.4f} / ${spend['max_daily_spend_usd']:.2f}")
    p3.metric("Monthly Spend", f"${spend['monthly_spend_usd']:.4f} / ${spend['max_monthly_spend_usd']:.2f}")

    b1, b2 = st.columns(2)
    if not paused_state and b1.button("⏸️ Pause Operations"):
        db.set_system_state("paused", "true")
        st.rerun()
    if paused_state and b2.button("▶️ Resume Operations"):
        db.set_system_state("paused", "false")
        st.rerun()

    checkpoints = db.list_worker_checkpoints()
    if checkpoints:
        st.write("**Worker Heartbeats & Checkpoints**")
        st.dataframe(pd.DataFrame([c.model_dump() for c in checkpoints]), use_container_width=True)

    qtasks = db.list_queued_tasks(limit=50)
    if qtasks:
        st.write("**Distributed Task Queue**")
        st.dataframe(pd.DataFrame([q.model_dump() for q in qtasks]), use_container_width=True)

    costs = db.list_costs(limit=50)
    if costs:
        st.write("**Cost Ledger**")
        st.dataframe(pd.DataFrame(costs), use_container_width=True)
