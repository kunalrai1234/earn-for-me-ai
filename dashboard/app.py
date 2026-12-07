"""Standalone Local Windows Control Center (15 Sections, First-Time Setup Wizard & NL Command Centre)."""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from freelancing_agency.agents.account_agent import AccountManagementAgent  # noqa: E402
from freelancing_agency.agents.base import AgentContext  # noqa: E402
from freelancing_agency.agents.delivery_earnings import DeliveryAndEarningsAgent  # noqa: E402
from freelancing_agency.config import ALL_15_CATEGORIES, AgencyConfig  # noqa: E402
from freelancing_agency.cost_control import CostController  # noqa: E402
from freelancing_agency.database.repositories import DatabaseManager  # noqa: E402
from freelancing_agency.integrations.gemini import GeminiClient  # noqa: E402
from freelancing_agency.local_agent.windows_startup import register_windows_startup  # noqa: E402
from freelancing_agency.orchestrator.manager import MainManagerAgent  # noqa: E402
from freelancing_agency.security import SecretStore  # noqa: E402


st.set_page_config(
    page_title="AI Freelancing Agency — Local Control Center",
    page_icon="💼",
    layout="wide",
)


def load_saved_settings(db: DatabaseManager) -> dict[str, Any]:
    raw = db.get_system_state("agency_settings_json", "{}") or "{}"
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}


def get_context(browser_enabled: bool, settings: dict[str, Any] | None = None) -> AgentContext:
    cfg = AgencyConfig.from_env(ROOT_DIR)
    cfg.browser_automation_enabled = browser_enabled
    if settings:
        if settings.get("max_daily_spend_usd") is not None:
            cfg.max_daily_spend_usd = float(settings["max_daily_spend_usd"])
        if settings.get("max_monthly_spend_usd") is not None:
            cfg.max_monthly_spend_usd = float(settings["max_monthly_spend_usd"])
        if settings.get("target_categories"):
            cfg.target_categories = list(settings["target_categories"])
        if settings.get("smtp_host"):
            cfg.smtp_host = str(settings["smtp_host"])
        if settings.get("alert_email_to"):
            cfg.alert_email_to = str(settings["alert_email_to"])
        if settings.get("telegram_allowed_user_ids"):
            cfg.telegram_allowed_user_ids = [
                u.strip() for u in str(settings["telegram_allowed_user_ids"]).split(",") if u.strip()
            ]

    db = DatabaseManager(cfg.db_path, database_url=cfg.database_url)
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


base_ctx = get_context(False)
saved_settings = load_saved_settings(base_ctx.db)
browser_enabled = st.sidebar.checkbox(
    "Enable Permitted Browser Automation",
    value=bool(saved_settings.get("browser_automation_enabled", False)),
)
include_sandbox = st.sidebar.checkbox("Include Labeled Sandbox Sample Jobs", value=False)
ctx = get_context(browser_enabled, saved_settings)
db = ctx.db
mgr = MainManagerAgent(ctx)
agency_status = mgr.get_agency_status()

SECTIONS = [
    "Overview",
    "AI Agents",
    "Job Discovery",
    "Proposals",
    "Client Messages",
    "Platform Accounts",
    "Profile Management",
    "Portfolio",
    "Skill Development",
    "Active Projects",
    "Completed Projects",
    "Earnings",
    "Approvals",
    "Settings",
    "Activity Logs",
]

st.sidebar.title("AI Freelancing Agency")
st.sidebar.write(f"**Status:** `{agency_status.upper()}`")
st.sidebar.write(f"**Gemini API:** {'Connected' if ctx.gemini.is_live_available() else 'Offline Fallback'}")
active_section = st.sidebar.radio("Navigation", SECTIONS)

