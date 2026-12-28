"""
FastAPI Router for Safe Journey Guardian.

Implements private owner-token-authenticated journey endpoints, sliding-window
rate limiting for location & SOS updates, explicit hackathon simulation helper,
and privacy-scoped trusted-contact read-only sharing endpoints.
"""

from collections import defaultdict, deque
import threading
import time
from typing import Deque, Dict, Tuple

from fastapi import APIRouter, Request

from src.api.auth import ApiError
from src.models.journey import (
    CheckInRequest,
    CompleteJourneyRequest,
    CreateJourneyRequest,
    LocationUpdateRequest,
    SOSRequest,
    SimulateEventRequest,
)
from src.services.journey_service import (
    JourneyAuthError,
    JourneyExpiredError,
    JourneyNotFoundError,
    JourneyService,
)

router = APIRouter()


class _SlidingWindowLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)

    def check(self, key: str, bucket: str, limit: int, window_seconds: float = 60.0) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._buckets[(key, bucket)]
            cutoff = now - window_seconds
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                raise ApiError(429, f"Rate limit exceeded for {bucket}. Please wait before retrying.")
            q.append(now)


_limiter = _SlidingWindowLimiter()


def _journey_service(request: Request) -> JourneyService:
    return request.app.state.journey_service


def _owner_token(request: Request) -> str:
    return request.headers.get("X-Journey-Token", "").strip()


def _map_journey_error(exc: Exception) -> ApiError:
    if isinstance(exc, JourneyNotFoundError):
        return ApiError(404, str(exc))
    if isinstance(exc, JourneyAuthError):
        return ApiError(403, str(exc))
    if isinstance(exc, JourneyExpiredError):
        return ApiError(409, str(exc))
    if isinstance(exc, ValueError):
        return ApiError(400, str(exc))
    return ApiError(500, "Journey operation failed.")


@router.post("/journeys", status_code=201)
def create_journey(payload: CreateJourneyRequest, request: Request):
    try:
        result = _journey_service(request).start_journey(payload)
        return {"status": "success", **result}
    except (JourneyNotFoundError, JourneyAuthError, JourneyExpiredError, ValueError) as exc:
        raise _map_journey_error(exc)


@router.get("/journeys/{journey_id}")
def get_journey(journey_id: str, request: Request):
    try:
        result = _journey_service(request).get_journey_state(journey_id, _owner_token(request))
        return {"status": "success", **result}
    except (JourneyNotFoundError, JourneyAuthError, JourneyExpiredError, ValueError) as exc:
        raise _map_journey_error(exc)


@router.post("/journeys/{journey_id}/location")
def submit_location(journey_id: str, payload: LocationUpdateRequest, request: Request):
    _limiter.check(journey_id, "location", limit=60, window_seconds=60.0)
    try:
        result = _journey_service(request).record_location(journey_id, _owner_token(request), payload)
        return {"status": "success", **result}
    except (JourneyNotFoundError, JourneyAuthError, JourneyExpiredError, ValueError) as exc:
        raise _map_journey_error(exc)


@router.get("/journeys/{journey_id}/risk")
def get_journey_risk(journey_id: str, request: Request):
    try:
        risk = _journey_service(request).get_risk(journey_id, _owner_token(request))
        return {"status": "success", "risk": risk}
    except (JourneyNotFoundError, JourneyAuthError, JourneyExpiredError, ValueError) as exc:
        raise _map_journey_error(exc)


@router.post("/journeys/{journey_id}/check-in")
def submit_checkin(journey_id: str, payload: CheckInRequest, request: Request):
    try:
        result = _journey_service(request).submit_checkin(journey_id, _owner_token(request), payload)
        return {"status": "success", **result}
    except (JourneyNotFoundError, JourneyAuthError, JourneyExpiredError, ValueError) as exc:
        raise _map_journey_error(exc)


@router.post("/journeys/{journey_id}/sos")
def trigger_sos(journey_id: str, payload: SOSRequest, request: Request):
    _limiter.check(journey_id, "sos", limit=6, window_seconds=60.0)
    try:
        result = _journey_service(request).trigger_sos(journey_id, _owner_token(request), payload)
        return {"status": "success", **result}
    except (JourneyNotFoundError, JourneyAuthError, JourneyExpiredError, ValueError) as exc:
        raise _map_journey_error(exc)


@router.post("/journeys/{journey_id}/complete")
def complete_journey(journey_id: str, payload: CompleteJourneyRequest, request: Request):
    try:
        result = _journey_service(request).complete_journey(
            journey_id, _owner_token(request), reason=payload.reason or "arrived"
        )
        return {"status": "success", **result}
    except (JourneyNotFoundError, JourneyAuthError, JourneyExpiredError, ValueError) as exc:
        raise _map_journey_error(exc)


@router.post("/journeys/{journey_id}/cancel")
def cancel_journey(journey_id: str, request: Request):
    try:
        result = _journey_service(request).cancel_journey(journey_id, _owner_token(request))
        return {"status": "success", **result}
    except (JourneyNotFoundError, JourneyAuthError, JourneyExpiredError, ValueError) as exc:
        raise _map_journey_error(exc)


@router.post("/journeys/{journey_id}/contacts/{contact_id}/revoke")
def revoke_contact(journey_id: str, contact_id: str, request: Request):
    try:
        result = _journey_service(request).revoke_contact(journey_id, _owner_token(request), contact_id)
        return {"status": "success", **result}
    except (JourneyNotFoundError, JourneyAuthError, JourneyExpiredError, ValueError) as exc:
        raise _map_journey_error(exc)


@router.post("/journeys/{journey_id}/simulate")
def simulate_event(journey_id: str, payload: SimulateEventRequest, request: Request):
    """Explicit hackathon demo simulation endpoint (always tags records `is_simulated=True`)."""
    try:
        result = _journey_service(request).simulate_event(journey_id, _owner_token(request), payload)
        return {"status": "success", **result}
    except (JourneyNotFoundError, JourneyAuthError, JourneyExpiredError, ValueError) as exc:
        raise _map_journey_error(exc)


@router.get("/shared/journeys/{token}")
def get_shared_journey(token: str, request: Request):
    try:
        shared = _journey_service(request).get_shared_journey(token)
        return {"status": "success", "shared_journey": shared}
    except (JourneyNotFoundError, JourneyAuthError, JourneyExpiredError, ValueError) as exc:
        raise _map_journey_error(exc)
