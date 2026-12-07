"""Starlette ASGI application mounting API routes, webhooks, and 24/7 Cloud Worker lifespan."""

from __future__ import annotations

import threading
import uuid
from contextlib import asynccontextmanager

from starlette.applications import Starlette

from ..agents.base import AgentContext
from ..config import AgencyConfig
from ..database.repositories import DatabaseManager
from ..integrations.gemini import GeminiClient
from ..logging_config import configure_logging
from ..security import SecretStore
from ..workers.project_execution import ProjectExecutionWorker
from .routes import build_api_routes
from .webhooks import build_webhook_routes


def build_cloud_context(config: AgencyConfig | None = None) -> AgentContext:
    cfg = config or AgencyConfig.from_env()
    configure_logging(cfg.log_level)
    db = DatabaseManager(cfg.db_path, database_url=cfg.database_url)
    secrets = SecretStore()
    gemini = GeminiClient(
        default_model=cfg.gemini_model,
        fast_model=cfg.gemini_fast_model,
        max_retries=cfg.max_retries,
        retry_base_delay=cfg.retry_base_delay_seconds,
        secret_store=secrets,
    )
    return AgentContext(
        config=cfg,
        db=db,
        gemini=gemini,
        secrets=secrets,
        run_id=f"cloud_{uuid.uuid4().hex[:10]}",
    )


def create_app(ctx: AgentContext | None = None, *, start_background_worker: bool = True) -> Starlette:
    context = ctx or build_cloud_context()
    worker = ProjectExecutionWorker(context)

    @asynccontextmanager
    async def lifespan(_app: Starlette):  # pragma: no cover
        thread: threading.Thread | None = None
        if start_background_worker:
            thread = threading.Thread(target=worker.run_forever, daemon=True)
            thread.start()
        try:
            yield
        finally:
            worker.request_shutdown()
            if thread is not None:
                thread.join(timeout=5.0)

    routes = build_api_routes(context, worker.manager) + build_webhook_routes(context, worker.manager)
    return Starlette(routes=routes, lifespan=lifespan)


app = create_app(start_background_worker=False)


def main() -> None:  # pragma: no cover
    import uvicorn

    live_app = create_app(start_background_worker=True)
    uvicorn.run(live_app, host="0.0.0.0", port=8080)


if __name__ == "__main__":  # pragma: no cover
    main()
