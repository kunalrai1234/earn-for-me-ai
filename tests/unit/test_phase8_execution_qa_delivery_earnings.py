"""Phase 8 tests: extended WorkExecution, QualityChecker confidentiality checks, Delivery invoices & 3-tier earnings."""

from __future__ import annotations

from pathlib import Path

import openpyxl

from freelancing_agency.agents.delivery_earnings import DeliveryAndEarningsAgent
from freelancing_agency.agents.quality_checker import QualityCheckerAgent
from freelancing_agency.agents.work_execution import WorkExecutionAgent
from freelancing_agency.config import AgencyConfig
from freelancing_agency.database.schemas import AgentTask, JobPosting, Platform, Project
from freelancing_agency.main import build_context


def _cfg(tmp_path: Path) -> AgencyConfig:
    data_dir = tmp_path / "data"
    return AgencyConfig(
        project_root=Path(__file__).resolve().parents[2],
        data_dir=data_dir,
        db_path=data_dir / "phase8.db",
        deliverables_dir=data_dir / "deliverables",
        browser_profiles_dir=data_dir / "browser_profiles",
        skills_library_dir=data_dir / "skills",
    )


def _seed_job(ctx, plat_id: int, ext_id: str, title: str = "Sample Job") -> int:
    jid, _ = ctx.db.upsert_job(
        JobPosting(
            platform_id=plat_id,
            platform_name="Contra",
            external_job_id=ext_id,
            title=title,
            description="Sample automated task.",
        )
    )
    return jid