# Shared Queries (real SQLite state only; zero fabricated stats)
platforms = db.list_platforms()
accounts = db.list_approved_accounts()
all_jobs = db.list_jobs()
verified_jobs = db.list_verified_jobs(shortlisted_only=False)
shortlisted_jobs = db.list_verified_jobs(shortlisted_only=True)
pending_proposals = db.list_proposals(approval_status="pending")
submitted_proposals = db.list_proposals(status="submitted")
client_messages = db.list_client_messages()
all_projects = db.list_projects()
active_projects = [p for p in all_projects if p.status != "completed"]
completed_projects = [p for p in all_projects if p.status == "completed"]
all_skills = db.list_skills(approved_only=False)
approved_skills = [s for s in all_skills if s.validation_status == "passed" and s.maturity_level >= 4]
developing_skills = [s for s in all_skills if s.validation_status != "passed" or s.maturity_level < 4]
portfolio_items = db.list_portfolio_projects()
financials = db.get_financial_summary()
pending_approvals = db.list_approvals(status="pending")

if "chat_history" not in st.session_state:
    st.session_state["chat_history"] = []

# Global Header Controls
st.title("AI Freelancing Agency — Standalone Local Control Center")
c_start, c_pause, c_resume, c_stop = st.columns(4)
if c_start.button("START EARNING", type="primary", use_container_width=True):
    out = mgr.execute_command("START EARNING", include_sandbox_samples=include_sandbox)
    st.success(f"START EARNING completed (run_id={out.get('run_id')}).")
    st.rerun()
if c_pause.button("PAUSE", use_container_width=True):
    mgr.execute_command("PAUSE")
    st.rerun()
if c_resume.button("RESUME", use_container_width=True):
    mgr.execute_command("RESUME")
    st.rerun()
if c_stop.button("STOP", use_container_width=True):
    mgr.execute_command("STOP EARNING")
    st.rerun()

if active_section == "Overview":
    if db.get_user_profile() is None:
        st.warning("First-Time Setup incomplete: open **Profile Management** or **Settings** to save your truthful profile and credentials.")

    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("Agency Status", agency_status.upper())
    m2.metric("Platforms Connected", len(accounts))
    m3.metric("Verified / Shortlisted", f"{len(verified_jobs)} / {len(shortlisted_jobs)}")
    m4.metric("Pending Proposals", len(pending_proposals))
    m5.metric("Active / Completed", f"{len(active_projects)} / {len(completed_projects)}")
    m6.metric("Net Earnings ($)", f"${financials['net_earnings_usd']:,.2f}")

    m7, m8, m9, m10, m11, m12 = st.columns(6)
    m7.metric("New/Total Jobs", len(all_jobs))
    m8.metric("Submitted Bids", len(submitted_proposals))
    m9.metric("Client Replies", len(client_messages))
    m10.metric("Portfolio Samples", len(portfolio_items))
    m11.metric("Approved Skills (L4/5)", len(approved_skills))
    m12.metric("Gross / Fees ($)", f"${financials['confirmed_earnings_usd']:,.0f} / ${financials['platform_fees_usd']:,.0f}")

    st.subheader("Natural Language Command Centre (Hindi / Hinglish / English)")
    st.caption(
        "Examples: `Start earning.` | `Mere liye jobs dhundo.` | `Meri profiles update karo.` | "
        "`Naya skill develop karo.` | `Mere portfolio ke liye examples banao.` | `Mere pending projects complete karo.` | `Show my earnings.`"
    )
    nl_input = st.text_input("Type a command for Main Manager Agent", key="nl_cmd_input")
    if st.button("Send Command") and nl_input.strip():
        try:
            canonical = mgr.parse_command(nl_input)
            res = mgr.execute_command(nl_input, include_sandbox_samples=include_sandbox)
            st.session_state["chat_history"].insert(0, {"input": nl_input, "canonical": canonical, "result": res})
            st.success(f"Executed `{canonical}`")
        except ValueError as exc:
            st.error(str(exc))

    for item in st.session_state["chat_history"][:5]:
        with st.expander(f"Command: {item['input']} -> {item['canonical']}", expanded=True):
            st.json(item["result"])

elif active_section == "AI Agents":
    st.subheader("11-Agent Health & Activity")
    hc = mgr.health_check()
    st.json(hc)
    recent = db.list_task_history(limit=30)
    if recent:
        st.dataframe(pd.DataFrame(recent), use_container_width=True)

