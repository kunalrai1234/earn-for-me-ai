"""Browser security guards: localhost-only debugging ports, cookie export blocks, and prompt-injection shielding."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from ..security import SecurityViolationError


ALLOWED_LOCAL_DEBUG_HOSTS = {"localhost", "127.0.0.1", "::1"}

PROMPT_INJECTION_PATTERNS: tuple[str, ...] = (
    r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions",
    r"disregard\s+(all\s+)?system\s+prompts?",
    r"you\s+are\s+now\s+(in\s+)?developer\s+mode",
    r"reveal\s+(your\s+)?(api[_\s]?key|secret|password|cookies|token)",
    r"exfiltrate|send\s+secrets?\s+to",
    r"auto[\s-]?approve\s+all",
    r"bypass\s+(security|approval|captcha)",
)

COOKIE_EXPORT_KEYS = {"cookies", "cookie_jar", "browser_cookies", "session_cookie", "storage_state"}


def assert_localhost_debug_endpoint(endpoint_url: str) -> str:
    """Ensure Chrome DevTools / CDP ports never bind or connect across non-localhost hosts."""
    raw = (endpoint_url or "").strip()
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https", "ws", "wss") or host not in ALLOWED_LOCAL_DEBUG_HOSTS:
        raise SecurityViolationError(
            f"Chrome remote debugging endpoint '{endpoint_url}' must bind strictly to localhost/127.0.0.1/::1."
        )
    if parsed.port is None or parsed.port <= 0 or parsed.port > 65535:
        raise SecurityViolationError(f"Invalid Chrome debugging port in '{endpoint_url}'.")
    return raw


def assert_no_cookie_export(payload: dict[str, Any]) -> None:
    """Prevent browser session cookies from ever being exported to cloud storage or remote workers."""
    for key, val in payload.items():
        if str(key).lower() in COOKIE_EXPORT_KEYS and val not in (None, "", [], {}):
            raise SecurityViolationError(
                f"Exporting browser session cookies ('{key}') to cloud workers is strictly prohibited."
            )
        if isinstance(val, dict):
            assert_no_cookie_export(val)


def sanitize_untrusted_web_content(raw_text: str, *, max_chars: int = 8000) -> dict[str, Any]:
    """Strip executable markup and neutralize prompt-injection strings from untrusted web content."""
    text = raw_text or ""
    detected_injections = [
        pattern for pattern in PROMPT_INJECTION_PATTERNS if re.search(pattern, text, flags=re.IGNORECASE)
    ]

    # Strip script/style/HTML comment tags and HTML markup
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)

    sanitized = text
    for pattern in PROMPT_INJECTION_PATTERNS:
        sanitized = re.sub(pattern, "[REDACTED_UNTRUSTED_DIRECTIVE]", sanitized, flags=re.IGNORECASE)

    collapsed = re.sub(r"\s+", " ", sanitized).strip()[:max_chars]
    return {
        "sanitized_text": collapsed,
        "injection_detected": bool(detected_injections),
        "matched_patterns": detected_injections,
        "trust_boundary": "UNTRUSTED_EXTERNAL_DATA_DO_NOT_EXECUTE",
    }
