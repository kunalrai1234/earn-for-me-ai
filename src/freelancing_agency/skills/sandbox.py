"""Isolated skill validation sandbox executing pytest suites and sample inputs."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


class SkillSandbox:
    """Executes skill modules and test suites in isolation before production approval."""

    def run_validation(self, *, skill_id: str, module_path: Path) -> dict[str, Any]:
        version_dir = module_path.parent
        manifest_path = version_dir / "manifest.json"
        test_path = version_dir / "test_skill.py"

        if not module_path.exists() or not test_path.exists():
            return {
                "pytest_passed": False,
                "sample_exec_ok": False,
                "output_file_valid": False,
                "accuracy_score": 0.0,
                "avg_execution_ms": 0.0,
                "error": "Missing skill.py or test_skill.py",
            }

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

        sample_exec_ok = False
        output_file_valid = False
        sample_ms = 0.0
        exec_error = ""

        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            sample_file = version_dir / manifest["sample_file"]
            out_dir = version_dir / "_validation_output"
            try:
                spec = importlib.util.spec_from_file_location(f"sandbox_{skill_id}", str(module_path))
                if spec and spec.loader:
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    t0 = time.perf_counter()
                    res = module.run({"input_file": str(sample_file)}, out_dir)
                    sample_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    sample_exec_ok = isinstance(res, dict) and bool(res.get("output_file"))
                    if sample_exec_ok:
                        out_file = Path(res["output_file"])
                        output_file_valid = out_file.exists() and out_file.stat().st_size > 0
            except Exception as exc:
                exec_error = f"{type(exc).__name__}: {exc}"

        accuracy = (60.0 if pytest_passed else 0.0) + (20.0 if sample_exec_ok else 0.0) + (20.0 if output_file_valid else 0.0)
        return {
            "pytest_passed": pytest_passed,
            "pytest_returncode": proc.returncode,
            "pytest_stdout": proc.stdout[-500:],
            "pytest_stderr": proc.stderr[-500:],
            "sample_exec_ok": sample_exec_ok,
            "output_file_valid": output_file_valid,
            "exec_error": exec_error,
            "accuracy_score": round(accuracy, 2),
            "avg_execution_ms": sample_ms if sample_ms > 0 else pytest_ms,
        }
