"""
Place search and optional OpenStreetMap Nominatim lookup.
Provides instant landmark search backed by SafeGuard's covered areas
plus optional OpenStreetMap Nominatim lookup when online, so users never
need to enter raw latitude/longitude coordinates.
"""

import json
from pathlib import Path
import os
import threading
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Tuple

logger = logging.getLogger(__name__)

# Short-lived in-memory cache for remote Nominatim lookups so repeated typing is instant
_NOMINATIM_CACHE: Dict[Tuple[str, int], Tuple[float, List[Dict[str, Any]]]] = {}
_NOMINATIM_TTL_SECONDS = 300.0
_LOOKUP_LOCK = threading.Lock()
_next_lookup = 0.0


def _reserve_lookup():
    global _next_lookup
    with _LOOKUP_LOCK:
        now = time.monotonic()
        if now < _next_lookup:
            raise ConnectionError("Place search is busy. Try again in a moment.")
        _next_lookup = now + 1.05


# No synthetic places or sample journeys are supplied to users.
CATALOG = Path(__file__).resolve().parents[2] / "data/reference/bengaluru_places.json"
CURATED_PLACES = json.loads(CATALOG.read_text(encoding="utf-8-sig"))

def in_bengaluru(latitude, longitude):
    return 12.80 <= latitude <= 13.15 and 77.40 <= longitude <= 77.80

NIGHT_WALK_PRESETS: List[Dict[str, Any]] = []

def get_presets() -> List[Dict[str, Any]]:
    """Return available user-authored night-walk presets."""
    return list(NIGHT_WALK_PRESETS)


def search_places(query: str, limit: int = 6, allow_remote: bool = True) -> List[Dict[str, Any]]:
    """
    Search curated SafeGuard landmarks first, optionally falling back to
    OpenStreetMap Nominatim geocoding when online.
    """
    q = (query or "").strip().lower()
    if not q:
        return CURATED_PLACES[:limit]

    local_matches: List[Dict[str, Any]] = []
    for place in CURATED_PLACES:
        haystack = f"{place['name']} {place['area']} {place['subtitle']}".lower()
        if q in haystack:
            local_matches.append(place)

    local_matches.sort(key=lambda place: (place["name"].lower() != q, place["subtitle"] == "Bus stop", place["name"]))
    if len(local_matches) >= limit or not allow_remote:
        return local_matches[:limit]

    cache_key = (q, limit)
    cached = _NOMINATIM_CACHE.get(cache_key)
    if cached and (time.monotonic() - cached[0]) < _NOMINATIM_TTL_SECONDS:
        return (local_matches + cached[1])[:limit]

    # Best-effort Nominatim search when local matches are sparse
    remote_matches: List[Dict[str, Any]] = []
    try:
        _reserve_lookup()
        base = os.environ.get("NOMINATIM_BASE_URL", "https://nominatim.openstreetmap.org").rstrip("/")
        encoded = urllib.parse.quote(query.strip())
        url = f"{base}/search?q={encoded}&bounded=1&countrycodes=in&viewbox=77.40,13.15,77.80,12.80&format=json&limit={max(1, limit - len(local_matches))}"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "SafeGuard-Safety-Engine/1.0",
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        for item in raw:
            if not in_bengaluru(float(item["lat"]), float(item["lon"])):
                continue
            display_name = str(item.get("display_name", ""))
            parts = [p.strip() for p in display_name.split(",") if p.strip()]
            short_name = parts[0] if parts else display_name
            area = parts[1] if len(parts) > 1 else ""
            osm_id = f"osm_{item.get('osm_type')}_{item.get('osm_id')}"
            if any(place["id"] == osm_id for place in local_matches):
                continue
            remote_matches.append({
                "id": f"osm_{item.get('place_id', short_name)}",
                "name": short_name,
                "area": area,
                "subtitle": ", ".join(parts[1:3]) if len(parts) > 1 else "OpenStreetMap location",
                "latitude": float(item["lat"]),
                "longitude": float(item["lon"]),
                "source": "osm_nominatim",
            })
        if len(_NOMINATIM_CACHE) > 256:
            _NOMINATIM_CACHE.clear()
        _NOMINATIM_CACHE[cache_key] = (time.monotonic(), remote_matches)
    except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
        raise ConnectionError("Bengaluru place search is temporarily unavailable.") from exc

    return (local_matches + remote_matches)[:limit]
