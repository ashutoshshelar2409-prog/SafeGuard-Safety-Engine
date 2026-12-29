"""
Places & Demo Night-Walk Presets Service.
Provides instant landmark search backed by SafeGuard's covered areas
plus optional OpenStreetMap Nominatim lookup when online, so users never
need to enter raw latitude/longitude coordinates.
"""

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request

from src.utils.http_ssl import get_ssl_context
from typing import Any, Dict, List, Tuple

logger = logging.getLogger(__name__)

# Short-lived in-memory cache for remote Nominatim lookups so repeated typing is instant
_NOMINATIM_CACHE: Dict[Tuple[str, int], Tuple[float, List[Dict[str, Any]]]] = {}
_NOMINATIM_TTL_SECONDS = 300.0


# Curated landmarks matching SafeGuard's covered Bengaluru, Pune, and Mumbai datasets.
CURATED_PLACES: List[Dict[str, Any]] = [
    {
        "id": "blr_university",
        "name": "University Campus Gate",
        "area": "Bengaluru",
        "subtitle": "Near Central Library & Hostel Road",
        "latitude": 12.9700,
        "longitude": 77.5900,
    },
    {
        "id": "blr_downtown",
        "name": "Downtown Bus Stand",
        "area": "Bengaluru",
        "subtitle": "Main transit hub · near Central Police Station",
        "latitude": 12.9716,
        "longitude": 77.5946,
    },
    {
        "id": "blr_central_park",
        "name": "Central Park Gate",
        "area": "Bengaluru",
        "subtitle": "Park perimeter walkway",
        "latitude": 12.9750,
        "longitude": 77.5980,
    },
    {
        "id": "blr_market",
        "name": "Market Street Metro",
        "area": "Bengaluru",
        "subtitle": "Lit commercial boulevard · near City General Hospital",
        "latitude": 12.9780,
        "longitude": 77.6010,
    },
    {
        "id": "blr_tech",
        "name": "Tech Corridor Gate",
        "area": "Bengaluru",
        "subtitle": "24/7 campus security corridor",
        "latitude": 12.9850,
        "longitude": 77.6100,
    },
    {
        "id": "pune_fc",
        "name": "FC Road Campus Strip",
        "area": "Pune",
        "subtitle": "Fergusson College Road · evening student hub",
        "latitude": 18.5236,
        "longitude": 73.8401,
    },
    {
        "id": "pune_shivajinagar",
        "name": "Shivajinagar Metro & Bus Hub",
        "area": "Pune",
        "subtitle": "Near Shivajinagar Police Station",
        "latitude": 18.5308,
        "longitude": 73.8474,
    },
    {
        "id": "pune_camp",
        "name": "Camp Bus Stop",
        "area": "Pune",
        "subtitle": "MG Road / Camp junction",
        "latitude": 18.5195,
        "longitude": 73.8553,
    },
    {
        "id": "pune_kp",
        "name": "Koregaon Park Lane",
        "area": "Pune",
        "subtitle": "Near Ruby Hall Clinic",
        "latitude": 18.5362,
        "longitude": 73.8938,
    },
    {
        "id": "pune_viman",
        "name": "Viman Nagar College Hub",
        "area": "Pune",
        "subtitle": "Near Viman Nagar Police Post",
        "latitude": 18.5679,
        "longitude": 73.9143,
    },
    {
        "id": "mum_bandra",
        "name": "Bandra West Station",
        "area": "Mumbai",
        "subtitle": "Near Bandra Police Station & Lilavati Hospital",
        "latitude": 19.0596,
        "longitude": 72.8295,
    },
    {
        "id": "mum_dadar",
        "name": "Dadar East Junction",
        "area": "Mumbai",
        "subtitle": "Railway & bus interchange",
        "latitude": 19.0178,
        "longitude": 72.8478,
    },
    {
        "id": "mum_colaba",
        "name": "Colaba Causeway",
        "area": "Mumbai",
        "subtitle": "Near Colaba Police Station",
        "latitude": 18.9067,
        "longitude": 72.8147,
    },
    {
        "id": "mum_lower_parel",
        "name": "Lower Parel Station",
        "area": "Mumbai",
        "subtitle": "Well-lit commercial promenade",
        "latitude": 18.9976,
        "longitude": 72.8328,
    },
]


