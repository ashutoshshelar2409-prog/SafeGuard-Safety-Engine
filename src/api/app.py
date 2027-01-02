"""
FastAPI Application Factory & Lifespan Configuration for Safora — SafeGuard Safety Engine.
"""

from contextlib import asynccontextmanager
import asyncio
import logging
import os
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.api.auth import ApiError, SlidingWindowLimiter
from src.api.routes_crime_stats import router as crime_stats_router
from src.api.routes_events import router as events_router
from src.api.routes_journeys import router as journeys_router
from src.api.routes_reports import router as reports_router
from src.api.routes_routing import router as routing_router
from src.processing.dataset_updater import DatasetUpdater
from src.providers.routing_provider import RoutingProvider
from src.services.community_service import CommunityReportService
from src.services.crime_context_service import CrimeContextService
from src.services.event_bus import EventBus
from src.services.journey_service import JourneyService
from src.services.routing_service import RoutingService
from src.services.safety_engine import SafetyEngine
from src.services.safety_engine_adapter import SafetyEngineAdapter
from src.services.scheduler_service import SafetyUpdateScheduler
from src.storage.report_store import ReportStore
from src.storage.sqlite_journey_store import SqliteJourneyStore
from src.storage.sqlite_report_store import SqliteReportStore
from src.utils.logging_config import configure_logging

logger = logging.getLogger(__name__)


def _allowed_cors_origins() -> list[str]:
    configured = os.environ.get("SAFEGUARD_CORS_ORIGINS", "").strip()
    if configured:
        return [o.strip().rstrip("/") for o in configured.split(",") if o.strip()]
    return ["http://localhost:5173", "http://127.0.0.1:5173"]


def _build_report_service(
    report_service: Optional[CommunityReportService],
    report_store: Optional[object],
) -> CommunityReportService:
    if report_service is not None:
        return report_service
    if report_store is not None:
        return CommunityReportService(store=report_store)

    store_cfg = os.environ.get("SAFEGUARD_REPORT_STORE", "sqlite").lower()
    if store_cfg == "postgres":
        dsn = os.environ.get("SAFEGUARD_DB_DSN")
        if not dsn:
            raise ValueError("SAFEGUARD_DB_DSN must be set when SAFEGUARD_REPORT_STORE=postgres")
        from src.storage.postgres_store import PostgresReportStore
        return CommunityReportService(store=PostgresReportStore(dsn=dsn))
    if store_cfg == "memory":
        return CommunityReportService(store=ReportStore())
    return CommunityReportService(store=SqliteReportStore())


