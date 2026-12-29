"""
Routing Provider Layer (Member 2).
Interacts with real external routing engines (OSRM) to calculate alternative routes,
extract geometries, distances, and travel times, and normalizes coordinates
for SafeGuard's Safety Engine.
"""

from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import math
import os
import urllib.error
import urllib.request
from typing import Any, List, Optional, Tuple

from src.models.route import Route
from src.models.route_request import Coordinate, RouteRequest
from src.utils.http_ssl import get_ssl_context

logger = logging.getLogger(__name__)


class RoutingError(Exception):
    """Base exception for routing failures."""
    pass


class RoutingConnectionError(RoutingError):
    """Raised when the routing provider cannot be reached (network/timeout)."""
    pass


class RoutingAPIError(RoutingError):
    """Raised when routing provider returns an HTTP error or error code."""
    pass


class NoRouteFoundError(RoutingError):
    """Raised when no viable route exists between origin and destination."""
    pass


class RoutingProvider(ABC):
    """Abstract interface for routing engines."""

    is_demo = False

    @abstractmethod
    def get_routes(self, request: RouteRequest) -> List[Route]:
        """
        Calculate one or more route alternatives for the given request.

        Args:
            request (RouteRequest): Validated origin, destination, profile, and options.

        Returns:
            List[Route]: List of Member 1 Route instances.

        Raises:
            RoutingError: If calculation or network fails.
        """
        pass


