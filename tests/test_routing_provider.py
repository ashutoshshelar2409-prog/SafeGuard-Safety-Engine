"""
Unit Tests for Routing Providers (Member 2).
Tests OSRM URL construction, coordinate normalization, error handling, and mock provider.
"""

import json
import unittest
from unittest.mock import patch, MagicMock
import urllib.error

from src.models.route_request import Coordinate, RouteRequest
from src.providers.routing_provider import (
    OSRMProvider,
    MockRoutingProvider,
    RoutingAPIError,
    RoutingConnectionError,
    NoRouteFoundError
)


class TestRoutingProvider(unittest.TestCase):

    def setUp(self):
        self.origin = Coordinate(12.9716, 77.5946)
        self.destination = Coordinate(12.9850, 77.6100)
        self.request = RouteRequest(origin=self.origin, destination=self.destination, profile="driving")

    def test_osrm_url_construction(self):
        provider = OSRMProvider(base_url="https://router.project-osrm.org")
        url = provider._build_url(self.request)

        # Coordinate syntax must be: {lon1},{lat1};{lon2},{lat2}
        expected_coords = f"{self.origin.longitude:.6f},{self.origin.latitude:.6f};{self.destination.longitude:.6f},{self.destination.latitude:.6f}"
        self.assertIn(expected_coords, url)
        self.assertIn("/route/v1/driving/", url)
        self.assertIn("overview=full", url)
        self.assertIn("geometries=geojson", url)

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
            supported_profiles=["driving", "walking", "cycling", "foot", "bike"]
        )
        self.assertEqual(custom_provider._resolve_profile("walking"), "foot")
        self.assertEqual(custom_provider._resolve_profile("foot"), "foot")
        self.assertEqual(custom_provider._resolve_profile("cycling"), "bike")
        self.assertEqual(custom_provider._resolve_profile("driving"), "driving")

    @patch("urllib.request.urlopen")
    def test_osrm_coordinate_normalization(self, mock_urlopen):
        """
        Verify that OSRM GeoJSON [lon, lat] coordinates are correctly mapped to
        {'latitude': lat, 'longitude': lon} for Member 1's Route model.
        """
        mock_response = MagicMock()
        mock_response.getcode.return_value = 200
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
                            [77.6100, 12.9850]
                        ]
                    }
                }
            ]
        }
        mock_response.read.return_value = json.dumps(mock_payload).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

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

    @patch("urllib.request.urlopen")
    def test_osrm_no_route_error(self, mock_urlopen):
        mock_response = MagicMock()
        mock_response.getcode.return_value = 200
        mock_response.read.return_value = json.dumps({"code": "NoRoute"}).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        provider = OSRMProvider()
        with self.assertRaises(NoRouteFoundError):
            provider.get_routes(self.request)

    @patch("urllib.request.urlopen")
    def test_osrm_network_connection_error(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.URLError("Connection refused")

        provider = OSRMProvider()
        with self.assertRaises(RoutingConnectionError):
            provider.get_routes(self.request)

    @patch("urllib.request.urlopen")
    def test_osrm_http_api_error(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.HTTPError(
            url="https://router.project-osrm.org",
            code=500,
            msg="Internal Server Error",
            hdrs={},
            fp=None
        )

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

    @patch("urllib.request.urlopen")
    def test_osrm_detour_waypoints_produce_three_to_five_routes(self, mock_urlopen):
        """When direct OSRM returns only 1 route, detour waypoints yield 3-5 distinct routes."""
        def fake_urlopen(req, timeout=10, **_kwargs):
            url = req.full_url
            # Extract via-point or direct signature to return distinct geometries
            if url.count(";") == 2:
                # 3 points -> detour query
                parts = url.split("/route/v1/driving/")[1].split("?")[0].split(";")
                via_lon, via_lat = [float(x) for x in parts[1].split(",")]
                coords = [[77.5946, 12.9716], [via_lon, via_lat], [77.6100, 12.9850]]
                dist = 3600.0 + abs(via_lat - 12.978) * 100000
            else:
                coords = [[77.5946, 12.9716], [77.6020, 12.9780], [77.6100, 12.9850]]
                dist = 3200.0

            resp = MagicMock()
            resp.getcode.return_value = 200
            resp.read.return_value = json.dumps({
                "code": "Ok",
                "routes": [{"distance": dist, "duration": dist / 5.0, "geometry": {"coordinates": coords}}],
            }).encode("utf-8")
            ctx = MagicMock()
            ctx.__enter__.return_value = resp
            return ctx

        mock_urlopen.side_effect = fake_urlopen
        provider = OSRMProvider()
        routes = provider.get_routes(self.request)
        self.assertGreaterEqual(len(routes), 3)
        self.assertLessEqual(len(routes), 5)
        self.assertEqual([r.route_id for r in routes], [f"route_{i}" for i in range(1, len(routes) + 1)])


if __name__ == "__main__":
    unittest.main()
