"""6. Work Execution Agent: executes projects via built-in engines and approved SkillLibrary modules."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from ..skills.excel.processor import clean_dataframe, write_formatted_workbook
from ..skills.pdf.processor import extract_pdf_to_dataframe
from ..skills.research.processor import compile_research_to_dataframe
from ..database.schemas import AgentMessage, AgentTask
from ..security import ApprovalRequiredError
from ..skills.loader import SkillLibrary
from .base import BaseAgent


BUILTIN_SCOPES = {
    "excel",
    "excel_automation",
    "data_entry",
    "data_cleaning",
    "pdf_conversion",
    "pdf_to_excel",
    "web_research",
}


class WorkExecutionAgent(BaseAgent):
    name = "WorkExecutionAgent"

    def handle_task(self, task: AgentTask) -> AgentMessage:
        input_data = task.input_data
        project_id = int(input_data["project_id"])
        correction_instructions = str(input_data.get("correction_instructions", "")).strip()
        requested_skill_ids: list[str] = list(input_data.get("skill_ids") or [])

        project = self.ctx.db.get_project(project_id)
        if project is None:
            return self.reply(task, payload={"success": False, "error": f"Project {project_id} not found."})

        if self.ctx.config.require_human_approval_for_contracts and not project.contract_approved:
            raise ApprovalRequiredError(
                f"Project {project_id} requires human contract approval before WorkExecutionAgent can run."
            )

        if project.project_type not in self.ctx.config.target_categories and not requested_skill_ids:
            return self.reply(
                task,
                payload={
                    "success": False,
                    "error": f"OutOfScopeProjectType: '{project.project_type}' is outside agreed scope.",
                },
            )

        if not project.input_files:
            return self.reply(
                task,
                payload={"success": False, "error": f"Project {project_id} has no input_files attached."},
            )

        project_dir = (self.ctx.config.deliverables_dir or Path("data/deliverables")) / f"project_{project_id}"
        project_dir.mkdir(parents=True, exist_ok=True)
        skill_lib = SkillLibrary(self.ctx.db)

        # 1. Dynamic Skill Library execution when explicit skills requested or extended category used
        if requested_skill_ids or project.project_type not in BUILTIN_SCOPES:
            if requested_skill_ids:
                skill_ids = requested_skill_ids
            else:
                hints = f"{project.title} {' '.join(project.scope_requirements)}"
                matched = skill_lib.find_matching_skills(project.project_type, hints)
                skill_ids = [s.skill_id for s in matched[:2]]

            if not skill_ids:
                # Notify MainManagerAgent -> SkillDiscoveryAgent & SkillBuilderAgent
                return self.reply(
                    task,
                    message_type="missing_skill_notification",
                    payload={
                        "success": False,
                        "missing_skill": True,
                        "missing_category": project.project_type,
                        "project_id": project_id,
                        "error": f"No approved skill available in SkillLibrary for '{project.project_type}'.",
                        "message": (
                            f"Missing approved skill for '{project.project_type}'. "
                            "Notifying SkillDiscoveryAgent and SkillBuilderAgent."
                        ),
                    },
                )

            chain_res = skill_lib.execute_chain(
                skill_ids,
                {"input_file": project.input_files[0], "project_id": project_id},
                project_dir,
            )
            deliverable = str(chain_res.get("final_output_file") or "")
            new_correction_count = project.correction_count + (1 if correction_instructions else 0)
            self.ctx.db.update_project(
                project_id,
                status="deliverable_ready_for_qa",
                deliverable_path=deliverable,
                correction_count=new_correction_count,
            )
            self.ctx.db.log_audit(
                self.name,
                "deliverable_generated_via_skills",
                "project",
                project_id,
                details={"skills_executed": skill_ids, "deliverable_path": deliverable},
            )
            return self.reply(
                task,
                payload={
                    "success": True,
                    "project_id": project_id,
                    "deliverable_path": deliverable,
                    "skills_executed": skill_ids,
                    "steps": chain_res["steps"],
                    "correction_count": new_correction_count,
                    "message": f"Executed project #{project_id} using approved skill(s) {skill_ids}.",
                },
            )

        # 2. Built-in high-precision engines (Excel, Data Entry, Data Cleaning, PDF, Web Research)
        fill_missing = "UNSPECIFIED" if ("missing" in correction_instructions.lower()) else None

        if project.project_type in ("pdf_conversion", "pdf_to_excel"):
            pdf_paths = [Path(p) for p in project.input_files]
            for p in pdf_paths:
                if not p.exists():
                    return self.reply(task, payload={"success": False, "error": f"Missing PDF input: {p}"})
            raw_df, file_summaries = extract_pdf_to_dataframe(pdf_paths)
            cleaned_df, metrics = clean_dataframe(raw_df, fill_missing_text=fill_missing)
            xlsx_path = project_dir / f"project_{project_id}_pdf_deliverable.xlsx"
            write_formatted_workbook(cleaned_df, metrics, xlsx_path, sheet_title="Extracted_PDF_Data")
            csv_path = project_dir / f"project_{project_id}_pdf_deliverable.csv"
            cleaned_df.to_csv(csv_path, index=False)
            extra_info: dict[str, Any] = {"csv_path": str(csv_path), "files": file_summaries}

        elif project.project_type == "web_research":
            raw_df = compile_research_to_dataframe(project.input_files)
            cleaned_df, metrics = clean_dataframe(raw_df, fill_missing_text=fill_missing)
            xlsx_path = project_dir / f"project_{project_id}_research_deliverable.xlsx"
            write_formatted_workbook(cleaned_df, metrics, xlsx_path, sheet_title="Research_Findings")
            extra_info = {"research_rows": len(cleaned_df)}

        else:
            frames: list[pd.DataFrame] = []
            for raw_src in project.input_files:
                src = Path(raw_src)
                if not src.exists():
                    return self.reply(task, payload={"success": False, "error": f"Missing data input: {src}"})
                if src.suffix.lower() in (".xlsx", ".xlsm", ".xls"):
                    frames.append(pd.read_excel(src))
                elif src.suffix.lower() == ".json":
                    frames.append(pd.read_json(src))
                else:
                    frames.append(pd.read_csv(src))
            combined = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0]
            cleaned_df, metrics = clean_dataframe(combined, fill_missing_text=fill_missing)
            xlsx_path = project_dir / f"project_{project_id}_excel_deliverable.xlsx"
            write_formatted_workbook(cleaned_df, metrics, xlsx_path, sheet_title="Cleaned_Data")
            extra_info = {"source_files_count": len(frames)}

        new_correction_count = project.correction_count + (1 if correction_instructions else 0)
        self.ctx.db.update_project(
            project_id,
            status="deliverable_ready_for_qa",
            deliverable_path=str(xlsx_path),
            correction_count=new_correction_count,
        )
        self.ctx.db.log_audit(
            self.name,
            "deliverable_generated",
            "project",
            project_id,
            details={
                "project_type": project.project_type,
                "deliverable_path": str(xlsx_path),
                "correction_count": new_correction_count,
                **metrics,
            },
        )
        return self.reply(
            task,
            payload={
                "success": True,
                "project_id": project_id,
                "deliverable_path": str(xlsx_path),
                "metrics": metrics,
                "correction_count": new_correction_count,
                **extra_info,
                "message": (
                    f"Executed {project.project_type} project #{project_id}: "
                    f"{metrics['original_rows']} -> {metrics['final_rows']} clean rows saved to {xlsx_path.name}."
                ),
            },
        )

