"""
OpenStreetMap Overpass API Data Collector.

Fetches real-world safety-relevant spatial features (street lighting, emergency
services, and pedestrian infrastructure) using the free, open-source Overpass API.

Design guarantees:
- Never fabricates safety data: if Overpass fails or returns empty, returns an
  explicit empty/error result so callers preserve last-known-good datasets.
- Exponential backoff retries + simple circuit breaker for resilience.
"""

import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from src.utils.http_ssl import get_ssl_context
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

DEFAULT_OVERPASS_URLS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)

# Default city bounding boxes: (south, west, north, east)
DEFAULT_CITY_BBOXES: Dict[str, Tuple[float, float, float, float]] = {
    "Pune": (18.45, 73.78, 18.59, 73.95),
    "Bengaluru": (12.90, 77.52, 13.03, 77.66),
    "Mumbai": (18.92, 72.80, 19.12, 72.92),
}


class OverpassError(Exception):
    """Raised when Overpass API queries fail after retries."""


@dataclass
class OverpassFetchResult:
    """Structured result of an Overpass collection run."""

    lighting: List[Dict[str, Any]] = field(default_factory=list)
    emergency_services: List[Dict[str, Any]] = field(default_factory=list)
    infrastructure: List[Dict[str, Any]] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    source: str = "openstreetmap_overpass"

    @property
    def has_any_data(self) -> bool:
        return bool(self.lighting or self.emergency_services or self.infrastructure)


