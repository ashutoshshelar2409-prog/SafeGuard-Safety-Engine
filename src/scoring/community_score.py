"""
Community Reports Safety Score Calculation.
Computes a 0–100 safety factor score based on user community reports along a route.
Calculated per-kilometre to eliminate route length bias, with exponential recency
decay (7.5-day half-life, 15-day expiry) and community resolution ("Fixed" votes).
"""

from datetime import datetime, timezone
from typing import List, Dict, Any, Optional, Union
from src.processing.normalization import min_max_scale
from src.processing.route_processing import route_length_km

MAX_COMMUNITY_SEVERITY_PER_KM = 5.0
MAX_COMMUNITY_SEVERITY_BENCHMARK = MAX_COMMUNITY_SEVERITY_PER_KM  # Backwards compatibility alias
DEFAULT_HALF_LIFE_DAYS = 7.5
DEFAULT_EXPIRE_DAYS = 15.0


def recency_weight(
    report: Dict[str, Any],
    *,
    now: Optional[datetime] = None,
    half_life_days: float = DEFAULT_HALF_LIFE_DAYS,
    expire_days: float = DEFAULT_EXPIRE_DAYS,
) -> float:
    """
    Compute effective severity weight (0.0 to 1.0) for a community report.
    - Reports marked resolved by "Fixed" votes return 0.0.
    - Reports older than `expire_days` return 0.0.
    - Reports without a timestamp default to 1.0 (preserves unit test compatibility).
    - Fresh reports decay exponentially with `half_life_days`.
    """
    if report.get("is_resolved"):
        return 0.0

    fixed_votes = int(report.get("fixed_votes", 0) or 0)
    still_votes = int(report.get("still_issue_votes", 0) or 0)
    if fixed_votes >= 3 and fixed_votes > still_votes * 1.5:
        return 0.0

    raw_ts = report.get("verified_at") or report.get("timestamp") or report.get("incident_time") or report.get("submission_timestamp")
    if not raw_ts or not isinstance(raw_ts, str):
        return 1.0

    try:
        dt = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return 1.0

    ref_now = now or datetime.now(timezone.utc)
    age_days = max(0.0, (ref_now - dt).total_seconds() / 86400.0)
    if age_days >= expire_days:
        return 0.0
    if half_life_days <= 0:
        return 1.0
    return float(0.5 ** (age_days / half_life_days))


def calculate_community_score(
    reports: List[Dict[str, Any]],
    route_km_or_coords: Optional[Union[float, int, List[Any]]] = None,
    *,
    route_km: Optional[float] = None,
    coordinates: Optional[List[Any]] = None,
    max_severity_per_km: float = MAX_COMMUNITY_SEVERITY_PER_KM,
    empty_default: float = 50.0,
    now: Optional[datetime] = None,
) -> float:
    """
    Calculates community factor safety score based on user community reports near the route,
    normalized per kilometre and weighted by recency/resolution.
    """
    if not reports:
        return empty_default

    total_severity = sum(
        float(r.get("severity", 1)) * recency_weight(r, now=now)
        for r in reports
    )
    if total_severity <= 0.0:
        return empty_default

    eff_km: Optional[float] = None
    if route_km is not None:
        eff_km = float(route_km)
    elif coordinates is not None:
        eff_km = route_length_km(coordinates)
    elif isinstance(route_km_or_coords, (int, float)):
        eff_km = float(route_km_or_coords)
    elif isinstance(route_km_or_coords, list):
        eff_km = route_length_km(route_km_or_coords)

    effective_km = max(eff_km if eff_km is not None else 1.0, 0.5)
    severity_per_km = total_severity / effective_km

    score = min_max_scale(
        value=severity_per_km,
        min_val=0.0,
        max_val=max_severity_per_km,
        invert=True,
    )
    return float(round(empty_default * score / 100.0, 2))
