"""Compliant interactive Google Colab session runner (no web servers, daemons, or keep-alives)."""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import pandas as pd

from ..agents.base import AgentContext
from ..config import ExecutionMode
from ..database.schemas import WorkerCheckpoint, WorkerRegistration, utc_now_iso
from ..integrations.storage import build_storage_backend
from ..orchestrator.manager import MainManagerAgent
from ..portfolio.generator import SharedPortfolioGenerator
from ..security import SecurityViolationError

ALLOWED_COLAB_TASKS: frozenset[str] = frozenset(
    {
        "skill_development",
        "practice_project",
        "data_analysis",
        "portfolio_sample",
        "code_testing",
        "file_processing",
    }
)

FORBIDDEN_COLAB_MODES: frozenset[str] = frozenset(
    {
        "web_server",
        "remote_desktop",
        "persistent_worker",
        "background_daemon",
        "keep_alive",
        "unattended_production",
    }
)


def assert_colab_task_allowed(task_kind: str) -> str:
    """Reject forbidden Colab patterns (servers, keep-alive, unattended daemons) and allow interactive tasks."""
    norm = (task_kind or "").strip().lower()
    if norm in FORBIDDEN_COLAB_MODES:
        raise SecurityViolationError(
            f"Colab usage restriction violation: '{norm}' is forbidden in free/interactive Colab mode."
        )
    if norm not in ALLOWED_COLAB_TASKS:
        raise SecurityViolationError(
            f"Unsupported Colab task '{norm}'. Allowed: {sorted(ALLOWED_COLAB_TASKS)}."
        )
    return norm


