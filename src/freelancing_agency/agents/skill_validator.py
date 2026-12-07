"""Skill Validator Agent: executes pytest + 5 practice tasks and assigns Maturity Levels 1-5."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..database.schemas import (
    AgentMessage,
    AgentTask,
    SKILL_MATURITY_LABELS,
    SkillMaturityLevel,
    SkillRecord,
)
from ..skills.sandbox import SkillSandbox
from .base import BaseAgent


class SkillValidatorAgent(BaseAgent):
    name = "SkillValidatorAgent"

    def __init__(self, ctx, sandbox: SkillSandbox | None = None) -> None:
        super().__init__(ctx)
        self.sandbox = sandbox or SkillSandbox()

    def _compute_maturity_level(
        self,
        *,
        pytest_passed: bool,
        practice_passed: int,
        practice_total: int,
        accuracy: float,
        avg_ms: float,
        error_rate: float,
    ) -> int:
        min_acc = self.ctx.config.skill_benchmark_min_accuracy
        if not pytest_passed and practice_passed == 0:
            return SkillMaturityLevel.LEARNING.value  # LEVEL 1
        if not pytest_passed or practice_passed < max(1, min(3, practice_total)):
            return SkillMaturityLevel.BASIC_IMPLEMENTATION.value  # LEVEL 2
        if accuracy < min_acc or (practice_total >= 5 and practice_passed < 5):
            return SkillMaturityLevel.TESTED_CAPABILITY.value  # LEVEL 3
        if accuracy == 100.0 and practice_passed >= 5 and error_rate == 0.0 and avg_ms < 2000.0:
            return SkillMaturityLevel.ADVANCED_CAPABILITY.value  # LEVEL 5
        return SkillMaturityLevel.PRODUCTION_READY.value  # LEVEL 4

    def validate_skill(self, skill_id: str) -> tuple[bool, SkillRecord, dict[str, Any]]:
        rec = self.ctx.db.get_skill(skill_id)
        if rec is None:
            raise ValueError(f"Skill '{skill_id}' not found in skills_registry.")

        results = self.sandbox.run_validation(skill_id=skill_id, module_path=Path(rec.module_path))
        maturity_level = self._compute_maturity_level(
            pytest_passed=bool(results["pytest_passed"]),
            practice_passed=int(results["practice_tasks_passed"]),
            practice_total=int(results["practice_tasks_total"]),
            accuracy=float(results["accuracy_score"]),
            avg_ms=float(results["avg_execution_ms"]),
            error_rate=float(results["error_rate"]),
        )
        # Only Level 4 and Level 5 skills can be approved for client production projects
        passed_benchmark = (
            maturity_level >= SkillMaturityLevel.PRODUCTION_READY.value
            and bool(results["pytest_passed"])
            and bool(results["output_file_valid"])
        )

        rec.accuracy_score = float(results["accuracy_score"])
        rec.avg_execution_ms = float(results["avg_execution_ms"])
        rec.error_rate = float(results["error_rate"])
        rec.practice_tasks_completed = int(results["practice_tasks_passed"])
        rec.maturity_level = maturity_level
        rec.maturity_label = SKILL_MATURITY_LABELS[maturity_level]
        rec.validation_status = "passed" if passed_benchmark else "failed"
        rec.production_approval_status = "approved" if passed_benchmark else "rejected"
        rec.test_results = {**results, "maturity_level": maturity_level, "maturity_label": rec.maturity_label}

        self.ctx.db.upsert_skill(rec, changelog=f"Validated at {rec.maturity_label} ({rec.accuracy_score}%)")
        self.ctx.db.save_skill_test(
            skill_id=skill_id,
            version=rec.version,
            passed=passed_benchmark,
            accuracy_score=rec.accuracy_score,
            execution_ms=rec.avg_execution_ms,
            report=rec.test_results,
        )

        if passed_benchmark:
            self.ctx.db.update_skill_gap_status(rec.skill_name, "approved")

        self.ctx.db.log_audit(
            self.name,
            "skill_validated",
            "skill",
            skill_id,
            details={
                "passed": passed_benchmark,
                "maturity_level": maturity_level,
                "practice_tasks_passed": rec.practice_tasks_completed,
                "accuracy_score": rec.accuracy_score,
            },
        )
        return passed_benchmark, rec, rec.test_results

    def handle_task(self, task: AgentTask) -> AgentMessage:
        skill_id = str(task.input_data["skill_id"])
        passed, rec, results = self.validate_skill(skill_id)
        if not passed:
            return self.reply(
                task,
                message_type="skill_improvement_request",
                payload={
                    "success": False,
                    "skill_id": skill_id,
                    "maturity_level": rec.maturity_level,
                    "maturity_label": rec.maturity_label,
                    "validation_status": rec.validation_status,
                    "production_approval_status": rec.production_approval_status,
                    "accuracy_score": rec.accuracy_score,
                    "practice_tasks_completed": rec.practice_tasks_completed,
                    "test_results": results,
                    "improvement_feedback": (
                        f"Benchmark failed ({rec.maturity_label}, accuracy={rec.accuracy_score}%, "
                        f"practice={rec.practice_tasks_completed}/{results.get('practice_tasks_total')}, "
                        f"err={results.get('exec_error')})."
                    ),
                    "message": f"Skill '{skill_id}' rejected ({rec.maturity_label}).",
                },
            )

        return self.reply(
            task,
            payload={
                "success": True,
                "skill_id": skill_id,
                "version": rec.version,
                "maturity_level": rec.maturity_level,
                "maturity_label": rec.maturity_label,
                "validation_status": rec.validation_status,
                "production_approval_status": rec.production_approval_status,
                "accuracy_score": rec.accuracy_score,
                "practice_tasks_completed": rec.practice_tasks_completed,
                "avg_execution_ms": rec.avg_execution_ms,
                "message": (
                    f"Skill '{skill_id}' v{rec.version} achieved {rec.maturity_label} "
                    f"(accuracy={rec.accuracy_score}%, {rec.practice_tasks_completed} practice tasks passed)."
                ),
            },
        )
