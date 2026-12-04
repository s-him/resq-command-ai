"""
Entry point of the FastAPI application.

Start the server (from the "backend" folder) with:
    uvicorn app.main:app --reload
"""

import asyncio
import logging
import os
import time
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from app import alert_service, incident_repository
from app.config import (
    ALERT_AUTO_SYNC_ENABLED,
    APP_DESCRIPTION,
    APP_NAME,
    APP_VERSION,
    GDACS_SYNC_INTERVAL_SECONDS,
    USGS_SYNC_INTERVAL_SECONDS,
    set_request_ai_mode,
    reset_request_ai_mode,
)
from app.database import init_database
from app.errors import validation_error_handler
from app.routers import actions, activity, alerts, assessments, demo, dispatch, events, health, incidents, recommendations, resources, response_plans, system


logger = logging.getLogger(__name__)


def _seed_public_demo_if_empty() -> None:
    """Seed synthetic records on each fresh serverless instance for a useful demo UI.

    Vercel Functions do not provide durable local SQLite storage. Seeding each
    empty instance keeps the public dashboard populated across cold starts while
    clearly treating user edits as temporary demo state.
    """
    if os.environ.get("RESQ_PUBLIC_DEMO_MODE", "false").strip().lower() not in {"1", "true", "yes", "on"}:
        return
    if incident_repository.list_incidents():
        return

    from app.demo_service import run_demo_scenario

    for scenario in ("cyclone", "flood", "earthquake"):
        run_demo_scenario(scenario)
    logger.info("Seeded synthetic public-demo scenarios on this function instance")


