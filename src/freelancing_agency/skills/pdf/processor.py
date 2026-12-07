"""PyMuPDF PDF table and structured field extraction engine."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd
import pymupdf


FIELD_PATTERNS: dict[str, str] = {
    "invoice_number": r"(?:invoice\s*(?:#|no\.?|number)\s*[:\-]?\s*)([A-Z0-9\-]+)",
    "date": r"(?:date\s*[:\-]?\s*)(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4})",
    "vendor": r"(?:vendor|from|company)\s*[:\-]\s*([^\n\r]+)",
    "total_amount": r"(?:total\s*(?:amount|due)?\s*[:\-]?\s*\$?)(\d[\d,]*\.?\d*)",
    "email": r"([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)",
}


def extract_pdf_to_dataframe(pdf_paths: list[Path]) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    records: list[dict[str, Any]] = []
    file_summaries: list[dict[str, Any]] = []

    for pdf_path in pdf_paths:
        doc = pymupdf.open(str(pdf_path))
        try:
            page_count = len(doc)
            total_chars = 0
            extracted_tables = 0
            for page_idx, page in enumerate(doc, start=1):
                text = page.get_text("text") or ""
                total_chars += len(text)

                # Attempt PyMuPDF native table detection first
                table_rows_added = 0
                if hasattr(page, "find_tables"):
                    finder = page.find_tables()
                    tables = getattr(finder, "tables", []) or []
                    for t_idx, table in enumerate(tables, start=1):
                        raw_rows = table.extract()
                        if raw_rows and len(raw_rows) >= 2:
                            headers = [str(h or f"col_{i}").strip() for i, h in enumerate(raw_rows[0])]
                            for row in raw_rows[1:]:
                                row_dict: dict[str, Any] = {
                                    "source_file": pdf_path.name,
                                    "page_number": page_idx,
                                    "table_index": t_idx,
                                }
                                for h_name, val in zip(headers, row):
                                    row_dict[h_name] = str(val).strip() if val is not None else None
                                records.append(row_dict)
                                table_rows_added += 1
                            extracted_tables += 1

                if table_rows_added == 0:
                    rec: dict[str, Any] = {
                        "source_file": pdf_path.name,
                        "page_number": page_idx,
                        "char_count": len(text.strip()),
                    }
                    for field_name, pattern in FIELD_PATTERNS.items():
                        match = re.search(pattern, text, flags=re.IGNORECASE)
                        if match:
                            val: Any = match.group(1).strip()
                            if field_name == "total_amount":
                                try:
                                    val = float(val.replace(",", ""))
                                except ValueError:
                                    pass
                            rec[field_name] = val
                        else:
                            rec[field_name] = None
                    rec["excerpt"] = " ".join(text.split())[:220]
                    records.append(rec)

            file_summaries.append(
                {
                    "source_file": pdf_path.name,
                    "page_count": page_count,
                    "total_characters": total_chars,
                    "tables_detected": extracted_tables,
                }
            )
        finally:
            doc.close()

    return pd.DataFrame(records), file_summaries
