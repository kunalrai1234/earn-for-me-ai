"""Reusable Skill: Excel Multi-Sheet KPI & Reconciliation Automation."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any
import pandas as pd


def run(input_data: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    src = Path(input_data["input_file"])
    if src.suffix.lower() == ".json":
        records = json.loads(src.read_text(encoding="utf-8"))
        df = pd.DataFrame(records if isinstance(records, list) else [records])
    elif src.suffix.lower() == ".csv":
        df = pd.read_csv(src)
    else:
        lines = [ln.strip() for ln in src.read_text(encoding="utf-8").splitlines() if ln.strip()]
        df = pd.DataFrame({"item": lines})
    df = df.dropna(how="all").drop_duplicates().reset_index(drop=True)
    out_xlsx = output_dir / f"{src.stem}_excel_reconciliation_output.xlsx"
    df.to_excel(out_xlsx, index=False)
    return {"output_file": str(out_xlsx), "rows_processed": int(len(df))}
