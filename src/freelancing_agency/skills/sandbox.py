"""Isolated skill validation sandbox executing pytest suites and 5+ practice tasks."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


class SkillSandbox:
    """Executes skill modules, pytest benchmarks, and multi-input practice runs safely."""

    def run_validation(self, *, skill_id: str, module_path: Path) -> dict[str, Any]:
        version_dir = module_path.parent
        manifest_path = version_dir / "manifest.json"
        test_path = version_dir / "test_skill.py"

        if not module_path.exists() or not test_path.exists():
            return {
                "pytest_passed": False,
                "practice_tasks_total": 0,
                "practice_tasks_passed": 0,
                "output_file_valid": False,
                "accuracy_score": 0.0,
                "error_rate": 1.0,
                "avg_execution_ms": 0.0,
                "error": "Missing skill.py or test_skill.py",
            }

        # 1. Execute automated pytest suite in isolated subprocess
        t_pytest = time.perf_counter()
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", str(test_path), "-q"],
            cwd=str(version_dir),
            capture_output=True,
            text=True,
            timeout=60,
        )
        pytest_ms = round((time.perf_counter() - t_pytest) * 1000.0, 2)
        pytest_passed = proc.returncode == 0

        # 2. Execute all practice inputs (5+ distinct tasks) & verify outputs
        practice_passed = 0
        practice_total = 0
        practice_details: list[dict[str, Any]] = []
        durations: list[float] = []
        exec_errors: list[str] = []

        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            practice_list = list(manifest.get("practice_files") or [])
            if not practice_list and manifest.get("sample_file"):
                practice_list = [manifest["sample_file"]]
            practice_total = len(practice_list)
            out_dir = version_dir / "_validation_output"

            try:
                spec = importlib.util.spec_from_file_location(f"sandbox_{skill_id}", str(module_path))
                if spec and spec.loader:
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    for rel_path in practice_list:
                        in_file = version_dir / rel_path
                        t0 = time.perf_counter()
                        try:
                            res = module.run({"input_file": str(in_file)}, out_dir)
                            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                            durations.append(elapsed_ms)
                            out_file = Path(res["output_file"]) if isinstance(res, dict) and res.get("output_file") else None
                            valid = bool(out_file and out_file.exists() and out_file.stat().st_size > 0)
                            if valid:
                                practice_passed += 1
                            practice_details.append({"input": rel_path, "passed": valid, "ms": elapsed_ms})
                        except Exception as exc:
                            err = f"{rel_path}: {type(exc).__name__}: {exc}"
                            exec_errors.append(err)
                            practice_details.append({"input": rel_path, "passed": False, "error": err})
            except Exception as exc:
                exec_errors.append(f"LoadError: {type(exc).__name__}: {exc}")

        output_file_valid = practice_passed > 0 and practice_passed == practice_total
        practice_ratio = (practice_passed / practice_total) if practice_total > 0 else 0.0
        error_rate = round(1.0 - practice_ratio, 4) if practice_total > 0 else (0.0 if pytest_passed else 1.0)
        accuracy = (60.0 if pytest_passed else 0.0) + (40.0 * practice_ratio)
        avg_ms = round(sum(durations) / len(durations), 2) if durations else pytest_ms

        return {
            "pytest_passed": pytest_passed,
            "pytest_returncode": proc.returncode,
            "pytest_stdout": proc.stdout[-500:],
            "pytest_stderr": proc.stderr[-500:],
            "practice_tasks_total": practice_total,
            "practice_tasks_passed": practice_passed,
            "practice_details": practice_details,
            "output_file_valid": output_file_valid,
            "exec_error": "; ".join(exec_errors),
            "error_rate": error_rate,
            "accuracy_score": round(accuracy, 2),
            "avg_execution_ms": avg_ms,
        }
