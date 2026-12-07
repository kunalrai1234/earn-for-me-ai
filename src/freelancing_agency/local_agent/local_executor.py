"""Local Laptop Agent executor for safe local file operations with checkpoint recovery."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from ..config import AgencyConfig
from ..database.schemas import utc_now_iso
from ..skills.excel.processor import clean_dataframe, write_formatted_workbook
from ..skills.pdf.processor import extract_pdf_to_dataframe


class LocalExecutor:
    """Executes supported local file operations and maintains crash-safe checkpoints."""

    def __init__(self, config: AgencyConfig, *, worker_id: str = "local_laptop_agent") -> None:
        self.config = config
        self.worker_id = worker_id
        self.checkpoint_file = (config.data_dir or Path("data")) / "local_agent_checkpoint.json"

    def save_checkpoint(self, queue_id: str, stage: str, extra: dict[str, Any] | None = None) -> None:
        payload = {
            "worker_id": self.worker_id,
            "queue_id": queue_id,
            "stage": stage,
            "updated_at": utc_now_iso(),
            **(extra or {}),
        }
        self.checkpoint_file.parent.mkdir(parents=True, exist_ok=True)
        self.checkpoint_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def read_checkpoint(self) -> dict[str, Any] | None:
        if not self.checkpoint_file.exists():
            return None
        return json.loads(self.checkpoint_file.read_text(encoding="utf-8"))

    def clear_checkpoint(self) -> None:
        if self.checkpoint_file.exists():
            self.checkpoint_file.unlink()

    def execute(self, queue_id: str, task_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.save_checkpoint(queue_id, "executing", {"task_type": task_type})
        out_dir = (self.config.deliverables_dir or Path("data/deliverables")) / f"local_{queue_id}"
        out_dir.mkdir(parents=True, exist_ok=True)

        if task_type in ("local_excel_clean", "excel_automation"):
            src = Path(payload["input_file"])
            if not src.exists():
                raise FileNotFoundError(f"Local input file missing: {src}")
            df = pd.read_csv(src) if src.suffix.lower() == ".csv" else pd.read_excel(src)
            cleaned_df, metrics = clean_dataframe(df)
            dest = out_dir / f"{src.stem}_cleaned.xlsx"
            write_formatted_workbook(cleaned_df, metrics, dest)
            self.clear_checkpoint()
            return {"output_file": str(dest), "metrics": metrics}

        if task_type in ("local_pdf_extract", "pdf_to_excel"):
            pdfs = [Path(p) for p in payload.get("input_files", [payload.get("input_file")])]
            raw_df, summaries = extract_pdf_to_dataframe(pdfs)
            cleaned_df, metrics = clean_dataframe(raw_df)
            dest = out_dir / "local_pdf_extracted.xlsx"
            write_formatted_workbook(cleaned_df, metrics, dest, sheet_title="Extracted_PDF_Data")
            self.clear_checkpoint()
            return {"output_file": str(dest), "files": summaries}

        raise ValueError(f"Unsupported local task_type: {task_type}")
