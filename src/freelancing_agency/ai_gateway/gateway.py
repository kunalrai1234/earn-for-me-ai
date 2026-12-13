"""Centralized Multi-Provider AI Gateway with OmniRoute, routing modes, fallback chain, and INR 0 guard."""

from __future__ import annotations

import json
import threading
import time
from typing import TYPE_CHECKING, Any, Callable

from ..config import AgencyConfig
from ..cost_control import CostController
from ..database.repository_interface import AgencyRepository
from ..database.schemas import AIProviderRecord, AIUsageRecord
from ..security import SecretStore

if TYPE_CHECKING:
    from ..integrations.gemini import GeminiClient, GeminiResponse
from .providers import (
    AnthropicAdapter,
    DirectGeminiAdapter,
    GatewayRequest,
    GatewayResponse,
    OllamaAdapter,
    OpenAICompatibleAdapter,
    ProviderRateLimitError,
    ProviderUnavailableError,
    is_local_endpoint,
)


VALID_ROUTING_MODES = {"free_first", "balanced", "high_quality", "manual"}


class RecursiveGatewayCallError(RuntimeError):
    """Raised when an AI gateway execution attempts to recursively re-enter AIGateway."""


class PaidProviderBlockedError(RuntimeError):
    """Raised when free_first mode blocks silently switching to a paid provider without approval."""


class AllProvidersFailedError(RuntimeError):
    """Raised when all eligible providers fail and the affected task must be paused."""


PROVIDER_SECRET_KEYS: dict[str, tuple[str, str]] = {
    "omniroute": ("omniroute_api_key", "OMNIROUTE_API_KEY"),
    "gemini": ("gemini_api_key", "GEMINI_API_KEY"),
    "openai": ("openai_api_key", "OPENAI_API_KEY"),
    "anthropic": ("anthropic_api_key", "ANTHROPIC_API_KEY"),
    "openrouter": ("openrouter_api_key", "OPENROUTER_API_KEY"),
    "deepseek": ("deepseek_api_key", "DEEPSEEK_API_KEY"),
    "groq": ("groq_api_key", "GROQ_API_KEY"),
    "custom_openai": ("custom_openai_api_key", "CUSTOM_OPENAI_API_KEY"),
}