async def _run_provider_sync_loop(source: str, interval_seconds: int) -> None:
    """Sync one provider in a worker thread, then wait for its next interval.

    Each provider has its own loop so a slow or failing provider does not
    delay the other provider. Cancellation stops the loop cleanly on shutdown.
    """
    logger.info(
        "Automatic %s alert sync enabled (interval: %s seconds)",
        source.upper(),
        interval_seconds,
    )
    while True:
        try:
            result = await asyncio.to_thread(alert_service.sync_sources, [source])
            source_result = result["sources"][0]
            if source_result["status"] == "success":
                logger.info(
                    "Automatic %s sync complete: fetched=%s new=%s updated=%s",
                    source.upper(),
                    source_result["fetched_count"],
                    source_result["created_count"],
                    source_result["updated_count"],
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Unexpected automatic %s sync error", source.upper())

        retry_delay = alert_service.retry_delay_seconds(source, interval_seconds)
        await asyncio.sleep(retry_delay)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Code before `yield` runs when the server starts; code after runs on shutdown."""
    init_database()  # create/upgrade tables
    incident_repository.fill_missing_severity()  # score incidents saved before scoring existed
    _seed_public_demo_if_empty()

    sync_tasks = []
    if ALERT_AUTO_SYNC_ENABLED:
        sync_tasks = [
            asyncio.create_task(
                _run_provider_sync_loop("gdacs", GDACS_SYNC_INTERVAL_SECONDS),
                name="gdacs-alert-sync",
            ),
            asyncio.create_task(
                _run_provider_sync_loop("usgs", USGS_SYNC_INTERVAL_SECONDS),
                name="usgs-alert-sync",
            ),
        ]
    else:
        logger.info("Automatic alert synchronization is disabled")

    try:
        yield
    finally:
        for task in sync_tasks:
            task.cancel()
        if sync_tasks:
            await asyncio.gather(*sync_tasks, return_exceptions=True)


app = FastAPI(
    title=APP_NAME,
    version=APP_VERSION,
    description=APP_DESCRIPTION,
    lifespan=lifespan,
)


_PUBLIC_DEMO_REQUESTS: dict[str, tuple[float, int]] = {}
_PUBLIC_DEMO_WINDOW_SECONDS = 60.0
_PUBLIC_DEMO_MAX_REQUESTS = 120


@app.middleware("http")
async def visitor_ai_preference(request, call_next):
    """Apply each browser visitor's AI preference to this request only."""
    token = set_request_ai_mode(request.headers.get("x-resq-ai-mode", "auto"))
    try:
        return await call_next(request)
    finally:
        reset_request_ai_mode(token)


@app.middleware("http")
async def public_demo_safety_guard(request, call_next):
    """Keep public demo endpoints sandboxed and prevent provider/API-key abuse."""
    if os.environ.get("RESQ_PUBLIC_DEMO_MODE", "false").strip().lower() in {"1", "true", "yes", "on"}:
        path = request.url.path
        if path == "/api/alerts/sync" or path.startswith("/api/system/llm"):
            return JSONResponse(
                status_code=403,
                content={"detail": "This action is disabled on the public demo. Use the local operator instance."},
            )
        if path == "/api/dispatch/settings" and request.method not in {"GET", "HEAD"}:
            return JSONResponse(
                status_code=403,
                content={"detail": "Dispatch settings are read-only on the public demo."},
            )

        # A modest per-instance guardrail for casual abuse; Vercel's edge
        # protection remains the outer layer and this counter is not durable.
        client_ip = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
        client_ip = client_ip or (request.client.host if request.client else "unknown")
        now = time.monotonic()
        window_start, count = _PUBLIC_DEMO_REQUESTS.get(client_ip, (now, 0))
        if now - window_start >= _PUBLIC_DEMO_WINDOW_SECONDS:
            window_start, count = now, 0
        if count >= _PUBLIC_DEMO_MAX_REQUESTS:
            return JSONResponse(
                status_code=429,
                content={"detail": "Public demo rate limit reached. Wait a minute and try again."},
                headers={"Retry-After": str(max(1, int(_PUBLIC_DEMO_WINDOW_SECONDS - (now - window_start))))},
            )
        _PUBLIC_DEMO_REQUESTS[client_ip] = (window_start, count + 1)
    return await call_next(request)

# Allow the local React dev server (Vite on port 5173) to call this API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Return short, readable validation errors instead of FastAPI's default format.
app.add_exception_handler(RequestValidationError, validation_error_handler)

# Register routers (groups of endpoints).
app.include_router(health.router)
app.include_router(system.router)
app.include_router(actions.router)
app.include_router(activity.router)
app.include_router(alerts.router)
app.include_router(assessments.router)
app.include_router(incidents.router)
app.include_router(resources.router)
app.include_router(recommendations.router)
app.include_router(response_plans.router)
app.include_router(dispatch.router)
app.include_router(events.router)
app.include_router(demo.router)


@app.get("/", tags=["Root"])
def root():
    """Friendly landing message pointing to the docs and health check."""
    if os.environ.get("VERCEL") == "1":
        index_path = Path(__file__).resolve().parents[2] / "frontend" / "dist" / "index.html"
        if index_path.is_file():
            return FileResponse(index_path)
    return {
        "message": f"{APP_NAME} is running.",
        "docs": "/docs",
        "health": "/health",
        "incidents": "/api/incidents",
        "alerts": "/api/alerts",
        "priority": "/api/incidents/priority",
        "resources": "/api/resources",
        "response_plans": "/api/response-plans",
        "dispatch_settings": "/api/dispatch/settings",
        "agent_trace": "/api/incidents/{incident_id}/agent-trace",
    }



@app.get("/{frontend_path:path}", include_in_schema=False)
def serve_frontend_routes(frontend_path: str):
    """Serve built React assets and SPA routes on Vercel's combined deployment."""
    if os.environ.get("VERCEL") != "1":
        raise HTTPException(status_code=404, detail="Not Found")
    if frontend_path == "api" or frontend_path.startswith("api/") or frontend_path == "health":
        raise HTTPException(status_code=404, detail="Not Found")

    dist_dir = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    index_path = dist_dir / "index.html"
    requested_path = (dist_dir / frontend_path).resolve()
    if dist_dir.resolve() not in requested_path.parents and requested_path != dist_dir.resolve():
        raise HTTPException(status_code=404, detail="Not Found")
    if requested_path.is_file():
        return FileResponse(requested_path)
    if index_path.is_file():
        return FileResponse(index_path)
    raise HTTPException(status_code=404, detail="Frontend build not found")