def _element_coords(elem: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    """Extract (lat, lon) from an Overpass node, way center, or relation center."""
    if "lat" in elem and "lon" in elem:
        return float(elem["lat"]), float(elem["lon"])
    center = elem.get("center")
    if isinstance(center, dict) and "lat" in center and "lon" in center:
        return float(center["lat"]), float(center["lon"])
    return None


def parse_lighting_elements(area: str, elements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Map OSM street_lamp / lit=* elements to lighting.csv schema."""
    rows: List[Dict[str, Any]] = []
    for elem in elements:
        coords = _element_coords(elem)
        if coords is None:
            continue
        tags = elem.get("tags") or {}
        if tags.get("highway") == "street_lamp":
            quality = 85.0
        elif tags.get("lit") == "yes":
            quality = 75.0
        elif tags.get("lit") == "limited":
            quality = 45.0
        elif tags.get("lit") == "no":
            quality = 15.0
        else:
            continue
        rows.append(
            {
                "area": area,
                "latitude": round(coords[0], 6),
                "longitude": round(coords[1], 6),
                "lighting_quality": quality,
                "osm_id": f"{elem.get('type', 'node')}/{elem.get('id', '')}",
            }
        )
    return rows


def parse_emergency_elements(area: str, elements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Map OSM emergency amenity elements to emergency_services.csv schema."""
    rows: List[Dict[str, Any]] = []
    for elem in elements:
        coords = _element_coords(elem)
        if coords is None:
            continue
        tags = elem.get("tags") or {}
        amenity = (tags.get("amenity") or "").lower()
        if amenity in ("police",):
            svc_type = "police"
        elif amenity in ("hospital", "clinic", "doctors"):
            svc_type = "hospital"
        elif amenity in ("fire_station",):
            svc_type = "fire_station"
        else:
            continue
        name = (tags.get("name") or f"{area} {svc_type.replace('_', ' ').title()}").strip()
        rows.append(
            {
                "name": name,
                "type": svc_type,
                "latitude": round(coords[0], 6),
                "longitude": round(coords[1], 6),
                "osm_id": f"{elem.get('type', 'node')}/{elem.get('id', '')}",
            }
        )
    return rows


def parse_infrastructure_elements(area: str, elements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Map OSM pedestrian / sidewalk / surface elements to infrastructure.csv schema."""
    rows: List[Dict[str, Any]] = []
    good_surfaces = {"paved", "asphalt", "concrete", "paving_stones", "sett"}
    poor_surfaces = {"unpaved", "dirt", "gravel", "mud", "sand", "ground"}

    for elem in elements:
        coords = _element_coords(elem)
        if coords is None:
            continue
        tags = elem.get("tags") or {}
        highway = (tags.get("highway") or "").lower()
        sidewalk = (tags.get("sidewalk") or "").lower()
        surface = (tags.get("surface") or "").lower()

        if surface in good_surfaces:
            road_condition = 80.0
        elif surface in poor_surfaces or highway == "track":
            road_condition = 30.0
        elif highway in ("footway", "pedestrian", "living_street", "path"):
            road_condition = 70.0
        else:
            road_condition = 55.0

        if highway in ("footway", "pedestrian", "steps", "living_street") or sidewalk in ("both", "left", "right", "yes", "separate"):
            pedestrian_access = 85.0
        elif sidewalk in ("no", "none") or tags.get("foot") == "no":
            pedestrian_access = 20.0
        else:
            pedestrian_access = 55.0

        rows.append(
            {
                "area": area,
                "latitude": round(coords[0], 6),
                "longitude": round(coords[1], 6),
                "road_condition": road_condition,
                "pedestrian_access": pedestrian_access,
                "osm_id": f"{elem.get('type', 'way')}/{elem.get('id', '')}",
            }
        )
    return rows


class OverpassProvider:
    """
    Resilient Overpass API client with retries, mirror fallback, and circuit breaker.
    """

    def __init__(
        self,
        endpoints: Optional[Tuple[str, ...]] = None,
        timeout_seconds: float = 20.0,
        max_retries: int = 2,
        backoff_base: float = 1.5,
        circuit_breaker_threshold: int = 3,
        circuit_breaker_cooldown: float = 300.0,
        http_post: Optional[Callable[[str, bytes, float], Dict[str, Any]]] = None,
    ):
        custom_url = os.environ.get("OVERPASS_API_URL")
        if endpoints is not None:
            self.endpoints = endpoints
        elif custom_url:
            self.endpoints = (custom_url,)
        else:
            self.endpoints = DEFAULT_OVERPASS_URLS

        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.circuit_breaker_threshold = circuit_breaker_threshold
        self.circuit_breaker_cooldown = circuit_breaker_cooldown
        self._http_post = http_post or self._default_http_post
        self._consecutive_failures = 0
        self._circuit_open_until = 0.0

    @staticmethod
    def _default_http_post(url: str, data: bytes, timeout: float) -> Dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
                "User-Agent": "Safora-SafeGuard-Engine/1.0",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout, context=get_ssl_context()) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def is_circuit_open(self) -> bool:
        return time.monotonic() < self._circuit_open_until

    def query(self, ql: str) -> Dict[str, Any]:
        """Execute an Overpass QL query with retries and mirror fallback."""
        if self.is_circuit_open():
            raise OverpassError("Overpass circuit breaker is open; skipping external query.")

        encoded = urllib.parse.urlencode({"data": ql}).encode("utf-8")
        last_exc: Optional[Exception] = None

        for attempt in range(self.max_retries + 1):
            for endpoint in self.endpoints:
                try:
                    payload = self._http_post(endpoint, encoded, self.timeout_seconds)
                    if not isinstance(payload, dict) or "elements" not in payload:
                        raise OverpassError(f"Malformed Overpass payload from {endpoint}")
                    self._consecutive_failures = 0
                    self._circuit_open_until = 0.0
                    return payload
                except Exception as exc:
                    last_exc = exc
                    logger.warning(
                        "Overpass query failed on %s (attempt %d/%d): %s",
                        endpoint,
                        attempt + 1,
                        self.max_retries + 1,
                        exc,
                    )
            if attempt < self.max_retries:
                time.sleep(self.backoff_base * (2 ** attempt))

        self._consecutive_failures += 1
        if self._consecutive_failures >= self.circuit_breaker_threshold:
            self._circuit_open_until = time.monotonic() + self.circuit_breaker_cooldown
            logger.error(
                "Overpass circuit breaker tripped for %.0fs after %d consecutive failures.",
                self.circuit_breaker_cooldown,
                self._consecutive_failures,
            )
        raise OverpassError(f"All Overpass endpoints failed: {last_exc}") from last_exc

    @staticmethod
    def build_lighting_query(bbox: Tuple[float, float, float, float], limit: int = 500) -> str:
        s, w, n, e = bbox
        return (
            f"[out:json][timeout:18];("
            f'node["highway"="street_lamp"]({s},{w},{n},{e});'
            f'way["lit"~"^(yes|no|limited)$"]({s},{w},{n},{e});'
            f");out center {limit};"
        )

    @staticmethod
    def build_emergency_query(bbox: Tuple[float, float, float, float], limit: int = 300) -> str:
        s, w, n, e = bbox
        return (
            f"[out:json][timeout:18];("
            f'node["amenity"~"^(police|hospital|clinic|fire_station)$"]({s},{w},{n},{e});'
            f'way["amenity"~"^(police|hospital|clinic|fire_station)$"]({s},{w},{n},{e});'
            f");out center {limit};"
        )

    @staticmethod
    def build_infrastructure_query(bbox: Tuple[float, float, float, float], limit: int = 500) -> str:
        s, w, n, e = bbox
        return (
            f"[out:json][timeout:18];("
            f'way["highway"~"^(footway|pedestrian|steps|living_street|residential)$"]["surface"]({s},{w},{n},{e});'
            f'way["sidewalk"~"^(both|left|right|yes|no|none|separate)$"]({s},{w},{n},{e});'
            f");out center {limit};"
        )

    def collect_city_data(
        self,
        cities: Optional[Dict[str, Tuple[float, float, float, float]]] = None,
    ) -> OverpassFetchResult:
        """Collect lighting, emergency services, and infrastructure across configured cities."""
        target_cities = cities or DEFAULT_CITY_BBOXES
        result = OverpassFetchResult()

        for area, bbox in target_cities.items():
            for kind, builder, parser, target_list in (
                ("lighting", self.build_lighting_query, parse_lighting_elements, result.lighting),
                ("emergency", self.build_emergency_query, parse_emergency_elements, result.emergency_services),
                ("infrastructure", self.build_infrastructure_query, parse_infrastructure_elements, result.infrastructure),
            ):
                try:
                    data = self.query(builder(bbox))
                    parsed = parser(area, data.get("elements", []))
                    target_list.extend(parsed)
                except OverpassError as exc:
                    msg = f"{area}/{kind}: {exc}"
                    result.errors.append(msg)
                    logger.warning("Overpass collection error (%s)", msg)

        return result