class AIGateway:
    """Single shared AI gateway handling model discovery, routing, fallback, and cost/usage logging."""

    def __init__(
        self,
        config: AgencyConfig,
        repo: AgencyRepository,
        secrets: SecretStore | None = None,
        gemini_client: GeminiClient | None = None,
    ) -> None:
        self.config = config
        self.repo = repo
        self.secrets = secrets or SecretStore()
        self.cost = CostController(config, repo)  # type: ignore[arg-type]
        self._guard = threading.local()

        self._adapters: dict[str, Any] = {
            "omniroute": OpenAICompatibleAdapter(require_api_key=False, cost_per_1k_tokens=0.0),
            "gemini": DirectGeminiAdapter(gemini_client=gemini_client, secrets=self.secrets),
            "groq": OpenAICompatibleAdapter(require_api_key=True, cost_per_1k_tokens=0.0),
            "openrouter": OpenAICompatibleAdapter(require_api_key=True, cost_per_1k_tokens=0.0),
            "ollama": OllamaAdapter(),
            "openai": OpenAICompatibleAdapter(require_api_key=True, cost_per_1k_tokens=0.002),
            "anthropic": AnthropicAdapter(cost_per_1k_tokens=0.003),
            "deepseek": OpenAICompatibleAdapter(require_api_key=True, cost_per_1k_tokens=0.0005),
            "custom_openai": OpenAICompatibleAdapter(require_api_key=False, cost_per_1k_tokens=0.0),
        }
        self._ensure_default_providers()

    def _ensure_default_providers(self) -> None:
        if self.repo.list_ai_providers():
            return
        defaults = [
            AIProviderRecord(
                provider_id="omniroute",
                provider_name="OmniRoute",
                provider_type="omniroute",
                base_url=self.config.omniroute_base_url,
                is_free_tier=True,
                enabled=True,
                priority_rank=10,
            ),
            AIProviderRecord(
                provider_id="gemini",
                provider_name="Google Gemini Direct",
                provider_type="gemini",
                base_url="https://generativelanguage.googleapis.com",
                is_free_tier=True,
                enabled=True,
                priority_rank=20,
            ),
            AIProviderRecord(
                provider_id="groq",
                provider_name="Groq API",
                provider_type="openai_compatible",
                base_url="https://api.groq.com/openai/v1",
                is_free_tier=True,
                enabled=True,
                priority_rank=30,
            ),
            AIProviderRecord(
                provider_id="openrouter",
                provider_name="OpenRouter",
                provider_type="openai_compatible",
                base_url="https://openrouter.ai/api/v1",
                is_free_tier=True,
                enabled=True,
                priority_rank=40,
            ),
            AIProviderRecord(
                provider_id="ollama",
                provider_name="Ollama Local",
                provider_type="ollama",
                base_url="http://localhost:11434",
                is_free_tier=True,
                enabled=True,
                priority_rank=50,
                supports_tools=False,
            ),
            AIProviderRecord(
                provider_id="deepseek",
                provider_name="DeepSeek API",
                provider_type="openai_compatible",
                base_url="https://api.deepseek.com/v1",
                is_free_tier=False,
                enabled=True,
                priority_rank=60,
            ),
            AIProviderRecord(
                provider_id="openai",
                provider_name="OpenAI API",
                provider_type="openai_compatible",
                base_url="https://api.openai.com/v1",
                is_free_tier=False,
                enabled=True,
                priority_rank=70,
            ),
            AIProviderRecord(
                provider_id="anthropic",
                provider_name="Anthropic API",
                provider_type="anthropic",
                base_url="https://api.anthropic.com/v1",
                is_free_tier=False,
                enabled=True,
                priority_rank=80,
            ),
            AIProviderRecord(
                provider_id="custom_openai",
                provider_name="Custom OpenAI-Compatible",
                provider_type="openai_compatible",
                base_url="",
                is_free_tier=True,
                enabled=False,
                priority_rank=90,
            ),
        ]
        for prov in defaults:
            self.repo.upsert_ai_provider(prov)

    def register_provider(self, provider: AIProviderRecord) -> AIProviderRecord:
        if provider.provider_id not in self._adapters:
            if provider.provider_type == "anthropic":
                self._adapters[provider.provider_id] = AnthropicAdapter()
            elif provider.provider_type == "ollama":
                self._adapters[provider.provider_id] = OllamaAdapter()
            else:
                self._adapters[provider.provider_id] = OpenAICompatibleAdapter(require_api_key=not provider.is_free_tier)
        return self.repo.upsert_ai_provider(provider)

    def _get_api_key(self, provider_id: str) -> str | None:
        if provider_id == "gemini":
            return self.secrets.get_gemini_api_key()
        key_pair = PROVIDER_SECRET_KEYS.get(provider_id)
        if not key_pair:
            return self.secrets.get_secret(f"{provider_id}_api_key")
        return self.secrets.get_secret(key_pair[0], env_fallback=key_pair[1])

    def get_routing_mode(self) -> str:
        return self.repo.get_system_state("ai_routing_mode", "free_first") or "free_first"

    def set_routing_mode(self, mode: str) -> str:
        normalized = mode.strip().lower()
        if normalized not in VALID_ROUTING_MODES:
            raise ValueError(f"Unsupported AI routing mode '{mode}'. Valid: {sorted(VALID_ROUTING_MODES)}")
        self.repo.set_system_state("ai_routing_mode", normalized)
        return normalized

    def set_agent_model_override(self, agent_name: str, provider_id: str, model_name: str = "") -> None:
        raw = self.repo.get_system_state("ai_agent_overrides_json", "{}") or "{}"
        overrides = json.loads(raw)
        overrides[agent_name] = {"provider_id": provider_id, "model": model_name}
        self.repo.set_system_state("ai_agent_overrides_json", json.dumps(overrides))

    def get_agent_model_override(self, agent_name: str) -> dict[str, str] | None:
        raw = self.repo.get_system_state("ai_agent_overrides_json", "{}") or "{}"
        return json.loads(raw).get(agent_name)

    def set_primary_provider(self, provider_id: str) -> AIProviderRecord:
        providers = self.repo.list_ai_providers()
        target = next((p for p in providers if p.provider_id == provider_id), None)
        if target is None:
            raise KeyError(f"Unknown AI provider '{provider_id}'.")
        target.enabled = True
        target.priority_rank = 1
        self.repo.upsert_ai_provider(target)
        rank = 10
        for p in providers:
            if p.provider_id != provider_id:
                p.priority_rank = max(rank, p.priority_rank)
                self.repo.upsert_ai_provider(p)
                rank += 10
        self.repo.log_audit("AIGateway", "primary_ai_provider_changed", "ai_provider", provider_id)
        return target

    def _is_reachable_from_env(self, provider: AIProviderRecord) -> bool:
        # Cloud workers must NOT assume laptop localhost OmniRoute/Ollama is reachable
        if self.config.worker_environment != "windows_local" and is_local_endpoint(provider.base_url):
            return False
        if not provider.base_url and provider.provider_id != "gemini":
            return False
        return True

    def discover_models(self, provider_id: str, *, combos: list[str] | None = None) -> list[str]:
        providers = self.repo.list_ai_providers()
        prov = next((p for p in providers if p.provider_id == provider_id), None)
        if prov is None:
            raise KeyError(f"Unknown provider '{provider_id}'")
        if not self._is_reachable_from_env(prov):
            return []
        adapter = self._adapters[provider_id]
        models = adapter.discover_models(prov.base_url, self._get_api_key(provider_id))
        prov.discovered_models = list(dict.fromkeys(models))
        if combos is not None:
            prov.combos = list(combos)
        self.repo.upsert_ai_provider(prov)
        return prov.discovered_models

    def test_provider_connection(self, provider_id: str) -> dict[str, Any]:
        providers = self.repo.list_ai_providers()
        prov = next((p for p in providers if p.provider_id == provider_id), None)
        if prov is None:
            raise KeyError(f"Unknown provider '{provider_id}'")
        if not self._is_reachable_from_env(prov):
            return {
                "provider_id": provider_id,
                "reachable": False,
                "models": [],
                "error": f"Local endpoint '{prov.base_url}' is unreachable from '{self.config.worker_environment}'.",
            }
        adapter = self._adapters[provider_id]
        res = adapter.test_connection(prov.base_url, self._get_api_key(provider_id))
        if res.get("models"):
            prov.discovered_models = list(res["models"])
            self.repo.upsert_ai_provider(prov)
        return {"provider_id": provider_id, **res}

    def _pick_model(self, prov: AIProviderRecord, request: GatewayRequest, override_model: str = "") -> str | None:
        if request.preferred_model and (not request.preferred_provider_id or request.preferred_provider_id == prov.provider_id):
            return request.preferred_model
        if override_model:
            return override_model
        if prov.combos and request.task_complexity in ("complex", "coding"):
            return prov.combos[0]
        if prov.discovered_models:
            if request.task_complexity in ("complex", "coding"):
                for m in prov.discovered_models:
                    if any(k in m.lower() for k in ("pro", "sonnet", "opus", "coder", "r1", "70b", "405b", "gpt-5", "hydrogen")):
                        return m
            if request.task_complexity == "simple":
                for m in prov.discovered_models:
                    if any(k in m.lower() for k in ("flash", "mini", "haiku", "8b", "nano", "lite")):
                        return m
            return prov.discovered_models[0]
        if prov.provider_id == "gemini":
            return self.config.gemini_fast_model if request.task_complexity == "simple" else self.config.gemini_model
        # Never invent/hardcode models for dynamic discovery endpoints like OmniRoute or Ollama
        if prov.provider_id in ("omniroute", "ollama"):
            return None
        defaults = {
            "groq": "llama-3.3-70b-versatile",
            "openrouter": "google/gemini-2.0-flash-exp:free",
            "deepseek": "deepseek-chat",
            "openai": "gpt-4o-mini",
            "anthropic": "claude-3-5-haiku-latest",
        }
        return defaults.get(prov.provider_id)

    def build_fallback_chain(self, request: GatewayRequest) -> list[tuple[AIProviderRecord, str]]:
        mode = self.get_routing_mode()
        enabled = [p for p in self.repo.list_ai_providers(enabled_only=True) if self._is_reachable_from_env(p)]
        if request.requires_tools:
            enabled = [p for p in enabled if p.supports_tools]
        stats = self.repo.get_provider_performance_stats()
        override = self.get_agent_model_override(request.agent_name) if request.agent_name else None

        if mode == "manual":
            target_pid = request.preferred_provider_id or (override["provider_id"] if override else "")
            enabled = [p for p in enabled if p.provider_id == target_pid]

        if mode == "free_first" and not request.paid_provider_approved:
            free_only = [p for p in enabled if p.is_free_tier]
            if not free_only and any(not p.is_free_tier for p in enabled):
                raise PaidProviderBlockedError(
                    "Free-first policy blocks paid AI providers without explicit paid_provider_approved=True."
                )
            enabled = free_only

        def _score(prov: AIProviderRecord) -> tuple[int, float, int]:
            p_boost = 0 if (request.preferred_provider_id == prov.provider_id or (override and override["provider_id"] == prov.provider_id)) else 1
            st = stats.get(prov.provider_id, {})
            perf_penalty = (1.0 - float(st.get("success_rate", 1.0))) * 100.0
            if mode == "high_quality":
                quality_bias = 0 if not prov.is_free_tier or prov.provider_id in ("omniroute", "gemini") else 10
                return (p_boost, perf_penalty + quality_bias, prov.priority_rank)
            if mode == "balanced":
                lat = float(st.get("avg_latency_ms", 0.0)) / 1000.0
                return (p_boost, perf_penalty + lat, prov.priority_rank)
            return (p_boost, perf_penalty, prov.priority_rank)

        enabled.sort(key=_score)
        chain: list[tuple[AIProviderRecord, str]] = []
        for prov in enabled:
            override_model = override["model"] if (override and override["provider_id"] == prov.provider_id) else ""
            model = self._pick_model(prov, request, override_model=override_model)
            if model:
                chain.append((prov, model))
        return chain

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        if getattr(self._guard, "active", False):
            raise RecursiveGatewayCallError("Recursive AIGateway call prevented.")

        self._guard.active = True
        attempts: list[dict[str, Any]] = []
        try:
            chain = self.build_fallback_chain(request)
            for prov, model in chain:
                adapter = self._adapters.get(prov.provider_id)
                if adapter is None:
                    continue
                for attempt in range(1, request.max_retries_per_provider + 1):
                    try:
                        resp = adapter.invoke(
                            request,
                            provider_id=prov.provider_id,
                            model=model,
                            base_url=prov.base_url,
                            api_key=self._get_api_key(prov.provider_id),
                        )
                        resp.attempts = [*attempts, {"provider_id": prov.provider_id, "model": model, "ok": True}]
                        self._log_usage(resp, request, success=True)
                        return resp
                    except RecursiveGatewayCallError:
                        raise
                    except ProviderRateLimitError as exc:
                        attempts.append({"provider_id": prov.provider_id, "model": model, "attempt": attempt, "error": str(exc)})
                        self._log_failure(prov.provider_id, model, request, str(exc))
                        break  # Respect rate limit: fall back immediately instead of hammering provider
                    except Exception as exc:
                        attempts.append({"provider_id": prov.provider_id, "model": model, "attempt": attempt, "error": str(exc)})
                        self._log_failure(prov.provider_id, model, request, str(exc))
                        if attempt < request.max_retries_per_provider:
                            time.sleep(min(0.1 * attempt, 0.25))

            if request.fallback_fn is not None:
                fallback_text = request.fallback_fn()
                structured = None
                if request.requires_structured_output:
                    try:
                        structured = json.loads(fallback_text)
                    except json.JSONDecodeError:
                        structured = None
                return GatewayResponse(
                    text=fallback_text,
                    provider_id="offline_fallback",
                    model="deterministic_fallback",
                    used_live_api=False,
                    structured_json=structured,
                    attempts=attempts,
                    error="No live AI provider succeeded; used deterministic fallback.",
                )

            self.repo.set_system_state("last_ai_gateway_status", "paused_all_providers_failed")
            raise AllProvidersFailedError(
                f"All AI providers failed across {len(attempts)} attempt(s). Task must pause until a provider recovers."
            )
        finally:
            self._guard.active = False

    def _log_usage(self, resp: GatewayResponse, req: GatewayRequest, *, success: bool) -> None:
        self.repo.record_ai_usage(
            AIUsageRecord(
                provider_id=resp.provider_id,
                model_name=resp.model,
                agent_name=req.agent_name,
                task_complexity=req.task_complexity,
                prompt_tokens=resp.prompt_tokens,
                completion_tokens=resp.completion_tokens,
                estimated_cost_usd=resp.estimated_cost_usd,
                latency_ms=resp.latency_ms,
                success=success,
            )
        )
        if resp.estimated_cost_usd > 0.0:
            self.cost.record_usage(
                category="ai_api",
                provider=resp.provider_id,
                units=float(resp.prompt_tokens + resp.completion_tokens),
                unit_type="tokens",
                unit_cost_usd=(
                    resp.estimated_cost_usd / max(1, resp.prompt_tokens + resp.completion_tokens)
                ),
                details={"model": resp.model, "agent": req.agent_name},
            )

    def _log_failure(self, provider_id: str, model: str, req: GatewayRequest, error: str) -> None:
        self.repo.record_ai_usage(
            AIUsageRecord(
                provider_id=provider_id,
                model_name=model,
                agent_name=req.agent_name,
                task_complexity=req.task_complexity,
                success=False,
                error_info=error,
            )
        )

    def get_status_summary(self) -> dict[str, Any]:
        return {
            "routing_mode": self.get_routing_mode(),
            "worker_environment": self.config.worker_environment,
            "free_first_budget_target_inr": self.config.free_first_budget_target_inr,
            "providers": [p.model_dump() for p in self.repo.list_ai_providers()],
            "performance": self.repo.get_provider_performance_stats(),
        }


