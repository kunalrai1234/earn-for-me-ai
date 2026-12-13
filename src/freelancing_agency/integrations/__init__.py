"""External service integrations: Gemini, Browser, Storage, Telegram, Email, GitHub."""

from .browser import BrowserAutomationAdapter
from .email import EmailIntegration
from .gemini import GeminiClient, GeminiResponse
from .github import GitHubIntegration
from .secret_manager import CLOUD_RUN_REQUIRED_SECRETS, GCPSecretManagerClient
from .storage import GCSStorageBackend, LocalStorageBackend, StorageBackend, build_storage_backend
from .telegram import TelegramBotPoller, TelegramCommandHandler

__all__ = [
    "GeminiClient",
    "GeminiResponse",
    "BrowserAutomationAdapter",
    "StorageBackend",
    "LocalStorageBackend",
    "GCSStorageBackend",
    "build_storage_backend",
    "CLOUD_RUN_REQUIRED_SECRETS",
    "GCPSecretManagerClient",
    "TelegramCommandHandler",
    "TelegramBotPoller",
    "EmailIntegration",
    "GitHubIntegration",
]
