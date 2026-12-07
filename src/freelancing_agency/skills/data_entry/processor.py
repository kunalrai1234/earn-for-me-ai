"""Structured bulk data entry validation and Excel export processor."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from ..excel.processor import clean_dataframe, write_formatted_workbook


def normalize_data_entry_records(
    records: list[dict[str, Any]],
    output_path: Path,
    *,
    required_fields: list[str] | None = None,
) -> dict[str, Any]:
    df = pd.DataFrame(records)
    cleaned_df, metrics = clean_dataframe(df)
    missing_required = [
        f for f in (required_fields or []) if f not in cleaned_df.columns or cleaned_df[f].isna().any()
    ]
    write_formatted_workbook(cleaned_df, metrics, output_path, sheet_title="Data_Entry_Records")
    return {
        "output_file": str(output_path),
        "metrics": metrics,
        "missing_required_fields": missing_required,
    }