class GatewayGeminiBridge:
    """Drop-in replacement for GeminiClient routing all agent AI calls through AIGateway."""

    def __init__(self, gateway: AIGateway, agent_name: str = "") -> None:
        self.gateway = gateway
        self.agent_name = agent_name
        self.default_model = gateway.config.gemini_model
        self.fast_model = gateway.config.gemini_fast_model

    def generate_text(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        fast: bool = False,
        fallback_fn: Callable[[], str] | None = None,
    ) -> GeminiResponse:
        from ..integrations.gemini import GeminiResponse as _GeminiResponse

        resp = self.gateway.complete(
            GatewayRequest(
                prompt=prompt,
                system_instruction=system_instruction,
                agent_name=self.agent_name,
                task_complexity="simple" if fast else "standard",
                fallback_fn=fallback_fn,
            )
        )
        return _GeminiResponse(
            text=resp.text,
            model=resp.model,
            used_live_api=resp.used_live_api,
            error=resp.error,
        )

    def generate_json(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        fast: bool = False,
        fallback_fn: Callable[[], dict[str, Any]] | None = None,
    ) -> tuple[dict[str, Any], GeminiResponse]:
        from ..integrations.gemini import GeminiResponse as _GeminiResponse

        resp = self.gateway.complete(
            GatewayRequest(
                prompt=prompt,
                system_instruction=system_instruction,
                agent_name=self.agent_name,
                task_complexity="simple" if fast else "standard",
                requires_structured_output=True,
                fallback_fn=(lambda: json.dumps(fallback_fn())) if fallback_fn else None,
            )
        )
        parsed = resp.structured_json if isinstance(resp.structured_json, dict) else (fallback_fn() if fallback_fn else {})
        return parsed, _GeminiResponse(
            text=resp.text,
            model=resp.model,
            used_live_api=resp.used_live_api,
            error=resp.error,
        )
