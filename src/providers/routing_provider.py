"""
Routing Provider Layer (Member 2).
Interacts with real external routing engines (OSRM) to calculate alternative routes,
extract geometries, distances, and travel times, and normalizes coordinates
for SafeGuard's Safety Engine.
"""

from abc import ABC, abstractmethod
import json
import logging
import math
import os
import urllib.error
import urllib.request
from typing import List, Optional

from src.models.route import Route
from src.models.route_request import Coordinate, RouteRequest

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

    def _build_url(self, request: RouteRequest) -> str:
        """Build OSRM route request URL with proper coordinate order (lon,lat)."""
        mode = self._resolve_profile(request.profile)
        # OSRM coordinate syntax: {lon1},{lat1};{lon2},{lat2}
        coords_str = (
            f"{request.origin.longitude:.6f},{request.origin.latitude:.6f};"
            f"{request.destination.longitude:.6f},{request.destination.latitude:.6f}"
        )
        alt_param = "true" if request.alternatives else "false"
        # Request full GeoJSON geometries so coordinates are exact
        return (
            f"{self.base_url}/route/v1/{mode}/{coords_str}"
            f"?overview=full&geometries=geojson&alternatives={alt_param}&steps=false"
        )

    def get_routes(self, request: RouteRequest) -> List[Route]:
        """
        Fetches route alternatives from the live OSRM service.
        Extracts distance (converted to km), duration (converted to minutes),
        and normalizes GeoJSON coordinates ([lon, lat] -> {'latitude': lat, 'longitude': lon}).
        """
        url = self._build_url(request)
        headers = {
            "User-Agent": self.user_agent,
            "Accept": "application/json"
        }

        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as response:
                status_code = response.getcode()
                if status_code != 200:
                    raise RoutingAPIError(f"OSRM returned HTTP status {status_code}")
                raw_bytes = response.read()
                data = json.loads(raw_bytes.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 400:
                try:
                    error_code = json.loads(exc.read()).get("code")
                except (ValueError, AttributeError):
                    error_code = None
                if error_code in {"NoRoute", "NoSegment"}:
                    raise NoRouteFoundError("No walkable connection found.") from exc
            raise RoutingAPIError(f"OSRM HTTP error {exc.code}: {exc.reason}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RoutingConnectionError(
                f"Failed to connect to OSRM routing provider at {self.base_url}: {exc}"
            ) from exc
        except json.JSONDecodeError as exc:
            raise RoutingAPIError(f"Invalid JSON response received from OSRM: {exc}") from exc

        code = data.get("code")
        if code in {"NoRoute", "NoSegment"}:
            raise NoRouteFoundError("No road route could be found between origin and destination.")
        if code != "Ok":
            message = data.get("message", code)
            raise RoutingAPIError(f"OSRM service error: {message}")

        raw_routes = data.get("routes", [])
        if not raw_routes:
            raise NoRouteFoundError("OSRM response contained no routes.")

        routes: List[Route] = []
        for idx, r in enumerate(raw_routes[:request.max_alternatives]):
            # Distance in OSRM is meters -> convert to kilometers
            dist_km = round(float(r.get("distance", 0.0)) / 1000.0, 3)
            # Duration in OSRM is seconds -> convert to minutes
            seconds = r.get("duration")
            if not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds < 0:
                raise RoutingAPIError("Routing provider returned an invalid travel duration.")
            dur_mins = seconds / 60.0

            geometry = r.get("geometry", {})
            geo_coords = geometry.get("coordinates", [])

            # CRITICAL COORDINATE NORMALIZATION:
            # GeoJSON geometry coordinates are [longitude, latitude].
            # Member 1's Route model requires {'latitude': lat, 'longitude': lon}.
            # We explicitly map longitude to lon and latitude to lat here.
            normalized_coords = []
            for point in geo_coords:
                if isinstance(point, (list, tuple)) and len(point) >= 2:
                    lon = float(point[0])
                    lat = float(point[1])
                    normalized_coords.append({"latitude": lat, "longitude": lon})

            if len(normalized_coords) < 2:
                raise RoutingAPIError("Routing provider returned incomplete route geometry.")

            route_id = f"route_{idx + 1}"
            route = Route(
                route_id=route_id,
                distance_km=dist_km,
                duration_minutes=dur_mins,
                coordinates=normalized_coords
            )
            routes.append(route)

        return routes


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

        # Generate 2 deterministic distinct alternative routes connecting origin & destination
        lat1, lon1 = request.origin.latitude, request.origin.longitude
        lat2, lon2 = request.destination.latitude, request.destination.longitude

        # Alternative 1: Direct path
        coords_alt1 = [
            {"latitude": lat1, "longitude": lon1},
            {"latitude": round((lat1 * 2 + lat2) / 3, 6), "longitude": round((lon1 * 2 + lon2) / 3, 6)},
            {"latitude": round((lat1 + lat2 * 2) / 3, 6), "longitude": round((lon1 + lon2 * 2) / 3, 6)},
            {"latitude": lat2, "longitude": lon2},
        ]
        # Alternative 2: Curved detour path (e.g. via main road)
        mid_lat = (lat1 + lat2) / 2 + 0.003
        mid_lon = (lon1 + lon2) / 2 + 0.003
        coords_alt2 = [
            {"latitude": lat1, "longitude": lon1},
            {"latitude": round(mid_lat, 6), "longitude": round(mid_lon, 6)},
            {"latitude": lat2, "longitude": lon2},
        ]

        route1 = Route(
            route_id="route_1",
            distance_km=3.2,
            duration_minutes=12.0,
            coordinates=coords_alt1
        )
        route2 = Route(
            route_id="route_2",
            distance_km=3.8,
            duration_minutes=16.0,
            coordinates=coords_alt2
        )

        return [route1, route2] if request.alternatives else [route1]
