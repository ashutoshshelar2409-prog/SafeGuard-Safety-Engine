"""
Route Annotation Service.
Correlates community reports and lighting data with route coordinates to produce
human-readable street-observation card labels for each route.

Example output per route:
  {
    "label": "Route A",
    "duration_text": "9 min",
    "observation": "Broken light verified near the gate",
    "observation_verified_at": "2026-10-01T20:30:00Z",
    "has_observation": true
  }

When no reports overlap a route the observation becomes "Lighting unknown."
"""

from typing import Any, Dict, List, Optional, Tuple, Union

from src.processing.route_processing import find_minimum_distance_to_route, filter_data_near_route


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ROUTE_LABELS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
DEFAULT_OBSERVATION = "Lighting unknown."
NEARBY_RADIUS_KM = 1.0  # match SafetyEngine buffer

# Categories whose reports describe street-condition observations
_CONDITION_CATEGORIES = {
    "streetlight_failure", "poor_lighting",
    "road_hazard", "unsafe_road",
    "infrastructure_problem",
}

# Human-friendly verbs per category
_CATEGORY_VERBS: Dict[str, str] = {
    "streetlight_failure": "Broken light verified",
    "poor_lighting": "Lighting checked",
    "road_hazard": "Road hazard reported",
    "unsafe_road": "Road hazard reported",
    "infrastructure_problem": "Infrastructure issue reported",
    "harassment": "Safety concern flagged",
    "suspicious_activity": "Suspicious activity reported",
    "other": "Observation noted",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _reports_near_route(
    route_coords: List[Dict[str, float]],
    reports: List[Dict[str, Any]],
    radius_km: float = NEARBY_RADIUS_KM,
) -> List[Tuple[Dict[str, Any], float]]:
    """
    Returns (report_dict, distance_km) pairs for every report within
    *radius_km* of the route, sorted nearest-first.
    """
    hits: List[Tuple[Dict[str, Any], float]] = []
    for rep in reports:
        lat = rep.get("latitude")
        lon = rep.get("longitude")
        if lat is None or lon is None:
            continue
        d = find_minimum_distance_to_route(route_coords, float(lat), float(lon))
        if d <= radius_km:
            hits.append((rep, d))
    hits.sort(key=lambda x: x[1])
    return hits


def _pick_best_report(
    nearby: List[Tuple[Dict[str, Any], float]],
) -> Optional[Dict[str, Any]]:
    """
    Choose the single most representative observation from nearby reports.

    Priority:
      1. Street-condition categories (lighting / road / infrastructure) first.
      2. Among those, prefer the nearest one.
      3. If none in that set, fall back to any nearest report.
    """
    condition_reports = [
        (rep, d)
        for rep, d in nearby
        if rep.get("report_type", rep.get("category", "other")) in _CONDITION_CATEGORIES
    ]
    if condition_reports:
        return condition_reports[0][0]  # already sorted nearest-first
    if nearby:
        return nearby[0][0]
    return None


def _build_observation_text(
    report: Optional[Dict[str, Any]],
    has_lighting_data: bool,
) -> str:
    """
    Compose a one-line observation.

    Rules:
      * If a community report is nearby use its verb + description snippet.
      * If lighting data covers only part of the route append a note.
      * If nothing at all, return DEFAULT_OBSERVATION.
    """
    if report is None:
        if has_lighting_data:
            return "Lighting data available near the route."
        return DEFAULT_OBSERVATION

    category = report.get("report_type", report.get("category", "other"))
    verb = _CATEGORY_VERBS.get(category, "Observation noted")
    desc = str(report.get("description", "")).strip()

    # Try to extract a short location hint from the description
    location_hint = _extract_location_hint(desc)
    if location_hint:
        return f"{verb} {location_hint}"

    # Fallback: trim description to a readable length
    if len(desc) > 60:
        desc = desc[:57].rsplit(" ", 1)[0] + "…"
    if desc:
        return f"{verb}: {desc}"
    return verb


def _extract_location_hint(description: str) -> str:
    """
    Pull a short "near …" or "on …" location phrase from a report description.
    Returns empty string when nothing suitable is found.

    Only matches keywords at a word boundary (preceded by a space or at the
    start of the string) to avoid false positives like "locati*on*".
    """
    lower = description.lower()
    for keyword in ("near ", "on ", "at ", "opposite ", "beside ", "behind "):
        # Search for keyword at word boundary positions
        search_pos = 0
        while True:
            idx = lower.find(keyword, search_pos)
            if idx < 0:
                break
            # Accept only if at the start of the string or preceded by whitespace
            if idx == 0 or lower[idx - 1] in (" ", "\t", "\n", ",", ";", "."):
                fragment = description[idx:]
                if len(fragment) > 50:
                    fragment = fragment[:47].rsplit(" ", 1)[0] + "…"
                return fragment
            search_pos = idx + 1
    return ""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def find_nearest_help_spot(
    route_coords: List[Dict[str, float]],
    emergency_data: Any,
) -> Optional[Dict[str, Any]]:
    """
    Find the closest emergency service (police station or hospital) to the route.
    Returns a compact dictionary with name, type, distance_m, and readable label.
    """
    if not route_coords or emergency_data is None:
        return None

    rows: List[Dict[str, Any]] = []
    if hasattr(emergency_data, "empty"):
        if emergency_data.empty:
            return None
        rows = emergency_data.to_dict("records")
    elif isinstance(emergency_data, list):
        rows = emergency_data
    else:
        return None

    best_row: Optional[Dict[str, Any]] = None
    best_dist_km = float("inf")
    for row in rows:
        try:
            lat = float(row["latitude"])
            lon = float(row["longitude"])
        except (KeyError, TypeError, ValueError):
            continue
        d_km = find_minimum_distance_to_route(route_coords, lat, lon)
        if d_km < best_dist_km:
            best_dist_km = d_km
            best_row = row

    if best_row is None or best_dist_km == float("inf"):
        return None

    distance_m = int(round(best_dist_km * 1000))
    dist_text = f"{distance_m}m" if distance_m < 1000 else f"{best_dist_km:.1f} km"
    name = str(best_row.get("name", "Help center"))
    spot_type = str(best_row.get("type", "emergency")).lower()

    return {
        "name": name,
        "type": spot_type,
        "distance_m": distance_m,
        "latitude": float(best_row["latitude"]),
        "longitude": float(best_row["longitude"]),
        "label": f"{name} · {dist_text} away",
    }


def annotate_route(
    route_coords: List[Dict[str, float]],
    community_reports: List[Dict[str, Any]],
    lighting_data: Any = None,
    route_label: str = "A",
    duration_minutes: float = 0.0,
    distance_km: float = 0.0,
    emergency_data: Any = None,
    walking: bool = False,
) -> Dict[str, Any]:
    """
    Build a single route-card annotation dictionary.

    Returns a dict with keys:
      label, duration_text, walking_minutes, walking_duration_text,
      observation, observation_verified_at, has_observation, nearest_help_spot
    """
    nearby = _reports_near_route(route_coords, community_reports)
    best_report = _pick_best_report(nearby)
    has_lighting_data = False
    if best_report is None and lighting_data is not None:
        nearby_lighting = filter_data_near_route(route_coords, lighting_data, radius_km=NEARBY_RADIUS_KM)
        has_lighting_data = len(nearby_lighting) > 0
    observation = _build_observation_text(best_report, has_lighting_data)

    verified_at = best_report.get("verified_at") if best_report else None

    total_seconds = int(duration_minutes * 60 + 0.5)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    duration_text = f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    nearest_help_spot = find_nearest_help_spot(route_coords, emergency_data)

    return {
        "label": f"Route {route_label}",
        "duration_text": duration_text,
        "walking_minutes": duration_minutes if walking else None,
        "walking_duration_text": duration_text if walking else None,
        "observation": observation,
        "observation_verified_at": verified_at,
        "has_observation": best_report is not None,
        "nearest_help_spot": nearest_help_spot,
    }


def annotate_routes(
    evaluated_routes: list,
    community_reports: List[Dict[str, Any]],
    lighting_data: Any = None,
    emergency_data: Any = None,
    walking: bool = False,
) -> List[Dict[str, Any]]:
    """
    Annotate a list of *EvaluatedRoute* objects in-order.

    Returns a list of annotation dicts (one per route, same order).
    The annotation is also injected into each ``EvaluatedRoute``'s
    ``street_observation`` attribute so ``to_dict()`` can include it.
    """
    annotations: List[Dict[str, Any]] = []
    for idx, ev in enumerate(evaluated_routes):
        label = ROUTE_LABELS[idx] if idx < len(ROUTE_LABELS) else str(idx + 1)
        ann = annotate_route(
            route_coords=ev.route.coordinates,
            community_reports=community_reports,
            lighting_data=lighting_data,
            route_label=label,
            duration_minutes=ev.duration_minutes,
            distance_km=getattr(ev, "distance_km", 0.0),
            emergency_data=emergency_data,
            walking=walking,
        )
        # Stash on the object for to_dict() to pick up
        ev.street_observation = ann  # type: ignore[attr-defined]
        annotations.append(ann)
    return annotations
