"""Secure Browser Control package (Chrome DevTools MCP, Playwright CDP, Manual Handoff, Local Worker)."""

from .controller import BrowserController, BrowserMode
from .local_worker import WAITING_FOR_LOCAL_WORKER, LocalBrowserWorker, RemoteBrowserTaskCoordinator
from .security_shield import (
    assert_localhost_debug_endpoint,
    assert_no_cookie_export,
    sanitize_untrusted_web_content,
)

__all__ = [
    "BrowserController",
    "BrowserMode",
    "LocalBrowserWorker",
    "RemoteBrowserTaskCoordinator",
    "WAITING_FOR_LOCAL_WORKER",
    "assert_localhost_debug_endpoint",
    "assert_no_cookie_export",
    "sanitize_untrusted_web_content",
]
