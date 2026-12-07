"""Gemini API integration using google-genai Interactions API with retries and safe fallback."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Callable

from ..security import SecretStore

try:
    from google import genai
except Exception:  # pragma: no cover
    genai = None  # type: ignore[assignment]


@dataclass
class GeminiResponse:
    text: str
    model: str
    used_live_api: bool
    interaction_id: str | None = None
    error: str | None = None


class GeminiClient:
    """Wrapper around google-genai Interactions API (gemini-4-hydrogen / gemini-3.5-flash-lite)."""

    def __init__(
        self,
        *,
        default_model: str = "gemini-4-hydrogen",
        fast_model: str = "gemini-3.5-flash-lite",
        max_retries: int = 3,
        retry_base_delay: float = 0.5,
        secret_store: SecretStore | None = None,
    ) -> None:
        self.default_model = default_model
        self.fast_model = fast_model
        self.max_retries = max_retries
        self.retry_base_delay = retry_base_delay
        self.secret_store = secret_store or SecretStore()
        self._client: Any = None

    def is_live_available(self) -> bool:
        return bool(genai is not None and self.secret_store.get_gemini_api_key())

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        api_key = self.secret_store.get_gemini_api_key()
        if not api_key or genai is None:
            return None
        self._client = genai.Client(api_key=api_key)
        return self._client

    def generate_text(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        fast: bool = False,
        fallback_fn: Callable[[], str] | None = None,
    ) -> GeminiResponse:
        model = self.fast_model if fast else self.default_model
        client = self._get_client()
        if client is None:
            fallback_text = fallback_fn() if fallback_fn else ""
            return GeminiResponse(
                text=fallback_text,
                model=model,
                used_live_api=False,
                error="Gemini API key not configured; used deterministic offline fallback.",
            )

        last_err: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                kwargs: dict[str, Any] = {"model": model, "input": prompt}
                if system_instruction:
                    kwargs["system_instruction"] = system_instruction
                interaction = client.interactions.create(**kwargs)
                text = getattr(interaction, "output_text", None) or ""
                if not text and hasattr(interaction, "steps") and interaction.steps:
                    parts: list[str] = []
                    for step in interaction.steps:
                        if getattr(step, "type", "") == "model_output":
                            for item in getattr(step, "content", []) or []:
                                if getattr(item, "text", None):
                                    parts.append(item.text)
                    text = "\n".join(parts)
                return GeminiResponse(
                    text=text.strip(),
                    model=model,
                    used_live_api=True,
                    interaction_id=getattr(interaction, "id", None),
                )
            except Exception as exc:  # pragma: no cover
                last_err = exc
                if attempt < self.max_retries:
                    time.sleep(self.retry_base_delay * (2 ** (attempt - 1)))

        fallback_text = fallback_fn() if fallback_fn else ""
        return GeminiResponse(
            text=fallback_text,
            model=model,
            used_live_api=False,
            error=f"Gemini API call failed after {self.max_retries} attempts: {last_err}",
        )

    def generate_json(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        fast: bool = False,
        fallback_fn: Callable[[], dict[str, Any]] | None = None,
    ) -> tuple[dict[str, Any], GeminiResponse]:
        json_instruction = (
            (system_instruction or "")
            + "\nRespond with valid JSON only. Do not include markdown fences or extra commentary."
        ).strip()
        resp = self.generate_text(
            prompt,
            system_instruction=json_instruction,
            fast=fast,
            fallback_fn=(lambda: json.dumps(fallback_fn())) if fallback_fn else None,
        )
        raw = resp.text.strip()
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL).strip()
        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                return parsed, resp
        except json.JSONDecodeError:
            pass
        if fallback_fn:
            return fallback_fn(), resp
        return {}, resp
