"""Provider adapters and request/response contracts for Multi-Provider AI Gateway."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Protocol
from urllib.parse import urlparse

import requests

from ..security import SecretStore

if TYPE_CHECKING:
    from ..integrations.gemini import GeminiClient


class ProviderCallError(RuntimeError):
    """Base error raised when an AI provider call fails."""


class ProviderRateLimitError(ProviderCallError):
    """Raised when an AI provider returns HTTP 429 or explicit rate-limit quota errors."""


class ProviderUnavailableError(ProviderCallError):
    """Raised when a provider endpoint or credential is unreachable/missing."""


@dataclass
class GatewayRequest:
    prompt: str
    system_instruction: str | None = None
    agent_name: str = ""
    task_complexity: str = "standard"  # simple | standard | complex | coding
    requires_tools: bool = False
    requires_structured_output: bool = False
    stream: bool = False
    tools: list[dict[str, Any]] = field(default_factory=list)
    preferred_provider_id: str | None = None
    preferred_model: str | None = None
    paid_provider_approved: bool = False
    max_retries_per_provider: int = 2
    fallback_fn: Callable[[], str] | None = None


@dataclass
class GatewayResponse:
    text: str
    provider_id: str
    model: str
    used_live_api: bool
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0
    latency_ms: float = 0.0
    structured_json: dict[str, Any] | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    attempts: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None


def is_local_endpoint(base_url: str) -> bool:
    if not base_url:
        return False
    host = (urlparse(base_url).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1", "0.0.0.0")


class ProviderAdapter(Protocol):
    def discover_models(self, base_url: str, api_key: str | None, timeout: float = 4.0) -> list[str]: ...
    def test_connection(self, base_url: str, api_key: str | None, timeout: float = 4.0) -> dict[str, Any]: ...
    def invoke(
        self,
        request: GatewayRequest,
        *,
        provider_id: str,
        model: str,
        base_url: str,
        api_key: str | None,
        timeout: float = 30.0,
    ) -> GatewayResponse: ...


def _parse_openai_sse_lines(lines: list[str]) -> tuple[str, list[dict[str, Any]]]:
    parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    for raw in lines:
        line = raw.strip()
        if not line.startswith("data:"):
            continue
        data = line.removeprefix("data:").strip()
        if data == "[DONE]":
            break
        try:
            chunk = json.loads(data)
        except json.JSONDecodeError:
            continue
        choices = chunk.get("choices") or []
        if not choices:
            continue
        delta = choices[0].get("delta") or {}
        if delta.get("content"):
            parts.append(str(delta["content"]))
        if delta.get("tool_calls"):
            tool_calls.extend(delta["tool_calls"])
    return "".join(parts), tool_calls


class OpenAICompatibleAdapter:
    """Shared adapter for OmniRoute, OpenAI, OpenRouter, DeepSeek, Groq, and custom endpoints."""

    def __init__(self, *, require_api_key: bool = True, cost_per_1k_tokens: float = 0.0) -> None:
        self.require_api_key = require_api_key
        self.cost_per_1k_tokens = cost_per_1k_tokens

    def _headers(self, api_key: str | None) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    def discover_models(self, base_url: str, api_key: str | None, timeout: float = 4.0) -> list[str]:
        if not base_url:
            return []
        url = f"{base_url.rstrip('/')}/models"
        resp = requests.get(url, headers=self._headers(api_key), timeout=timeout)
        if resp.status_code == 429:
            raise ProviderRateLimitError("Rate limit during model discovery")
        resp.raise_for_status()
        payload = resp.json()
        data = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(data, list):
            return []
        models: list[str] = []
        for item in data:
            if isinstance(item, dict) and item.get("id"):
                models.append(str(item["id"]))
            elif isinstance(item, str):
                models.append(item)
        return models

    def test_connection(self, base_url: str, api_key: str | None, timeout: float = 4.0) -> dict[str, Any]:
        if self.require_api_key and not api_key:
            return {"reachable": False, "models": [], "error": "API key not configured"}
        t0 = time.perf_counter()
        try:
            models = self.discover_models(base_url, api_key, timeout=timeout)
            return {
                "reachable": True,
                "models": models,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "error": "",
            }
        except Exception as exc:
            return {
                "reachable": False,
                "models": [],
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "error": f"{type(exc).__name__}: {exc}",
            }

    def invoke(
        self,
        request: GatewayRequest,
        *,
        provider_id: str,
        model: str,
        base_url: str,
        api_key: str | None,
        timeout: float = 30.0,
    ) -> GatewayResponse:
        if self.require_api_key and not api_key:
            raise ProviderUnavailableError(f"Missing API key for provider '{provider_id}'.")
        if not base_url:
            raise ProviderUnavailableError(f"Missing base_url for provider '{provider_id}'.")

        messages: list[dict[str, str]] = []
        if request.system_instruction:
            messages.append({"role": "system", "content": request.system_instruction})
        messages.append({"role": "user", "content": request.prompt})

        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": request.stream,
        }
        if request.requires_structured_output:
            body["response_format"] = {"type": "json_object"}
        if request.tools:
            body["tools"] = request.tools

        t0 = time.perf_counter()
        url = f"{base_url.rstrip('/')}/chat/completions"
        try:
            resp = requests.post(
                url,
                headers=self._headers(api_key),
                json=body,
                timeout=timeout,
                stream=request.stream,
            )
        except requests.RequestException as exc:
            raise ProviderUnavailableError(f"{provider_id} connection failed: {exc}") from exc

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if resp.status_code == 429:
            raise ProviderRateLimitError(f"{provider_id} rate limit exceeded (HTTP 429).")
        if resp.status_code >= 500:
            raise ProviderUnavailableError(f"{provider_id} server error HTTP {resp.status_code}.")
        resp.raise_for_status()

        tool_calls: list[dict[str, Any]] = []
        prompt_tokens = 0
        completion_tokens = 0
        if request.stream:
            lines = [line.decode("utf-8", errors="ignore") if isinstance(line, bytes) else line for line in resp.iter_lines()]
            text, tool_calls = _parse_openai_sse_lines(lines)
        else:
            data = resp.json()
            choices = data.get("choices") or []
            msg = choices[0].get("message", {}) if choices else {}
            text = str(msg.get("content") or "")
            tool_calls = list(msg.get("tool_calls") or [])
            usage = data.get("usage") or {}
            prompt_tokens = int(usage.get("prompt_tokens") or 0)
            completion_tokens = int(usage.get("completion_tokens") or 0)

        structured = _try_parse_json(text) if request.requires_structured_output else None
        est_cost = round(((prompt_tokens + completion_tokens) / 1000.0) * self.cost_per_1k_tokens, 6)
        return GatewayResponse(
            text=text.strip(),
            provider_id=provider_id,
            model=model,
            used_live_api=True,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            estimated_cost_usd=est_cost,
            latency_ms=latency_ms,
            structured_json=structured,
            tool_calls=tool_calls,
        )


class AnthropicAdapter:
    """Adapter for Anthropic Messages API."""

    def __init__(self, *, cost_per_1k_tokens: float = 0.003) -> None:
        self.cost_per_1k_tokens = cost_per_1k_tokens

    def discover_models(self, base_url: str, api_key: str | None, timeout: float = 4.0) -> list[str]:
        if not api_key or not base_url:
            return []
        resp = requests.get(
            f"{base_url.rstrip('/')}/models",
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
            timeout=timeout,
        )
        if resp.status_code == 429:
            raise ProviderRateLimitError("Anthropic rate limit")
        resp.raise_for_status()
        data = resp.json().get("data") or []
        return [str(m["id"]) for m in data if isinstance(m, dict) and m.get("id")]

    def test_connection(self, base_url: str, api_key: str | None, timeout: float = 4.0) -> dict[str, Any]:
        if not api_key:
            return {"reachable": False, "models": [], "error": "Anthropic API key not configured"}
        t0 = time.perf_counter()
        try:
            models = self.discover_models(base_url, api_key, timeout=timeout)
            return {"reachable": True, "models": models, "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2), "error": ""}
        except Exception as exc:
            return {"reachable": False, "models": [], "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2), "error": str(exc)}

    def invoke(
        self,
        request: GatewayRequest,
        *,
        provider_id: str,
        model: str,
        base_url: str,
        api_key: str | None,
        timeout: float = 30.0,
    ) -> GatewayResponse:
        if not api_key:
            raise ProviderUnavailableError("Anthropic API key not configured.")
        t0 = time.perf_counter()
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": 1024,
            "messages": [{"role": "user", "content": request.prompt}],
        }
        if request.system_instruction:
            body["system"] = request.system_instruction
        try:
            resp = requests.post(
                f"{base_url.rstrip('/')}/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json=body,
                timeout=timeout,
            )
        except requests.RequestException as exc:
            raise ProviderUnavailableError(f"Anthropic connection failed: {exc}") from exc
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if resp.status_code == 429:
            raise ProviderRateLimitError("Anthropic rate limit exceeded")
        resp.raise_for_status()
        payload = resp.json()
        blocks = payload.get("content") or []
        text = "".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict))
        usage = payload.get("usage") or {}
        pt = int(usage.get("input_tokens") or 0)
        ct = int(usage.get("output_tokens") or 0)
        structured = _try_parse_json(text) if request.requires_structured_output else None
        return GatewayResponse(
            text=text.strip(),
            provider_id=provider_id,
            model=model,
            used_live_api=True,
            prompt_tokens=pt,
            completion_tokens=ct,
            estimated_cost_usd=round(((pt + ct) / 1000.0) * self.cost_per_1k_tokens, 6),
            latency_ms=latency_ms,
            structured_json=structured,
        )


class OllamaAdapter:
    """Adapter for local Ollama (/api/tags discovery and /api/chat generation)."""

    def discover_models(self, base_url: str, api_key: str | None = None, timeout: float = 3.0) -> list[str]:
        if not base_url:
            return []
        root = base_url.rstrip("/").removesuffix("/v1")
        resp = requests.get(f"{root}/api/tags", timeout=timeout)
        resp.raise_for_status()
        models = resp.json().get("models") or []
        return [str(m["name"]) for m in models if isinstance(m, dict) and m.get("name")]

    def test_connection(self, base_url: str, api_key: str | None = None, timeout: float = 3.0) -> dict[str, Any]:
        t0 = time.perf_counter()
        try:
            models = self.discover_models(base_url, api_key, timeout=timeout)
            return {"reachable": True, "models": models, "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2), "error": ""}
        except Exception as exc:
            return {"reachable": False, "models": [], "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2), "error": str(exc)}

    def invoke(
        self,
        request: GatewayRequest,
        *,
        provider_id: str,
        model: str,
        base_url: str,
        api_key: str | None = None,
        timeout: float = 30.0,
    ) -> GatewayResponse:
        root = base_url.rstrip("/").removesuffix("/v1")
        messages: list[dict[str, str]] = []
        if request.system_instruction:
            messages.append({"role": "system", "content": request.system_instruction})
        messages.append({"role": "user", "content": request.prompt})
        t0 = time.perf_counter()
        try:
            resp = requests.post(
                f"{root}/api/chat",
                json={"model": model, "messages": messages, "stream": False},
                timeout=timeout,
            )
        except requests.RequestException as exc:
            raise ProviderUnavailableError(f"Ollama connection failed: {exc}") from exc
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        resp.raise_for_status()
        data = resp.json()
        text = str((data.get("message") or {}).get("content") or "")
        structured = _try_parse_json(text) if request.requires_structured_output else None
        return GatewayResponse(
            text=text.strip(),
            provider_id=provider_id,
            model=model,
            used_live_api=True,
            prompt_tokens=int(data.get("prompt_eval_count") or 0),
            completion_tokens=int(data.get("eval_count") or 0),
            estimated_cost_usd=0.0,
            latency_ms=latency_ms,
            structured_json=structured,
        )


class DirectGeminiAdapter:
    """Wraps existing GeminiClient without duplicating Gemini SDK logic."""

    def __init__(self, gemini_client: GeminiClient | None = None, secrets: SecretStore | None = None) -> None:
        from ..integrations.gemini import GeminiClient as _GeminiClient

        self.secrets = secrets or SecretStore()
        self.gemini = gemini_client or _GeminiClient(secret_store=self.secrets)

    def discover_models(self, base_url: str, api_key: str | None, timeout: float = 4.0) -> list[str]:
        if not (api_key or self.gemini.is_live_available()):
            return []
        return [self.gemini.default_model, self.gemini.fast_model]

    def test_connection(self, base_url: str, api_key: str | None, timeout: float = 4.0) -> dict[str, Any]:
        available = bool(api_key or self.gemini.is_live_available())
        return {
            "reachable": available,
            "models": self.discover_models(base_url, api_key, timeout=timeout) if available else [],
            "latency_ms": 0.0,
            "error": "" if available else "GEMINI_API_KEY not configured",
        }

    def invoke(
        self,
        request: GatewayRequest,
        *,
        provider_id: str,
        model: str,
        base_url: str,
        api_key: str | None,
        timeout: float = 30.0,
    ) -> GatewayResponse:
        if not (api_key or self.gemini.is_live_available()):
            raise ProviderUnavailableError("Direct Gemini API key not configured.")
        t0 = time.perf_counter()
        use_fast = request.task_complexity == "simple"
        if request.requires_structured_output:
            parsed, gresp = self.gemini.generate_json(
                request.prompt, system_instruction=request.system_instruction, fast=use_fast
            )
            structured = parsed or None
        else:
            gresp = self.gemini.generate_text(
                request.prompt, system_instruction=request.system_instruction, fast=use_fast
            )
            structured = None
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if not gresp.used_live_api:
            msg = gresp.error or "Gemini live call unavailable"
            if "429" in msg or "quota" in msg.lower():
                raise ProviderRateLimitError(msg)
            raise ProviderUnavailableError(msg)
        return GatewayResponse(
            text=gresp.text,
            provider_id=provider_id,
            model=gresp.model,
            used_live_api=True,
            estimated_cost_usd=0.0,
            latency_ms=latency_ms,
            structured_json=structured,
        )


def _try_parse_json(raw: str) -> dict[str, Any] | None:
    import re

    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip(), flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None