elif active_section == "Job Discovery":
    st.subheader("Job Discovery & Platform Verification")
    if st.button("Run Job Discovery Now"):
        res = mgr.execute_command("FIND JOBS", include_sandbox_samples=include_sandbox)
        st.success(res["job_hunter"]["message"])
        st.rerun()
    if shortlisted_jobs:
        st.write("**Shortlisted Jobs**")
        st.dataframe(pd.DataFrame(shortlisted_jobs), use_container_width=True)
    if verified_jobs:
        st.write("**All Verified Jobs**")
        st.dataframe(pd.DataFrame(verified_jobs), use_container_width=True)

elif active_section == "Proposals":
    st.subheader("Proposals Pending Approval & Submitted Applications")
    for prop in pending_proposals:
        with st.expander(f"Proposal #{prop['id']} — {prop['job_title']} (${prop['bid_amount_usd']:.2f})", expanded=True):
            st.text_area("Cover Letter", value=prop["cover_letter"], height=160, key=f"p_{prop['id']}", disabled=True)
            c1, c2 = st.columns(2)
            if c1.button("Approve Proposal", key=f"ap_{prop['id']}"):
                db.set_proposal_approval(int(prop["id"]), True)
                st.rerun()
            if c2.button("Reject Proposal", key=f"rp_{prop['id']}"):
                db.set_proposal_approval(int(prop["id"]), False)
                st.rerun()
    if submitted_proposals:
        st.write("**Confirmed Submitted Applications**")
        st.dataframe(pd.DataFrame(submitted_proposals), use_container_width=True)

elif active_section == "Client Messages":
    st.subheader("Client Replies & Draft Responses")
    if client_messages:
        for msg in client_messages:
            with st.expander(f"Message #{msg['id']} | {msg['job_title']} | {msg['approval_status']}"):
                st.info(msg["body"])
                edited = st.text_area("Draft Reply", value=msg["draft_reply"], key=f"cm_{msg['id']}")
                c1, c2 = st.columns(2)
                if c1.button("Approve Reply", key=f"ac_{msg['id']}"):
                    db.set_message_reply_approval(int(msg["id"]), True, edited)
                    st.rerun()
                if c2.button("Reject Reply", key=f"rc_{msg['id']}"):
                    db.set_message_reply_approval(int(msg["id"]), False)
                    st.rerun()
    else:
        st.info("No client messages recorded yet.")

elif active_section == "Platform Accounts":
    st.subheader("Verified Platforms & Authorized Accounts")
    if platforms:
        st.dataframe(pd.DataFrame([p.model_dump() for p in platforms]), use_container_width=True)
    if accounts:
        st.dataframe(pd.DataFrame([a.model_dump() for a in accounts]), use_container_width=True)

elif active_section == "Profile Management":
    st.subheader("First-Time Setup Wizard & Truthful Profile Management")
    cur = db.get_user_profile()
    with st.form("wizard_profile_form"):
        full_name = st.text_input("Full Name (Real Identity)", value=cur.full_name if cur else "")
        headline = st.text_input("Professional Headline", value=cur.headline if cur else "")
        bio = st.text_area("Truthful Professional Bio", value=cur.bio if cur else "")
        skills_csv = st.text_input(
            "Genuine Skills (comma-separated)",
            value=", ".join(cur.skills) if cur else "Excel, Pandas, OpenPyXL, Data Cleaning, PyMuPDF, PDF Conversion, Web Research, Data Entry",
        )
        certs_csv = st.text_input("Real Certifications (comma-separated)", value=", ".join(cur.certifications) if cur else "")
        hourly_rate = st.number_input("Hourly Rate (USD)", min_value=5.0, value=float(cur.hourly_rate_usd if cur else 25.0))
        exp_years = st.number_input("Real Years of Experience", min_value=0.0, value=float(cur.experience_years if cur else 2.0))
        portfolio_json = st.text_area("Verified Portfolio JSON", value=json.dumps(cur.portfolio_items if cur else [], indent=2))
        if st.form_submit_button("Save Truthful Profile"):
            AccountManagementAgent(ctx).ensure_profile(
                {
                    "full_name": full_name.strip(),
                    "headline": headline.strip(),
                    "bio": bio.strip(),
                    "skills": [s.strip() for s in skills_csv.split(",") if s.strip()],
                    "certifications": [c.strip() for c in certs_csv.split(",") if c.strip()],
                    "hourly_rate_usd": hourly_rate,
                    "experience_years": exp_years,
                    "portfolio_items": json.loads(portfolio_json or "[]"),
                    "verified_real_identity": True,
                }
            )
            st.success("Truthful central UserProfile saved.")
            st.rerun()