# Curated 1-tap demo walks with realistic intermediate street waypoints so both
# online OSRM and offline fallback comparison work cleanly.
NIGHT_WALK_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "campus_to_metro",
        "title": "University Gate → Market Metro",
        "city": "Bengaluru",
        "subtitle": "9–14 min evening student walk",
        "origin": {"name": "University Campus Gate", "latitude": 12.9700, "longitude": 77.5900},
        "destination": {"name": "Market Street Metro", "latitude": 12.9780, "longitude": 77.6010},
        "fallback_routes": [
            {
                "route_id": "route_gate_shortcut",
                "distance_km": 0.92,
                "duration_minutes": 11.5,
                "coordinates": [
                    {"latitude": 12.9700, "longitude": 77.5900},
                    {"latitude": 12.9720, "longitude": 77.5950},
                    {"latitude": 12.9752, "longitude": 77.5982},
                    {"latitude": 12.9780, "longitude": 77.6010},
                ],
            },
            {
                "route_id": "route_main_avenue",
                "distance_km": 1.18,
                "duration_minutes": 14.5,
                "coordinates": [
                    {"latitude": 12.9700, "longitude": 77.5900},
                    {"latitude": 12.9716, "longitude": 77.5946},
                    {"latitude": 12.9760, "longitude": 77.6000},
                    {"latitude": 12.9780, "longitude": 77.6010},
                ],
            },
        ],
    },
    {
        "id": "fc_to_shivajinagar",
        "title": "FC Road → Shivajinagar Hub",
        "city": "Pune",
        "subtitle": "8–12 min late-evening walk",
        "origin": {"name": "FC Road Campus Strip", "latitude": 18.5236, "longitude": 73.8401},
        "destination": {"name": "Shivajinagar Metro & Bus Hub", "latitude": 18.5308, "longitude": 73.8474},
        "fallback_routes": [
            {
                "route_id": "route_fc_main",
                "distance_km": 1.05,
                "duration_minutes": 13.0,
                "coordinates": [
                    {"latitude": 18.5236, "longitude": 73.8401},
                    {"latitude": 18.5275, "longitude": 73.8442},
                    {"latitude": 18.5308, "longitude": 73.8474},
                ],
            },
            {
                "route_id": "route_camp_detour",
                "distance_km": 1.45,
                "duration_minutes": 18.0,
                "coordinates": [
                    {"latitude": 18.5236, "longitude": 73.8401},
                    {"latitude": 18.5195, "longitude": 73.8553},
                    {"latitude": 18.5308, "longitude": 73.8474},
                ],
            },
        ],
    },
    {
        "id": "bandra_to_lower_parel",
        "title": "Bandra → Lower Parel",
        "city": "Mumbai",
        "subtitle": "Evening transit corridor check",
        "origin": {"name": "Bandra West Station", "latitude": 19.0596, "longitude": 72.8295},
        "destination": {"name": "Lower Parel Station", "latitude": 18.9976, "longitude": 72.8328},
        "fallback_routes": [
            {
                "route_id": "route_worli_sea",
                "distance_km": 7.1,
                "duration_minutes": 18.0,
                "coordinates": [
                    {"latitude": 19.0596, "longitude": 72.8295},
                    {"latitude": 19.0176, "longitude": 72.8177},
                    {"latitude": 18.9976, "longitude": 72.8328},
                ],
            },
            {
                "route_id": "route_dharavi_inner",
                "distance_km": 6.4,
                "duration_minutes": 15.0,
                "coordinates": [
                    {"latitude": 19.0596, "longitude": 72.8295},
                    {"latitude": 19.0376, "longitude": 72.8563},
                    {"latitude": 19.0178, "longitude": 72.8478},
                    {"latitude": 18.9976, "longitude": 72.8328},
                ],
            },
        ],
    },
]


def get_presets() -> List[Dict[str, Any]]:
    """Return curated night-walk presets for 1-tap demo navigation."""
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
            local_matches.append({**place, "source": "safeguard_landmark"})

    if len(local_matches) >= limit or not allow_remote or len(q) < 2:
        return local_matches[:limit]

    cache_key = (q, limit)
    cached = _NOMINATIM_CACHE.get(cache_key)
    if cached and (time.monotonic() - cached[0]) < _NOMINATIM_TTL_SECONDS:
        return (local_matches + cached[1])[:limit]

    # Fast autocomplete via Photon (Komoot's free OSM search engine), with Nominatim fallback
    remote_matches: List[Dict[str, Any]] = []
    needed = max(1, limit - len(local_matches))
    encoded = urllib.parse.quote(query.strip())

    try:
        photon_url = f"https://photon.komoot.io/api/?q={encoded}&limit={needed}&lang=en"
        req = urllib.request.Request(
            photon_url,
            headers={"User-Agent": "SafeGuard-Safety-Engine/2.0", "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=1.2, context=get_ssl_context()) as resp:
            raw_photon = json.loads(resp.read().decode("utf-8"))
        for feat in raw_photon.get("features", []):
            props = feat.get("properties") or {}
            coords = (feat.get("geometry") or {}).get("coordinates") or []
            if len(coords) < 2:
                continue
            name = str(props.get("name") or props.get("street") or props.get("city") or "").strip()
            if not name:
                continue
            area = str(props.get("city") or props.get("district") or props.get("state") or "").strip()
            sub_parts = [p for p in (props.get("street"), props.get("city"), props.get("state")) if p and p != name]
            remote_matches.append({
                "id": f"osm_{props.get('osm_id', name)}",
                "name": name,
                "area": area,
                "subtitle": ", ".join(sub_parts[:2]) or "OpenStreetMap location",
                "latitude": float(coords[1]),
                "longitude": float(coords[0]),
                "source": "osm_photon",
            })
    except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
        logger.debug("Photon lookup skipped: %s", exc)

    if not remote_matches:
        try:
            url = f"https://nominatim.openstreetmap.org/search?q={encoded}&format=json&limit={needed}"
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "SafeGuard-Safety-Engine/2.0", "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=1.5, context=get_ssl_context()) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
            for item in raw:
                display_name = str(item.get("display_name", ""))
                parts = [p.strip() for p in display_name.split(",") if p.strip()]
                short_name = parts[0] if parts else display_name
                area = parts[1] if len(parts) > 1 else ""
                remote_matches.append({
                    "id": f"osm_{item.get('place_id', short_name)}",
                    "name": short_name,
                    "area": area,
                    "subtitle": ", ".join(parts[1:3]) if len(parts) > 1 else "OpenStreetMap location",
                    "latitude": float(item["lat"]),
                    "longitude": float(item["lon"]),
                    "source": "osm_nominatim",
                })
        except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            logger.debug("Nominatim lookup skipped or unavailable: %s", exc)

    if remote_matches:
        if len(_NOMINATIM_CACHE) > 256:
            _NOMINATIM_CACHE.clear()
        _NOMINATIM_CACHE[cache_key] = (time.monotonic(), remote_matches)

    return (local_matches + remote_matches)[:limit]
