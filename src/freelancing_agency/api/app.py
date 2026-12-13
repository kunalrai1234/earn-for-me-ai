"""FastAPI unified ASGI application mounting API routes, webhooks, React PWA frontend & Cloud Worker lifespan."""

from __future__ import annotations

import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ..agents.base import AgentContext
from ..ai_gateway import AIGateway
from ..config import AgencyConfig
from ..database.repositories import DatabaseManager
from ..integrations.gemini import GeminiClient
from ..integrations.secret_manager import GCPSecretManagerClient
from ..logging_config import configure_logging
from ..security import SecretStore
from ..workers.project_execution import ProjectExecutionWorker
from .routes import build_api_router
from .webhooks import build_webhook_routes


def build_cloud_context(config: AgencyConfig | None = None) -> AgentContext:
    GCPSecretManagerClient(config.firestore_project_id if config else None).hydrate_env()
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
    gateway = AIGateway(cfg, db, secrets, gemini_client=gemini)
    return AgentContext(
        config=cfg,
        db=db,
        gemini=gemini,
        secrets=secrets,
        run_id=f"cloud_{uuid.uuid4().hex[:10]}",
        ai_gateway=gateway,
    )


def create_app(ctx: AgentContext | None = None, *, start_background_worker: bool = True) -> FastAPI:
    context = ctx or build_cloud_context()
    worker = ProjectExecutionWorker(context)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):  # pragma: no cover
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

    application = FastAPI(title="Earn for Me AI — Hybrid Control Plane & PWA", version="0.3.0", lifespan=lifespan)
    application.include_router(build_api_router(context, worker.manager))
    for route in build_webhook_routes(context, worker.manager):
        application.router.routes.append(route)

    dist_dir = context.config.project_root / "apps" / "dashboard" / "dist"
    if (dist_dir / "index.html").exists():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="pwa-assets")

        @application.get("/manifest.webmanifest", include_in_schema=False)
        async def pwa_manifest():
            mf = dist_dir / "manifest.webmanifest"
            if mf.exists():
                return FileResponse(str(mf), media_type="application/manifest+json")
            return JSONResponse({"error": "manifest missing"}, status_code=404)

        @application.get("/sw.js", include_in_schema=False)
        async def pwa_sw():
            sw = dist_dir / "sw.js"
            if sw.exists():
                return FileResponse(str(sw), media_type="application/javascript")
            return JSONResponse({"error": "sw missing"}, status_code=404)

        @application.get("/", include_in_schema=False)
        async def spa_index():
            return FileResponse(str(dist_dir / "index.html"))
    else:
        @application.get("/", include_in_schema=False)
        async def api_root():
            return JSONResponse(
                {
                    "app": "Earn for Me AI",
                    "status": "api_ready",
                    "pwa_built": False,
                    "hint": "Build apps/dashboard via npm run build to serve the React PWA.",
                }
            )

    return application


app = create_app(start_background_worker=False)


def main() -> None:  # pragma: no cover
    import uvicorn

    live_app = create_app(start_background_worker=True)
    uvicorn.run(live_app, host="0.0.0.0", port=8080)


if __name__ == "__main__":  # pragma: no cover
    main()
