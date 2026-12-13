"""Phase 3 tests: Multi-Provider AI Gateway, OmniRoute discovery/streaming/tools, fallback, INR 0 guard, recursion & cloud reachability."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from freelancing_agency.ai_gateway import (
    AIGateway,
    AllProvidersFailedError,
    GatewayRequest,
    PaidProviderBlockedError,
    RecursiveGatewayCallError,
)
from freelancing_agency.config import AgencyConfig
from freelancing_agency.database.schemas import AIProviderRecord
from freelancing_agency.main import build_context
from freelancing_agency.orchestrator.manager import MainManagerAgent


def _cfg(tmp_path: Path, **overrides: Any) -> AgencyConfig:
    data_dir = tmp_path / "data"
    return AgencyConfig(
        project_root=Path(__file__).resolve().parents[2],
        data_dir=data_dir,
        db_path=data_dir / "phase3.db",
        deliverables_dir=data_dir / "deliverables",
        browser_profiles_dir=data_dir / "browser_profiles",
        skills_library_dir=data_dir / "skills",
        **overrides,
    )


class _DummyResponse:
    def __init__(self, status_code: int, payload: Any = None, lines: list[str] | None = None) -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self._lines = lines or []

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> Any:
        return self._payload

    def iter_lines(self) -> list[str]:
        return self._lines


def test_default_providers_and_omniroute_dynamic_discovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    gw: AIGateway = ctx.ai_gateway

    providers = {p.provider_id for p in ctx.db.list_ai_providers()}
    assert {"omniroute", "gemini", "groq", "openrouter", "ollama", "openai", "anthropic", "deepseek", "custom_openai"} <= providers
    # OmniRoute & Ollama must not hardcode fake models before discovery
    pre_chain_pids = [p.provider_id for p, _ in gw.build_fallback_chain(GatewayRequest(prompt="hi"))]
    assert "omniroute" not in pre_chain_pids
    assert "ollama" not in pre_chain_pids
    omni_rec = next(p for p in ctx.db.list_ai_providers() if p.provider_id == "omniroute")
    assert omni_rec.discovered_models == []

    # Mock OmniRoute /v1/models and /v1/chat/completions (tools + structured output + streaming)
    def fake_get(url: str, **kwargs: Any) -> _DummyResponse:
        if "20128/v1/models" in url:
            return _DummyResponse(200, {"data": [{"id": "omni/free-combo"}, {"id": "omni/coder-pro"}]})
        raise RuntimeError(f"Unexpected GET {url}")

    def fake_post(url: str, **kwargs: Any) -> _DummyResponse:
        body = kwargs.get("json", {})
        if body.get("stream"):
            return _DummyResponse(
                200,
                lines=[
                    'data: {"choices":[{"delta":{"content":"Hello "}}]}',
                    'data: {"choices":[{"delta":{"content":"OmniRoute"}}]}',
                    "data: [DONE]",
                ],
            )
        return _DummyResponse(
            200,
            payload={
                "choices": [
                    {
                        "message": {
                            "content": '{"status":"ok","plan":"clean_excel"}',
                            "tool_calls": [{"id": "tc_1", "function": {"name": "verify_job"}}],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 25, "completion_tokens": 15},
            },
        )

    monkeypatch.setattr("freelancing_agency.ai_gateway.providers.requests.get", fake_get)
    monkeypatch.setattr("freelancing_agency.ai_gateway.providers.requests.post", fake_post)

    conn_res = gw.test_provider_connection("omniroute")
    assert conn_res["reachable"] is True
    assert conn_res["models"] == ["omni/free-combo", "omni/coder-pro"]

    # Non-streaming structured JSON + tool calling
    resp = gw.complete(
        GatewayRequest(
            prompt="Analyze job",
            agent_name="JobHunterAgent",
            task_complexity="coding",
            requires_tools=True,
            requires_structured_output=True,
        )
    )
    assert resp.provider_id == "omniroute"
    assert resp.model == "omni/coder-pro"
    assert resp.structured_json == {"status": "ok", "plan": "clean_excel"}
    assert len(resp.tool_calls) == 1

    # Streaming SSE
    stream_resp = gw.complete(GatewayRequest(prompt="Stream test", stream=True))
    assert stream_resp.text == "Hello OmniRoute"
    assert len(ctx.db.list_ai_usage()) >= 2


def test_fallback_chain_rate_limit_and_free_first_paid_block(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    gw: AIGateway = ctx.ai_gateway

    # Configure OmniRoute rate-limited (429) + Groq free working fallback
    monkeypatch.setenv("GROQ_API_KEY", "test_groq_key")
    omni = next(p for p in ctx.db.list_ai_providers() if p.provider_id == "omniroute")
    omni.discovered_models = ["omni/model-1"]
    ctx.db.upsert_ai_provider(omni)

    def fake_post(url: str, **kwargs: Any) -> _DummyResponse:
        if "20128" in url:
            return _DummyResponse(429, {"error": "rate limit"})
        if "groq.com" in url:
            return _DummyResponse(
                200,
                {"choices": [{"message": {"content": "Groq free fallback succeeded"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}},
            )
        raise RuntimeError(f"Unexpected POST {url}")

    monkeypatch.setattr("freelancing_agency.ai_gateway.providers.requests.post", fake_post)

    resp = gw.complete(GatewayRequest(prompt="Draft summary", max_retries_per_provider=1))
    assert resp.provider_id == "groq"
    assert resp.text == "Groq free fallback succeeded"
    assert any(a["provider_id"] == "omniroute" for a in resp.attempts)

    # Free-first strict guard: disable all free providers leaving only paid ones -> PaidProviderBlockedError!
    for p in ctx.db.list_ai_providers():
        if p.is_free_tier:
            p.enabled = False
            ctx.db.upsert_ai_provider(p)

    with pytest.raises(PaidProviderBlockedError):
        gw.complete(GatewayRequest(prompt="Should not use paid OpenAI silently"))


def test_recursion_guard_all_failed_pause_and_cloud_reachability(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _cfg(tmp_path, worker_environment="cloud_run")
    ctx = build_context(cfg)
    gw: AIGateway = ctx.ai_gateway

    # Localhost OmniRoute and Ollama must NOT be treated as reachable from Cloud Run!
    omni_check = gw.test_provider_connection("omniroute")
    ollama_check = gw.test_provider_connection("ollama")
    assert omni_check["reachable"] is False
    assert "cloud_run" in omni_check["error"]
    assert ollama_check["reachable"] is False

    # All live providers fail without fallback_fn -> raises AllProvidersFailedError & records pause state
    for p in ctx.db.list_ai_providers():
        p.enabled = False
        ctx.db.upsert_ai_provider(p)
    with pytest.raises(AllProvidersFailedError):
        gw.complete(GatewayRequest(prompt="No live providers"))
    assert ctx.db.get_system_state("last_ai_gateway_status") == "paused_all_providers_failed"

    # Re-entry / recursive gateway call guard
    gw_local = AIGateway(_cfg(tmp_path / "local"), ctx.db, ctx.secrets)
    gw_local.register_provider(
        AIProviderRecord(
            provider_id="custom_openai",
            provider_name="Custom",
            base_url="https://mock.local/v1",
            is_free_tier=True,
            enabled=True,
            priority_rank=1,
            discovered_models=["m1"],
        )
    )

    def recursive_post(*args: Any, **kwargs: Any) -> Any:
        gw_local.complete(GatewayRequest(prompt="nested"))

    monkeypatch.setattr("freelancing_agency.ai_gateway.providers.requests.post", recursive_post)
    gw_local.set_routing_mode("manual")
    with pytest.raises(RecursiveGatewayCallError):
        gw_local.complete(GatewayRequest(prompt="nested trigger", preferred_provider_id="custom_openai"))


def test_manager_hinglish_provider_command_and_per_agent_override(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    mgr = MainManagerAgent(ctx)

    assert mgr.parse_command("OmniRoute ko primary provider banao.") == "SET PRIMARY AI PROVIDER"
    res = mgr.execute_command("OmniRoute ko primary provider banao.")
    assert res["primary_provider"]["provider_id"] == "omniroute"
    assert res["primary_provider"]["priority_rank"] == 1

    mgr.ai_gateway.set_agent_model_override("ProposalAgent", "groq", "llama-3.3-70b-versatile")
    override = mgr.ai_gateway.get_agent_model_override("ProposalAgent")
    assert override == {"provider_id": "groq", "model": "llama-3.3-70b-versatile"}

    # Fallback deterministic execution still works cleanly via GatewayGeminiBridge when offline
    resp = ctx.ai_gateway.complete(
        GatewayRequest(
            prompt="hello",
            fallback_fn=lambda: json.dumps({"ok": True}),
            requires_structured_output=True,
        )
    )
    assert resp.used_live_api is False
    assert resp.structured_json == {"ok": True}


def test_anthropic_and_ollama_adapters_and_gateway_health(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _cfg(tmp_path)
    ctx = build_context(cfg)
    gw: AIGateway = ctx.ai_gateway
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test_anth_key")

    def fake_get(url: str, **kwargs: Any) -> _DummyResponse:
        if "11434/api/tags" in url:
            return _DummyResponse(200, {"models": [{"name": "llama3.2:latest"}]})
        if "anthropic.com/v1/models" in url:
            return _DummyResponse(200, {"data": [{"id": "claude-3-5-haiku-latest"}]})
        raise RuntimeError(f"Unexpected GET {url}")

    def fake_post(url: str, **kwargs: Any) -> _DummyResponse:
        if "11434/api/chat" in url:
            return _DummyResponse(
                200,
                {"message": {"content": "Local Ollama response"}, "prompt_eval_count": 12, "eval_count": 6},
            )
        if "anthropic.com/v1/messages" in url:
            return _DummyResponse(
                200,
                {"content": [{"text": "Anthropic response"}], "usage": {"input_tokens": 20, "output_tokens": 10}},
            )
        raise RuntimeError(f"Unexpected POST {url}")

    monkeypatch.setattr("freelancing_agency.ai_gateway.providers.requests.get", fake_get)
    monkeypatch.setattr("freelancing_agency.ai_gateway.providers.requests.post", fake_post)

    ollama_conn = gw.test_provider_connection("ollama")
    assert ollama_conn["reachable"] is True
    assert ollama_conn["models"] == ["llama3.2:latest"]

    gw.set_routing_mode("manual")
    ol_resp = gw.complete(GatewayRequest(prompt="Test ollama", preferred_provider_id="ollama"))
    assert ol_resp.text == "Local Ollama response"
    assert ol_resp.estimated_cost_usd == 0.0

    anth_conn = gw.test_provider_connection("anthropic")
    assert anth_conn["reachable"] is True
    anth_resp = gw.complete(
        GatewayRequest(prompt="Test anthropic", preferred_provider_id="anthropic", paid_provider_approved=True)
    )
    assert anth_resp.text == "Anthropic response"
    assert anth_resp.estimated_cost_usd > 0.0

    summary = gw.get_status_summary()
    assert summary["routing_mode"] == "manual"
    assert summary["free_first_budget_target_inr"] == 0.0

