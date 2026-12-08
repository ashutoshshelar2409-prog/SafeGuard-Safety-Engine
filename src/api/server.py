"""
SafeGuard HTTP API Server (Member 2 & Member 4).
Provides lightweight REST endpoints with full CORS support for the React SafeRoute frontend:
- GET   /api/health               -> System health and provider status
- POST  /api/routes/calculate     -> Calculate real routes, compute safety score, and rank
- POST  /api/routes/compare       -> Compare and rank pre-computed or custom routes
- POST  /api/reports              -> Submit community incident report with AI classification
- GET   /api/reports              -> List public community reports with spatial/status filters
- GET   /api/reports/summary      -> Get aggregate report stats, category counts, and verified status
- GET   /api/reports/{id}         -> View individual public report by ID
- POST  /api/reports/{id}/review  -> Update report review status (verified, rejected, duplicate)
- PATCH /api/reports/{id}/review  -> Update report review status (verified, rejected, duplicate)
"""

import hmac
import json
import logging
import os
import re
import tempfile
try:
    from http.server import ThreadingHTTPServer as DefaultHTTPServer
except ImportError:
    from http.server import HTTPServer as DefaultHTTPServer
from http.server import BaseHTTPRequestHandler

import mimetypes
import queue
import sys
import urllib.parse
from typing import Dict, Any, Optional, List

# Ensure project root is in sys.path when running script directly
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from src.services.routing_service import RoutingService
from src.providers.routing_provider import RoutingError, RoutingConnectionError, NoRouteFoundError
from src.services.safety_engine import SafetyEngine
from src.services.safety_engine_adapter import SafetyEngineAdapter, SafetyEngineIntegrationError
from src.services.community_service import CommunityReportService
from src.services.places_service import get_presets, search_places
from src.services.event_bus import EventBus, format_sse_message
from src.services.scheduler_service import SafetyUpdateScheduler
from src.processing.dataset_updater import DatasetUpdater, compute_freshness_summary
from src.processing.report_validation import ReportValidationError
from src.storage.report_store import ReportStore
from src.storage.rewards_db import RewardsDatabase
from src.providers.routing_provider import RoutingProvider
from src.utils.logging_config import configure_logging

logger = logging.getLogger(__name__)

# Canonical endpoint definitions
HEALTH_PATHS = {"/health", "/api/health"}
CALCULATE_PATHS = {"/routes/calculate", "/api/routes/calculate"}
COMPARE_PATHS = {"/routes/compare", "/api/routes/compare"}
REPORTS_PATHS = {"/reports", "/api/reports"}
REPORTS_SUMMARY_PATHS = {"/reports/summary", "/api/reports/summary"}
PLACES_SEARCH_PATHS = {"/places/search", "/api/places/search"}
PLACES_PRESETS_PATHS = {"/places/presets", "/api/places/presets"}
ADMIN_CHECK_PATHS = {"/admin/check", "/api/admin/check"}
LEADERBOARD_PATHS = {"/leaderboard", "/api/leaderboard"}
REWARDS_ME_PATHS = {"/rewards/me", "/api/rewards/me"}
REWARDS_CLAIM_PATHS = {"/rewards/claim-coupon", "/api/rewards/claim-coupon"}
USERS_SYNC_PATHS = {"/users/sync", "/api/users/sync"}
EVENTS_PATHS = {"/events", "/api/events"}

REPORT_ITEM_PATTERN = re.compile(r"^/(?:api/)?reports/([a-zA-Z0-9_\-]+)$")
REPORT_REVIEW_PATTERN = re.compile(r"^/(?:api/)?reports/([a-zA-Z0-9_\-]+)/review$")
UPLOAD_FILE_PATTERN = re.compile(r"^/api/uploads/(rep_[a-zA-Z0-9]+\.(?:jpg|png|webp))$")

# Static frontend assets directory
WEB_DIR = os.path.join(project_root, "web")


