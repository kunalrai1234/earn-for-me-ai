"""Hardened isolated skill validation sandbox enforcing AST, filesystem, network, CPU, memory & timeout limits."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import psutil

from ..security import SecurityViolationError


FORBIDDEN_SANDBOX_MODULES = frozenset(
    {
        "socket",
        "http",
        "urllib",
        "requests",
        "httpx",
        "aiohttp",
        "ftplib",
        "smtplib",
        "subprocess",
        "pty",
        "ctypes",
        "freelancing_agency",  # Skills must NEVER import or modify core agency internals
    }
)

FORBIDDEN_SANDBOX_CALLS = frozenset({"eval", "exec", "compile", "__import__", "system", "popen"})


class SandboxSecurityError(SecurityViolationError):
    """Raised when generated skill code violates sandbox filesystem, network, or core integrity policy."""


def audit_skill_source(source_code: str, *, allowed_root: Path | None = None) -> list[str]:
    """Static AST audit blocking network libraries, subprocesses, dynamic exec, and core imports."""
    violations: list[str] = []
    try:
        tree = ast.parse(source_code)
    except SyntaxError as exc:
        return [f"SyntaxError: {exc}"]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top in FORBIDDEN_SANDBOX_MODULES:
                    violations.append(f"Forbidden import '{alias.name}' inside isolated skill.")
        elif isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".")[0]
            if mod in FORBIDDEN_SANDBOX_MODULES:
                violations.append(f"Forbidden from-import '{node.module}' inside isolated skill.")
        elif isinstance(node, ast.Call):
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
            if name in FORBIDDEN_SANDBOX_CALLS:
                violations.append(f"Forbidden dynamic/process call '{name}()' inside isolated skill.")
    return violations


def _build_runner_script(module_path: Path, in_file: Path, out_dir: Path) -> str:
    """Construct an isolated Python runner disabling outbound sockets & enforcing local root boundary."""
    return f"""
import json, socket, importlib.util
from pathlib import Path

ALLOWED_ROOT = Path({str(module_path.parent.resolve())!r}).resolve()
IN_FILE = Path({str(in_file.resolve())!r}).resolve()
OUT_DIR = Path({str(out_dir.resolve())!r}).resolve()

if not str(IN_FILE).startswith(str(ALLOWED_ROOT)) or not str(OUT_DIR).startswith(str(ALLOWED_ROOT)):
    raise PermissionError("Sandbox filesystem boundary violation.")

def _blocked_network(*args, **kwargs):
    raise PermissionError("Outbound network access is disabled inside the skill sandbox.")

socket.socket = _blocked_network
socket.create_connection = _blocked_network

try:
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (15, 15))
except Exception:
    pass

