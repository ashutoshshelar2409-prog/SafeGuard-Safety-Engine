"""
Route Deviation, Stationary, Delay & Arrival Detection Service (Layer 4).

Uses deterministic geospatial calculations (reusing `route_processing.py`) and
configurable thresholds. Suppresses false deviation alerts when reported GPS
accuracy is too poor to classify reliably. Never independently declares danger.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.processing.route_processing import find_minimum_distance_to_route, haversine_distance

DEFAULT_DEVIATION_THRESHOLD_M = 80.0
DEFAULT_POOR_ACCURACY_M = 100.0
DEFAULT_STATIONARY_MINUTES = 5.0
DEFAULT_STATIONARY_RADIUS_M = 25.0
DEFAULT_DESTINATION_GEOFENCE_M = 50.0


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def analyze_journey_position(
    *,
    route_coords: List[Dict[str, float]],
    destination: Dict[str, float],
    latest_location: Dict[str, Any],
    recent_locations: Optional[List[Dict[str, Any]]] = None,
    expected_arrival_at: Optional[str] = None,
    deviation_threshold_m: float = DEFAULT_DEVIATION_THRESHOLD_M,
    poor_accuracy_threshold_m: float = DEFAULT_POOR_ACCURACY_M,
    stationary_minutes: float = DEFAULT_STATIONARY_MINUTES,
    stationary_radius_m: float = DEFAULT_STATIONARY_RADIUS_M,
    destination_geofence_m: float = DEFAULT_DESTINATION_GEOFENCE_M,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Evaluate the latest GPS fix against the planned route, destination, and history.
    Returns structured event metadata without claiming the user is in danger.
    """
    ref_now = now or datetime.now(timezone.utc)
    lat = float(latest_location["latitude"])
    lon = float(latest_location["longitude"])
    raw_accuracy = latest_location.get("accuracy")
    accuracy_m = float(raw_accuracy) if raw_accuracy is not None else None

    dist_from_route_km = find_minimum_distance_to_route(route_coords, lat, lon)
    dist_from_route_m = round(dist_from_route_km * 1000.0, 1) if dist_from_route_km != float("inf") else 0.0

    dist_to_dest_m = round(
        haversine_distance(lat, lon, float(destination["latitude"]), float(destination["longitude"])) * 1000.0,
        1,
    )

    gps_accuracy_poor = accuracy_m is not None and accuracy_m > poor_accuracy_threshold_m
    arrived_destination = (not gps_accuracy_poor) and dist_to_dest_m <= destination_geofence_m

    # Determine deviation status carefully respecting GPS noise
    if gps_accuracy_poor:
        route_status = "accuracy_too_low"
        is_deviated = False
    elif dist_from_route_m > deviation_threshold_m:
        route_status = "route_deviation"
        is_deviated = True
    elif dist_from_route_m > max(15.0, deviation_threshold_m * 0.4):
        route_status = "minor_gps_drift"
        is_deviated = False
    else:
        route_status = "on_route"
        is_deviated = False

    # Prolonged stationary detection across recent fixes
    is_stationary = False
    stationary_duration_min = 0.0
    if recent_locations and len(recent_locations) >= 2 and not arrived_destination and not gps_accuracy_poor:
        oldest_dt = _parse_iso(recent_locations[-1].get("recorded_at"))
        span_start_dt = None
        for fix in reversed(recent_locations):
            d_m = haversine_distance(lat, lon, float(fix["latitude"]), float(fix["longitude"])) * 1000.0
            if d_m <= stationary_radius_m:
                span_start_dt = _parse_iso(fix.get("recorded_at"))
            else:
                break
        if span_start_dt and oldest_dt:
            stationary_duration_min = round(max(0.0, (ref_now - span_start_dt).total_seconds() / 60.0), 1)
            is_stationary = stationary_duration_min >= stationary_minutes

    # Unexpected delay detection against expected ETA
    is_delayed = False
    delay_minutes = 0.0
    eta_dt = _parse_iso(expected_arrival_at)
    if eta_dt and ref_now > eta_dt and not arrived_destination:
        delay_minutes = round((ref_now - eta_dt).total_seconds() / 60.0, 1)
        is_delayed = delay_minutes >= 2.0

    # Compose calm non-alarming prompt when user action is suggested
    prompt_message = None
    event_type = "arrived_destination" if arrived_destination else route_status
    if arrived_destination:
        prompt_message = "You appear to have arrived near your destination. Ready to complete your journey?"
    elif gps_accuracy_poor:
        prompt_message = (
            f"GPS accuracy is currently weak (±{round(accuracy_m)} m), so route deviation checks are paused."
        )
    elif is_deviated:
        prompt_message = (
            f"Your current location appears to be about {round(dist_from_route_m)} m outside your planned route "
            f"(threshold: {round(deviation_threshold_m)} m). Are you okay?"
        )
    elif is_stationary:
        event_type = "prolonged_stationary"
        prompt_message = (
            f"You appear to have stayed near the same spot for about {stationary_duration_min:.0f} minutes. Are you okay?"
        )
    elif is_delayed:
        event_type = "delayed"
        prompt_message = (
            f"Your journey is about {delay_minutes:.0f} minutes past the estimated arrival time."
        )

    return {
        "event_type": event_type,
        "route_status": route_status,
        "is_deviated": is_deviated,
        "is_stationary": is_stationary,
        "stationary_duration_minutes": stationary_duration_min,
        "is_delayed": is_delayed,
        "delay_minutes": delay_minutes,
        "gps_accuracy_poor": gps_accuracy_poor,
        "accuracy_m": accuracy_m,
        "distance_from_route_m": dist_from_route_m,
        "distance_to_destination_m": dist_to_dest_m,
        "deviation_threshold_m": float(deviation_threshold_m),
        "arrived_destination": arrived_destination,
        "prompt_message": prompt_message,
    }
