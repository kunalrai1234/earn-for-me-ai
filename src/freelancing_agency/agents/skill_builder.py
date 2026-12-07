"""Skill Builder Agent: develops reusable versioned Python skill modules, datasets, tests, and docs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..database.schemas import AgentMessage, AgentTask, SkillRecord
from .base import BaseAgent
from .skill_discovery import CATEGORY_SKILL_CATALOG


def _bump_patch_version(version: str) -> str:
    parts = version.split(".")
    if len(parts) == 3 and parts[2].isdigit():
        return f"{parts[0]}.{parts[1]}.{int(parts[2]) + 1}"
    return "1.0.1"


def _render_skill_bundle(category: str, skill_id: str, skill_name: str, version: str) -> dict[str, Any]:
    """Generate real, executable Python skill code, sample dataset, pytest suite, and SKILL.md."""
    if category == "data_analysis":
        deps = ["pandas", "openpyxl"]
        skill_code = '''"""Reusable Skill: Statistical KPI Summary Analysis."""
from __future__ import annotations
from pathlib import Path
from typing import Any
import pandas as pd


def run(input_data: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    src = Path(input_data["input_file"])
    df = pd.read_csv(src) if src.suffix.lower() == ".csv" else pd.read_excel(src)
    numeric = df.select_dtypes(include=["number"])
    summary_rows = []
    for col in numeric.columns:
        summary_rows.append({
            "metric": col,
            "count": int(numeric[col].count()),
            "sum": round(float(numeric[col].sum()), 2),
            "mean": round(float(numeric[col].mean()), 2),
            "min": round(float(numeric[col].min()), 2),
            "max": round(float(numeric[col].max()), 2),
        })
    summary_df = pd.DataFrame(summary_rows)
    out_xlsx = output_dir / "kpi_analysis_output.xlsx"
    with pd.ExcelWriter(out_xlsx, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="Source_Data", index=False)
        summary_df.to_excel(writer, sheet_name="KPI_Summary", index=False)
    return {
        "output_file": str(out_xlsx),
        "metrics_computed": len(summary_rows),
        "summary": summary_rows,
    }
'''
        sample_data = "Region,Revenue,Units\nNorth,1200,10\nSouth,800,8\nEast,1000,12\n"
        sample_filename = "sample_sales.csv"
        test_code = '''from pathlib import Path
import openpyxl
from skill import run


def test_kpi_analysis_skill(tmp_path: Path) -> None:
    sample = Path(__file__).parent / "sample_sales.csv"
    res = run({"input_file": str(sample)}, tmp_path)
    out = Path(res["output_file"])
    assert out.exists()
    assert res["metrics_computed"] == 2
    rev = next(m for m in res["summary"] if m["metric"] == "Revenue")
    assert rev["sum"] == 3000.0
    assert rev["mean"] == 1000.0
    wb = openpyxl.load_workbook(out)
    assert "KPI_Summary" in wb.sheetnames
    wb.close()
'''

    elif category == "image_processing":
        deps = ["pillow"]
        skill_code = '''"""Reusable Skill: Batch Image Resize and Format Standardization."""
from __future__ import annotations
from pathlib import Path
from typing import Any
from PIL import Image


def run(input_data: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    src = Path(input_data["input_file"])
    width = int(input_data.get("width", 128))
    height = int(input_data.get("height", 128))
    out_path = output_dir / f"{src.stem}_resized.png"
    with Image.open(src) as img:
        resized = img.convert("RGB").resize((width, height))
        resized.save(out_path, format="PNG")
    return {
        "output_file": str(out_path),
        "target_size": [width, height],
        "format": "PNG",
    }
'''
        sample_data = "__GENERATE_PNG__"
        sample_filename = "sample_image.png"
        test_code = '''from pathlib import Path
from PIL import Image
from skill import run


def test_image_batch_skill(tmp_path: Path) -> None:
    src = tmp_path / "input.png"
    Image.new("RGB", (400, 300), color=(30, 120, 200)).save(src)
    res = run({"input_file": str(src), "width": 100, "height": 100}, tmp_path / "out")
    out = Path(res["output_file"])
    assert out.exists()
    with Image.open(out) as img:
        assert img.size == (100, 100)
'''

    elif category == "product_listing_management":
        deps = ["pandas", "openpyxl"]
        skill_code = '''"""Reusable Skill: E-Commerce Product Listing CSV/XLSX Normalizer."""
from __future__ import annotations
from pathlib import Path
from typing import Any
import pandas as pd


def run(input_data: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    src = Path(input_data["input_file"])
    df = pd.read_csv(src) if src.suffix.lower() == ".csv" else pd.read_excel(src)
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    if "sku" in df.columns:
        df["sku"] = df["sku"].astype(str).str.strip().str.upper()
        df = df.drop_duplicates(subset=["sku"])
    if "title" in df.columns:
        df["title"] = df["title"].astype(str).str.strip().str.title()
    if "price" in df.columns:
        df["price"] = pd.to_numeric(df["price"].astype(str).str.replace(r"[$,]", "", regex=True), errors="coerce").round(2)
    out_xlsx = output_dir / "normalized_listings.xlsx"
    df.to_excel(out_xlsx, index=False)
    return {"output_file": str(out_xlsx), "listing_count": int(len(df))}
'''
        sample_data = "SKU,Title,Price\n sku-01 , wireless mouse ,$24.50\nsku-01,wireless mouse,$24.50\nsku-02,usb hub,$19.00\n"
        sample_filename = "sample_listings.csv"
        test_code = '''from pathlib import Path
import pandas as pd
from skill import run


def test_product_listing_skill(tmp_path: Path) -> None:
    sample = Path(__file__).parent / "sample_listings.csv"
    res = run({"input_file": str(sample)}, tmp_path)
    out = Path(res["output_file"])
    assert out.exists()
    assert res["listing_count"] == 2
    df = pd.read_excel(out)
    assert list(df["sku"]) == ["SKU-01", "SKU-02"]
    assert float(df.loc[0, "price"]) == 24.5
'''

    elif category == "web_scraping":
        deps = ["pandas", "openpyxl"]
        skill_code = '''"""Reusable Skill: Permitted HTML Table Extractor."""
from __future__ import annotations
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
import pandas as pd


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.in_td = False
        self.rows: list[list[str]] = []
        self._cur_row: list[str] = []
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self._cur_row = []
        elif tag in ("td", "th"):
            self.in_td = True
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self.in_td:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self.in_td:
            self._cur_row.append("".join(self._buf).strip())
            self.in_td = False
        elif tag == "tr" and self._cur_row:
            self.rows.append(self._cur_row)


def run(input_data: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    html_text = Path(input_data["input_file"]).read_text(encoding="utf-8")
    parser = _TableParser()
    parser.feed(html_text)
    headers = parser.rows[0]
    df = pd.DataFrame(parser.rows[1:], columns=headers)
    out_xlsx = output_dir / "extracted_html_table.xlsx"
    df.to_excel(out_xlsx, index=False)
    return {"output_file": str(out_xlsx), "rows_extracted": int(len(df))}
'''
        sample_data = "<table><tr><th>Company</th><th>City</th></tr><tr><td>Alpha</td><td>Austin</td></tr><tr><td>Beta</td><td>Denver</td></tr></table>"
        sample_filename = "sample_table.html"
        test_code = '''from pathlib import Path
import pandas as pd
from skill import run


def test_html_table_extractor(tmp_path: Path) -> None:
    sample = Path(__file__).parent / "sample_table.html"
    res = run({"input_file": str(sample)}, tmp_path)
    assert res["rows_extracted"] == 2
    df = pd.read_excel(res["output_file"])
    assert list(df["Company"]) == ["Alpha", "Beta"]
'''

    else:
        # Generic reusable Python automation / document / reporting / VA skill
        deps = ["pandas", "openpyxl"]
        skill_code = f'''"""Reusable Skill: {skill_name}."""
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
        df = pd.DataFrame({{"item": lines}})
    df = df.dropna(how="all").drop_duplicates().reset_index(drop=True)
    out_xlsx = output_dir / "{skill_id}_output.xlsx"
    df.to_excel(out_xlsx, index=False)
    return {{"output_file": str(out_xlsx), "rows_processed": int(len(df))}}
'''
        sample_data = json.dumps([{"task": "Reconcile invoices", "priority": "high"}, {"task": "Send summary", "priority": "medium"}])
        sample_filename = "sample_input.json"
        test_code = f'''from pathlib import Path
import pandas as pd
from skill import run


def test_{skill_id}_skill(tmp_path: Path) -> None:
    sample = Path(__file__).parent / "{sample_filename}"
    res = run({{"input_file": str(sample)}}, tmp_path)
    out = Path(res["output_file"])
    assert out.exists()
    assert res["rows_processed"] == 2
    df = pd.read_excel(out)
    assert len(df) == 2
'''

    return {
        "dependencies": deps,
        "skill_code": skill_code,
        "sample_data": sample_data,
        "sample_filename": sample_filename,
        "test_code": test_code,
    }


class SkillBuilderAgent(BaseAgent):
    name = "SkillBuilderAgent"

    def build_skill(
        self,
        *,
        category: str,
        skill_id: str | None = None,
        skill_name: str | None = None,
        improvement_feedback: str = "",
    ) -> SkillRecord:
        spec = CATEGORY_SKILL_CATALOG.get(category, {})
        sid = skill_id or spec.get("skill_id") or f"skill_{category}"
        sname = skill_name or spec.get("skill_name") or f"Reusable {category.replace('_', ' ').title()} Skill"

        existing = self.ctx.db.get_skill(sid)
        version = _bump_patch_version(existing.version) if existing else "1.0.0"

        lib_root = self.ctx.config.skills_library_dir or Path("src/freelancing_agency/skills/library")
        version_dir = lib_root / sid / f"v{version}"
        version_dir.mkdir(parents=True, exist_ok=True)

        bundle = _render_skill_bundle(category, sid, sname, version)

        # Write skill module, sample dataset, pytest test, documentation, and manifest
        skill_path = version_dir / "skill.py"
        skill_path.write_text(bundle["skill_code"], encoding="utf-8")

        sample_path = version_dir / bundle["sample_filename"]
        if bundle["sample_data"] == "__GENERATE_PNG__":
            from PIL import Image
            Image.new("RGB", (240, 180), color=(40, 100, 180)).save(sample_path)
        else:
            sample_path.write_text(bundle["sample_data"], encoding="utf-8")

        test_path = version_dir / "test_skill.py"
        test_path.write_text(bundle["test_code"], encoding="utf-8")

        doc_md = (
            f"# {sname}\n\n"
            f"- **Skill ID:** `{sid}`\n"
            f"- **Category:** `{category}`\n"
            f"- **Version:** `{version}`\n"
            f"- **Dependencies:** `{', '.join(bundle['dependencies'])}`\n"
            f"- **Entrypoint:** `run(input_data: dict, output_dir: Path) -> dict`\n"
            + (f"- **Improvement Notes:** {improvement_feedback}\n" if improvement_feedback else "")
        )
        (version_dir / "SKILL.md").write_text(doc_md, encoding="utf-8")
        (version_dir / "manifest.json").write_text(
            json.dumps(
                {
                    "skill_id": sid,
                    "skill_name": sname,
                    "category": category,
                    "version": version,
                    "dependencies": bundle["dependencies"],
                    "sample_file": bundle["sample_filename"],
                    "test_file": "test_skill.py",
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        # Register as untested; never deploy untested generated code
        record = SkillRecord(
            skill_id=sid,
            skill_name=sname,
            category=category,
            version=version,
            module_path=str(skill_path.resolve()),
            required_dependencies=bundle["dependencies"],
            test_results={},
            accuracy_score=0.0,
            avg_execution_ms=0.0,
            validation_status="untested",
            production_approval_status="pending_validation",
        )
        self.ctx.db.upsert_skill(record)
        self.ctx.db.update_skill_gap_status(sname, "built")
        self.ctx.db.log_audit(
            self.name,
            "skill_module_built",
            "skill",
            sid,
            details={"version": version, "category": category, "module_path": str(skill_path)},
        )
        return record

    def handle_task(self, task: AgentTask) -> AgentMessage:
        input_data = task.input_data
        category = str(input_data.get("category", "")).strip()
        if not category:
            gaps = self.ctx.db.list_skill_gaps(status="recommended")
            if not gaps:
                return self.reply(
                    task,
                    payload={"success": False, "error": "No category specified and no recommended skill gaps."},
                )
            category = gaps[0].category

        rec = self.build_skill(
            category=category,
            skill_id=input_data.get("skill_id"),
            skill_name=input_data.get("skill_name"),
            improvement_feedback=str(input_data.get("improvement_feedback", "")),
        )
        return self.reply(
            task,
            payload={
                "success": True,
                "skill_id": rec.skill_id,
                "skill_name": rec.skill_name,
                "category": rec.category,
                "version": rec.version,
                "module_path": rec.module_path,
                "validation_status": rec.validation_status,
                "production_approval_status": rec.production_approval_status,
                "message": (
                    f"Built skill '{rec.skill_id}' v{rec.version} ({rec.category}) with tests and docs; "
                    "awaiting SkillValidatorAgent verification before production approval."
                ),
            },
        )