spec = importlib.util.spec_from_file_location("isolated_skill", {str(module_path.resolve())!r})
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
res = mod.run({{"input_file": str(IN_FILE)}}, OUT_DIR)
print("__SANDBOX_RESULT__" + json.dumps(res, default=str))
""".strip()


class SkillSandbox:
    """Executes skill modules, pytest benchmarks, and multi-input practice runs in isolated subprocesses."""

    def __init__(
        self,
        *,
        task_timeout_seconds: float = 20.0,
        pytest_timeout_seconds: float = 45.0,
        memory_limit_mb: int = 512,
    ) -> None:
        self.task_timeout_seconds = task_timeout_seconds
        self.pytest_timeout_seconds = pytest_timeout_seconds
        self.memory_limit_mb = memory_limit_mb

    def _run_subprocess_bounded(
        self, args: list[str], *, cwd: Path, timeout_seconds: float
    ) -> tuple[int, str, str, float, float]:
        env = os.environ.copy()
        env["OMP_NUM_THREADS"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["AGENCY_SANDBOX_MODE"] = "1"

        t0 = time.perf_counter()
        proc = subprocess.Popen(
            args,
            cwd=str(cwd),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        peak_mb = 0.0
        try:
            ps = psutil.Process(proc.pid)
        except Exception:
            ps = None

        while proc.poll() is None:
            if ps is not None:
                try:
                    rss_mb = ps.memory_info().rss / (1024 * 1024)
                    peak_mb = max(peak_mb, rss_mb)
                    if rss_mb > self.memory_limit_mb:
                        proc.kill()
                        stdout, stderr = proc.communicate()
                        raise SandboxSecurityError(
                            f"Sandbox memory limit exceeded ({rss_mb:.1f} MB > {self.memory_limit_mb} MB)."
                        )
                except psutil.Error:
                    pass
            if (time.perf_counter() - t0) > timeout_seconds:
                proc.kill()
                proc.communicate()
                raise TimeoutError(f"Sandbox execution timed out after {timeout_seconds}s.")
            time.sleep(0.03)

        stdout, stderr = proc.communicate()
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return proc.returncode, stdout, stderr, elapsed_ms, round(peak_mb, 2)

    def run_validation(self, *, skill_id: str, module_path: Path) -> dict[str, Any]:
        version_dir = module_path.parent.resolve()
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

        # 0. Static AST security & core-modification audit BEFORE running any code
        source_code = module_path.read_text(encoding="utf-8")
        violations = audit_skill_source(source_code, allowed_root=version_dir)
        if violations:
            return {
                "pytest_passed": False,
                "practice_tasks_total": 0,
                "practice_tasks_passed": 0,
                "output_file_valid": False,
                "accuracy_score": 0.0,
                "error_rate": 1.0,
                "avg_execution_ms": 0.0,
                "security_violations": violations,
                "exec_error": "; ".join(violations),
            }

        # 1. Execute automated pytest suite in isolated subprocess
        rc_py, out_py, err_py, pytest_ms, peak_mem_mb = self._run_subprocess_bounded(
            [sys.executable, "-m", "pytest", str(test_path), "-q"],
            cwd=version_dir,
            timeout_seconds=self.pytest_timeout_seconds,
        )
        pytest_passed = rc_py == 0

        # 2. Execute all practice inputs (5+ distinct tasks) inside isolated subprocesses (no in-process import!)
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
            out_dir = (version_dir / "_validation_output").resolve()
            out_dir.mkdir(parents=True, exist_ok=True)

            for rel_path in practice_list:
                in_file = (version_dir / rel_path).resolve()
                if not in_file.is_relative_to(version_dir):
                    exec_errors.append(f"{rel_path}: Filesystem traversal outside sandbox directory blocked.")
                    practice_details.append({"input": rel_path, "passed": False, "error": "Filesystem boundary violation"})
                    continue
                runner_src = _build_runner_script(module_path, in_file, out_dir)
                try:
                    rc, stdout, stderr, elapsed_ms, mem_mb = self._run_subprocess_bounded(
                        [sys.executable, "-c", runner_src],
                        cwd=version_dir,
                        timeout_seconds=self.task_timeout_seconds,
                    )
                    durations.append(elapsed_ms)
                    peak_mem_mb = max(peak_mem_mb, mem_mb)
                    if rc != 0:
                        err = f"{rel_path}: ExitCode={rc}: {(stderr or stdout)[-250:]}"
                        exec_errors.append(err)
                        practice_details.append({"input": rel_path, "passed": False, "error": err})
                        continue
                    marker_line = next(
                        (ln for ln in stdout.splitlines() if ln.startswith("__SANDBOX_RESULT__")), ""
                    )
                    res = json.loads(marker_line.removeprefix("__SANDBOX_RESULT__")) if marker_line else {}
                    out_file = Path(res["output_file"]).resolve() if isinstance(res, dict) and res.get("output_file") else None
                    valid = bool(
                        out_file
                        and out_file.is_relative_to(version_dir)
                        and out_file.exists()
                        and out_file.stat().st_size > 0
                    )
                    if valid:
                        practice_passed += 1
                    practice_details.append({"input": rel_path, "passed": valid, "ms": elapsed_ms, "peak_mb": mem_mb})
                except Exception as exc:
                    err = f"{rel_path}: {type(exc).__name__}: {exc}"
                    exec_errors.append(err)
                    practice_details.append({"input": rel_path, "passed": False, "error": err})

        output_file_valid = practice_passed > 0 and practice_passed == practice_total
        practice_ratio = (practice_passed / practice_total) if practice_total > 0 else 0.0
        error_rate = round(1.0 - practice_ratio, 4) if practice_total > 0 else (0.0 if pytest_passed else 1.0)
        accuracy = (60.0 if pytest_passed else 0.0) + (40.0 * practice_ratio)
        avg_ms = round(sum(durations) / len(durations), 2) if durations else pytest_ms

        return {
            "pytest_passed": pytest_passed,
            "pytest_returncode": rc_py,
            "pytest_stdout": out_py[-500:],
            "pytest_stderr": err_py[-500:],
            "practice_tasks_total": practice_total,
            "practice_tasks_passed": practice_passed,
            "practice_details": practice_details,
            "output_file_valid": output_file_valid,
            "exec_error": "; ".join(exec_errors),
            "error_rate": error_rate,
            "accuracy_score": round(accuracy, 2),
            "avg_execution_ms": avg_ms,
            "peak_memory_mb": peak_mem_mb,
            "isolated_subprocess": True,
        }
