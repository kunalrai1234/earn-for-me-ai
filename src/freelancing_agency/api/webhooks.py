"""Webhook routes for Telegram Bot commands and GitHub CI/CD events."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ..agents.base import AgentContext
from ..integrations.telegram import TelegramCommandHandler
from ..orchestrator.manager import MainManagerAgent


def build_webhook_routes(context: AgentContext, manager: MainManagerAgent) -> list[Route]:
    tg_handler = TelegramCommandHandler(context, manager=manager)

    async def telegram_webhook(request: Request) -> JSONResponse:
        upd = await request.json()
        msg = upd.get("message") or {}
        sender = (msg.get("from") or {}).get("id", "")
        text = msg.get("text", "")
        if not sender or not text:
            return JSONResponse({"ok": True, "ignored": True})
        out = tg_handler.handle_command(sender, text)
        return JSONResponse({"ok": True, **out})

    async def github_webhook(request: Request) -> JSONResponse:
        event = request.headers.get("X-GitHub-Event", "unknown")
        payload = await request.json()
        context.db.log_audit(
            "GitHubWebhook",
            f"github_{event}",
            "repository",
            details={"action": payload.get("action", ""), "ref": payload.get("ref", "")},
        )
        return JSONResponse({"ok": True, "event": event})

    return [
        Route("/api/telegram/webhook", telegram_webhook, methods=["POST"]),
        Route("/webhooks/telegram", telegram_webhook, methods=["POST"]),
        Route("/webhooks/github", github_webhook, methods=["POST"]),
    ]