def create_app(
    report_store: Optional[object] = None,
    report_service: Optional[CommunityReportService] = None,
    routing_service: Optional[RoutingService] = None,
    routing_provider: Optional[RoutingProvider] = None,
    journey_service: Optional[JourneyService] = None,
    auth_verifier: Optional[object] = None,
    data_dir: str = "data/raw",
    enable_scheduler: Optional[bool] = None,
) -> FastAPI:
    """Create and configure the FastAPI application with dependency injection."""
    report_svc = _build_report_service(report_service, report_store)
    event_bus = EventBus()

    if routing_service is None:
        engine = SafetyEngine(
            data_dir=data_dir,
            community_reports_provider=report_svc.export_verified_reports_for_safety_engine,
        )
        adapter = SafetyEngineAdapter(engine=engine, data_dir=data_dir)
        routing_svc = RoutingService(
            provider=routing_provider,
            adapter=adapter,
            data_dir=data_dir,
        )
    else:
        routing_svc = routing_service

    should_schedule = (
        enable_scheduler
        if enable_scheduler is not None
        else os.environ.get("SAFEGUARD_DISABLE_SCHEDULER", "").lower() not in ("1", "true", "yes")
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_logging()
        scheduler: Optional[SafetyUpdateScheduler] = None
        if should_schedule:
            def _on_datasets_updated(_result):
                app.state.routing_service.adapter.reload_data()
                app.state.routing_service.invalidate_cache()

            scheduler = SafetyUpdateScheduler(
                updater=DatasetUpdater(data_dir=data_dir),
                on_datasets_updated=_on_datasets_updated,
                event_bus=app.state.event_bus,
            )
            app.state.scheduler = scheduler
            scheduler.start(run_immediately=False)
        async def monitor_journey_checkins():
            while True:
                try:
                    await asyncio.to_thread(app.state.journey_service.evaluate_active_checkins)
                except Exception:
                    logging.getLogger(__name__).exception("Journey check-in monitor failed")
                await asyncio.sleep(15)

        monitor = asyncio.create_task(monitor_journey_checkins()) if should_schedule else None
        try:
            yield
        finally:
            if monitor is not None:
                monitor.cancel()
                try:
                    await monitor
                except asyncio.CancelledError:
                    pass
            if scheduler is not None:
                scheduler.stop()

    app = FastAPI(
        title="Safora — SafeGuard Safety Engine",
        version="2.0.0",
        lifespan=lifespan,
    )
    app.state.report_service = report_svc
    app.state.routing_service = routing_svc
    app.state.event_bus = event_bus
    app.state.scheduler = None
    app.state.auth_verifier = auth_verifier
    app.state.report_limiter = SlidingWindowLimiter()
    app.state.crime_context_service = CrimeContextService()
    app.state.journey_service = journey_service or JourneyService(
        store=SqliteJourneyStore(),
        event_bus=event_bus,
        verified_reports_provider=report_svc.export_verified_reports_for_safety_engine,
        data_dir=data_dir,
    )

    app.add_middleware(GZipMiddleware, minimum_size=500)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_allowed_cors_origins(),
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-Admin-Key", "X-Journey-Token"],
    )

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api") or request.url.path in ("/health", "/reports", "/routes/calculate", "/routes/compare"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(ApiError)
    async def api_error_handler(_request: Request, exc: ApiError):
        return exc.to_response()

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=400,
            content={"status": "error", "message": "Invalid request parameters.", "errors": exc.errors()},
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(_request: Request, exc: StarletteHTTPException):
        msg = exc.detail if isinstance(exc.detail, str) else "Request failed."
        if exc.status_code == 405:
            msg = "Method not allowed for this endpoint."
        elif exc.status_code == 404:
            msg = "Endpoint not found."
        return JSONResponse(
            status_code=exc.status_code,
            content={"status": "error", "message": msg},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception):
        logger.exception("Unhandled server exception: %s", exc)
        return JSONResponse(
            status_code=500,
            content={"status": "error", "message": "Internal server error. Check server logs."},
        )

    # Mount API routers at both /api/* and root aliases for full backwards compatibility
    for r in (routing_router, reports_router, events_router):
        app.include_router(r, prefix="/api")
        app.include_router(r)
    # Safe Journey Guardian & NCRB crime context routes are versioned under /api only
    app.include_router(journeys_router, prefix="/api")
    app.include_router(crime_stats_router, prefix="/api")

    # Serve built React frontend (web/) if present
    web_root = os.path.abspath("web")

    @app.get("/", include_in_schema=False)
    @app.get("/routes", include_in_schema=False)
    @app.get("/routes/{subpath:path}", include_in_schema=False)
    @app.get("/community", include_in_schema=False)
    @app.get("/community/{subpath:path}", include_in_schema=False)
    @app.get("/journey", include_in_schema=False)
    @app.get("/journey/{subpath:path}", include_in_schema=False)
    @app.get("/shared/journey/{subpath:path}", include_in_schema=False)
    @app.get("/admin", include_in_schema=False)
    @app.get("/admin/{subpath:path}", include_in_schema=False)
    def serve_spa(subpath: str = ""):
        index_path = os.path.join(web_root, "index.html")
        if os.path.isfile(index_path):
            return FileResponse(index_path)
        return JSONResponse(
            status_code=404,
            content={"status": "error", "message": "Frontend build not found. Run 'npm run build' in frontend/."},
        )

    @app.get("/assets/{asset_path:path}", include_in_schema=False)
    def serve_asset(asset_path: str):
        assets_dir = os.path.join(web_root, "assets")
        target = os.path.abspath(os.path.join(assets_dir, asset_path))
        if target.startswith(assets_dir + os.sep) and os.path.isfile(target):
            return FileResponse(target)
        return JSONResponse(status_code=404, content={"status": "error", "message": "Asset not found."})

    return app
