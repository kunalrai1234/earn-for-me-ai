"""Skill Validator Agent: executes sample tasks and pytest benchmarks before approving skills."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from ..database.schemas import AgentMessage, AgentTask, SkillRecord
from .base import BaseAgent


class SkillValidatorAgent(BaseAgent):
    name = "SkillValidatorAgent"

    def validate_skill(self, skill_id: str) -> tuple[bool, SkillRecord, dict[str, Any]]:
        rec = self.ctx.db.get_skill(skill_id)
        if rec is None:
            raise ValueError(f"Skill '{skill_id}' not found in skills_registry.")

        mod_path = Path(rec.module_path)
        version_dir = mod_path.parent
        manifest_path = version_dir / "manifest.json"
        test_path = version_dir / "test_skill.py"

        if not mod_path.exists() or not test_path.exists():
            rec.validation_status = "failed"
            rec.production_approval_status = "rejected"
            rec.test_results = {"error": "Missing skill.py or test_skill.py"}
            self.ctx.db.upsert_skill(rec)
            return False, rec, rec.test_results

        # 1. Execute pytest test suite in isolated subprocess
        start = time.perf_counter()
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", str(test_path), "-q"],
            cwd=str(version_dir),
            capture_output=True,
            text=True,
            timeout=60,
        )
        pytest_ms = round((time.perf_counter() - start) * 1000.0, 2)
        pytest_passed = proc.returncode == 0

        # 2. Direct sample task execution & output verification
        sample_exec_ok = False
        sample_ms = 0.0
        output_file_valid = False
        exec_error = ""
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            sample_file = version_dir / manifest["sample_file"]
            run_out_dir = version_dir / "_validation_output"
            try:
                spec = importlib.util.spec_from_file_location(f"val_{skill_id}", str(mod_path))
                if spec and spec.loader:
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    t0 = time.perf_counter()
                    res = module.run({"input_file": str(sample_file)}, run_out_dir)
                    sample_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    sample_exec_ok = isinstance(res, dict) and bool(res.get("output_file"))
                    if sample_exec_ok:
                        out_f = Path(res["output_file"])
                        output_file_valid = out_f.exists() and out_f.stat().st_size > 0
            except Exception as exc:
                exec_error = f"{type(exc).__name__}: {exc}"

        # Compute objective accuracy/confidence score
        accuracy = 0.0
        if pytest_passed:
            accuracy += 60.0
        if sample_exec_ok:
            accuracy += 20.0
        if output_file_valid:
            accuracy += 20.0

        min_acc = self.ctx.config.skill_benchmark_min_accuracy
        passed_benchmark = pytest_passed and output_file_valid and accuracy >= min_acc

        rec.accuracy_score = round(accuracy, 2)
        rec.avg_execution_ms = sample_ms if sample_ms > 0 else pytest_ms
        rec.validation_status = "passed" if passed_benchmark else "failed"
        rec.production_approval_status = "approved" if passed_benchmark else "rejected"
        rec.test_results = {
            "pytest_passed": pytest_passed,
            "pytest_returncode": proc.returncode,
            "pytest_stdout": proc.stdout[-500:],
            "pytest_stderr": proc.stderr[-500:],
            "sample_exec_ok": sample_exec_ok,
            "output_file_valid": output_file_valid,
            "exec_error": exec_error,
            "confidence_score": rec.accuracy_score,
        }
        self.ctx.db.upsert_skill(rec)

        if passed_benchmark:
            self.ctx.db.update_skill_gap_status(rec.skill_name, "approved")

        self.ctx.db.log_audit(
            self.name,
            "skill_validated",
            "skill",
            skill_id,
            details={
                "passed": passed_benchmark,
                "accuracy_score": rec.accuracy_score,
                "avg_execution_ms": rec.avg_execution_ms,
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
                    "validation_status": rec.validation_status,
                    "production_approval_status": rec.production_approval_status,
                    "accuracy_score": rec.accuracy_score,
                    "test_results": results,
                    "improvement_feedback": (
                        f"Benchmark failed (accuracy={rec.accuracy_score}%, "
                        f"pytest_passed={results.get('pytest_passed')}, err={results.get('exec_error')})."
                    ),
                    "message": f"Skill '{skill_id}' FAILED validation and was rejected for production.",
                },
            )

        return self.reply(
            task,
            payload={
                "success": True,
                "skill_id": skill_id,
                "version": rec.version,
                "validation_status": rec.validation_status,
                "production_approval_status": rec.production_approval_status,
                "accuracy_score": rec.accuracy_score,
                "avg_execution_ms": rec.avg_execution_ms,
                "message": (
                    f"Skill '{skill_id}' v{rec.version} PASSED benchmarks "
                    f"(accuracy={rec.accuracy_score}%, exec={rec.avg_execution_ms}ms) and is APPROVED."
                ),
            },
        )

