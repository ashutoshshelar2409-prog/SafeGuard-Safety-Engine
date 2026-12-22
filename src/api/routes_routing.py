"""
FastAPI Router for Health, Places, and Safety Routing Endpoints.
"""

import logging
from fastapi import APIRouter, Query, Request

from src.api.auth import ApiError
from src.config.weights import FACTOR_WEIGHTS, validate_weights
from src.processing.dataset_updater import compute_freshness_summary
from src.providers.routing_provider import (
    NoRouteFoundError,
    RoutingConnectionError,
    RoutingError,
)
from src.services.places_service import get_presets, search_places
from src.services.safety_engine_adapter import SafetyEngineIntegrationError

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/health")
def health_check(request: Request):
    routing_svc = request.app.state.routing_service
    scheduler = getattr(request.app.state, "scheduler", None)
    data_dir = (
        routing_svc.adapter.data_dir
        if routing_svc and getattr(routing_svc, "adapter", None)
        else "data/raw"
    )
    sched_status = scheduler.status() if scheduler else {"running": False}
    return {
        "status": "healthy",
        "service": "safeguard-routing-engine",
        "version": "2.0.0",
        "framework": "FastAPI",
        "routing_provider": "OSRM",
        "modules": {
            "routing": "active",
            "safety_scoring": "active",
            "community_reports": "active",
            "sse_events": "active",
            "scheduler": "active" if sched_status.get("running") else "standby",
        },
        "data_freshness": compute_freshness_summary(data_dir),
        "scheduler": sched_status,
    }


@router.get("/places/presets")
def places_presets():
    presets = get_presets()
    return {"status": "success", "count": len(presets), "presets": presets}


@router.get("/places/search")
def places_search(q: str = Query(default=""), limit: int = Query(default=6)):
    clamped_limit = max(1, min(20, limit))
    places = search_places(q, limit=clamped_limit)
    return {"status": "success", "query": q, "count": len(places), "places": places}


@router.post("/routes/calculate")
async def calculate_routes(request: Request):
    body = await _read_json_object(request, max_bytes=100 * 1024)
    routing_svc = request.app.state.routing_service

    if "alternatives" in body and not isinstance(body["alternatives"], bool):
        raise ApiError(400, "alternatives must be a boolean.")
    if "night_mode" in body and not isinstance(body["night_mode"], bool):
        raise ApiError(400, "night_mode must be a boolean.")
    if "max_alternatives" in body:
        max_alt = body["max_alternatives"]
        if isinstance(max_alt, bool) or not isinstance(max_alt, int) or max_alt < 1 or max_alt > 5:
            raise ApiError(400, "max_alternatives must be an integer between 1 and 5.")

    preferred_ranking = body.get("preferred_ranking", "balanced")
    if not isinstance(preferred_ranking, str) or preferred_ranking not in {"fastest", "safest", "balanced"}:
        raise ApiError(400, "preferred_ranking must be fastest, safest, or balanced.")
    _validate_optional_weights(body.get("weights"))

    try:
        return routing_svc.calculate_routes(body, preferred_ranking=preferred_ranking)
    except (ValueError, TypeError) as exc:
        raise ApiError(400, str(exc))
    except NoRouteFoundError:
        raise ApiError(404, "No route was found between the selected locations.")
    except RoutingConnectionError:
        logger.warning("Routing provider connection failed", exc_info=True)
        raise ApiError(503, "Routing provider is temporarily unavailable.")
    except RoutingError:
        logger.warning("Routing provider request failed", exc_info=True)
        raise ApiError(502, "Routing provider could not complete the request.")
    except SafetyEngineIntegrationError:
        logger.exception("Safety Engine integration error")
        raise ApiError(500, "Safety Engine integration error. Check server logs.")


@router.post("/routes/compare")
async def compare_routes(request: Request):
    body = await _read_json_object(request, max_bytes=100 * 1024)
    routing_svc = request.app.state.routing_service

    routes_data = body.get("routes", [])
    if not routes_data or not isinstance(routes_data, list):
        raise ApiError(400, "Payload for /api/routes/compare requires a non-empty 'routes' array.")
    if len(routes_data) > 10:
        raise ApiError(400, "A maximum of 10 routes can be compared per request.")
    for route_data in routes_data:
        if not isinstance(route_data, dict):
            raise ApiError(400, "Each route must be a JSON object.")
        coordinates = route_data.get("coordinates", [])
        if not isinstance(coordinates, list) or len(coordinates) > 500:
            raise ApiError(400, "Each route must contain a coordinates array with at most 500 points.")

    preferred_ranking = body.get("preferred_ranking", "balanced")
    if not isinstance(preferred_ranking, str) or preferred_ranking not in {"fastest", "safest", "balanced"}:
        raise ApiError(400, "preferred_ranking must be fastest, safest, or balanced.")
    _validate_optional_weights(body.get("weights"))
    if "night_mode" in body and not isinstance(body["night_mode"], bool):
        raise ApiError(400, "night_mode must be a boolean.")

    night_mode = bool(body.get("night_mode", False))
    custom_weights = _validate_optional_weights(body.get("weights"))
    try:
        kwargs = {"preferred_ranking": preferred_ranking}
        if night_mode:
            kwargs["night_mode"] = True
        if custom_weights is not None:
            kwargs["weights"] = custom_weights
        return routing_svc.compare_custom_routes(routes_data, **kwargs)
    except (ValueError, TypeError) as exc:
        raise ApiError(400, str(exc))
    except NoRouteFoundError:
        raise ApiError(404, "No route was found between the selected locations.")
    except RoutingConnectionError:
        logger.warning("Routing provider connection failed", exc_info=True)
        raise ApiError(503, "Routing provider is temporarily unavailable.")
    except RoutingError:
        logger.warning("Routing provider request failed", exc_info=True)
        raise ApiError(502, "Routing provider could not complete the request.")
    except SafetyEngineIntegrationError:
        logger.exception("Safety Engine integration error")
        raise ApiError(500, "Safety Engine integration error. Check server logs.")


def _validate_optional_weights(raw_weights) -> dict | None:
    """Validate optional custom safety factor weights from API payload."""
    if raw_weights is None:
        return None
    if not isinstance(raw_weights, dict):
        raise ApiError(400, "weights must be a JSON object.")
    unknown = set(raw_weights.keys()) - set(FACTOR_WEIGHTS.keys())
    if unknown:
        raise ApiError(400, f"Unknown safety weight factor(s): {sorted(unknown)}")
    try:
        normalized = {k: float(raw_weights.get(k, 0.0)) for k in FACTOR_WEIGHTS}
        validate_weights(normalized)
        return normalized
    except (TypeError, ValueError) as exc:
        raise ApiError(400, f"Invalid safety weights: {exc}")


async def _read_json_object(request: Request, max_bytes: int) -> dict:
    """Shared strict JSON body reader enforcing Content-Type and size limits."""
    import json

    raw_bytes = await request.body()
    if len(raw_bytes) == 0:
        raise ApiError(400, "Request body cannot be empty. JSON payload required.")
    if len(raw_bytes) > max_bytes:
        raise ApiError(413, f"Request body exceeds the {max_bytes}-byte limit.")

    content_type = request.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise ApiError(415, "Content-Type must be application/json.")

    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ApiError(400, "Malformed JSON request body.")
    if not isinstance(parsed, dict):
        raise ApiError(400, "JSON request body must be an object.")
    return parsed
