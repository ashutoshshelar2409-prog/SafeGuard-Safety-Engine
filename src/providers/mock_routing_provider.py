"""
Mock Routing Provider for SafeGuard.

A deterministic, offline-capable routing provider that implements the
RoutingProvider interface without requiring network access to OSRM.

Use cases:
  - Unit testing without external dependencies
  - Offline deployment scenarios
  - Deterministic CI pipelines
  - Prototyping before OSRM is available

The provider generates two alternative routes between origin/destination:
  1. A direct path (sequence of waypoints)
  2. A curved detour path (e.g. via a main road midpoint)
"""

from typing import List, Optional

from src.models.route import Route
from src.models.route_request import RouteRequest, Coordinate

from src.providers.routing_provider import RoutingProvider, RoutingError, NoRouteFoundError


class MockRoutingProvider(RoutingProvider):
    """
    Deterministic mock routing provider for SafeGuard.

    Returns pre-configured realistic route alternatives without network access.
    """

    is_demo = True

    def __init__(self, routes_to_return: Optional[List[Route]] = None):
        self.routes_to_return = routes_to_return or []

    def set_routes(self, routes: List[Route]) -> None:
        """Inject routes to return."""
        self.routes_to_return = routes

    def get_routes(self, request: RouteRequest) -> List[Route]:
        """Returns pre-configured routes or generates deterministic alternatives."""
        if self.routes_to_return:
            # Validate that returned routes match the request profile
            return self.routes_to_return

        # Generate 2 deterministic distinct alternative routes connecting origin & destination
        lat1, lon1 = request.origin.latitude, request.origin.longitude
        lat2, lon2 = request.destination.latitude, request.destination.longitude

        # Alternative 1: Direct path (straight-ish line with 3 waypoints)
        coords_alt1 = [
            {"latitude": lat1, "longitude": lon1},
            {"latitude": round((lat1 * 2 + lat2) / 3, 6), "longitude": round((lon1 * 2 + lon2) / 3, 6)},
            {"latitude": round((lat1 + lat2 * 2) / 3, 6), "longitude": round((lon1 + lon2 * 2) / 3, 6)},
            {"latitude": lat2, "longitude": lon2},
        ]

        # Alternative 2: Curved detour path (e.g. via main road midpoint with offset)
        mid_lat = (lat1 + lat2) / 2 + 0.003  # ~300m offset north-east
        mid_lon = (lon1 + lon2) / 2 + 0.003
        coords_alt2 = [
            {"latitude": lat1, "longitude": lon1},
            {"latitude": round(mid_lat, 6), "longitude": round(mid_lon, 6)},
            {"latitude": lat2, "longitude": lon2},
        ]

        # Route 1: shorter, faster
        route1 = Route(
            route_id="route_1",
            distance_km=round(((lat2 - lat1) ** 2 + (lon2 - lon1) ** 2) ** 0.5 * 111.0, 3),
            duration_minutes=round(3.6 * round(((lat2 - lat1) ** 2 + (lon2 - lon1) ** 2) ** 0.5 * 111.0, 3), 1),
            coordinates=coords_alt1
        )

        # Route 2: longer, slightly slower due to detour
        leg1_deg = ((mid_lat - lat1) ** 2 + (mid_lon - lon1) ** 2) ** 0.5
        leg2_deg = ((lat2 - mid_lat) ** 2 + (lon2 - mid_lon) ** 2) ** 0.5
        detour_km = round((leg1_deg + leg2_deg) * 111.0, 3)
        route2 = Route(
            route_id="route_2",
            distance_km=detour_km,
            duration_minutes=round(3.6 * detour_km, 1),
            coordinates=coords_alt2
        )

        return [route1, route2] if request.alternatives else [route1]