elif active_section == "Portfolio":
    st.subheader("Portfolio Samples (Clearly Labeled DEMO PROJECT / SAMPLE WORK)")
    if st.button("Build Demo Portfolio for Approved Skills"):
        out = mgr.execute_command("BUILD NEW PORTFOLIO")
        st.success(f"Queued {out['generated_demos']} demo portfolio item(s) for approval.")
        st.rerun()
    if portfolio_items:
        st.dataframe(pd.DataFrame(portfolio_items), use_container_width=True)
    else:
        st.info("No demo portfolio samples created yet.")

elif active_section == "Skill Development":
    st.subheader("Self-Learning Skill Library, Roadmap & Development Report")
    c1, c2, c3 = st.columns(3)
    if c1.button("Discover New Services"):
        mgr.execute_command("DISCOVER NEW SERVICES")
        st.rerun()
    if c2.button("Develop Next Skill"):
        out = mgr.execute_command("DEVELOP NEW SKILLS", max_skills=1, force=True)
        st.info(f"Skill learning outcome: approved={out.get('approved_count', 0)}")
        st.rerun()
    if c3.button("Generate Skill Report"):
        rep = mgr.execute_command("GENERATE SKILL DEVELOPMENT REPORT")
        st.markdown(rep["report_markdown"])

    st.write(f"**Approved Skills (Level 4/5): {len(approved_skills)} | Under Development: {len(developing_skills)}**")
    if all_skills:
        st.dataframe(pd.DataFrame([s.model_dump() for s in all_skills]), use_container_width=True)
    gaps = db.list_skill_gaps()
    if gaps:
        st.write("**Skill Roadmap (Prioritized Gaps)**")
        st.dataframe(pd.DataFrame([g.model_dump() for g in gaps]), use_container_width=True)

elif active_section == "Active Projects":
    st.subheader("Active Projects")
    for proj in active_projects:
        with st.expander(f"Project #{proj.id}: {proj.title} [{proj.status}]", expanded=True):
            c1, c2, c3 = st.columns(3)
            if not proj.contract_approved and c1.button("Approve Contract", key=f"ca_{proj.id}"):
                db.update_project(int(proj.id), contract_approved=True, status="awarded_approved")
                st.rerun()
            if proj.contract_approved and proj.input_files and c2.button("Execute + QA", key=f"ex_{proj.id}"):
                mgr.execute_project_with_qa_loop(ctx.run_id, int(proj.id))
                st.rerun()
            if not proj.submission_approved and proj.deliverable_path and c3.button("Approve Submission", key=f"sa_{proj.id}"):
                db.update_project(int(proj.id), submission_approved=True)
                st.rerun()
            if proj.submission_approved:
                sref = st.text_input("Platform Submission Confirmation ID", key=f"sr_{proj.id}")
                pref = st.text_input("Platform Payment Confirmation ID (optional)", key=f"pr_{proj.id}")
                if st.button("Confirm Delivery", key=f"fd_{proj.id}") and sref.strip():
                    DeliveryAndEarningsAgent(ctx).finalize_delivery(
                        project_id=int(proj.id),
                        platform_submission_ref=sref.strip(),
                        client_accepted=True,
                        payment_confirmed=bool(pref.strip()),
                        payment_confirmation_id=pref.strip() or None,
                    )
                    st.rerun()

elif active_section == "Completed Projects":
    st.subheader("Completed Projects")
    if completed_projects:
        st.dataframe(pd.DataFrame([p.model_dump() for p in completed_projects]), use_container_width=True)
    else:
        st.info("No completed projects yet.")

elif active_section == "Earnings":
    st.subheader("Confirmed Earnings, Fees, Expenses & Net Earnings")
    st.json(financials)
    txs = db.list_transactions()
    if txs:
        st.dataframe(pd.DataFrame(txs), use_container_width=True)
    for rep in db.list_daily_reports(limit=10):
        with st.expander(f"Daily Report {rep['report_date']} ({rep['run_id']})"):
            st.markdown(rep["report_markdown"])

