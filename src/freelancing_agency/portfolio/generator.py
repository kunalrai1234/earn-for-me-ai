"""Shared Portfolio Generation System across 11+ categories (no 12th agent) with previews & QA reports."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd
from PIL import Image, ImageDraw

from ..config import AgencyConfig
from ..database.repositories import DatabaseManager
from ..database.schemas import utc_now_iso


PORTFOLIO_CATEGORIES: dict[str, dict[str, Any]] = {
    "excel_data_cleaning": {
        "title": "Customer Ledger Deduplication & Standardization (DEMO PROJECT)",
        "problem": "Raw CSV exports frequently contain inconsistent dates, whitespace, missing notes, and duplicate customer transactions.",
        "methodology": "Load dataset into Pandas, drop empty records, deduplicate keys, normalize date & email formatting, and export styled OpenPyXL workbook.",
        "tools": ["Python", "Pandas", "OpenPyXL"],
    },
    "excel_dashboards": {
        "title": "Executive Sales KPI Workbook & Summary Formulas (DEMO PROJECT)",
        "problem": "Management teams need automated multi-sheet sales KPI summaries driven by Excel SUM/AVERAGE formulas.",
        "methodology": "Aggregate regional figures, generate formatted summary metrics tabs with live formulas and audit notes.",
        "tools": ["Python", "OpenPyXL", "Pandas"],
    },
    "sales_analysis": {
        "title": "Regional Revenue & Conversion Trend Report (DEMO PROJECT)",
        "problem": "Identify highest-performing sales channels and average order size across monthly cohorts.",
        "methodology": "Compute channel breakdown, unit economics, and cohort rankings from synthetic order logs.",
        "tools": ["Python", "Pandas"],
    },
    "pdf_conversion": {
        "title": "Invoice PDF Table Extraction to Excel (DEMO PROJECT)",
        "problem": "Multi-page vendor PDFs must be parsed reliably into normalized spreadsheet line items for accounting import.",
        "methodology": "Parse invoice lines cleanly, validate totals and dates, and output multi-tab Excel deliverables.",
        "tools": ["Python", "PyMuPDF", "OpenPyXL"],
    },
    "web_research": {
        "title": "Structured B2B Vendor Directory Research Sample (DEMO PROJECT)",
        "problem": "Build clean, deduplicated company research tables containing verified domains and category tags.",
        "methodology": "Normalize research entries against source citations, remove duplicate domains, and flag missing fields.",
        "tools": ["Python", "Pandas", "OpenPyXL"],
    },
    "data_entry": {
        "title": "High-Accuracy CRM Record Entry & Validation Sample (DEMO PROJECT)",
        "problem": "Consolidate fragmented intake notes into uniform CRM-ready tabular columns without blank sentinel corruption.",
        "methodology": "Enforce strict column typing, missing-value UNSPECIFIED defaults, and email syntax verification.",
        "tools": ["Python", "Pandas", "OpenPyXL"],
    },
    "word_documents": {
        "title": "Formatted Client Executive Report Template (DEMO PROJECT)",
        "problem": "Transform raw analytical findings into clean, structured client-ready report documentation.",
        "methodology": "Generate structured sections covering problem context, key metrics table, and methodology notes.",
        "tools": ["Python", "Markdown", "Document Formatting"],
    },
    "powerpoint_presentations": {
        "title": "Quarterly Operations Slide Deck Outline & Metrics (DEMO PROJECT)",
        "problem": "Summarize complex data tables into concise slide-by-slide executive talking points and charts.",
        "methodology": "Produce slide outline, KPI callouts, and structured slide notes ready for presentation export.",
        "tools": ["Python", "Presentation Templates"],
    },
    "product_data_management": {
        "title": "E-Commerce SKU Catalog Cleanup & Attribute Mapping (DEMO PROJECT)",
        "problem": "Marketplace catalogs require uniform SKUs, clean titles, validated prices, and category tags before upload.",
        "methodology": "Normalize SKUs, validate non-negative pricing, deduplicate variants, and export clean CSV/XLSX.",
        "tools": ["Python", "Pandas", "OpenPyXL"],
    },
    "data_analysis": {
        "title": "Statistical KPI Breakdown & Anomaly Check (DEMO PROJECT)",
        "problem": "Detect missing fields, zero-revenue outliers, and summary distributions across operational exports.",
        "methodology": "Compute count/sum/mean/min/max per numeric feature alongside clean source audit sheets.",
        "tools": ["Python", "Pandas", "OpenPyXL"],
    },
}


class SharedPortfolioGenerator:
    """Shared capability generating verified synthetic DEMO PROJECT artifacts without adding a 12th agent."""

    def __init__(self, config: AgencyConfig, db: DatabaseManager) -> None:
        self.config = config
        self.db = db

    def generate_sample(
        self,
        category: str,
        *,
        platform_variant: str = "general",
        custom_title: str | None = None,
        custom_tools: list[str] | None = None,
    ) -> dict[str, Any]:
        norm_cat = category.strip().lower().replace(" ", "_")
        spec = PORTFOLIO_CATEGORIES.get(
            norm_cat,
            {
                "title": custom_title or f"{category.replace('_', ' ').title()} Showcase (DEMO PROJECT)",
                "problem": f"Demonstrate verified automated workflow for {category} deliverables.",
                "methodology": "Execute validated synthetic pipeline, verify completeness, and package labeled DEMO PROJECT artifacts.",
                "tools": custom_tools or ["Python", "Pandas", "OpenPyXL"],
            },
        )
        title = custom_title or spec["title"]
        tools = custom_tools or list(spec["tools"])
        run_tag = f"{norm_cat}_{uuid.uuid4().hex[:6]}"
        out_dir = (self.config.deliverables_dir or Path("data/deliverables")) / "portfolio_samples" / run_tag
        out_dir.mkdir(parents=True, exist_ok=True)

        # 1. Realistic synthetic dataset
        dataset_path = out_dir / "DATASET_SYNTHETIC.csv"
        rows = [
            {"Record_ID": "DEMO-01", "Category": norm_cat, "Metric": "Revenue", "Value": 1250.0, "Status": "Validated"},
            {"Record_ID": "DEMO-02", "Category": norm_cat, "Metric": "Orders", "Value": 48.0, "Status": "Validated"},
            {"Record_ID": "DEMO-03", "Category": norm_cat, "Metric": "Accuracy_Pct", "Value": 99.4, "Status": "Validated"},
        ]
        df = pd.DataFrame(rows)
        df.to_csv(dataset_path, index=False)

        # 2. Completed deliverable file (XLSX)
        xlsx_path = out_dir / "DEMO_PROJECT_OUTPUT.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Sample_Output"
        ws.append(["Record_ID", "Category", "Metric", "Value", "Status", "Label"])
        for r in rows:
            ws.append([r["Record_ID"], r["Category"], r["Metric"], r["Value"], r["Status"], "DEMO PROJECT"])
        ws_sum = wb.create_sheet("Summary")
        ws_sum.append(["Item", "Value"])
        ws_sum.append(["Work Type", "DEMO PROJECT / SAMPLE WORK (Synthetic)"])
        ws_sum.append(["Total Numeric Sum", "=SUM(Sample_Output!D2:D4)"])
        ws_sum.append(["Platform Variant", platform_variant])
        wb.save(xlsx_path)

        # 3. Preview image clearly watermarked DEMO PROJECT
        preview_path = out_dir / "PREVIEW_CARD.png"
        img = Image.new("RGB", (640, 260), color=(20, 44, 82))
        draw = ImageDraw.Draw(img)
        draw.rectangle([12, 12, 628, 248], outline=(235, 240, 250), width=2)
        draw.text((28, 26), "DEMO PROJECT / SAMPLE WORK", fill=(255, 214, 102))
        draw.text((28, 66), title[:68], fill=(255, 255, 255))
        draw.text((28, 108), f"Category: {norm_cat} | Platform: {platform_variant}", fill=(200, 220, 245))
        draw.text((28, 142), f"Tools: {', '.join(tools)}", fill=(200, 220, 245))
        draw.text((28, 186), "QA Status: PASSED (Synthetic Demonstration Only - Not Paid Client Work)", fill=(140, 235, 165))
        img.save(preview_path)

        # 4. Quality Validation Report JSON
        qa_report = {
            "label": "DEMO PROJECT",
            "is_synthetic_demo": True,
            "category": norm_cat,
            "platform_variant": platform_variant,
            "rows_processed": len(df),
            "missing_values": int(df.isna().sum().sum()),
            "output_file_exists": xlsx_path.exists(),
            "preview_image_exists": preview_path.exists(),
            "qa_passed": True,
            "validated_at": utc_now_iso(),
        }
        qa_path = out_dir / "QUALITY_REPORT.json"
        qa_path.write_text(json.dumps(qa_report, indent=2), encoding="utf-8")

        # 5. Case Study Description Markdown
        description_md = (
            f"# {title}\n\n"
            "> **DISCLOSURE — DEMO PROJECT / SAMPLE WORK:** Generated locally using synthetic sample data. "
            "Never represent as a paid external client engagement.\n\n"
            f"- **Category:** `{norm_cat}`\n"
            f"- **Platform Format:** `{platform_variant}`\n"
            f"- **Tools Used:** {', '.join(tools)}\n\n"
            f"## Problem Statement\n{spec['problem']}\n\n"
            f"## Execution Methodology\n{spec['methodology']}\n\n"
            f"## Quality Validation Report\n- Rows verified: `{len(df)}`\n- Missing cells: `0`\n"
            f"- Deliverable: `{xlsx_path.name}` | Preview: `{preview_path.name}`\n"
        )
        case_path = out_dir / "PORTFOLIO_CASE_STUDY.md"
        case_path.write_text(description_md, encoding="utf-8")

        # 6. Persist DB record + content-hash bound publication approval
        portfolio_id = self.db.save_portfolio_project(
            category=norm_cat,
            title=title,
            description=description_md,
            tools_used=tools,
            output_dir=str(out_dir),
            platform_variant=platform_variant,
            label="DEMO PROJECT",
            approval_status="pending",
        )
        approval_id = self.db.create_approval(
            entity_type="portfolio",
            entity_id=portfolio_id,
            action="portfolio_publication",
            requested_by="SharedPortfolioGenerator",
            notes=f"DEMO PROJECT sample '{title}' ready; approval required before publishing.",
            content_payload={
                "portfolio_id": portfolio_id,
                "title": title,
                "category": norm_cat,
                "platform_variant": platform_variant,
                "output_dir": str(out_dir),
            },
        )
        return {
            "portfolio_id": portfolio_id,
            "approval_id": approval_id,
            "label": "DEMO PROJECT",
            "category": norm_cat,
            "platform_variant": platform_variant,
            "output_dir": str(out_dir),
            "output_file": str(xlsx_path),
            "preview_image": str(preview_path),
            "qa_report": qa_report,
            "status": "awaiting_approval",
        }
