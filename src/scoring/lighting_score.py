"""
Lighting Safety Score Calculation.
Computes a 0–100 safety factor score based on:
1. Mean OSM/dataset `lighting_quality` (0–100).
2. Optional light-density weighting per 100 m (so 1 lamp on a 1 km road does not
   score the same as 20 lamps on a 1 km road).
3. Optional fusion with active verified darkness reports (`poor_lighting` /
   `streetlight_failure`), respecting recency decay and resolution votes.
"""

from datetime import datetime
from typing import Union, List, Dict, Any, Optional
from src.processing.normalization import min_max_scale
from src.scoring.community_score import recency_weight

try:
    import pandas as pd
    HAS_PANDAS = True
except ImportError:
    HAS_PANDAS = False

TARGET_LIGHTS_PER_100M = 2.0
DARKNESS_REPORT_CATEGORIES = {"poor_lighting", "streetlight_failure"}
DARKNESS_PENALTY_PER_SEVERITY = 6.0
MAX_DARKNESS_PENALTY = 40.0


def calculate_lighting_score(
    lighting_data: Union[Any, List[Dict[str, Any]]],
    *,
    route_km: Optional[float] = None,
    darkness_reports: Optional[List[Dict[str, Any]]] = None,
    now: Optional[datetime] = None,
) -> float:
    """
    Calculates lighting factor safety score from lighting data along the route.
    When `route_km` and/or `darkness_reports` are omitted, falls back cleanly
    to the mean `lighting_quality` (preserving existing caller behavior).
    """
    if HAS_PANDAS and isinstance(lighting_data, pd.DataFrame):
        count = len(lighting_data)
        avg_lighting = 50.0 if count == 0 else float(lighting_data["lighting_quality"].mean())
    elif isinstance(lighting_data, list):
        count = len(lighting_data)
        avg_lighting = (
            50.0
            if count == 0
            else sum(float(item.get("lighting_quality", 50)) for item in lighting_data) / count
        )
    else:
        count = 0
        avg_lighting = 50.0

    # Apply light-density weighting per 100 m when route length is known and points exist
    if count > 0 and route_km is not None and route_km > 0.0:
        lights_per_100m = count / (route_km * 10.0)
        density_ratio = min(1.0, lights_per_100m / TARGET_LIGHTS_PER_100M)
        score = avg_lighting * (0.35 + 0.65 * density_ratio)
    else:
        score = avg_lighting

    # Combine OSM/dataset lighting with active verified darkness reports
    if darkness_reports:
        weighted_dark_severity = 0.0
        for rep in darkness_reports:
            cat = str(rep.get("report_type") or rep.get("category") or "").lower()
            if cat not in DARKNESS_REPORT_CATEGORIES:
                continue
            w = recency_weight(rep, now=now)
            if w > 0.0:
                weighted_dark_severity += float(rep.get("severity", 1)) * w
        if weighted_dark_severity > 0.0:
            penalty = min(MAX_DARKNESS_PENALTY, weighted_dark_severity * DARKNESS_PENALTY_PER_SEVERITY)
            score -= penalty

    bounded = min_max_scale(value=score, min_val=0.0, max_val=100.0, invert=False)
    return float(round(bounded, 2))