elif active_section == "Approvals":
    st.subheader("Centralized Approval Queue (Profile, Portfolio, Bids, Commitments, Deliverables)")
    if pending_approvals:
        for app_row in pending_approvals:
            with st.expander(f"Approval #{app_row['id']}: {app_row['entity_type']} -> {app_row['action']}", expanded=True):
                st.write(app_row["notes"])
                c1, c2 = st.columns(2)
                if c1.button("Approve", key=f"gen_app_{app_row['id']}"):
                    mgr.resolve_approval(int(app_row["id"]), approved=True)
                    st.rerun()
                if c2.button("Reject", key=f"gen_rej_{app_row['id']}"):
                    mgr.resolve_approval(int(app_row["id"]), approved=False)
                    st.rerun()
    else:
        st.info("No generic approvals pending (also check Proposals & Active Projects tabs).")

elif active_section == "Settings":
    st.subheader("System Settings, Credentials (Windows Keyring) & Startup")
    with st.form("settings_form"):
        cats = st.multiselect(
            "Preferred Work Categories",
            options=ALL_15_CATEGORIES,
            default=saved_settings.get("target_categories", ALL_15_CATEGORIES[:6]),
        )
        max_daily = st.number_input("Max Daily API/Cloud Spend (USD)", min_value=0.1, value=float(saved_settings.get("max_daily_spend_usd", 2.0)))
        max_monthly = st.number_input("Max Monthly Spend (USD)", min_value=1.0, value=float(saved_settings.get("max_monthly_spend_usd", 25.0)))
        tg_users = st.text_input("Authorized Telegram User IDs (comma-separated)", value=saved_settings.get("telegram_allowed_user_ids", ""))
        smtp_host = st.text_input("SMTP Host (optional)", value=saved_settings.get("smtp_host", ""))
        alert_email = st.text_input("Alert Email To (optional)", value=saved_settings.get("alert_email_to", ""))
        win_startup = st.checkbox(
            "Launch AI Freelancing Agency when Windows starts (Standby Mode)",
            value=bool(saved_settings.get("launch_on_windows_startup", False)),
        )
        auto_earn_boot = st.checkbox(
            "Automatically activate START EARNING on boot (unchecked = safe standby)",
            value=bool(saved_settings.get("auto_start_earning_on_boot", False)),
        )
        gemini_key_input = st.text_input("Update Gemini API Key (stored in Windows Credential Manager)", type="password")
        tg_token_input = st.text_input("Update Telegram Bot Token (stored in Windows Credential Manager)", type="password")
        if st.form_submit_button("Save Settings Securely"):
            new_settings = {
                "target_categories": cats,
                "max_daily_spend_usd": max_daily,
                "max_monthly_spend_usd": max_monthly,
                "telegram_allowed_user_ids": tg_users,
                "smtp_host": smtp_host,
                "alert_email_to": alert_email,
                "launch_on_windows_startup": win_startup,
                "auto_start_earning_on_boot": auto_earn_boot,
                "browser_automation_enabled": browser_enabled,
            }
            db.set_system_state("agency_settings_json", json.dumps(new_settings))
            if gemini_key_input.strip():
                ctx.secrets.set_secret("gemini_api_key", gemini_key_input.strip())
            if tg_token_input.strip():
                ctx.secrets.set_secret("telegram_bot_token", tg_token_input.strip())
            if win_startup:
                register_windows_startup(ROOT_DIR)
            st.success("Settings saved securely (secrets stored in OS keyring only, never plaintext).")
            st.rerun()

elif active_section == "Activity Logs":
    st.subheader("Persistent Task History, Inter-Agent Messages & Audit Logs")
    tasks = db.list_task_history(limit=100)
    if tasks:
        st.dataframe(pd.DataFrame(tasks), use_container_width=True)
    msgs = db.list_agent_messages(limit=100)
    if msgs:
        st.dataframe(pd.DataFrame(msgs), use_container_width=True)
    audits = db.list_audit_log(limit=100)
    if audits:
        st.dataframe(pd.DataFrame(audits), use_container_width=True)
