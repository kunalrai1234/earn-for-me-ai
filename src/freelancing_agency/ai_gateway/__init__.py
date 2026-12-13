"""Centralized Multi-Provider AI Gateway package."""

from .gateway import (
    AIGateway,
    AllProvidersFailedError,
    GatewayGeminiBridge,
    PaidProviderBlockedError,
    RecursiveGatewayCallError,
)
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

__all__ = [
    "AIGateway",
    "AllProvidersFailedError",
    "AnthropicAdapter",
    "DirectGeminiAdapter",
    "GatewayGeminiBridge",
    "GatewayRequest",
    "GatewayResponse",
    "OllamaAdapter",
    "OpenAICompatibleAdapter",
    "PaidProviderBlockedError",
    "ProviderRateLimitError",
    "ProviderUnavailableError",
    "RecursiveGatewayCallError",
    "is_local_endpoint",
]
