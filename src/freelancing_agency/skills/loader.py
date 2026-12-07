"""Approved Production Skill Loader and multi-skill chain executor."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from ..database.repositories import DatabaseManager
from ..database.schemas import SkillRecord


class SkillNotApprovedError(RuntimeError):
    """Raised when attempting to load or execute a skill without validation & approval."""


class SkillLoader:
    """Loads and chains only validated, production-approved Python skill modules."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def list_approved(self) -> list[SkillRecord]:
        return self.db.list_skills(approved_only=True)

    def find_matching_skills(self, category: str, text_hints: str = "") -> list[SkillRecord]:
        approved = self.list_approved()
        low_hints = text_hints.lower()
        cat_low = category.lower()

        exact: list[SkillRecord] = []
        related: list[SkillRecord] = []
        for sk in approved:
            if sk.category.lower() == cat_low:
                exact.append(sk)
            elif any(tok in sk.skill_name.lower() or tok in sk.category.lower() for tok in low_hints.split() if len(tok) > 3):
                related.append(sk)
        return exact + [r for r in related if r.skill_id not in {e.skill_id for e in exact}]

    def load_module(self, skill_id: str) -> Any:
        rec = self.db.get_skill(skill_id)
        if rec is None:
            raise SkillNotApprovedError(f"Skill '{skill_id}' not found in skills_registry.")
        if rec.validation_status != "passed" or rec.production_approval_status != "approved" or rec.maturity_level < 4:
            raise SkillNotApprovedError(
                f"Skill '{skill_id}' is not production-ready Level 4/5 "
                f"(level={rec.maturity_level}, validation={rec.validation_status}, approval={rec.production_approval_status})."
            )
        mod_path = Path(rec.module_path)
        if not mod_path.exists():
            raise FileNotFoundError(f"Skill module missing at {mod_path}")

        spec = importlib.util.spec_from_file_location(f"agency_skill_{skill_id}", str(mod_path))
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Could not load module spec for {mod_path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def execute_skill(self, skill_id: str, input_data: dict[str, Any], output_dir: Path) -> dict[str, Any]:
        module = self.load_module(skill_id)
        output_dir.mkdir(parents=True, exist_ok=True)
        return module.run(input_data, output_dir)

    def execute_chain(
        self, skill_ids: list[str], initial_input: dict[str, Any], output_dir: Path
    ) -> dict[str, Any]:
        current_input = dict(initial_input)
        step_outputs: list[dict[str, Any]] = []
        for sid in skill_ids:
            res = self.execute_skill(sid, current_input, output_dir)
            step_outputs.append({"skill_id": sid, **res})
            if res.get("output_file"):
                current_input["input_file"] = res["output_file"]
        return {
            "skills_executed": skill_ids,
            "steps": step_outputs,
            "final_output_file": step_outputs[-1].get("output_file") if step_outputs else None,
        }


SkillLibrary = SkillLoader
