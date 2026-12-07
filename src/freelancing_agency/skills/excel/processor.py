"""Pandas + OpenPyXL spreadsheet processing, cleaning, and formatted workbook generation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
import pandas as pd


def clean_dataframe(
    df: pd.DataFrame, *, fill_missing_text: str | None = None
) -> tuple[pd.DataFrame, dict[str, Any]]:
    original_rows = len(df)
    cleaned = df.copy()
    cleaned.columns = [str(c).strip() for c in cleaned.columns]

    cleaned = cleaned.dropna(how="all")
    empty_rows_removed = original_rows - len(cleaned)

    for col in cleaned.select_dtypes(include=["object", "string"]).columns:
        cleaned[col] = (
            cleaned[col]
            .astype("string")
            .str.strip()
            .str.replace(r"\s+", " ", regex=True)
        )
        if "email" in col.lower():
            cleaned[col] = cleaned[col].str.lower()

    for col in cleaned.columns:
        low = col.lower()
        if any(k in low for k in ("amount", "price", "total", "revenue", "cost", "qty", "quantity")):
            if cleaned[col].dtype == "object" or str(cleaned[col].dtype) == "string":
                stripped = cleaned[col].astype(str).str.replace(r"[$,\s]", "", regex=True)
                numeric = pd.to_numeric(stripped, errors="coerce")
                if numeric.notna().sum() >= max(1, int(len(cleaned) * 0.6)):
                    cleaned[col] = numeric
        elif "date" in low:
            parsed_dates = pd.to_datetime(cleaned[col], errors="coerce")
            if parsed_dates.notna().sum() >= max(1, int(len(cleaned) * 0.6)):
                cleaned[col] = parsed_dates.dt.strftime("%Y-%m-%d")

    if fill_missing_text is not None:
        for col in cleaned.select_dtypes(include=["object", "string"]).columns:
            cleaned[col] = cleaned[col].fillna(fill_missing_text)

    before_dedup = len(cleaned)
    cleaned = cleaned.drop_duplicates().reset_index(drop=True)
    duplicates_removed = before_dedup - len(cleaned)

    missing_by_col = {str(col): int(cleaned[col].isna().sum()) for col in cleaned.columns}
    metrics = {
        "original_rows": original_rows,
        "final_rows": len(cleaned),
        "empty_rows_removed": empty_rows_removed,
        "duplicates_removed": duplicates_removed,
        "columns_count": len(cleaned.columns),
        "missing_values_by_column": missing_by_col,
    }
    return cleaned, metrics


def write_formatted_workbook(
    df: pd.DataFrame,
    metrics: dict[str, Any],
    output_path: Path,
    *,
    sheet_title: str = "Cleaned_Data",
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_title

    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")

    headers = list(df.columns)
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row in df.itertuples(index=False, name=None):
        ws.append([None if pd.isna(v) else v for v in row])

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(max(1, len(headers)))}{max(1, len(df) + 1)}"

    for col_idx, col_name in enumerate(headers, start=1):
        max_len = len(str(col_name))
        for r_idx in range(2, len(df) + 2):
            val = ws.cell(row=r_idx, column=col_idx).value
            if val is not None:
                max_len = max(max_len, len(str(val)))
        ws.column_dimensions[get_column_letter(col_idx)].width = min(48, max(12, max_len + 4))

    # Summary_Metrics sheet with dynamic Excel formulas
    ws_sum = wb.create_sheet("Summary_Metrics")
    ws_sum.append(["Metric", "Value"])
    for col_idx in (1, 2):
        c = ws_sum.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font

    data_end_row = max(2, len(df) + 1)
    ws_sum.append(["Original Rows", metrics["original_rows"]])
    ws_sum.append(["Final Clean Rows (Formula)", f"=COUNTA({sheet_title}!A2:A{data_end_row})"])
    ws_sum.append(["Empty Rows Removed", metrics["empty_rows_removed"]])
    ws_sum.append(["Duplicates Removed", metrics["duplicates_removed"]])
    ws_sum.append(["Column Count", metrics["columns_count"]])

    for ncol in df.select_dtypes(include=["number"]).columns:
        col_idx = headers.index(ncol) + 1
        col_letter = get_column_letter(col_idx)
        ws_sum.append([
            f"Total {ncol} (Formula)",
            f"=SUM({sheet_title}!{col_letter}2:{col_letter}{data_end_row})",
        ])

    ws_sum.column_dimensions["A"].width = 34
    ws_sum.column_dimensions["B"].width = 22

    # Data_Audit sheet
    ws_audit = wb.create_sheet("Data_Audit")
    ws_audit.append(["Column", "Missing Values After Cleaning"])
    for col_idx in (1, 2):
        c = ws_audit.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font
    for col_name, missing_cnt in metrics["missing_values_by_column"].items():
        ws_audit.append([col_name, missing_cnt])
    ws_audit.column_dimensions["A"].width = 30
    ws_audit.column_dimensions["B"].width = 28

    wb.save(output_path)
    return output_path