class SafeGuardRequestHandler(BaseHTTPRequestHandler):
    """
    HTTP Request Handler serving SafeGuard navigation and community incident API requests.
    """

    routing_service: Optional[RoutingService] = None
    report_service: Optional[CommunityReportService] = None
    rewards_db: Optional[RewardsDatabase] = None
    event_bus: Optional[EventBus] = None
    scheduler: Optional[SafetyUpdateScheduler] = None

    def _handle_sse_stream(self) -> None:
        """Stream privacy-safe real-time safety updates over Server-Sent Events."""
        self.send_response(200)
        origin = self.headers.get("Origin", "") if getattr(self, "headers", None) else ""
        if origin and origin.rstrip("/") in self._allowed_cors_origins():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        bus = self._get_event_bus()
        sub_q = bus.subscribe()
        try:
            self.wfile.write(format_sse_message("connected", {"status": "subscribed"}))
            self.wfile.flush()
            while True:
                try:
                    evt = sub_q.get(timeout=15.0)
                    self.wfile.write(format_sse_message(evt["type"], evt["data"]))
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": heartbeat\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            bus.unsubscribe(sub_q)

    def _handle_review_update(self, report_id: str, body: Dict[str, Any]) -> None:
        """Shared handler for POST/PATCH /api/reports/{id}/review with cache invalidation & SSE."""
        report_svc = self.report_service or CommunityReportService()
        new_status = body.get("status") or body.get("review_status")
        if not new_status:
            self._send_error_response(400, "Missing required 'status' field in review payload.")
            return
        try:
            result = report_svc.update_review_status(
                report_id,
                str(new_status),
                category=body.get("category"),
                severity=body.get("severity"),
            )
            if not result:
                self._send_error_response(404, f"Report '{report_id}' not found.")
                return
            updated, event = result
            if str(new_status).lower() == "verified":
                self._get_rewards_db().award_verification_bonus(report_id)

            # Invalidate route cache and broadcast privacy-safe SSE event
            if self.routing_service is not None:
                self.routing_service.invalidate_cache()
            self._get_event_bus().publish("report_verified", event.to_dict())

            self._send_json_response(200, {
                "status": "success",
                "message": f"Report '{report_id}' review status updated to '{new_status}'.",
                "report": updated,
                "verification_event": event.to_dict(),
            })
        except ReportValidationError as exc:
            self._send_error_response(400, str(exc), errors=exc.errors)
        except Exception:
            logger.exception("Unexpected error updating report review")
            self._send_error_response(500, "Internal server error. Check server logs.")

    def _get_rewards_db(self) -> RewardsDatabase:
        if SafeGuardRequestHandler.rewards_db is None:
            SafeGuardRequestHandler.rewards_db = RewardsDatabase()
        return SafeGuardRequestHandler.rewards_db

    def _get_event_bus(self) -> EventBus:
        if SafeGuardRequestHandler.event_bus is None:
            SafeGuardRequestHandler.event_bus = EventBus()
        return SafeGuardRequestHandler.event_bus

    def _normalize_path(self) -> str:
        """Parses and normalizes the request URL path (stripping trailing slash)."""
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path.strip()
        if len(path) > 1:
            path = path.rstrip("/")
        return path

    def _get_query_params(self) -> Dict[str, str]:
        """Parses URL query parameters into a flat dictionary."""
        parsed_url = urllib.parse.urlparse(self.path)
        raw_params = urllib.parse.parse_qs(parsed_url.query)
        return {k: v[0] for k, v in raw_params.items() if v}

    def _allowed_cors_origins(self) -> set:
        """Return explicitly allowed browser origins; deployments should set the env var."""
        configured = os.environ.get("SAFEGUARD_CORS_ORIGINS", "").strip()
        if configured:
            return {origin.strip().rstrip("/") for origin in configured.split(",") if origin.strip()}
        # Local-development defaults only. Configure the deployed frontend origin explicitly.
        return {"http://localhost:5173", "http://127.0.0.1:5173"}

    def _set_headers(
        self,
        status_code: int = 200,
        content_type: str = "application/json",
        extra_headers: Optional[Dict[str, str]] = None
    ):
        """Sets response and security headers; CORS is granted only to allowlisted origins."""
        self.send_response(status_code)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        origin = self.headers.get("Origin", "") if getattr(self, "headers", None) else ""
        if origin and origin.rstrip("/") in self._allowed_cors_origins():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Admin-Key, X-Clerk-User-Id")
        if extra_headers:
            for key, val in extra_headers.items():
                self.send_header(key, val)
        self.end_headers()

    def _send_json_response(
        self,
        status_code: int,
        payload: Any,
        extra_headers: Optional[Dict[str, str]] = None
    ):
        """Sends a JSON response with explicit Content-Length and CORS headers."""
        response_bytes = json.dumps(payload, indent=2).encode("utf-8")
        headers = {
            "Content-Length": str(len(response_bytes))
        }
        if extra_headers:
            headers.update(extra_headers)
        self._set_headers(status_code, content_type="application/json", extra_headers=headers)
        self.wfile.write(response_bytes)

    def _serve_static_file(self, file_path: str):
        """Serves a static frontend asset with appropriate content-type and CORS headers."""
        content_type, _ = mimetypes.guess_type(file_path)
        content_type = content_type or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {"application/javascript", "application/json"}:
            content_type += "; charset=utf-8"
        try:
            with open(file_path, "rb") as f:
                content = f.read()
            self._set_headers(200, content_type=content_type, extra_headers={"Content-Length": str(len(content))})
            self.wfile.write(content)
        except Exception as exc:
            logger.exception("Error serving static file %s: %s", file_path, exc)
            self._send_error_response(500, "Error loading static asset.")

    def do_OPTIONS(self):
        """Handles CORS preflight requests using the same origin allowlist as normal responses."""
        self.send_response(204)
        origin = self.headers.get("Origin", "") if getattr(self, "headers", None) else ""
        if origin and origin.rstrip("/") in self._allowed_cors_origins():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Admin-Key, X-Clerk-User-Id")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    # Bug 4 fix: maximum allowed request body size (100 KB default, 2 MB for photo reports)
    _MAX_BODY_BYTES: int = 100 * 1024  # 100 KB
    _MAX_REPORT_BODY_BYTES: int = 2 * 1024 * 1024  # 2 MB for photo attachments

    def _read_json_body(self, max_bytes: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """Reads and parses JSON request body, sending 400 response on failure."""
        limit = max_bytes if max_bytes is not None else self._MAX_BODY_BYTES
        try:
            content_length_header = self.headers.get("Content-Length")
            if not content_length_header:
                self._send_error_response(400, "Missing Content-Length header or empty request body.")
                return None
            if not content_length_header.isdecimal():
                self._send_error_response(400, "Content-Length must be a valid non-negative integer.")
                return None
            content_length = int(content_length_header)
            if content_length <= 0:
                self._send_error_response(400, "Request body cannot be empty. JSON payload required.")
                return None
            if content_length > limit:
                self._send_error_response(
                    413,
                    f"Request body exceeds the {limit}-byte limit."
                )
                return None
            content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                self._send_error_response(415, "Content-Type must be application/json.")
                return None
            body_bytes = self.rfile.read(content_length)
            if len(body_bytes) != content_length:
                self._send_error_response(400, "Request body was incomplete.")
                return None
            body = json.loads(body_bytes.decode("utf-8"))
            if not isinstance(body, dict):
                self._send_error_response(400, "JSON request body must be an object.")
                return None
            return body
        except (ValueError, json.JSONDecodeError, UnicodeDecodeError):
            self._send_error_response(400, "Malformed JSON request body.")
            return None
        except Exception:
            logger.warning("Unable to read JSON request body", exc_info=True)
            self._send_error_response(400, "Unable to read request body.")
            return None

    def do_GET(self):
        """Handles GET requests."""
        path = self._normalize_path()
        params = self._get_query_params()
        report_svc = self.report_service or CommunityReportService()

        # 1. Health check
        if path in HEALTH_PATHS:
            data_dir = (
                self.routing_service.adapter.data_dir
                if self.routing_service and getattr(self.routing_service, "adapter", None)
                else "data/raw"
            )
            payload = {
                "status": "healthy",
                "service": "safeguard-routing-engine",
                "version": "1.0.0",
                "routing_provider": "OSRM",
                "modules": {
                    "routing": "active",
                    "safety_scoring": "active",
                    "community_reports": "active",
                    "sse_events": "active",
                    "scheduler": "active" if (self.scheduler and self.scheduler.status().get("running")) else "standby",
                },
                "data_freshness": compute_freshness_summary(data_dir),
                "scheduler": self.scheduler.status() if self.scheduler else {"running": False},
            }
            self._send_json_response(200, payload)
            return

        # 1a. Real-time Server-Sent Events (SSE) stream
        if path in EVENTS_PATHS:
            self._handle_sse_stream()
            return

        # 1b. Serve uploaded report evidence images safely
        upload_match = UPLOAD_FILE_PATTERN.match(path)
        if upload_match:
            if not self._check_admin_key():
                return
            uploads_dir = os.path.abspath(os.environ.get("SAFEGUARD_UPLOADS_DIR") or "data/uploads")
            target = os.path.abspath(os.path.join(uploads_dir, upload_match.group(1)))
            if target.startswith(uploads_dir + os.sep) and os.path.isfile(target):
                self._serve_static_file(target)
            else:
                self._send_error_response(404, "Uploaded image not found.")
            return

        # 1c. Leaderboard & personal rewards
        if path in LEADERBOARD_PATHS:
            limit_raw = params.get("limit", "20")
            try:
                limit = max(1, min(50, int(limit_raw)))
            except ValueError:
                limit = 20
            board = self._get_rewards_db().get_leaderboard(limit=limit)
            self._send_json_response(200, {
                "status": "success",
                "leaderboard": board,
                "top_coupon_slots": 10,
            })
            return

        if path in REWARDS_ME_PATHS:
            uid = (self.headers.get("X-Clerk-User-Id", "") or params.get("user_id", "")).strip()
            if not uid:
                self._send_error_response(401, "Sign in with Clerk to view your rewards and rank.")
                return
            stats = self._get_rewards_db().get_user_stats(uid)
            self._send_json_response(200, {"status": "success", "rewards": stats})
            return

        # 2. Method-not-allowed checks for POST-only route endpoints
        if path in CALCULATE_PATHS:
            if "text/html" in self.headers.get("Accept", "").lower():
                self._set_headers(303, extra_headers={"Location": "/?directions=1", "Content-Length": "0"})
                return
            self._send_error_response(
                405,
                f"Method 'GET' not allowed for '{path}'. Use POST to calculate routes.",
                extra_headers={"Allow": "POST, OPTIONS"}
            )
            return

        if path in COMPARE_PATHS:
            self._send_error_response(
                405,
                f"Method 'GET' not allowed for '{path}'. Use POST to compare routes.",
                extra_headers={"Allow": "POST, OPTIONS"}
            )
            return

        # 3. Community report summary
        # Bug 1 fix: wrap float parsing so invalid query params return 400
        moderator_summary = path == "/api/admin/reports/summary"
        if path in REPORTS_SUMMARY_PATHS or moderator_summary:
            if moderator_summary and not self._check_admin_key():
                return
            try:
                lat = float(params["lat"]) if "lat" in params else None
                lon = float(params["lon"]) if "lon" in params else None
                radius_km = float(params["radius_km"]) if "radius_km" in params else None
            except (ValueError, TypeError) as exc:
                self._send_error_response(400, f"Invalid query parameter value: {exc}")
                return
            summarize = report_svc.get_summary if moderator_summary else report_svc.get_public_summary
            summary = summarize(lat=lat, lon=lon, radius_km=radius_km)
            self._send_json_response(200, {"status": "success", "summary": summary})
            return

        # 4. Community reports list
        # Bug 1 fix: wrap float parsing so invalid query params return 400
        moderator_queue = path == "/api/admin/reports"
        if moderator_queue or path in REPORTS_PATHS:
            if moderator_queue and not self._check_admin_key():
                return
            status = params.get("status")
            category = params.get("category")
            try:
                lat = float(params["lat"]) if "lat" in params else None
                lon = float(params["lon"]) if "lon" in params else None
                radius_km = float(params["radius_km"]) if "radius_km" in params else None
            except (ValueError, TypeError) as exc:
                self._send_error_response(400, f"Invalid query parameter value: {exc}")
                return
            time_window = params.get("time_window")
            since_iso = params.get("since")

            fetcher = report_svc.get_admin_reports if moderator_queue else report_svc.get_public_reports
            reports = fetcher(
                status=status if moderator_queue else "verified",
                category=category,
                lat=lat,
                lon=lon,
                radius_km=radius_km,
                time_window=time_window,
                since_iso=since_iso
            )
            if not moderator_queue and status not in (None, "all", "verified"):
                reports = []
            self._send_json_response(200, {
                "status": "success",
                "count": len(reports),
                "reports": reports,
                "disclaimer": "Community reports are crowdsourced user observations and do not represent confirmed crime statistics."
            })
            return

        # 5. Report review endpoint rejects GET with 405
        review_match = REPORT_REVIEW_PATTERN.match(path)
        if review_match:
            self._send_error_response(
                405,
                f"Method 'GET' not allowed for '{path}'. Use POST or PATCH to update review status.",
                extra_headers={"Allow": "POST, PATCH, OPTIONS"}
            )
            return

        # 6. Single report lookup by ID
        item_match = REPORT_ITEM_PATTERN.match(path)
        if item_match:
            report_id = item_match.group(1)
            report = report_svc.get_report(report_id)
            if not report or report["review_status"] != "verified":
                self._send_error_response(404, f"Report '{report_id}' not found.")
                return
            self._send_json_response(200, {"status": "success", "report": report})
            return

        # 6.5 Places search & curated night-walk presets
        if path in PLACES_SEARCH_PATHS:
            query = params.get("q", "")
            try:
                limit = int(params["limit"]) if "limit" in params else 6
            except (ValueError, TypeError):
                limit = 6
            limit = max(1, min(limit, 12))
            allow_remote = params.get("remote", "0").strip().lower() not in {"0", "false", "no"}
            try:
                places = search_places(query=query, limit=limit, allow_remote=allow_remote)
            except ConnectionError as exc:
                self._send_error_response(503, str(exc))
                return
            self._send_json_response(200, {"status": "success", "count": len(places), "places": places})
            return

        if path in PLACES_PRESETS_PATHS:
            presets = get_presets()
            self._send_json_response(200, {"status": "success", "count": len(presets), "presets": presets})
            return

        # 6.6 Admin key verification for the /admin portal
        if path in ADMIN_CHECK_PATHS:
            if not self._check_admin_key():
                return
            self._send_json_response(200, {"status": "success", "authorized": True})
            return

        # 7. Static frontend demo files
        clean_path = path.lstrip("/")
        if clean_path in {"", "index.html", "admin"}:
            clean_path = "index.html"

        web_root = os.path.abspath(WEB_DIR)
        target_file = os.path.abspath(os.path.join(web_root, clean_path))
        try:
            inside_web = os.path.commonpath([web_root, target_file]) == web_root
        except ValueError:
            inside_web = False
        if inside_web and os.path.isfile(target_file):
            self._serve_static_file(target_file)
            return

        self._send_error_response(404, f"Endpoint '{path}' not found.")

    def do_POST(self):
        """Handles POST requests."""
        path = self._normalize_path()

        # Disallow POST on GET-only endpoints
        if path in HEALTH_PATHS:
            self._send_error_response(
                405,
                f"Method 'POST' not allowed for '{path}'. Use GET for health check.",
                extra_headers={"Allow": "GET, OPTIONS"}
            )
            return

        if path in REPORTS_SUMMARY_PATHS:
            self._send_error_response(
                405,
                f"Method 'POST' not allowed for '{path}'. Use GET for report summary.",
                extra_headers={"Allow": "GET, OPTIONS"}
            )
            return

        if path in ADMIN_CHECK_PATHS:
            self._send_error_response(
                405,
                f"Method 'POST' not allowed for '{path}'. Use GET to verify admin access.",
                extra_headers={"Allow": "GET, OPTIONS"}
            )
            return

        # Check if route is a recognized POST endpoint
        is_calc = path in CALCULATE_PATHS
        is_compare = path in COMPARE_PATHS
        is_reports = path in REPORTS_PATHS
        is_users_sync = path in USERS_SYNC_PATHS
        is_claim_coupon = path in REWARDS_CLAIM_PATHS
        review_match = REPORT_REVIEW_PATTERN.match(path)

        if not (is_calc or is_compare or is_reports or is_users_sync or is_claim_coupon or review_match):
            # Check if this was a GET on single report item
            if REPORT_ITEM_PATTERN.match(path):
                self._send_error_response(
                    405,
                    f"Method 'POST' not allowed for '{path}'. Use GET to retrieve report details.",
                    extra_headers={"Allow": "GET, OPTIONS"}
                )
                return
            self._send_error_response(404, f"Endpoint '{path}' not found.")
            return

        # Read JSON body (allow up to 2 MB for photo attachments on /api/reports)
        body = self._read_json_body(max_bytes=self._MAX_REPORT_BODY_BYTES if is_reports else None)
        if body is None:
            return

        if is_users_sync:
            uid = str(body.get("clerk_user_id") or self.headers.get("X-Clerk-User-Id", "")).strip()
            if not uid:
                self._send_error_response(400, "clerk_user_id is required.")
                return
            stats = self._get_rewards_db().upsert_user(
                clerk_user_id=uid,
                display_name=body.get("display_name"),
                email=body.get("email"),
                avatar_url=body.get("avatar_url"),
            )
            self._send_json_response(200, {"status": "success", "rewards": stats})
            return

        if is_claim_coupon:
            uid = str(body.get("clerk_user_id") or self.headers.get("X-Clerk-User-Id", "")).strip()
            if not uid:
                self._send_error_response(401, "Sign in with Clerk to claim your Top-10 coupon.")
                return
            try:
                coupon = self._get_rewards_db().claim_top10_coupon(uid)
                self._send_json_response(200, {"status": "success", "coupon": coupon})
            except PermissionError as exc:
                self._send_error_response(403, str(exc))
            return

        # 1. Route calculation
        if is_calc:
            service = self.routing_service or RoutingService()
            try:
                preferred_ranking = body.get("preferred_ranking", "balanced")
                if not isinstance(preferred_ranking, str) or preferred_ranking not in {"fastest", "safest", "balanced"}:
                    self._send_error_response(400, "preferred_ranking must be fastest, safest, or balanced.")
                    return
                max_alternatives = body.get("max_alternatives", 3)
                if isinstance(max_alternatives, bool) or not isinstance(max_alternatives, int) or not 1 <= max_alternatives <= 5:
                    self._send_error_response(400, "max_alternatives must be an integer between 1 and 5.")
                    return
                if "alternatives" in body and not isinstance(body["alternatives"], bool):
                    self._send_error_response(400, "alternatives must be a boolean.")
                    return
                if "night_mode" in body and not isinstance(body["night_mode"], bool):
                    self._send_error_response(400, "night_mode must be a boolean.")
                    return
                result = service.calculate_routes(body, preferred_ranking=preferred_ranking)
                self._send_json_response(200, result)
            except (ValueError, TypeError) as exc:
                self._send_error_response(400, str(exc))
            except NoRouteFoundError:
                self._send_error_response(404, "No route was found between the selected locations.")
            except RoutingConnectionError:
                logger.warning("Routing provider connection failed", exc_info=True)
                self._send_error_response(503, "Routing provider is temporarily unavailable.")
            except RoutingError:
                logger.warning("Routing provider request failed", exc_info=True)
                self._send_error_response(502, "Routing provider could not complete the request.")
            except SafetyEngineIntegrationError as exc:
                logger.exception("Safety Engine integration error")
                self._send_error_response(500, "Safety Engine integration error. Check server logs.")
            except Exception as exc:
                logger.exception("Unexpected server error")
                self._send_error_response(500, "Internal server error. Check server logs.")
            return

        # 2. Route comparison
        if is_compare:
            service = self.routing_service or RoutingService()
            try:
                routes_data = body.get("routes", [])
                if not routes_data or not isinstance(routes_data, list):
                    self._send_error_response(
                        400,
                        "Payload for /api/routes/compare requires a non-empty 'routes' array."
                    )
                    return
                if len(routes_data) > 10:
                    self._send_error_response(400, "A maximum of 10 routes can be compared per request.")
                    return
                for route_data in routes_data:
                    if not isinstance(route_data, dict):
                        self._send_error_response(400, "Each route must be a JSON object.")
                        return
                    coordinates = route_data.get("coordinates", [])
                    if not isinstance(coordinates, list) or len(coordinates) > 500:
                        self._send_error_response(400, "Each route must contain a coordinates array with at most 500 points.")
                        return
                preferred_ranking = body.get("preferred_ranking", "balanced")
                if not isinstance(preferred_ranking, str) or preferred_ranking not in {"fastest", "safest", "balanced"}:
                    self._send_error_response(400, "preferred_ranking must be fastest, safest, or balanced.")
                    return
                if "night_mode" in body and not isinstance(body["night_mode"], bool):
                    self._send_error_response(400, "night_mode must be a boolean.")
                    return
                night_mode = bool(body.get("night_mode", False))
                result = (
                    service.compare_custom_routes(routes_data, preferred_ranking=preferred_ranking, night_mode=True)
                    if night_mode
                    else service.compare_custom_routes(routes_data, preferred_ranking=preferred_ranking)
                )
                self._send_json_response(200, result)
            except (ValueError, TypeError) as exc:
                self._send_error_response(400, str(exc))
            except NoRouteFoundError:
                self._send_error_response(404, "No route was found between the selected locations.")
            except RoutingConnectionError:
                logger.warning("Routing provider connection failed", exc_info=True)
                self._send_error_response(503, "Routing provider is temporarily unavailable.")
            except RoutingError:
                logger.warning("Routing provider request failed", exc_info=True)
                self._send_error_response(502, "Routing provider could not complete the request.")
            except SafetyEngineIntegrationError as exc:
                logger.exception("Safety Engine integration error")
                self._send_error_response(500, "Safety Engine integration error. Check server logs.")
            except Exception as exc:
                logger.exception("Unexpected server error")
                self._send_error_response(500, "Internal server error. Check server logs.")
            return

        # 3. Community report submission
        if is_reports:
            report_svc = self.report_service or CommunityReportService()
            try:
                report, meta = report_svc.submit_report(body)
                reporter = body.get("reporter") if isinstance(body.get("reporter"), dict) else {}
                clerk_uid = str(
                    reporter.get("clerk_user_id") or self.headers.get("X-Clerk-User-Id", "")
                ).strip()
                rewards_stats = None
                if clerk_uid:
                    rewards_stats = self._get_rewards_db().record_submission(
                        report_id=report.report_id,
                        clerk_user_id=clerk_uid,
                        display_name=reporter.get("display_name"),
                        email=reporter.get("email"),
                        avatar_url=reporter.get("avatar_url"),
                        has_photo=bool(report.image_url),
                    )
                response_payload = {
                    "status": "success",
                    "message": "Community incident report submitted successfully.",
                    "report": report.to_public_dict(),
                    "metadata": meta,
                    "rewards": rewards_stats,
                }
                self._send_json_response(201, response_payload)
            except ReportValidationError as exc:
                self._send_error_response(400, str(exc), errors=exc.errors)
            except Exception as exc:
                logger.exception("Unexpected error in report submission")
                self._send_error_response(500, "Internal server error. Check server logs.")
            return

        # 4. Review status update
        # Bug 3 fix: require X-Admin-Key header to protect review integrity
        if review_match:
            if not self._check_admin_key():
                return
            self._handle_review_update(review_match.group(1), body)
            return

    def do_PATCH(self):
        """Handles PATCH requests (e.g. for /api/reports/{id}/review)."""
        path = self._normalize_path()
        review_match = REPORT_REVIEW_PATTERN.match(path)

        if not review_match:
            self._handle_unsupported_method("PATCH")
            return

        # Bug 3 fix: require X-Admin-Key header before reading body
        if not self._check_admin_key():
            return

        body = self._read_json_body()
        if body is None:
            return

        self._handle_review_update(review_match.group(1), body)

    def do_PUT(self):
        """Rejects PUT with proper 405 or 404."""
        self._handle_unsupported_method("PUT")

    def do_DELETE(self):
        """Rejects DELETE with proper 405 or 404."""
        self._handle_unsupported_method("DELETE")

    def _handle_unsupported_method(self, method: str):
        path = self._normalize_path()
        if path in HEALTH_PATHS or path in REPORTS_SUMMARY_PATHS:
            self._send_error_response(
                405,
                f"Method '{method}' not allowed for '{path}'.",
                extra_headers={"Allow": "GET, OPTIONS"}
            )
        elif path in CALCULATE_PATHS or path in COMPARE_PATHS:
            self._send_error_response(
                405,
                f"Method '{method}' not allowed for '{path}'.",
                extra_headers={"Allow": "POST, OPTIONS"}
            )
        elif path in REPORTS_PATHS:
            self._send_error_response(
                405,
                f"Method '{method}' not allowed for '{path}'.",
                extra_headers={"Allow": "GET, POST, OPTIONS"}
            )
        elif REPORT_REVIEW_PATTERN.match(path):
            self._send_error_response(
                405,
                f"Method '{method}' not allowed for '{path}'.",
                extra_headers={"Allow": "POST, PATCH, OPTIONS"}
            )
        elif REPORT_ITEM_PATTERN.match(path):
            self._send_error_response(
                405,
                f"Method '{method}' not allowed for '{path}'.",
                extra_headers={"Allow": "GET, OPTIONS"}
            )
        else:
            self._send_error_response(404, f"Endpoint '{path}' not found.")

    # Sentinel value that must never be accepted as a real key.
    _PLACEHOLDER_KEY = "change-me-before-deploying"

    def _check_admin_key(self) -> bool:
        """Bug 5 fix: validates X-Admin-Key header against SAFEGUARD_ADMIN_KEY env var.

        Decision matrix:
        - Key unset or is the placeholder:
            * SAFEGUARD_ALLOW_INSECURE_ADMIN=1 → allow (dev mode, warn loudly).
            * Otherwise                         → 503 Service Unavailable (endpoint disabled).
        - Key set and provided value matches (hmac.compare_digest) → allow.
        - Key set but provided value is wrong or missing            → 401 Unauthorized.
        """
        required_key = os.environ.get("SAFEGUARD_ADMIN_KEY", "").strip()
        key_missing_or_placeholder = (
            not required_key or required_key == self._PLACEHOLDER_KEY
        )

        if key_missing_or_placeholder:
            allow_insecure = os.environ.get("SAFEGUARD_ALLOW_INSECURE_ADMIN", "").strip() == "1"
            if allow_insecure:
                logger.warning(
                    "SAFEGUARD_ALLOW_INSECURE_ADMIN=1: admin endpoints are unprotected. "
                    "Never use this setting in production."
                )
                return True
            # Endpoint is effectively disabled until a real key is configured.
            self._send_error_response(
                503,
                "Admin endpoint is disabled: SAFEGUARD_ADMIN_KEY is not configured. "
                "Set a strong random key or export SAFEGUARD_ALLOW_INSECURE_ADMIN=1 "
                "for local development only."
            )
            return False

        provided_key = self.headers.get("X-Admin-Key", "").strip()
        # hmac.compare_digest prevents timing-based key enumeration.
        if not hmac.compare_digest(
            provided_key.encode("utf-8"),
            required_key.encode("utf-8")
        ):
            self._send_error_response(
                401,
                "Unauthorized. A valid 'X-Admin-Key' header is required for this endpoint."
            )
            return False
        return True

    def _send_error_response(
        self,
        status_code: int,
        message: str,
        extra_headers: Optional[Dict[str, str]] = None,
        errors: Optional[List[str]] = None
    ):
        """Sends uniform JSON error response."""
        error_payload = {
            "status": "error",
            "code": status_code,
            "message": message
        }
        if errors:
            error_payload["errors"] = errors
        self._send_json_response(status_code, error_payload, extra_headers=extra_headers)

    def log_message(self, format, *args):
        """Silences default noisy stderr logging in favor of python logging."""
        logger.debug("%s - - [%s] %s", self.address_string(), self.log_date_time_string(), format % args)


def _build_report_service(report_service: Optional[CommunityReportService] = None,
                          report_store: Optional[ReportStore] = None) -> CommunityReportService:
    """Build a CommunityReportService, optionally with a custom ReportStore backend."""
    if report_service is not None:
        return report_service
    if report_store is not None:
        return CommunityReportService(store=report_store)
    # Default: in-memory ReportStore
    return CommunityReportService()


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    routing_service: Optional[RoutingService] = None,
    report_service: Optional[CommunityReportService] = None,
    report_store: Optional[ReportStore] = None,
    routing_provider: Optional[RoutingProvider] = None,
    data_dir: str = "data/raw"
) -> DefaultHTTPServer:
    """Factory creating an instance of HTTPServer configured with SafeGuardRequestHandler.

    Supports dependency injection for report store backends (in-memory or PostgreSQL)
    and routing providers (OSRM or Mock).

    Environment variables:
      SAFEGUARD_REPORT_STORE — "postgres" to use PostgresReportStore, otherwise in-memory
      SAFEGUARD_DB_DSN       — PostgreSQL DSN (required if SAFEGUARD_REPORT_STORE=postgres)
      SAFEGUARD_MOCK_ROUTING — "1" to use MockRoutingProvider instead of OSRM
    """
    report_svc = _build_report_service(report_service, report_store)

    if routing_service is None:
        # Wire the shared CommunityReportService into the safety engine chain so newly
        # verified reports immediately affect route safety scores and observations.
        engine = SafetyEngine(
            data_dir=data_dir,
            community_reports_provider=report_svc.export_verified_reports_for_safety_engine
        )
        adapter = SafetyEngineAdapter(engine=engine, data_dir=data_dir)
        routing_svc = RoutingService(
            provider=routing_provider,
            adapter=adapter,
            data_dir=data_dir
        )
    else:
        routing_svc = routing_service

    if SafeGuardRequestHandler.event_bus is None:
        SafeGuardRequestHandler.event_bus = EventBus()
    SafeGuardRequestHandler.routing_service = routing_svc
    SafeGuardRequestHandler.report_service = report_svc
    DefaultHTTPServer.allow_reuse_address = True
    return DefaultHTTPServer((host, port), SafeGuardRequestHandler)