def test_work_execution_reports_dashboards_and_workspace_manifest(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    plat_id = ctx.db.upsert_platform(Platform(name="Contra", url="https://contra.com"))
    j1 = _seed_job(ctx, plat_id, "EXT-P8-1", "Monthly Sales Dashboard")
    j2 = _seed_job(ctx, plat_id, "EXT-P8-2", "Executive Analytics Report")

    sales_csv = tmp_path / "sales.csv"
    sales_csv.write_text("Month,Revenue\nJan,1000\nFeb,1500\n", encoding="utf-8")

    # 1. Data visualization / Excel dashboard with embedded chart
    p_dash = ctx.db.create_project(
        Project(
            job_id=j1,
            platform_id=plat_id,
            title="Monthly Sales Dashboard",
            project_type="excel_dashboards",
            budget_usd=150.0,
            net_expected_usd=150.0,
            contract_approved=True,
            input_files=[str(sales_csv)],
        )
    )
    res_dash = WorkExecutionAgent(ctx).handle_task(
        AgentTask(run_id="r8", assigned_agent="WorkExecutionAgent", action="exec", input_data={"project_id": p_dash})
    )
    assert res_dash.payload["success"] is True
    assert res_dash.payload["chart_embedded"] is True
    wb = openpyxl.load_workbook(res_dash.payload["deliverable_path"])
    assert len(wb["Dashboard_Data"]._charts) == 1
    wb.close()
    assert Path(res_dash.payload["deliverable_path"]).with_name("workspace_manifest.json").exists()

    # 2. Structured Word/Document report generation + QA inspection
    p_doc = ctx.db.create_project(
        Project(
            job_id=j2,
            platform_id=plat_id,
            title="Executive Analytics Report",
            project_type="document_formatting",
            budget_usd=80.0,
            net_expected_usd=80.0,
            contract_approved=True,
            input_files=[str(sales_csv)],
        )
    )
    res_doc = WorkExecutionAgent(ctx).handle_task(
        AgentTask(run_id="r8", assigned_agent="WorkExecutionAgent", action="exec", input_data={"project_id": p_doc})
    )
    assert res_doc.payload["success"] is True
    qa_doc = QualityCheckerAgent(ctx).handle_task(
        AgentTask(run_id="r8", assigned_agent="QualityCheckerAgent", action="qa", input_data={"project_id": p_doc})
    )
    assert qa_doc.payload["passed"] is True


def test_quality_checker_confidentiality_leak_and_three_tier_earnings_ledger(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    plat_id = ctx.db.upsert_platform(Platform(name="Contra", url="https://contra.com"))
    j_leak = _seed_job(ctx, plat_id, "EXT-P8-LEAK", "Confidentiality Test")
    j_active = _seed_job(ctx, plat_id, "EXT-P8-ACT", "Active Pipeline Project")
    j_del = _seed_job(ctx, plat_id, "EXT-P8-DEL", "Delivered Unpaid Project")

    # Confidentiality check fails when an API key or SSN leaks into a deliverable
    leaked_csv = tmp_path / "leaked.csv"
    leaked_csv.write_text("User,Secret\nAlice,AIzaSyDUMMYLEAKEDKEY1234567890ABCD\n", encoding="utf-8")
    p_leak = ctx.db.create_project(
        Project(
            job_id=j_leak,
            platform_id=plat_id,
            title="Confidentiality Test",
            project_type="excel_automation",
            budget_usd=100.0,
            net_expected_usd=100.0,
            status="deliverable_ready_for_qa",
            contract_approved=True,
            input_files=[str(leaked_csv)],
            deliverable_path=str(leaked_csv),
        )
    )
    qa_fail = QualityCheckerAgent(ctx).handle_task(
        AgentTask(run_id="r8b", assigned_agent="QualityCheckerAgent", action="qa", input_data={"project_id": p_leak})
    )
    assert qa_fail.payload["passed"] is False
    assert qa_fail.payload["checks"]["confidentiality_clean"] is False

    # Prepare clean project -> deliver awaiting payment -> verify 3-tier separation
    clean_csv = tmp_path / "clean.csv"
    clean_csv.write_text("Customer,Amount\nBob,200\nCarol,300\n", encoding="utf-8")

    p_active = ctx.db.create_project(
        Project(
            job_id=j_active,
            platform_id=plat_id,
            title="Active Pipeline Project",
            project_type="excel_automation",
            budget_usd=200.0,
            platform_fee_usd=20.0,
            net_expected_usd=180.0,
            status="awarded_approved",
            contract_approved=True,
            input_files=[str(clean_csv)],
        )
    )
    p_delivered = ctx.db.create_project(
        Project(
            job_id=j_del,
            platform_id=plat_id,
            title="Delivered Unpaid Project",
            project_type="excel_automation",
            budget_usd=120.0,
            platform_fee_usd=10.0,
            net_expected_usd=110.0,
            status="awarded_approved",
            contract_approved=True,
            input_files=[str(clean_csv)],
        )
    )
    WorkExecutionAgent(ctx).handle_task(
        AgentTask(run_id="r8c", assigned_agent="WorkExecutionAgent", action="exec", input_data={"project_id": p_delivered})
    )
    qa_ok = QualityCheckerAgent(ctx).handle_task(
        AgentTask(run_id="r8c", assigned_agent="QualityCheckerAgent", action="qa", input_data={"project_id": p_delivered})
    )
    assert qa_ok.payload["passed"] is True

    delivery = DeliveryAndEarningsAgent(ctx)
    pkg = delivery.prepare_delivery_package(p_delivered)
    assert pkg["status"] == "awaiting_delivery_approval"
    assert Path(pkg["invoice"]["invoice_path"]).exists()
    assert pkg["invoice"]["payment_status"] == "pending_acceptance"

    ctx.db.update_project(p_delivered, submission_approved=True)
    # Finalize delivery WITHOUT confirmed payment -> shifts from estimated to pending_payments, NOT confirmed earnings!
    delivery.finalize_delivery(
        project_id=p_delivered,
        platform_submission_ref="SUB-CONTRA-01",
        client_accepted=False,
        payment_confirmed=False,
    )
    mid_summary = ctx.db.get_financial_summary()
    assert mid_summary["estimated_revenue_usd"] == 280.0  # p_active ($180) + p_leak ($100 in correction)
    assert mid_summary["pending_payments_usd"] == 110.0
    assert mid_summary["confirmed_earnings_usd"] == 0.0

    # Now confirm platform payout -> moves strictly into confirmed_earnings_usd!
    delivery.finalize_delivery(
        project_id=p_delivered,
        platform_submission_ref="SUB-CONTRA-01",
        client_accepted=True,
        payment_confirmed=True,
        payment_confirmation_id="PAY-CONTRA-9001",
    )
    final_summary = ctx.db.get_financial_summary()
    assert final_summary["estimated_revenue_usd"] == 280.0
    assert final_summary["pending_payments_usd"] == 0.0
    assert final_summary["confirmed_earnings_usd"] == 120.0
    assert final_summary["net_earnings_usd"] == 110.0
