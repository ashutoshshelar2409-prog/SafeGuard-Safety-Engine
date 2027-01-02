"""
Unit Tests for Routing Providers (Member 2).
Tests OSRM URL construction, coordinate normalization, pooled HTTP error handling,
parallel detour discovery, and mock provider.
"""

import unittest
from unittest.mock import patch, MagicMock

import httpx

from src.models.route_request import Coordinate, RouteRequest
from src.providers.routing_provider import (
    OSRMProvider,
    MockRoutingProvider,
    RoutingAPIError,
    RoutingConnectionError,
    NoRouteFoundError,
)


def _mock_httpx_response(status_code=200, payload=None, reason="OK"):
    resp = MagicMock()
    resp.status_code = status_code
    resp.reason_phrase = reason
    if payload is not None:
        resp.json.return_value = payload
    return resp


class TestRoutingProvider(unittest.TestCase):

    def setUp(self):
        self.origin = Coordinate(12.9716, 77.5946)
        self.destination = Coordinate(12.9850, 77.6100)
        self.request = RouteRequest(origin=self.origin, destination=self.destination, profile="driving")

    def test_osrm_url_construction(self):
        provider = OSRMProvider(base_url="https://router.project-osrm.org")
        url = provider._build_url(self.request)

        # Coordinate syntax must be: {lon1},{lat1};{lon2},{lat2}
        expected_coords = (
            f"{self.origin.longitude:.6f},{self.origin.latitude:.6f};"
            f"{self.destination.longitude:.6f},{self.destination.latitude:.6f}"
        )
        self.assertIn(expected_coords, url)
        self.assertIn("/route/v1/driving/", url)
        self.assertIn("overview=full", url)
        self.assertIn("geometries=geojson", url)

        fast_provider = OSRMProvider(base_url="https://router.project-osrm.org", overview="simplified")
        self.assertIn("overview=simplified", fast_provider._build_url(self.request))

    def test_osrm_profile_mapping_honesty(self):
        # Public demo server only supports driving; walking/cycling are honestly rejected
        public_provider = OSRMProvider()
        self.assertEqual(public_provider._resolve_profile("driving"), "driving")
        with self.assertRaises(ValueError):
            public_provider._resolve_profile("walking")
        with self.assertRaises(ValueError):
            public_provider._resolve_profile("cycling")

        # Custom provider configured with supported profiles maps properly
        custom_provider = OSRMProvider(
            base_url="http://custom-osrm.internal",
            supported_profiles=["driving", "walking", "cycling", "foot", "bike"],
        )
        self.assertEqual(custom_provider._resolve_profile("walking"), "foot")
        self.assertEqual(custom_provider._resolve_profile("foot"), "foot")
        self.assertEqual(custom_provider._resolve_profile("cycling"), "bike")
        self.assertEqual(custom_provider._resolve_profile("driving"), "driving")

    @patch("src.providers.routing_provider._get_shared_http_client")
    def test_osrm_coordinate_normalization(self, mock_get_client):
        """
        Verify that OSRM GeoJSON [lon, lat] coordinates are correctly mapped to
        {'latitude': lat, 'longitude': lon} for Member 1's Route model.
        """
        mock_payload = {
            "code": "Ok",
            "routes": [
                {
                    "distance": 3500.0,  # meters
                    "duration": 480.0,   # seconds (8 mins)
                    "geometry": {
                        "coordinates": [
                            [77.5946, 12.9716],
                            [77.6000, 12.9780],
                            [77.6100, 12.9850],
                        ]
                    },
                }
            ],
        }
        mock_client = MagicMock()
        mock_client.get.return_value = _mock_httpx_response(200, mock_payload)
        mock_get_client.return_value = mock_client

        provider = OSRMProvider()
        routes = provider.get_routes(self.request)

        self.assertEqual(len(routes), 1)
        route = routes[0]
        self.assertEqual(route.distance_km, 3.5)
        self.assertEqual(route.duration_minutes, 8.0)
        self.assertEqual(len(route.coordinates), 3)

        # Verify latitude and longitude are NOT swapped
        first_pt = route.coordinates[0]
        self.assertEqual(first_pt["latitude"], 12.9716)
        self.assertEqual(first_pt["longitude"], 77.5946)

    @patch("src.providers.routing_provider._get_shared_http_client")
    def test_osrm_no_route_error(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get.return_value = _mock_httpx_response(200, {"code": "NoRoute"})
        mock_get_client.return_value = mock_client

        provider = OSRMProvider()
        with self.assertRaises(NoRouteFoundError):
            provider.get_routes(self.request)

    @patch("src.providers.routing_provider._get_shared_http_client")
    def test_osrm_network_connection_error(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get.side_effect = httpx.ConnectError("Connection refused")
        mock_get_client.return_value = mock_client

        provider = OSRMProvider()
        with self.assertRaises(RoutingConnectionError):
            provider.get_routes(self.request)

    @patch("src.providers.routing_provider._get_shared_http_client")
    def test_osrm_http_api_error(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get.return_value = _mock_httpx_response(500, None, reason="Internal Server Error")
        mock_get_client.return_value = mock_client

        provider = OSRMProvider()
        with self.assertRaises(RoutingAPIError):
            provider.get_routes(self.request)

    def test_mock_routing_provider(self):
        provider = MockRoutingProvider()
        routes = provider.get_routes(self.request)
        self.assertEqual(len(routes), 4)
        self.assertGreaterEqual(len(routes), 3)
        self.assertLessEqual(len(routes), 5)
        for r in routes:
            self.assertGreater(len(r.coordinates), 0)

    @patch("src.providers.routing_provider._get_shared_http_client")
    def test_osrm_detour_waypoints_produce_three_to_five_routes(self, mock_get_client):
        """When direct OSRM returns only 1 route, parallel detour waypoints yield 3-5 distinct routes."""
        def fake_get(url, headers=None, timeout=10):
            if url.count(";") == 2:
                parts = url.split("/route/v1/driving/")[1].split("?")[0].split(";")
                via_lon, via_lat = [float(x) for x in parts[1].split(",")]
                coords = [[77.5946, 12.9716], [via_lon, via_lat], [77.6100, 12.9850]]
                dist = 3600.0 + abs(via_lat - 12.978) * 100000
            else:
                coords = [[77.5946, 12.9716], [77.6020, 12.9780], [77.6100, 12.9850]]
                dist = 3200.0

            return _mock_httpx_response(
                200,
                {
                    "code": "Ok",
                    "routes": [{"distance": dist, "duration": dist / 5.0, "geometry": {"coordinates": coords}}],
                },
            )

        mock_client = MagicMock()
        mock_client.get.side_effect = fake_get
        mock_get_client.return_value = mock_client

        provider = OSRMProvider()
        routes = provider.get_routes(self.request)
        self.assertGreaterEqual(len(routes), 3)
        self.assertLessEqual(len(routes), 5)
        self.assertEqual([r.route_id for r in routes], [f"route_{i}" for i in range(1, len(routes) + 1)])


if __name__ == "__main__":
    unittest.main()