def run_server(host: str = "127.0.0.1", port: int = 8000):
    """Runs the API server until interrupted."""
    # Load .env file if present (python-dotenv); silently skipped when not installed.
    try:
        from dotenv import load_dotenv  # type: ignore[import-not-found]
    except ImportError:
        def load_dotenv(*_args, **_kwargs):
            """No-op fallback for environments without python-dotenv."""
            return False
    load_dotenv()
    configure_logging()

    # Resolve configuration from environment variables
    report_store_cfg = os.environ.get("SAFEGUARD_REPORT_STORE", "memory").lower()
    dsn = os.environ.get("SAFEGUARD_DB_DSN") or os.environ.get("SAFEGFUARD_DB_DSN")
    routing_mock = os.environ.get("SAFEGUARD_MOCK_ROUTING", "").lower() in ("1", "true", "yes")

    report_store: Optional[ReportStore] = None
    if report_store_cfg == "postgres":
        if not dsn:
            raise ValueError("SAFEGUARD_DB_DSN must be set when SAFEGUARD_REPORT_STORE=postgres")
        from src.storage.postgres_store import PostgresReportStore
        report_store = PostgresReportStore(dsn=dsn)
        logger.info("Using PostgresReportStore backend")
    else:
        logger.info("Using in-memory ReportStore backend")

    # Choose routing provider
    routing_provider: Optional[RoutingProvider] = None
    if routing_mock:
        from src.providers.mock_routing_provider import MockRoutingProvider
        routing_provider = MockRoutingProvider()
        logger.info("Using MockRoutingProvider (offline mode)")
    else:
        logger.info("Using OSRM routing provider (online mode)")

    server = create_server(
        host=host,
        port=port,
        report_store=report_store,
        routing_provider=routing_provider,
        data_dir="data/raw"
    )

    scheduler: Optional[SafetyUpdateScheduler] = None
    if os.environ.get("SAFEGUARD_DISABLE_SCHEDULER", "").lower() not in ("1", "true", "yes"):
        routing_svc = SafeGuardRequestHandler.routing_service

        def _on_datasets_updated(_result):
            if routing_svc is not None:
                routing_svc.adapter.reload_data()
                routing_svc.invalidate_cache()

        scheduler = SafetyUpdateScheduler(
            updater=DatasetUpdater(data_dir="data/raw"),
            on_datasets_updated=_on_datasets_updated,
            event_bus=SafeGuardRequestHandler.event_bus,
        )
        SafeGuardRequestHandler.scheduler = scheduler
        scheduler.start(run_immediately=False)

    print(f"==================================================", flush=True)
    print(f" SafeGuard Routing & Safety API Server (Members 2 & 4)", flush=True)
    print(f" Running on http://{host}:{port}", flush=True)
    print(f" Demo Website:  GET   http://{host}:{port}/", flush=True)
    print(f" Health check:  GET   http://{host}:{port}/api/health", flush=True)
    print(f" Live Events:   GET   http://{host}:{port}/api/events (SSE)", flush=True)
    print(f" Calculate:     POST  http://{host}:{port}/api/routes/calculate", flush=True)
    print(f" Compare:       POST  http://{host}:{port}/api/routes/compare", flush=True)
    print(f" Submit Report: POST  http://{host}:{port}/api/reports", flush=True)
    print(f" List Reports:  GET   http://{host}:{port}/api/reports", flush=True)
    print(f" Summary:       GET   http://{host}:{port}/api/reports/summary", flush=True)
    print(f" CORS enabled for React SafeRoute frontend", flush=True)
    print(f" Press Ctrl+C to terminate.", flush=True)
    print(f"==================================================", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...", flush=True)
        if scheduler is not None:
            scheduler.stop()
        server.server_close()


if __name__ == "__main__":
    env_port = os.environ.get("PORT")
    port = int(env_port) if env_port and env_port.isdigit() else 8000
    host = os.environ.get("HOST") or ("0.0.0.0" if env_port else "127.0.0.1")
    if len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
        except ValueError:
            pass
    run_server(host=host, port=port)
