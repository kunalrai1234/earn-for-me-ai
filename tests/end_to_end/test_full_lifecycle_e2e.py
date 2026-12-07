"""End-to-end tests: START EARNING -> proposals -> auto-learn skill -> work + QA correction loop -> delivery & earnings."""

from __future__ import annotations

from pathlib import Path
import openpyxl
import pymupdf
import pytest

from freelancing_agency.agents.account_agent import AccountManagementAgent
from freelancing_agency.agents.base import AgentContext
from freelancing_agency.agents.delivery_earnings import DeliveryAndEarningsAgent
from freelancing_agency.config import AgencyConfig
from freelancing_agency.database.repositories import DatabaseManager
from freelancing_agency.database.schemas import Milestone, Project
from freelancing_agency.integrations.gemini import GeminiClient
from freelancing_agency.orchestrator.manager import MainManagerAgent
from freelancing_agency.security import ApprovalRequiredError, SecretStore


@pytest.fixture
def ctx(tmp_path: Path) -> AgentContext:
    cfg = AgencyConfig(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        db_path=tmp_path / "data" / "e2e.db",
        deliverables_dir=tmp_path / "data" / "deliverables",
        browser_profiles_dir=tmp_path / "data" / "browser_profiles",
        skills_library_dir=tmp_path / "skills_lib",
        retry_base_delay_seconds=0.01,
    )
    db = DatabaseManager(cfg.db_path)
    secrets = SecretStore(service_name="test_e2e_agency")
    gemini = GeminiClient(secret_store=secrets)
    return AgentContext(config=cfg, db=db, gemini=gemini, secrets=secrets, run_id="e2e_run_01")


def test_full_end_to_end_freelancing_and_self_learning_lifecycle(ctx: AgentContext, tmp_path: Path) -> None:
    AccountManagementAgent(ctx).ensure_profile(
        {
            "full_name": "Alex Rivera",
            "headline": "Excel, PDF & Data Analysis Specialist",
            "bio": "Data cleaning, OpenPyXL, Pandas, PyMuPDF.",
            "skills": ["Excel", "Pandas", "OpenPyXL", "Data Cleaning", "PDF Conversion", "PyMuPDF", "Web Research", "Data Entry"],
            "hourly_rate_usd": 25.0,
            "experience_years": 4.0,
            "portfolio_items": [{"title": "Sales CSV Cleanup", "summary": "Cleaned 10k rows"}],
            "verified_real_identity": True,
        }
    )

    mgr = MainManagerAgent(ctx)
    start_summary = mgr.start_earning(include_sandbox_samples=True)
    assert start_summary["daily_report"]["shortlisted_jobs"] >= 2

    pending = ctx.db.list_proposals(approval_status="pending")
    assert len(pending) >= 2
    ctx.db.set_proposal_approval(int(pending[0]["id"]), True)
    ctx.db.mark_proposal_submitted(int(pending[0]["id"]), "CONTRA-BID-5501")

    job = ctx.db.list_verified_jobs(shortlisted_only=True)[0]

    # 1. Excel project triggering QA correction loop
    messy_csv = tmp_path / "messy.csv"
    messy_csv.write_text("Customer,Notes,Amount\nAlice,,100\nBob,,200\nBob,,200\nCarol,VIP,300\n", encoding="utf-8")
    p1 = ctx.db.create_project(
        Project(
            job_id=int(job["id"]),
            platform_id=int(job["platform_id"]),
            title="Excel Cleanup",
            project_type="excel_automation",
            budget_usd=150.0,
            platform_fee_usd=15.0,
            net_expected_usd=135.0,
            status="awarded_approved",
            input_files=[str(messy_csv)],
            contract_approved=True,
        )
    )
    r1 = mgr.execute_project_with_qa_loop(ctx.run_id, p1)
    assert r1["success"] is True
    assert r1["correction_loops_used"] >= 1
    wb = openpyxl.load_workbook(ctx.db.get_project(p1).deliverable_path, data_only=False)
    assert "Summary_Metrics" in wb.sheetnames
    wb.close()

    # 2. PDF conversion project
    pdf_path = tmp_path / "invoice.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Vendor: Mercer\nInvoice #: INV-10\nDate: 2026-04-01\nTotal Amount: $250.00")
    doc.save(str(pdf_path))
    doc.close()
    p2 = ctx.db.create_project(
        Project(
            job_id=int(job["id"]),
            platform_id=int(job["platform_id"]),
            title="PDF Extraction",
            project_type="pdf_to_excel",
            budget_usd=100.0,
            platform_fee_usd=10.0,
            net_expected_usd=90.0,
            status="awarded_approved",
            input_files=[str(pdf_path)],
            contract_approved=True,
        )
    )
    assert mgr.execute_project_with_qa_loop(ctx.run_id, p2)["success"] is True

    # 3. Dynamic Skill Auto-Learning project (data_analysis not yet built)
    kpi_csv = tmp_path / "kpi.csv"
    kpi_csv.write_text("Region,Sales\nNorth,500\nSouth,700\n", encoding="utf-8")
    p3 = ctx.db.create_project(
        Project(
            job_id=int(job["id"]),
            platform_id=int(job["platform_id"]),
            title="KPI Statistical Analysis",
            project_type="data_analysis",
            budget_usd=120.0,
            platform_fee_usd=12.0,
            net_expected_usd=108.0,
            status="awarded_approved",
            input_files=[str(kpi_csv)],
            contract_approved=True,
        )
    )
    r3 = mgr.execute_project_with_qa_loop(ctx.run_id, p3)
    assert r3["success"] is True
    assert r3["auto_learned_skill"] is True

    # 4. Delivery approval gate + milestone + confirmed net earnings
    ctx.db.create_milestone(
        Milestone(project_id=p1, title="Final Delivery", due_at="2026-12-20T00:00:00+00:00", amount_usd=150.0)
    )
    delivery = DeliveryAndEarningsAgent(ctx)
    with pytest.raises(ApprovalRequiredError):
        delivery.finalize_delivery(project_id=p1, platform_submission_ref="SUB-1")

    ctx.db.update_project(p1, submission_approved=True)
    fin = delivery.finalize_delivery(
        project_id=p1,
        platform_submission_ref="CONTRA-DEL-1",
        client_accepted=True,
        payment_confirmed=True,
        payment_confirmation_id="PAY-1",
    )
    assert fin["status"] == "completed"
    delivery.record_expense(amount_usd=5.0, description="API usage", project_id=p1)
    assert ctx.db.get_financial_summary()["net_earnings_usd"] == 130.0
