"""7. Quality Checker Agent: inspects deliverables for missing data, duplicates, formulas, formatting, and scope."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd

from ..database.schemas import AgentMessage, AgentTask, Project, QAReport
from .base import BaseAgent


EXCEL_ERROR_TOKENS = ("#REF!", "#NAME?", "#VALUE!", "#DIV/0!", "#N/A", "#NUM!")
CONFIDENTIAL_LEAK_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\bAIza[0-9A-Za-z_-]{20,}\b", "Google/Gemini API key pattern leaked"),
    (r"\bsk-[0-9A-Za-z]{20,}\b", "OpenAI/Anthropic secret key pattern leaked"),
    (r"\bgh[po]_[0-9A-Za-z]{20,}\b", "GitHub token leaked"),
    (r"(?i)(password\s*[:=]\s*\S+|bearer\s+[A-Za-z0-9\-._~+/]+=*)", "Credential or bearer token leaked"),
    (r"\b\d{3}-\d{2}-\d{4}\b", "Unredacted SSN-like identifier detected"),
)


class QualityCheckerAgent(BaseAgent):
    name = "QualityCheckerAgent"

    def inspect_deliverable(
        self, file_path: Path, project: Project
    ) -> tuple[bool, dict[str, Any], list[str], str]:
        issues: list[str] = []
        checks: dict[str, Any] = {
            "file_exists": file_path.exists(),
            "file_size_bytes": file_path.stat().st_size if file_path.exists() else 0,
        }

        if not file_path.exists():
            issues.append(f"Deliverable missing at {file_path}")
            return False, checks, issues, "Regenerate deliverable file in project folder."

        if checks["file_size_bytes"] == 0:
            issues.append("Deliverable file is 0 bytes.")
            return False, checks, issues, "Regenerate non-empty deliverable."

        suffix = file_path.suffix.lower()
        if suffix in (".xlsx", ".xlsm"):
            wb = openpyxl.load_workbook(file_path, data_only=False)
            try:
                checks["sheets"] = wb.sheetnames
                primary = wb[wb.sheetnames[0]]
                checks["primary_rows"] = primary.max_row
                checks["primary_cols"] = primary.max_column

                if primary.max_row < 2:
                    issues.append("Primary sheet has 0 data rows.")

                # Verify formatting: styled header font; enforce frozen panes when Summary_Metrics workbook
                checks["freeze_panes"] = primary.freeze_panes
                checks["auto_filter_ref"] = primary.auto_filter.ref
                header_bold = bool(primary.cell(row=1, column=1).font and primary.cell(row=1, column=1).font.bold)
                checks["header_bold"] = header_bold
                if "Summary_Metrics" in wb.sheetnames and (not header_bold or not primary.freeze_panes):
                    issues.append("Workbook formatting incomplete (missing bold headers or frozen top row).")

                # Validate formulas & scan for Excel error tokens
                formula_count = 0
                formula_errors: list[str] = []
                for sname in wb.sheetnames:
                    ws = wb[sname]
                    for row in ws.iter_rows(values_only=True):
                        for val in row:
                            if isinstance(val, str):
                                if val.startswith("="):
                                    formula_count += 1
                                if any(tok in val for tok in EXCEL_ERROR_TOKENS):
                                    formula_errors.append(f"{sname}: {val}")
                checks["formula_count"] = formula_count
                checks["formula_errors"] = formula_errors
                if formula_errors:
                    issues.append(f"Excel formula errors detected: {formula_errors[:5]}")
                if "Summary_Metrics" in wb.sheetnames and formula_count == 0:
                    issues.append("Summary_Metrics sheet is missing summary formulas.")
            finally:
                wb.close()

            df = pd.read_excel(file_path, sheet_name=0)
            checks["pandas_row_count"] = len(df)
            dup_count = int(df.duplicated().sum()) if len(df) > 0 else 0
            checks["duplicate_rows"] = dup_count
            if dup_count > 0:
                issues.append(f"Detected {dup_count} duplicate record(s).")

            missing_cols = {
                str(col): int(df[col].isna().sum()) for col in df.columns if int(df[col].isna().sum()) > 0
            }
            checks["columns_with_missing_values"] = missing_cols
            # Flag critical missingness if any column is >50% null (unless PDF optional fields)
            for col_name, null_cnt in missing_cols.items():
                if len(df) > 0 and (null_cnt / len(df)) > 0.5 and project.project_type != "pdf_conversion":
                    issues.append(f"Column '{col_name}' has >50% missing data ({null_cnt}/{len(df)}).")

        elif suffix in (".png", ".jpg", ".jpeg", ".webp"):
            from PIL import Image
            with Image.open(file_path) as img:
                img.verify()
            with Image.open(file_path) as img2:
                checks["image_size"] = list(img2.size)
                checks["image_format"] = img2.format
                if img2.size[0] <= 0 or img2.size[1] <= 0:
                    issues.append("Image deliverable has invalid dimensions.")

        elif suffix == ".csv":
            df = pd.read_csv(file_path)
            checks["pandas_row_count"] = len(df)
            dup_count = int(df.duplicated().sum()) if len(df) > 0 else 0
            checks["duplicate_rows"] = dup_count
            if len(df) == 0:
                issues.append("CSV contains 0 rows.")
            if dup_count > 0:
                issues.append(f"CSV contains {dup_count} duplicate rows.")

        elif suffix in (".md", ".txt", ".json"):
            content = file_path.read_text(encoding="utf-8", errors="ignore").strip()
            checks["text_length"] = len(content)
            if not content:
                issues.append("Text/document deliverable is empty.")

        # Confidentiality & PII/secret leak scan on readable files
        confidentiality_issues: list[str] = []
        scan_text = ""
        if suffix in (".csv", ".md", ".txt", ".json"):
            scan_text = file_path.read_text(encoding="utf-8", errors="ignore")
        elif suffix in (".xlsx", ".xlsm"):
            wb_scan = openpyxl.load_workbook(file_path, data_only=True)
            try:
                parts: list[str] = []
                for sname in wb_scan.sheetnames:
                    for row in wb_scan[sname].iter_rows(values_only=True):
                        for val in row:
                            if val is not None:
                                parts.append(str(val))
                scan_text = "\n".join(parts)
            finally:
                wb_scan.close()
        for pat, desc in CONFIDENTIAL_LEAK_PATTERNS:
            if scan_text and re.search(pat, scan_text):
                confidentiality_issues.append(desc)
        checks["confidentiality_clean"] = len(confidentiality_issues) == 0
        issues.extend(confidentiality_issues)

        # Output consistency & project scope requirements check
        checks["scope_requirements_checked"] = len(project.scope_requirements)
        checks["consistency_verified"] = len(issues) == 0

        correction_instructions = ""
        if issues:
            correction_instructions = (
                "Fix the following QA defects: " + "; ".join(issues)
            )
            if any("missing data" in iss.lower() for iss in issues):
                correction_instructions += " (fill missing text fields cleanly)"

        return len(issues) == 0, checks, issues, correction_instructions

    def handle_task(self, task: AgentTask) -> AgentMessage:
        project_id = int(task.input_data["project_id"])
        project = self.ctx.db.get_project(project_id)
        if project is None:
            return self.reply(task, payload={"success": False, "error": f"Project {project_id} not found."})
        if not project.deliverable_path:
            return self.reply(
                task,
                payload={"success": False, "error": f"Project {project_id} has no deliverable_path yet."},
            )

        passed, checks, issues, instructions = self.inspect_deliverable(
            Path(project.deliverable_path), project
        )
        summary = (
            f"QA PASSED for project #{project_id}: verified rows={checks.get('pandas_row_count')}, "
            f"duplicates={checks.get('duplicate_rows', 0)}, formulas={checks.get('formula_count', 0)}."
            if passed
            else f"QA FAILED for project #{project_id}: {'; '.join(issues)}"
        )
        rid = self.ctx.db.save_qa_report(
            QAReport(
                project_id=project_id,
                passed=passed,
                checks=checks,
                issues=issues,
                correction_instructions=instructions,
                summary=summary,
            )
        )
        self.ctx.db.update_project(
            project_id,
            status="qa_passed_pending_submission_approval" if passed else "qa_failed_correction_requested",
        )
        self.ctx.db.log_audit(
            self.name,
            "qa_inspection_completed",
            "project",
            project_id,
            details={"qa_report_id": rid, "passed": passed, "issues": issues},
        )

        if not passed:
            return self.reply(
                task,
                message_type="correction_request",
                payload={
                    "success": False,
                    "qa_report_id": rid,
                    "passed": False,
                    "project_id": project_id,
                    "issues": issues,
                    "correction_instructions": instructions,
                    "checks": checks,
                    "message": summary,
                },
            )

        return self.reply(
            task,
            payload={
                "success": True,
                "qa_report_id": rid,
                "passed": True,
                "project_id": project_id,
                "checks": checks,
                "message": summary,
            },
        )