class ColabSessionRunner:
    """Runs bounded, human-interactive Colab notebook workflows with validation, export, and checkpointing."""

    def __init__(self, ctx: AgentContext, *, session_id: str | None = None) -> None:
        self.ctx = ctx
        self.session_id = session_id or f"colab_{uuid.uuid4().hex[:8]}"
        self.manager = MainManagerAgent(ctx)
        self.storage = build_storage_backend(ctx.config)
        self.selected_task: dict[str, Any] | None = None
        self.last_result: dict[str, Any] | None = None
        self.validation_report: dict[str, Any] | None = None
        self.export_report: dict[str, Any] | None = None
        self._ended = False

        self.ctx.db.register_worker(
            WorkerRegistration(
                worker_id=self.session_id,
                worker_name="Google Colab Interactive Notebook",
                environment="colab",
                arch="x86_64",
                capabilities=sorted(ALLOWED_COLAB_TASKS),
                status="idle",
                metadata={
                    "interactive_notebook_only": True,
                    "always_online_worker": False,
                },
            )
        )

    def select_task(self, task_kind: str, **params: Any) -> dict[str, Any]:
        norm = assert_colab_task_allowed(task_kind)
        self.selected_task = {"task_kind": norm, "params": params, "selected_at": utc_now_iso()}
        self.ctx.db.log_audit(
            "ColabSessionRunner",
            "colab_task_selected",
            "colab_session",
            self.session_id,
            details={"task_kind": norm, "params": params},
        )
        return self.selected_task

    def run_selected_task(self) -> dict[str, Any]:
        if not self.selected_task:
            raise ValueError("Call select_task(...) before run_selected_task().")
        if self._ended:
            raise RuntimeError("Colab session has already ended.")

        kind = self.selected_task["task_kind"]
        params = dict(self.selected_task.get("params", {}))
        run_id = self.ctx.run_id or self.session_id

        if kind == "skill_development":
            out = self.manager.learn_skills(
                run_id,
                categories=params.get("categories") or ["excel_automation"],
                max_skills=int(params.get("max_skills", 1)),
            )
            artifacts = []
        elif kind == "portfolio_sample":
            gen = SharedPortfolioGenerator(self.ctx.config, self.ctx.db)
            out = gen.generate_sample(
                str(params.get("category", "excel_dashboards")),
                platform_variant=str(params.get("platform_variant", "general")),
            )
            artifacts = [
                p
                for p in (
                    out.get("output_file") or out.get("output_path"),
                    out.get("preview_image") or out.get("preview_path"),
                )
                if p
            ]
        elif kind in {"practice_project", "data_analysis", "file_processing"}:
            out_dir = self.ctx.config.deliverables_dir / "colab_practice" / self.session_id
            out_dir.mkdir(parents=True, exist_ok=True)
            rows = params.get("rows") or [
                {"item": "Widget A", "region": "North", "revenue_usd": 420.0, "units": 14},
                {"item": "Widget B", "region": "South", "revenue_usd": 610.0, "units": 20},
                {"item": "Widget A", "region": "North", "revenue_usd": 420.0, "units": 14},
            ]
            df = pd.DataFrame(rows).drop_duplicates().reset_index(drop=True)
            xlsx_path = out_dir / f"{kind}_output.xlsx"
            summary_path = out_dir / f"{kind}_summary.json"
            df.to_excel(xlsx_path, index=False)
            summary = {
                "label": "DEMO / PRACTICE WORK",
                "task_kind": kind,
                "row_count": len(df),
                "total_revenue_usd": float(df["revenue_usd"].sum()) if "revenue_usd" in df.columns else 0.0,
                "generated_at": utc_now_iso(),
            }
            summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
            out = {"status": "completed", **summary, "output_path": str(xlsx_path), "summary_path": str(summary_path)}
            artifacts = [str(xlsx_path), str(summary_path)]
        elif kind == "code_testing":
            test_target = str(params.get("test_path", "tests/unit/test_phase1_control_plane.py"))
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", test_target],
                cwd=str(self.ctx.config.project_root),
                capture_output=True,
                text=True,
                timeout=120,
            )
            out = {
                "status": "passed" if proc.returncode == 0 else "failed",
                "returncode": proc.returncode,
                "test_target": test_target,
                "stdout": proc.stdout[-1500:],
                "stderr": proc.stderr[-500:],
            }
            artifacts = []
        else:  # pragma: no cover
            raise SecurityViolationError(f"Unsupported task: {kind}")

        self.last_result = {
            "session_id": self.session_id,
            "task_kind": kind,
            "result": out,
            "artifacts": artifacts,
            "execution_mode_note": ExecutionMode.MANUAL.value,
        }
        return self.last_result

    def validate_result(self) -> dict[str, Any]:
        if not self.last_result:
            raise ValueError("Call run_selected_task() before validate_result().")

        issues: list[str] = []
        artifacts = [Path(p) for p in self.last_result.get("artifacts", [])]
        for art in artifacts:
            if not art.exists():
                issues.append(f"Missing expected artifact: {art}")
            elif art.stat().st_size <= 0:
                issues.append(f"Empty artifact generated: {art}")

        kind = self.last_result["task_kind"]
        res = self.last_result["result"]
        if kind == "code_testing" and int(res.get("returncode", 1)) != 0:
            issues.append(f"Pytest exited with non-zero code {res.get('returncode')}")
        if kind == "portfolio_sample" and not res.get("qa_report"):
            issues.append("Portfolio sample missing QA report.")

        passed = len(issues) == 0
        self.validation_report = {
            "passed": passed,
            "issues": issues,
            "checked_artifacts": [str(a) for a in artifacts],
            "validated_at": utc_now_iso(),
        }
        return self.validation_report

    def export_results(self, *, export_dir: Path | None = None) -> dict[str, Any]:
        if not self.validation_report:
            self.validate_result()
        dest_root = (
            Path(export_dir)
            if export_dir is not None
            else (self.ctx.config.deliverables_dir / "colab_exports" / self.session_id)
        )
        dest_root.mkdir(parents=True, exist_ok=True)
        uploaded_uris: list[str] = []
        for art_str in (self.last_result or {}).get("artifacts", []):
            art = Path(art_str)
            if art.exists():
                uploaded_uris.append(
                    self.storage.upload_file(art, f"colab/{self.session_id}/{art.name}")
                )

        manifest_path = dest_root / "colab_session_manifest.json"
        manifest = {
            "session_id": self.session_id,
            "selected_task": self.selected_task,
            "validation_report": self.validation_report,
            "uploaded_uris": uploaded_uris,
            "exported_at": utc_now_iso(),
        }
        manifest_path.write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")
        self.export_report = {
            "manifest_path": str(manifest_path),
            "uploaded_uris": uploaded_uris,
            "status": "exported",
        }
        return self.export_report

    def save_checkpoint(self, *, stage: str = "ready_to_finish") -> dict[str, Any]:
        ckpt = WorkerCheckpoint(
            worker_id=self.session_id,
            run_id=self.ctx.run_id or self.session_id,
            last_task_id=str((self.selected_task or {}).get("task_kind", "idle")),
            state={
                "stage": stage,
                "interactive_notebook_only": True,
                "selected_task": self.selected_task,
                "validation_passed": bool((self.validation_report or {}).get("passed", False)),
                "export_report": self.export_report,
            },
            status="checkpointed",
        )
        self.ctx.db.save_worker_checkpoint(ckpt)
        return {"worker_id": self.session_id, "stage": stage, "saved": True}

    def end_session(self) -> dict[str, Any]:
        self._ended = True
        self.ctx.db.save_worker_checkpoint(
            WorkerCheckpoint(
                worker_id=self.session_id,
                run_id=self.ctx.run_id or self.session_id,
                last_task_id=str((self.selected_task or {}).get("task_kind", "idle")),
                state={"stage": "session_ended", "interactive_notebook_only": True},
                status="ended_cleanly",
            )
        )
        self.ctx.db.register_worker(
            WorkerRegistration(
                worker_id=self.session_id,
                worker_name="Google Colab Interactive Notebook",
                environment="colab",
                arch="x86_64",
                capabilities=sorted(ALLOWED_COLAB_TASKS),
                status="offline",
                metadata={"interactive_notebook_only": True, "always_online_worker": False},
            )
        )
        self.ctx.db.log_audit(
            "ColabSessionRunner",
            "colab_session_ended",
            "colab_session",
            self.session_id,
            details={"selected_task": (self.selected_task or {}).get("task_kind", "")},
        )
        return {"session_id": self.session_id, "status": "ended_cleanly"}
