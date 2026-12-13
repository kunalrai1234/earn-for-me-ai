"""Phase 7 tests: isolated sandbox AST/network/FS/memory enforcement and Shared Portfolio generation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from freelancing_agency.agents.skill_builder import SkillBuilderAgent
from freelancing_agency.agents.skill_validator import SkillValidatorAgent
from freelancing_agency.config import AgencyConfig
from freelancing_agency.database.schemas import AgentTask, SkillRecord
from freelancing_agency.main import build_context
from freelancing_agency.portfolio import PORTFOLIO_CATEGORIES, SharedPortfolioGenerator
from freelancing_agency.security import SecurityViolationError
from freelancing_agency.skills.sandbox import SkillSandbox, audit_skill_source


def _cfg(tmp_path: Path) -> AgencyConfig:
    data_dir = tmp_path / "data"
    return AgencyConfig(
        project_root=Path(__file__).resolve().parents[2],
        data_dir=data_dir,
        db_path=data_dir / "phase7.db",
        deliverables_dir=data_dir / "deliverables",
        browser_profiles_dir=data_dir / "browser_profiles",
        skills_library_dir=data_dir / "skills",
    )


def test_sandbox_blocks_network_core_imports_eval_and_path_traversal(tmp_path: Path) -> None:
    malicious_net = "import socket\ndef run(d, o):\n    return {'output_file': ''}\n"
    net_violations = audit_skill_source(malicious_net)
    assert any("socket" in v for v in net_violations)

    malicious_core = "from freelancing_agency.security import SecretStore\ndef run(d, o): pass\n"
    core_violations = audit_skill_source(malicious_core)
    assert any("freelancing_agency" in v for v in core_violations)

    malicious_exec = "def run(d, o):\n    eval('1+1')\n"
    exec_violations = audit_skill_source(malicious_exec)
    assert any("eval" in v for v in exec_violations)

    # Path traversal out of skills_library_dir MUST fail cleanly in SkillBuilderAgent
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    builder = SkillBuilderAgent(ctx)
    with pytest.raises(SecurityViolationError):
        builder.build_skill(category="data_analysis", skill_id="../../core_tamper")

    # Sandbox runtime rejects malicious code without executing in host process
    skill_dir = tmp_path / "unsafe_skill" / "v1.0.0"
    skill_dir.mkdir(parents=True)
    mod_path = skill_dir / "skill.py"
    mod_path.write_text(malicious_net, encoding="utf-8")
    (skill_dir / "test_skill.py").write_text("def test_ok(): assert True\n", encoding="utf-8")
    res = SkillSandbox().run_validation(skill_id="unsafe_net", module_path=mod_path)
    assert res["pytest_passed"] is False
    assert "security_violations" in res


def test_isolated_subprocess_skill_validation_and_filesystem_boundary(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    builder = SkillBuilderAgent(ctx)
    validator = SkillValidatorAgent(ctx)

    rec = builder.build_skill(category="data_analysis", skill_id="iso_kpi_skill")
    passed, validated_rec, report = validator.validate_skill("iso_kpi_skill")
    assert passed is True
    assert report.get("isolated_subprocess") is True
    assert validated_rec.practice_tasks_completed == 5
    assert validated_rec.maturity_level >= 4

    # Verify manifest path traversal outside version_dir is blocked by sandbox
    manifest_path = Path(rec.module_path).parent / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["practice_files"].append("../../secret_outside.csv")
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    traversal_res = SkillSandbox().run_validation(skill_id="iso_kpi_skill", module_path=Path(rec.module_path))
    assert "Filesystem boundary violation" in str(traversal_res["practice_details"][-1])


def test_shared_portfolio_all_categories_preview_qa_and_approval(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    gen = SharedPortfolioGenerator(cfg, ctx.db)

    assert len(PORTFOLIO_CATEGORIES) >= 10
    for cat in ("excel_data_cleaning", "excel_dashboards", "pdf_conversion", "powerpoint_presentations", "word_documents"):
        res = gen.generate_sample(cat, platform_variant="contra")
        assert res["label"] == "DEMO PROJECT"
        assert res["status"] == "awaiting_approval"
        assert Path(res["output_file"]).exists()
        assert Path(res["preview_image"]).exists()
        assert Path(res["output_dir"], "QUALITY_REPORT.json").exists()
        assert Path(res["output_dir"], "PORTFOLIO_CASE_STUDY.md").exists()
        assert res["qa_report"]["qa_passed"] is True

    # Newly validated custom skill category works too
    skill_demo = gen.generate_sample("custom_newly_validated_skill", custom_title="Validated Parser (DEMO PROJECT)")
    assert skill_demo["label"] == "DEMO PROJECT"
    assert len(ctx.db.list_portfolio_projects()) == 6
    pub_approvals = [a for a in ctx.db.list_approvals(status="pending") if a["action"] == "portfolio_publication"]
    assert len(pub_approvals) == 6
    assert all(a["content_hash"] != "" for a in pub_approvals)