class OSRMProvider(RoutingProvider):
    """
    Real routing provider integrating with Open Source Routing Machine (OSRM).
    Fetches real road network routes, alternative paths, geometry, distance, and duration.
    """

    DEFAULT_BASE_URL = "https://router.project-osrm.org"
    PROFILE_MAP = {
        "driving": "driving",
        "car": "driving",
        "walking": "foot",
        "foot": "foot",
        "cycling": "bike",
        "bike": "bike",
    }

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout_seconds: float = 4.5,
        user_agent: str = "SafeGuard-Safety-Engine/1.0",
        supported_profiles: Optional[List[str]] = None
    ):
        """
        Initialize OSRM routing provider.

        Args:
            base_url (str, optional): OSRM server URL. Defaults to env OSRM_BASE_URL or public demo.
            timeout_seconds (float): Network request timeout.
            user_agent (str): Request User-Agent header.
            supported_profiles (list, optional): Explicit list of supported profiles for this instance.
        """
        raw_url = (
            base_url
            or os.environ.get("OSRM_BASE_URL")
            or self.DEFAULT_BASE_URL
        )
        self.base_url = raw_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.user_agent = user_agent

        # Check provider profile capabilities honestly:
        # The public demo OSRM instance (router.project-osrm.org) ONLY hosts the car/driving profile.
        # Walking and cycling are not supported by the public demo server.
        # Self-hosted OSRM instances or custom setups can specify supported profiles explicitly.
        if supported_profiles is not None:
            self.supported_profiles = tuple(p.lower() for p in supported_profiles)
        elif self.base_url == self.DEFAULT_BASE_URL:
            self.supported_profiles = ("driving", "car")
        else:
            self.supported_profiles = ("driving", "car", "walking", "foot", "cycling", "bike")

    def _resolve_profile(self, profile: str) -> str:
        """
        Map generic profile names to OSRM mode profiles while verifying provider capabilities.
        Reports unsupported profiles honestly rather than returning deceptive routing data.
        """
        prof_key = (profile or "driving").lower()
        if prof_key not in self.supported_profiles:
            if self.base_url == self.DEFAULT_BASE_URL:
                raise ValueError(
                    f"Routing profile '{profile}' is not supported by the public OSRM server ({self.base_url}). "
                    "The public demo server only hosts the 'driving' profile. "
                    "Walking and cycling routing require a dedicated OSRM instance."
                )
            raise ValueError(
                f"Routing profile '{profile}' is not supported by OSRM provider at {self.base_url}. "
                f"Supported profiles: {list(self.supported_profiles)}"
            )
        return self.PROFILE_MAP.get(prof_key, "driving")

    def _build_url(self, request: RouteRequest, via: Optional[Coordinate] = None) -> str:
        """Build OSRM route request URL with proper coordinate order (lon,lat)."""
        mode = self._resolve_profile(request.profile)
        if via is not None:
            coords_str = (
                f"{request.origin.longitude:.6f},{request.origin.latitude:.6f};"
                f"{via.longitude:.6f},{via.latitude:.6f};"
                f"{request.destination.longitude:.6f},{request.destination.latitude:.6f}"
            )
            alt_param = "false"
        else:
            # OSRM coordinate syntax: {lon1},{lat1};{lon2},{lat2}
            coords_str = (
                f"{request.origin.longitude:.6f},{request.origin.latitude:.6f};"
                f"{request.destination.longitude:.6f},{request.destination.latitude:.6f}"
            )
            alt_param = "3" if request.alternatives else "false"
        # Request full GeoJSON geometries so coordinates are exact
        return (
            f"{self.base_url}/route/v1/{mode}/{coords_str}"
            f"?overview=full&geometries=geojson&alternatives={alt_param}&steps=false"
        )

    def _fetch_osrm_routes(self, url: str, timeout_override: Optional[float] = None) -> List[Route]:
        """Execute a single OSRM HTTP request and normalize returned Route objects."""
        headers = {
            "User-Agent": self.user_agent,
            "Accept": "application/json"
        }

        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(
                req,
                timeout=timeout_override or self.timeout_seconds,
                context=get_ssl_context(),
            ) as response:
                status_code = response.getcode()
                if status_code != 200:
                    raise RoutingAPIError(f"OSRM returned HTTP status {status_code}")
                raw_bytes = response.read()
                data = json.loads(raw_bytes.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise RoutingAPIError(f"OSRM HTTP error {exc.code}: {exc.reason}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RoutingConnectionError(
                f"Failed to connect to OSRM routing provider at {self.base_url}: {exc}"
            ) from exc
        except json.JSONDecodeError as exc:
            raise RoutingAPIError(f"Invalid JSON response received from OSRM: {exc}") from exc

        code = data.get("code")
        if code == "NoRoute":
            raise NoRouteFoundError("No road route could be found between origin and destination.")
        if code != "Ok":
            message = data.get("message", code)
            raise RoutingAPIError(f"OSRM service error: {message}")

        raw_routes = data.get("routes", [])
        if not raw_routes:
            raise NoRouteFoundError("OSRM response contained no routes.")

        parsed: List[Route] = []
        for idx, r in enumerate(raw_routes):
            dist_km = round(float(r.get("distance", 0.0)) / 1000.0, 3)
            seconds = r.get("duration")
            if not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds < 0:
                raise RoutingAPIError("Routing provider returned an invalid travel duration.")
            dur_mins = seconds / 60.0

            geometry = r.get("geometry", {})
            geo_coords = geometry.get("coordinates", [])

            normalized_coords = []
            for point in geo_coords:
                if isinstance(point, (list, tuple)) and len(point) >= 2:
                    lon = float(point[0])
                    lat = float(point[1])
                    normalized_coords.append({"latitude": lat, "longitude": lon})

            if len(normalized_coords) < 2:
                raise RoutingAPIError("Routing provider returned incomplete route geometry.")

            parsed.append(
                Route(
                    route_id=f"route_{idx + 1}",
                    distance_km=dist_km,
                    duration_minutes=dur_mins,
                    coordinates=normalized_coords,
                )
            )
        return parsed

    @staticmethod
    def _route_signature(route: Route) -> Tuple[Any, ...]:
        """Coarse geometric signature to filter identical detour routes."""
        coords = route.coordinates
        mid = coords[len(coords) // 2]
        q1 = coords[len(coords) // 4]
        q3 = coords[(3 * len(coords)) // 4]
        return (
            round(route.distance_km, 2),
            round(q1["latitude"], 4),
            round(q1["longitude"], 4),
            round(mid["latitude"], 4),
            round(mid["longitude"], 4),
            round(q3["latitude"], 4),
            round(q3["longitude"], 4),
        )

    @staticmethod
    def _detour_waypoints(origin: Coordinate, destination: Coordinate) -> List[Coordinate]:
        """Compute left/right perpendicular midpoint detours to discover 3-5 distinct routes."""
        dlat = destination.latitude - origin.latitude
        dlon = destination.longitude - origin.longitude
        chord = math.hypot(dlat, dlon)
        if chord < 1e-4:
            return []

        perp_lat = -dlon / chord
        perp_lon = dlat / chord
        mid_lat = (origin.latitude + destination.latitude) / 2.0
        mid_lon = (origin.longitude + destination.longitude) / 2.0

        waypoints: List[Coordinate] = []
        for scale in (0.20, -0.20, 0.35, -0.35):
            offset = max(0.0015, min(0.012, chord * abs(scale))) * (1 if scale > 0 else -1)
            cand_lat = max(-89.9, min(89.9, mid_lat + perp_lat * offset))
            cand_lon = max(-179.9, min(179.9, mid_lon + perp_lon * offset))
            waypoints.append(Coordinate(latitude=cand_lat, longitude=cand_lon))
        return waypoints

    def get_routes(self, request: RouteRequest) -> List[Route]:
        """
        Fetches up to `request.max_alternatives` (3-5) distinct route alternatives from OSRM.
        When direct OSRM returns fewer than 3 routes, queries perpendicular detour waypoints
        in parallel to surface additional real street alternatives.
        """
        primary_routes = self._fetch_osrm_routes(self._build_url(request))
        if not request.alternatives:
            return primary_routes[:1]

        limit = max(1, min(5, request.max_alternatives))
        unique: List[Route] = []
        seen = set()
        for r in primary_routes:
            sig = self._route_signature(r)
            if sig not in seen:
                seen.add(sig)
                unique.append(r)

        target_min = min(limit, 3)
        if len(unique) < target_min:
            waypoints = self._detour_waypoints(request.origin, request.destination)
            if waypoints:
                def _query_via(wp: Coordinate) -> List[Route]:
                    try:
                        return self._fetch_osrm_routes(
                            self._build_url(request, via=wp),
                            timeout_override=min(self.timeout_seconds, 2.5),
                        )
                    except RoutingError:
                        return []

                with ThreadPoolExecutor(max_workers=min(4, len(waypoints))) as pool:
                    for batch in pool.map(_query_via, waypoints):
                        for r in batch:
                            sig = self._route_signature(r)
                            if sig not in seen:
                                seen.add(sig)
                                unique.append(r)
                                if len(unique) >= limit:
                                    break
                        if len(unique) >= limit:
                            break

        result: List[Route] = []
        for idx, r in enumerate(unique[:limit]):
            result.append(
                Route(
                    route_id=f"route_{idx + 1}",
                    distance_km=r.distance_km,
                    duration_minutes=r.duration_minutes,
                    coordinates=r.coordinates,
                )
            )
        return result


class MockRoutingProvider(RoutingProvider):
    """
    Deterministic routing provider for testing and offline scenarios.
    Returns pre-configured realistic route alternatives without network access.
    """

    is_demo = True

    def __init__(self, routes_to_return: Optional[List[Route]] = None):
        self.routes_to_return = routes_to_return or []

    def set_routes(self, routes: List[Route]) -> None:
        """Inject routes to return."""
        self.routes_to_return = routes

    def get_routes(self, request: RouteRequest) -> List[Route]:
        """Returns pre-configured routes or generates deterministic alternatives between endpoints."""
        if self.routes_to_return:
            return self.routes_to_return

        # Generate 4 deterministic distinct alternative routes connecting origin & destination
        lat1, lon1 = request.origin.latitude, request.origin.longitude
        lat2, lon2 = request.destination.latitude, request.destination.longitude
        mid_lat = (lat1 + lat2) / 2
        mid_lon = (lon1 + lon2) / 2

        coords_alt1 = [
            {"latitude": lat1, "longitude": lon1},
            {"latitude": round((lat1 * 2 + lat2) / 3, 6), "longitude": round((lon1 * 2 + lon2) / 3, 6)},
            {"latitude": round((lat1 + lat2 * 2) / 3, 6), "longitude": round((lon1 + lon2 * 2) / 3, 6)},
            {"latitude": lat2, "longitude": lon2},
        ]
        coords_alt2 = [
            {"latitude": lat1, "longitude": lon1},
            {"latitude": round(mid_lat + 0.003, 6), "longitude": round(mid_lon + 0.003, 6)},
            {"latitude": lat2, "longitude": lon2},
        ]
        coords_alt3 = [
            {"latitude": lat1, "longitude": lon1},
            {"latitude": round(mid_lat - 0.003, 6), "longitude": round(mid_lon - 0.003, 6)},
            {"latitude": lat2, "longitude": lon2},
        ]
        coords_alt4 = [
            {"latitude": lat1, "longitude": lon1},
            {"latitude": round(mid_lat + 0.005, 6), "longitude": round(mid_lon - 0.002, 6)},
            {"latitude": lat2, "longitude": lon2},
        ]

        candidates = [
            Route(route_id="route_1", distance_km=3.2, duration_minutes=12.0, coordinates=coords_alt1),
            Route(route_id="route_2", distance_km=3.8, duration_minutes=16.0, coordinates=coords_alt2),
            Route(route_id="route_3", distance_km=4.1, duration_minutes=17.5, coordinates=coords_alt3),
            Route(route_id="route_4", distance_km=4.5, duration_minutes=19.0, coordinates=coords_alt4),
        ]

        if not request.alternatives:
            return candidates[:1]
        limit = max(1, min(5, request.max_alternatives))
        return candidates[:limit]
