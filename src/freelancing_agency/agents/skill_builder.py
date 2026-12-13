"""Skill Builder Agent: 12-step skill development, 5 practice tasks, demo output, service launch & rollback."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from ..database.schemas import (
    AgentMessage,
    AgentTask,
    SKILL_MATURITY_LABELS,
    SkillMaturityLevel,
    SkillRecord,
)
from ..security import SecurityViolationError
from ..skills.sandbox import SandboxSecurityError, audit_skill_source
from .base import BaseAgent
from .skill_discovery import CATEGORY_SKILL_CATALOG


def _bump_patch_version(version: str) -> str:
    parts = version.split(".")
    if len(parts) == 3 and parts[2].isdigit():
        return f"{parts[0]}.{parts[1]}.{int(parts[2]) + 1}"
    return "1.0.1"


def _render_skill_bundle(category: str, skill_id: str, skill_name: str, version: str) -> dict[str, Any]:
    """Generate real reusable Python code, 5 diverse practice datasets, pytest suite, and learning plan."""
    if category in ("data_analysis", "data_analytics", "business_reporting"):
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
    df = df.dropna(how="all")
    numeric = df.select_dtypes(include=["number"])
    summary_rows = []
    for col in numeric.columns:
        summary_rows.append({
            "metric": col,
            "count": int(numeric[col].count()),
            "sum": round(float(numeric[col].sum()), 2) if numeric[col].count() else 0.0,
            "mean": round(float(numeric[col].mean()), 2) if numeric[col].count() else 0.0,
            "min": round(float(numeric[col].min()), 2) if numeric[col].count() else 0.0,
            "max": round(float(numeric[col].max()), 2) if numeric[col].count() else 0.0,
        })
    summary_df = pd.DataFrame(summary_rows)
    out_xlsx = output_dir / f"{src.stem}_kpi_analysis.xlsx"
    with pd.ExcelWriter(out_xlsx, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="Source_Data", index=False)
        summary_df.to_excel(writer, sheet_name="KPI_Summary", index=False)
    return {
        "output_file": str(out_xlsx),
        "metrics_computed": len(summary_rows),
        "summary": summary_rows,
    }
'''
        practice_files = {
            "task_1.csv": "Region,Revenue,Units\nNorth,1200,10\nSouth,800,8\nEast,1000,12\n",
            "task_2.csv": "Channel,Revenue,Units\nWeb,500,5\nMobile,750,9\nRetail,250,3\n",
            "task_3.csv": "Month,Revenue,Units\nJan,100.5,2\nFeb,200.5,4\n",
            "task_4.csv": "Team,Revenue,Units\nAlpha,0,0\nBeta,100,1\n",
            "task_5.csv": "Segment,Revenue,Units\nSMB,340,4\nEnterprise,1660,16\nMidMarket,500,5\n",
        }
        test_code = '''from pathlib import Path
import openpyxl
from skill import run


def test_kpi_analysis_skill(tmp_path: Path) -> None:
    sample = Path(__file__).parent / "practice_inputs" / "task_1.csv"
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
    return {"output_file": str(out_path), "target_size": [width, height], "format": "PNG"}
'''
        practice_files = {f"task_{i}.png": "__GENERATE_PNG__" for i in range(1, 6)}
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
    out_xlsx = output_dir / f"{src.stem}_normalized_listings.xlsx"
    df.to_excel(out_xlsx, index=False)
    return {"output_file": str(out_xlsx), "listing_count": int(len(df))}
'''
        practice_files = {
            "task_1.csv": "SKU,Title,Price\n sku-01 , wireless mouse ,$24.50\nsku-01,wireless mouse,$24.50\nsku-02,usb hub,$19.00\n",
            "task_2.csv": "SKU,Title,Price\nsku-10,laptop stand,$39.99\nsku-11,desk mat,$15.00\n",
            "task_3.csv": "SKU,Title,Price\nsku-20,webcam hd,$59.00\n",
            "task_4.csv": "SKU,Title,Price\nsku-30,keyboard,$79.50\nsku-30,keyboard,$79.50\n",
            "task_5.csv": "SKU,Title,Price\nsku-40,monitor arm,$89.00\nsku-41,usb cable,$9.99\n",
        }
        test_code = '''from pathlib import Path
import pandas as pd
from skill import run


def test_product_listing_skill(tmp_path: Path) -> None:
    sample = Path(__file__).parent / "practice_inputs" / "task_1.csv"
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
    src = Path(input_data["input_file"])
    html_text = src.read_text(encoding="utf-8")
    parser = _TableParser()
    parser.feed(html_text)
    headers = parser.rows[0]
    df = pd.DataFrame(parser.rows[1:], columns=headers)
    out_xlsx = output_dir / f"{src.stem}_extracted_table.xlsx"
    df.to_excel(out_xlsx, index=False)
    return {"output_file": str(out_xlsx), "rows_extracted": int(len(df))}
'''
        practice_files = {
            f"task_{i}.html": f"<table><tr><th>Company</th><th>City</th></tr><tr><td>Firm{i}A</td><td>Austin</td></tr><tr><td>Firm{i}B</td><td>Denver</td></tr></table>"
            for i in range(1, 6)
        }
        test_code = '''from pathlib import Path
import pandas as pd
from skill import run


def test_html_table_extractor(tmp_path: Path) -> None:
    sample = Path(__file__).parent / "practice_inputs" / "task_1.html"
    res = run({"input_file": str(sample)}, tmp_path)
    assert res["rows_extracted"] == 2
    df = pd.read_excel(res["output_file"])
    assert list(df["Company"]) == ["Firm1A", "Firm1B"]
'''

    else:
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
    out_xlsx = output_dir / f"{{src.stem}}_{skill_id}_output.xlsx"
    df.to_excel(out_xlsx, index=False)
    return {{"output_file": str(out_xlsx), "rows_processed": int(len(df))}}
'''
        practice_files = {
            "task_1.json": json.dumps([{"task": "Reconcile invoices", "priority": "high"}, {"task": "Send summary", "priority": "medium"}]),
            "task_2.json": json.dumps([{"task": "Format report", "priority": "high"}, {"task": "Verify links", "priority": "low"}]),
            "task_3.json": json.dumps([{"task": "Clean CRM sheet", "priority": "high"}]),
            "task_4.json": json.dumps([{"task": "Export CSV", "priority": "medium"}, {"task": "Export CSV", "priority": "medium"}]),
            "task_5.json": json.dumps([{"task": "Audit data", "priority": "high"}, {"task": "Archive log", "priority": "low"}, {"task": "Update status", "priority": "medium"}]),
        }
        test_code = f'''from pathlib import Path
import pandas as pd
from skill import run


def test_{skill_id}_skill(tmp_path: Path) -> None:
    sample = Path(__file__).parent / "practice_inputs" / "task_1.json"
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
        "practice_files": practice_files,
        "sample_filename": next(iter(practice_files.keys())),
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

        lib_root = (self.ctx.config.skills_library_dir or Path("src/freelancing_agency/skills/library")).resolve()
        version_dir = (lib_root / sid / f"v{version}").resolve()
        if not version_dir.is_relative_to(lib_root):
            raise SecurityViolationError(
                f"Skill path '{version_dir}' escapes approved skills_library_dir '{lib_root}'; core modification blocked."
            )
        practice_dir = version_dir / "practice_inputs"
        practice_dir.mkdir(parents=True, exist_ok=True)

        bundle = _render_skill_bundle(category, sid, sname, version)
        violations = audit_skill_source(bundle["skill_code"], allowed_root=version_dir)
        if violations:
            raise SandboxSecurityError("; ".join(violations))

        # Steps 1, 4, 5: Research, learning plan & study documentation
        learning_plan = {
            "skill_id": sid,
            "skill_name": sname,
            "category": category,
            "version": version,
            "learning_steps": [
                "1. Research domain requirements and target deliverables",
                "2. Check SkillRegistry for existing approved capability",
                "3. Define edge-case handling & validation rules",
                "4. Study official library docs (Pandas/OpenPyXL/PyMuPDF/Pillow)",
                "5. Implement reusable Python module and 5 practice datasets",
            ],
            "improvement_feedback": improvement_feedback,
        }
        (version_dir / "learning_plan.json").write_text(json.dumps(learning_plan, indent=2), encoding="utf-8")

        # Step 6: Reusable Python module
        skill_path = version_dir / "skill.py"
        skill_path.write_text(bundle["skill_code"], encoding="utf-8")

        # Step 7: 5 diverse practice datasets
        for fname, content in bundle["practice_files"].items():
            fpath = practice_dir / fname
            if content == "__GENERATE_PNG__":
                from PIL import Image
                Image.new("RGB", (240, 180), color=(40, 100, 180)).save(fpath)
            else:
                fpath.write_text(content, encoding="utf-8")

        # Step 9 test suite
        test_path = version_dir / "test_skill.py"
        test_path.write_text(bundle["test_code"], encoding="utf-8")

        doc_md = (
            f"# {sname}\n\n"
            f"- **Skill ID:** `{sid}`\n"
            f"- **Category:** `{category}`\n"
            f"- **Version:** `{version}`\n"
            f"- **Dependencies:** `{', '.join(bundle['dependencies'])}`\n"
            f"- **Practice Datasets:** {len(bundle['practice_files'])} scenarios under `practice_inputs/`\n"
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
                    "sample_file": f"practice_inputs/{bundle['sample_filename']}",
                    "practice_files": [f"practice_inputs/{f}" for f in bundle["practice_files"]],
                    "test_file": "test_skill.py",
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        # Never deploy untested code; starts at LEVEL 2 (Basic implementation), pending validation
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
            error_rate=0.0,
            practice_tasks_completed=0,
            maturity_level=SkillMaturityLevel.BASIC_IMPLEMENTATION.value,
            maturity_label=SKILL_MATURITY_LABELS[2],
            validation_status="untested",
            production_approval_status="pending_validation",
        )
        self.ctx.db.upsert_skill(record, changelog=improvement_feedback or "Initial skill build with 5 practice tasks")
        self.ctx.db.update_skill_gap_status(sname, "built")
        self.ctx.db.log_audit(
            self.name,
            "skill_module_built",
            "skill",
            sid,
            details={"version": version, "category": category, "practice_datasets": len(bundle["practice_files"])},
        )
        return record

    def generate_service_launch_assets(self, skill_id: str) -> dict[str, Any]:
        """Steps 10-12: Generate DEMO PROJECT output, service launch proposal & approval request."""
        rec = self.ctx.db.get_skill(skill_id)
        if rec is None:
            raise ValueError(f"Skill '{skill_id}' not found.")
        if rec.maturity_level < SkillMaturityLevel.PRODUCTION_READY.value or rec.validation_status != "passed":
            raise RuntimeError(
                f"Skill '{skill_id}' is at {rec.maturity_label}; only Level 4/5 validated skills can launch services."
            )

        from ..skills.loader import SkillLoader

        loader = SkillLoader(self.ctx.db)
        version_dir = Path(rec.module_path).parent
        manifest = json.loads((version_dir / "manifest.json").read_text(encoding="utf-8"))
        demo_dir = (self.ctx.config.deliverables_dir or Path("data/deliverables")) / "demo_portfolio" / skill_id
        demo_res = loader.execute_skill(
            skill_id, {"input_file": str(version_dir / manifest["sample_file"])}, demo_dir
        )

        spec = CATEGORY_SKILL_CATALOG.get(rec.category, {})
        est_hours = float(spec.get("learning_hours", 2.0))
        recommended_price = float(spec.get("avg_budget_usd", 120.0))

        portfolio_desc = (
            f"DEMO PROJECT / SAMPLE WORK — {rec.skill_name}. "
            f"Demonstrates automated execution using {', '.join(rec.required_dependencies)} "
            f"validated at {rec.accuracy_score:.1f}% benchmark accuracy."
        )
        portfolio_id = self.ctx.db.save_portfolio_project(
            category=rec.category,
            title=f"DEMO PROJECT: {rec.skill_name}",
            description=portfolio_desc,
            tools_used=rec.required_dependencies,
            output_dir=str(demo_dir),
            label="DEMO PROJECT",
            approval_status="pending",
        )

        launch_proposal = {
            "skill_id": rec.skill_id,
            "service_title": rec.skill_name,
            "service_description": (
                f"Professional {rec.category.replace('_', ' ')} service powered by tested Python automation "
                f"({', '.join(rec.required_dependencies)}) with automated QA verification."
            ),
            "portfolio_project_id": portfolio_id,
            "portfolio_description": portfolio_desc,
            "demo_output_file": demo_res.get("output_file", ""),
            "estimated_delivery_days": max(1, round(est_hours / 2.0)),
            "recommended_price_usd": recommended_price,
            "target_categories": [rec.category],
            "sample_work_disclosure": "SAMPLE WORK / DEMO PROJECT - Not paid client work",
        }
        rec.service_launch_proposal = launch_proposal
        self.ctx.db.upsert_skill(rec, changelog="Generated demo project & service launch proposal")

        approval_id = self.ctx.db.create_approval(
            entity_type="service_launch",
            entity_id=rec.skill_id,
            action="approve_service_launch_and_portfolio",
            requested_by=self.name,
            notes=f"New {rec.maturity_label} service ready for user approval: ${recommended_price:.2f}",
            content_payload=launch_proposal,
        )
        return {"approval_id": approval_id, "portfolio_id": portfolio_id, **launch_proposal}

    def rollback_skill(self, skill_id: str, target_version: str) -> SkillRecord:
        """Restore a previously recorded version of a skill from skill_versions."""
        versions = self.ctx.db.list_skill_versions(skill_id)
        match = next((v for v in versions if v["version"] == target_version), None)
        if not match:
            raise ValueError(f"Version '{target_version}' not found for skill '{skill_id}'.")
        rec = self.ctx.db.get_skill(skill_id)
        if not rec:
            raise ValueError(f"Skill '{skill_id}' not found.")

        target_path = Path(match["module_path"])
        if not target_path.exists():
            raise FileNotFoundError(f"Saved module file missing at {target_path}")

        rec.version = target_version
        rec.module_path = str(target_path)
        rec.validation_status = "untested"
        rec.production_approval_status = "pending_validation"
        rec.maturity_level = SkillMaturityLevel.BASIC_IMPLEMENTATION.value
        rec.maturity_label = SKILL_MATURITY_LABELS[2]
        self.ctx.db.upsert_skill(rec, changelog=f"Rolled back to v{target_version} (re-validation required)")
        self.ctx.db.log_audit(self.name, "skill_rolled_back", "skill", skill_id, {"target_version": target_version})
        return rec

    def analyze_past_projects_for_improvements(self) -> dict[str, Any]:
        """Analyze past projects, QA issues, and jobs to recommend TDD skill improvements."""
        projects = self.ctx.db.list_projects()
        qa_issues: list[str] = []
        repeated_categories: dict[str, int] = {}
        for p in projects:
            repeated_categories[p.project_type] = repeated_categories.get(p.project_type, 0) + 1
            if p.id is not None:
                qa = self.ctx.db.get_latest_qa_report(p.id)
                if qa and qa.issues:
                    qa_issues.extend(qa.issues)

        return {
            "projects_analyzed": len(projects),
            "frequent_project_types": repeated_categories,
            "common_qa_issues": qa_issues[:10],
            "recommended_tdd_actions": (
                ["Add missing-value normalization defaults", "Expand duplicate key checks"]
                if qa_issues
                else ["All inspected projects passed cleanly; continue expanding adjacent service categories."]
            ),
        }

    def handle_task(self, task: AgentTask) -> AgentMessage:
        input_data = task.input_data
        if task.action == "prepare_service_launch":
            launch = self.generate_service_launch_assets(str(input_data["skill_id"]))
            return self.reply(
                task,
                message_type="approval_request",
                payload={"success": True, **launch, "message": f"Service launch queued for approval (#{launch['approval_id']})."},
            )
        if task.action == "rollback_skill":
            rec = self.rollback_skill(str(input_data["skill_id"]), str(input_data["target_version"]))
            return self.reply(task, payload={"success": True, "skill_id": rec.skill_id, "version": rec.version})
        if task.action == "analyze_improvements":
            analysis = self.analyze_past_projects_for_improvements()
            return self.reply(task, payload={"success": True, **analysis})

        category = str(input_data.get("category", "")).strip()
        if not category:
            gaps = self.ctx.db.list_skill_gaps(status="recommended")
            if not gaps:
                return self.reply(task, payload={"success": False, "error": "No category or recommended skill gaps."})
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
                "maturity_level": rec.maturity_level,
                "maturity_label": rec.maturity_label,
                "validation_status": rec.validation_status,
                "production_approval_status": rec.production_approval_status,
                "message": (
                    f"Built '{rec.skill_id}' v{rec.version} ({rec.maturity_label}) with 5 practice tasks & pytest suite; "
                    "awaiting SkillValidatorAgent verification."
                ),
            },
        )
